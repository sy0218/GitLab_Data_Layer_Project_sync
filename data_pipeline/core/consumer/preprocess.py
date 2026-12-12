# ===============================================
# [preprocess.py]
#   - 전처리 함수 레지스트리
#
# (entity_type, target.name) 을 키로 전처리 함수를 등록하고 조회한다.
#
# 전처리 함수 계약:
#   - 입력 : (CDMEnvelope, StoreTarget)
#   - 출력 : 각 Consumer의 IR
#   - 조회 : resolve(entity_type, name)

# target.name을 키로 사용하는 이유 ↷
#   - 하나의 엔티티가 동일 Store에 여러 타겟을 가질 수 있기 때문

# 각 Consumer가 자신의 전처리 모듈을 import하면
# → 해당 함수가 프로세스 내 전역 레지스트리에 등록된다.
# ===============================================
from __future__ import annotations

from typing import Callable

from .. import objstore
from ..models import CDMEnvelope, StoreTarget

Preprocessor = Callable[[CDMEnvelope, StoreTarget], object]

_REG: dict[tuple[str, str], Preprocessor] = {}


def prep(entity_type: str, name: str):
    """전처리 함수 등록. 동일 키 중복 등록은 예외 처리한다."""
    def deco(fn: Preprocessor) -> Preprocessor:
        if (entity_type, name) in _REG:
            raise RuntimeError(f"칸 중복 등록: ({entity_type!r}, {name!r})")
        _REG[(entity_type, name)] = fn
        return fn
    return deco


def resolve(entity_type: str, name: str) -> Preprocessor:
    """등록된 전처리 함수 조회. 미등록 시 KeyError를 발생시킨다."""
    try:
        return _REG[(entity_type, name)]
    except KeyError:
        raise KeyError(f"전처리 미등록: ({entity_type!r}, {name!r})") from None


def has(entity_type: str, name: str) -> bool:
    """전처리 함수 등록 여부 확인. 기존 수동 등록 함수를 보호한다."""
    return (entity_type, name) in _REG


def check_coverage(store: str, tenant: str) -> None:
    """기동 시 YAML 설정과 전처리 함수 등록 상태를 검증한다.

    - YAML 필수 키 및 토픽 간 설정 규칙 검증
    - 해당 테넌트의 대상 Store별 전처리 함수 등록 여부 확인
    - 중복 타겟 및 전처리 누락 시 기동 실패

    다른 테넌트의 설정과 전처리 함수는 검증 대상에서 제외한다.
    """
    docs = objstore.topic_configs()

    for topic, doc in docs.items():
        if not isinstance(doc, dict) or not {"tenant", "entity", "targets"} <= doc.keys():
            raise ValueError(f"'tenant'/'entity'/'targets' 키가 필요함: {topic}")

    objstore.check_cross_topic_rules(docs)

    declared: set[tuple[str, str]] = set()

    for doc in docs.values():
        if doc["tenant"] != tenant:
            continue

        entity_type = doc["entity"]

        for t in doc["targets"]:
            target = StoreTarget(**t)

            if target.store != store:
                continue

            key = (entity_type, target.name)

            if key in declared:
                raise RuntimeError(f"중복 타겟 name: ({entity_type!r}, {target.name!r})")

            declared.add(key)

    missing = declared - set(_REG)

    if missing:
        raise RuntimeError(
            f"칸 없는 YAML 타겟(tenant={tenant}, store={store}): {sorted(missing)}"
        )
