"""
IcebergWriter → Row를 Iceberg 테이블에 bulk upsert/append한다.
  - 동일한 table/conflict_cols/컬럼셋의 Row를 그룹으로 묶어 1회 커밋한다.
  - 카탈로그: PostgreSQL SqlCatalog
  - 데이터: HDFS Iceberg Warehouse
  - 테이블이 없으면 첫 배치의 스키마로 생성한다.
  - conflict_cols가 있으면 upsert, 없으면 append한다.
  - HDFS 접속 정보는 실행 환경(307-pipeline)이 관리한다.

필수 환경변수:
  - ICEBERG_CATALOG_URI : Iceberg Catalog 접속 URI
  - ICEBERG_WAREHOUSE   : Iceberg 데이터 저장 경로

HDFS 설정:
  - HADOOP_CONF_DIR   : HDFS HA 및 NameNode 설정
  - HADOOP_USER_NAME  : HDFS 실행 사용자
"""

from __future__ import annotations

import os
from collections import defaultdict

import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog

from .ir import Row

class IcebergWriter:
    """Iceberg bulk upsert/append DAO."""

    def __init__(self) -> None:
        # Catalog와 Warehouse는 환경변수로 주입한다.
        # 필수 값이 없으면 초기화 단계에서 즉시 실패한다.
        self._catalog = SqlCatalog(
            "cdm",
            uri=os.environ["ICEBERG_CATALOG_URI"],
            warehouse=os.environ["ICEBERG_WAREHOUSE"],
        )

        # 테이블 생성 여부를 캐시한다.
        self._ensured: set[str] = set()

    def _table(self, name: str, schema: pa.Schema):
        # namespace.table 형식만 허용한다.
        if "." not in name:
            raise ValueError(
                f"{name}: Iceberg 테이블은 'namespace.table' 형식이어야 함"
            )

        # 테이블이 없으면 첫 배치의 스키마로 생성한다.
        if name not in self._ensured:
            namespace = name.rsplit(".", 1)[0]

            self._catalog.create_namespace_if_not_exists(namespace)
            self._catalog.create_table_if_not_exists(name, schema=schema)

            self._ensured.add(name)

        # 최신 테이블 메타데이터를 조회한다.
        return self._catalog.load_table(name)

    def write(self, payloads: list[Row]) -> None:
        # 동일한 테이블/키/컬럼 구조의 Row를 하나의 배치로 묶는다.
        groups: dict[tuple, list[dict]] = defaultdict(list)

        for r in payloads:
            if not r.row:
                continue

            groups[
                (r.table, tuple(r.conflict_cols), tuple(r.row))
            ].append(r.row)

        for (table, conflict, _cols), rows in groups.items():
            # 테이블이 없으면 현재 배치의 스키마로 생성한다.
            tbl = self._table(
                table,
                pa.Table.from_pylist(rows).schema,
            )

            # 기존 Iceberg 스키마에 맞춰 타입과 컬럼 순서를 정렬한다.
            data = pa.Table.from_pylist(
                rows,
                schema=tbl.schema().as_arrow(),
            )

            if conflict:
                # 키 기준 upsert → 동일 데이터 재처리에도 중복을 방지한다.
                tbl.upsert(
                    data,
                    join_cols=list(conflict),
                )
            else:
                # 키가 없으면 단순 append한다.
                tbl.append(data)

    def close(self) -> None:
        # SqlCatalog의 DB 연결을 정리한다.
        engine = getattr(self._catalog, "engine", None)

        if engine is not None:
            engine.dispose()
