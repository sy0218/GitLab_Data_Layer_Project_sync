# =======================================================
# [RDB 공통 컬럼 매핑]
# =======================================================
#   - Mapper 가 표준화한 env.data 에서 YAML fields 에 선언된 컬럼만 골라
#   → RDB 테이블 컬럼으로 넣는다.
#
# - 현재 테넌트의 Postgres 타겟만 등록
# - YAML fields의 출력 이름(to)을 컬럼명으로 사용
# - 수동 전처리 함수가 있으면 기존 함수 우선 사용
# - 동일 엔티티의 여러 타겟은 동일한 컬럼 구성 사용
#
# → 등록은 runner에서 명시적으로 호출한다.
# =======================================================
from __future__ import annotations

from ...core import objstore
from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer import preprocess as registry
from ..ir import Row


def _make(columns: list[str]):
    """
    표준 CDM 데이터를 RDB 적재용 Row로 변환한다.
      - entity_key / ingest_ts는 봉투에서 가져오고,
      - 나머지 컬럼은 env.data에서 YAML에 선언된 순서대로 추출한다.
    """
    def _pg(env: CDMEnvelope, t: StoreTarget) -> Row:
        row: dict = {"entity_key": env.entity_key}
        row.update({col: env.data.get(col) for col in columns})
        row["ingest_ts"] = env.ingest_ts
        return Row(t.table_or_label, t.conflict_cols, row)

    return _pg


def register_from_config(store: str = "Postgres", *, tenant: str) -> int:
    """
    YAML 설정을 읽어 해당 테넌트의 RDB 공통 전처리 함수를 등록한다.
      - 수동 등록된 함수는 유지하며, 실제 등록한 함수 개수를 반환한다.
      - tenant는 키워드 인자로 전달해야 한다.
    """
    count = 0

    for doc in objstore.topic_configs().values():
        if doc.get("tenant") != tenant:
            continue

        entity_type = doc.get("entity")
        fields = doc.get("fields") or {}

        if not fields:
            continue

        # YAML fields의 출력 컬럼명(to) 추출
        columns = [(fspec or {}).get("to") or raw for raw, fspec in fields.items()]

        for target in doc.get("targets") or []:
            if (target or {}).get("store") != store:
                continue

            # 수동 등록된 전처리 함수 우선
            if registry.has(entity_type, target["name"]):
                continue

            registry.prep(entity_type, target["name"])(_make(columns))
            count += 1

    return count