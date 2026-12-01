"""CDM 도메인 설정에서 {raw 토픽: id_columns} 인덱스를 만든다.

메시지 키 컬럼의 단일 원본은 MinIO 설정 버킷의 config/*.yaml 이다 (mapper/consumer 와
같은 오브젝트). register_data_quality_schemas.py 가 만드는 인덱스와 같은 규칙이며, 같은
설정이 `required ⊇ id_columns` 를 강제하므로 DQ 게이트와 키 컬럼이 자동으로 정합한다.
규칙이 바뀌면 세 곳(여기 · objstore.raw_id_columns — register_data_quality_schemas.py 와
data_layer_tcp_socket/runner.py 는 objstore.topic_raw_id_columns 를 호출만 한다 ·
data_layer_mappers/mapper.py 의 id_columns 규칙)을 같이 고칠 것.

⚠ cdm.core.objstore 를 그대로 쓰지 못하는 건 패키지 경계 때문이다 — airflow 이미지에는 cdm
  패키지가 없다. 접속 규칙(env 이름·키 레이아웃)이 갈리지 않게 objstore 와 같은 이름을 쓴다.

env (300 ConfigMap data-layer-env / Secret data-layer-secrets → 태스크 파드 envFrom, 누락 시 topic_id_columns() 호출에서 죽는다):
- CDM_OBJSTORE_ENDPOINT / CDM_OBJSTORE_ACCESS_KEY / CDM_OBJSTORE_SECRET_KEY
- CDM_OBJSTORE_BUCKET
- CDM_OBJSTORE_CONFIG_PREFIX → objstore.CONFIG_PREFIX 와 같은 키 (원본 values.common.yaml global.env)
  import 가 아니라 호출 시점에 읽는다 → DAG 파싱(dag-processor)은 이 키 없이도 되고, 태스크 파드는 기동마다 새로 받는다
"""
from __future__ import annotations  # 반환 타입의 Minio 를 함수 정의 때 찾지 않게 (minio import 가 _client() 안이라)

import os
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import yaml  # airflow 이미지에 PyYAML 존재

if TYPE_CHECKING:  # 타입 표기용 → 실제 import 는 _client() 안 (태스크 실행 때만)
    from minio import Minio


def _env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        # 기본값을 두지 않는 이유: 접속 정보가 비면 '빈 인덱스'로 흘러가 모든 토픽이 키를 잃는다.
        raise RuntimeError(f"{name} 이 없습니다 → 300 ConfigMap data-layer-env / Secret data-layer-secrets 확인")
    return value


def _client() -> tuple[Minio, str]:
    # minio 는 import 만으로 약 0.05초 → DAG 파싱(dag-processor, 30초마다) 때 안 읽도록 여기서 import
    from minio import Minio

    url = urlparse(_env("CDM_OBJSTORE_ENDPOINT"))
    client = Minio(
        url.netloc,
        access_key=_env("CDM_OBJSTORE_ACCESS_KEY"),
        secret_key=_env("CDM_OBJSTORE_SECRET_KEY"),
        secure=url.scheme == "https",
    )
    return client, _env("CDM_OBJSTORE_BUCKET")


def _raw_id_columns(spec: dict) -> list[str]:
    """id_columns(CDM 표준 이름) → raw 컬럼명.

    publisher 는 표준화 '이전'의 raw 행에서 키를 뽑으므로, fields 의 cdm_field 선언을
    역으로 타서 raw 이름으로 되돌린다. fields 가 없으면 id_columns 가 곧 raw 이름.
    ⚠ objstore.raw_id_columns 와 같은 규칙의 사본이다(airflow 이미지엔 cdm 패키지 없음) —
      규칙을 바꾸면 그쪽과 같이 고칠 것.
    """
    to_raw: dict[str, str] = {}
    for raw_name, fspec in (spec.get("fields") or {}).items():
        out = (fspec or {}).get("cdm_field") or raw_name
        to_raw.setdefault(out, raw_name)
    return [to_raw.get(col, col) for col in (spec.get("id_columns") or [])]


def topic_id_columns() -> dict[str, list[str]]:
    """{raw 토픽명: raw id_columns}. 캐시하지 않는다 — 설정 수정이 다음 태스크에 바로 반영된다."""
    client, bucket = _client()
    config_prefix = _env("CDM_OBJSTORE_CONFIG_PREFIX")
    topics: dict[str, list[str]] = {}
    for obj in client.list_objects(bucket, prefix=config_prefix, recursive=True):
        name = obj.object_name
        # `_` 접두 키(_common.yaml)는 도메인 문서가 아니라 공용 사전 — 건너뜀
        if not name.endswith(".yaml") or name.removeprefix(config_prefix).startswith("_"):
            continue
        resp = client.get_object(bucket, name)
        try:
            raw = yaml.safe_load(resp.read().decode("utf-8")) or {}
        finally:
            resp.close()
            resp.release_conn()
        for spec in (raw.get("entities") or {}).values():
            topic = (spec or {}).get("topic")
            if topic:
                topics[topic] = _raw_id_columns(spec)
    if not topics:
        # 설정 누락을 '조용한 무키 발행'으로 흘려보내지 않는다 (시끄러운 실패가 의도).
        raise RuntimeError(f"CDM 도메인 설정이 비어있음: {bucket}/{config_prefix} (config 버킷 시드 여부 확인 → 301-rustfs README '버킷')")
    return topics
