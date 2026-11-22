"""워커 공용 런타임 헬퍼 — 환경변수 읽기 + 로그 포맷.

mapper / cdm_consumer_* / lineage_consumer / dlq_replay / tcp_socket 워커가 같은 규칙을 쓴다 —
기본값 없음, 누락이면 기동 실패("설정 누락 시 조용히 도는 것보다 안 뜨는 게 낫다").

core/*.py 는 전 워커 이미지에 들어가므로 워커가 공유하는 상수의 단일 출처를 여기 둔다
→ core/consumer/ 는 컨슈머 3형제 이미지에만 있다.
"""
from __future__ import annotations

import os

# 전 워커 공통 로그 포맷. core/consumer/consumer.py 가 재수출하므로 `consumer.LOG_FORMAT` 도 이 값이다.
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def _env(name: str) -> str:
    if value := os.getenv(name):
        return value
    raise RuntimeError(f"missing env: {name}")
