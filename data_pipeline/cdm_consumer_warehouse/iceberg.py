# ===========================================================
# IcebergWriter → Row 데이터를 Iceberg 테이블에 일괄 적재한다.
#
# - 동일한 테이블과 컬럼 구조의 데이터를 묶어 처리한다.
# - Catalog: PostgreSQL SqlCatalog
# - 데이터 저장소: HDFS
# - 테이블이 없으면 첫 데이터 기준으로 생성한다.
# - conflict_cols가 있으면 upsert, 없으면 append한다.
#
# 환경변수:
#     ICEBERG_CATALOG_URI
#     ICEBERG_WAREHOUSE
#     HADOOP_CONF_DIR
#     HADOOP_USER_NAME
# ===========================================================

from __future__ import annotations

import os
from collections import defaultdict

import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog

from .ir import Row


class IcebergWriter:
    """Row 데이터를 Iceberg에 일괄 적재한다."""

    def __init__(self) -> None:
        # 환경변수로 Catalog와 Warehouse를 설정한다.
        self._catalog = SqlCatalog(
            "cdm",
            uri=os.environ["ICEBERG_CATALOG_URI"],
            warehouse=os.environ["ICEBERG_WAREHOUSE"],
        )

        # 테이블 생성 여부를 기록한다.
        self._ensured: set[str] = set()

    def _table(self, name: str, schema: pa.Schema):
        # namespace.table 형식 확인
        if "." not in name:
            raise ValueError(
                f"{name}: Iceberg 테이블은 'namespace.table' 형식이어야 함"
            )

        # namespace와 테이블이 없으면 생성한다.
        if name not in self._ensured:
            namespace = name.rsplit(".", 1)[0]

            self._catalog.create_namespace_if_not_exists(namespace)
            self._catalog.create_table_if_not_exists(name, schema=schema)

            self._ensured.add(name)

        # 테이블 정보 반환
        return self._catalog.load_table(name)

    def write(self, payloads: list[Row]) -> None:
        # 테이블, 중복 방지 키, 컬럼 구성이 같은 데이터를 묶는다.
        groups: dict[tuple, list[dict]] = defaultdict(list)

        for r in payloads:
            if not r.row:
                continue

            groups[
                (r.table, tuple(r.conflict_cols), tuple(r.row))
            ].append(r.row)

        for (table, conflict, _cols), rows in groups.items():
            # 테이블이 없으면 현재 데이터의 스키마로 생성한다.
            tbl = self._table(
                table,
                pa.Table.from_pylist(rows).schema,
            )

            # 테이블 스키마에 맞춰 데이터 타입과 컬럼을 정렬한다.
            data = pa.Table.from_pylist(
                rows,
                schema=tbl.schema().as_arrow(),
            )

            if conflict:
                # 지정한 키를 기준으로 기존 데이터를 갱신하거나 추가한다.
                tbl.upsert(
                    data,
                    join_cols=list(conflict),
                )
            else:
                # 중복 확인 없이 데이터를 추가한다.
                tbl.append(data)

    def close(self) -> None:
        # Catalog DB 연결을 종료한다.
        engine = getattr(self._catalog, "engine", None)

        if engine is not None:
            engine.dispose()