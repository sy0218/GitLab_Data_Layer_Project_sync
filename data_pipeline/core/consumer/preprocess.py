"""전처리 칸(preprocessor) 레지스트리 — (entity_type, target.name) → 칸 함수.

칸은 입력/출력/조회가 고정된다:
  - 입력 : (CDMEnvelope, StoreTarget)  — 모든 칸 동일 시그니처
  - 출력 : 각 컨슈머의 IR (cdm_consumer_*/ir.py)
  - 조회 : resolve(entity_type, name)

키가 store 가 아니라 target.name 인 이유: 한 엔티티가 같은 store 에 타겟을 여러 개
가질 수 있어(예: RDB 두 테이블), 중복 안 되는 name 으로 구분한다.

한 프로세스 = 한 컨슈머이므로 레지스트리는 모듈 전역 하나면 된다 — 각 컨슈머의
runner 가 자기 preprocess 패키지만 import 하면 자기 칸만 등록된다.
"""
from __future__ import annotations

from typing import Callable

from .. import objstore
from ..models import CDMEnvelope, StoreTarget

Preprocessor = Callable[[CDMEnvelope, StoreTarget], object]

_REG: dict[tuple[str, str], Preprocessor] = {}


def prep(entity_type: str, name: str):
    """칸 등록 데코레이터. (entity_type, target.name) 으로 등록한다."""
    def deco(fn: Preprocessor) -> Preprocessor:
        if (entity_type, name) in _REG:
            raise RuntimeError(f"칸 중복 등록: ({entity_type!r}, {name!r})")
        _REG[(entity_type, name)] = fn
        return fn
    return deco


def resolve(entity_type: str, name: str) -> Preprocessor:
    """칸 조회. 전처리 필수 → 없으면 KeyError(consumer 가 잡아 DLQ)."""
    try:
        return _REG[(entity_type, name)]
    except KeyError:
        raise KeyError(f"전처리 미등록: ({entity_type!r}, {name!r})") from None


def has(entity_type: str, name: str) -> bool:
    """등록 여부 조회 — 제네릭 칸 등록 루프가 손으로 쓴 칸(먼저 import 됨)을
    덮어치지 않고 건너뛰기 위한 공개 조회 창구."""
    return (entity_type, name) in _REG


def check_coverage(stores: tuple[str, ...]) -> None:
    """부팅 검증 — 이 컨슈머 store 의 YAML 타겟 ↔ 등록된 칸 1:1 강제. 불일치면 기동 실패.

    YAML↔칸 어긋남(drift)을 런타임 DLQ 가 아니라 기동 시점에 잡는다. 라우팅 자체는
    봉투(env.metadata)가 담당하므로 YAML 은 여기서 검증에만 쓴다 — mapper 가 봉투에 실을
    목적지와 같은 설정(MinIO 설정 버킷)이라 검증이 유효하다.
    """
    declared: set[tuple[str, str]] = set()
    seen_entity: dict[str, str] = {}
    for key, raw in objstore.config_docs().items():
        entities = raw.get("entities")
        if not isinstance(entities, dict) or not entities:
            raise ValueError(f"'entities' 매핑이 필요함: {key}")
        for entity_type, body in entities.items():
            if entity_type in seen_entity:
                raise ValueError(
                    f"entity_type 중복(도메인 간): {entity_type!r} @ {seen_entity[entity_type]}, {key}")
            seen_entity[entity_type] = key
            if not isinstance(body, dict) or "targets" not in body:
                raise ValueError(f"{entity_type!r}: 'targets' 키가 필요함 ({key})")
            for t in body["targets"]:
                target = StoreTarget(**t)
                if target.store not in stores:
                    continue
                if (entity_type, target.name) in declared:
                    raise RuntimeError(f"중복 타겟 name: ({entity_type!r}, {target.name!r})")
                declared.add((entity_type, target.name))

    registered = set(_REG)
    if declared != registered:
        raise RuntimeError(
            f"YAML↔칸 불일치(stores={stores}) — YAML만(칸 없음): {sorted(declared - registered)}, "
            f"칸만(YAML 없음): {sorted(registered - declared)}")
