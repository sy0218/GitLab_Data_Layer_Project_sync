# =======================================================
# [RDB 전처리 — 제네릭 칸 1개]
#
# 표준화(이름/타입/날짜/코드값)는 mapper 가 YAML(fields)로 이미 끝냈다 — env.data 는
# CDM 표준형으로 도착한다. RDB 적재는 전 엔티티가 '표준형을 컬럼으로 1:1 투영'뿐이라
# (구조 변환 0 — 있던 8개 칸 전부 평면 매핑이었다) 엔티티별 파일 대신 등록 루프 하나로 접는다.
#
# 등록 목록의 단일 출처 = config/topics/*.yaml (이 테넌트의 Postgres 타겟이 있는 엔티티 전부):
#   - check_coverage(이 테넌트 YAML 타겟 ⊆ 등록 칸, 기동 검증)와 구성상 자동 정합.
#   - 투영 컬럼 = fields 의 출력 이름(선언 순서). fields 없는 엔티티는 등록하지 않는다
#     → 그 엔티티에 Postgres 타겟이 있으면 check_coverage 가 기동을 막는다(설정 누락 = 실패).
#   - 손으로 쓴 칸이 필요하면 qm_<entity>.py 로 만들어 register_from_config() 전에
#     import 하면 된다 — 이미 등록된 (entity, name) 쌍은 루프가 건너뛴다.
#   - ⚠ 한 엔티티에 Postgres 타겟이 여러 개면 전부 '같은 컬럼셋'(fields 출력 전체)으로
#     투영된다 — 타겟별 부분 컬럼이 필요한 순간이 오면 그 타겟만 손 칸으로 뺄 것
#     (컬럼 불일치는 기동이 아니라 INSERT 시점 DLQ 로 드러난다).
#
# 등록은 import 부수효과가 아니라 runner.run() 이 명시 호출한다(objstore I/O 를
# import 시점에 숨기지 않는다).
# =======================================================
from __future__ import annotations

from ...core import objstore
from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer import preprocess as registry
from ..ir import Row


def _make(columns: list[str]):
    """엔티티 1개용 투영 칸 — env.data(표준형)에서 선언 컬럼만 뽑아 Row 로.

    entity_key / ingest_ts 는 봉투 유래 공통 컬럼. 시각 값(ingest_ts·datetime 필드)은
    ISO8601(+09:00) '문자열' 그대로 넘긴다 — psycopg(3)가 str 파라미터를 미지정 타입으로
    보내고 PG 가 컬럼 타입(timestamptz)으로 캐스팅한다. 칸에서 datetime 파싱을 하지
    않으므로 RDB 컨슈머는 pandas/_tz 의존이 없다.
    """
    def _pg(env: CDMEnvelope, t: StoreTarget) -> Row:
        row: dict = {"entity_key": env.entity_key}
        row.update({col: env.data.get(col) for col in columns})
        row["ingest_ts"] = env.ingest_ts
        return Row(t.table_or_label, t.conflict_cols, row)

    return _pg


def register_from_config(stores: tuple[str, ...] = ("Postgres",), *, tenant: str) -> int:
    """config/topics/*.yaml 중 이 테넌트의 Postgres 타겟 전부에 제네릭 칸을 등록한다. 반환 = 등록 수.

    tenant 는 키워드 전용 → 옛 호출 register_from_config(STORES) 가 남아 있으면 TypeError 로 바로 드러난다.
    """
    count = 0
    for doc in objstore.topic_configs().values():
        if doc.get("tenant") != tenant:
            continue  # 다른 테넌트 → 그 테넌트 컨슈머 몫 (같은 entity 라도 fields 가 다를 수 있다)
        entity_type = doc.get("entity")
        fields = doc.get("fields") or {}
        if not fields:
            continue  # 표준화 미선언 엔티티 → 제네릭 투영 불가(컬럼 목록을 모름)
        columns = [(fspec or {}).get("to") or raw for raw, fspec in fields.items()]
        for target in doc.get("targets") or []:
            if (target or {}).get("store") not in stores:
                continue
            if registry.has(entity_type, target["name"]):
                continue  # 손으로 쓴 칸이 먼저 등록됨 → 그쪽 우선
            registry.prep(entity_type, target["name"])(_make(columns))
            count += 1
    return count
