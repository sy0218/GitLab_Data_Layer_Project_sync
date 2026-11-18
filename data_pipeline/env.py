"""워커 공용 런타임 헬퍼 — 환경변수 읽기 + 로그 포맷.

mapper / cdm_consumer_* / lineage_consumer / dlq_replay / tcp_socket 워커가 같은 규칙을 쓴다 —
기본값 없음, 누락이면 기동 실패("설정 누락 시 조용히 도는 것보다 안 뜨는 게 낫다").

전 워커 이미지에 들어가는 유일한 공용 모듈이라(tcp_socket·api 는 선별 복사, 나머지는 트리 전체)
워커가 공유하는 상수의 단일 출처를 여기 둔다 — shared/ 는 컨슈머 3형제 이미지에만 있다.
"""
from __future__ import annotations

import os

# 전 워커 공통 로그 포맷. shared.consumer 가 재수출하므로 `consumer.LOG_FORMAT` 도 이 값이다.
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def _env(name: str) -> str:
    if value := os.getenv(name):
        return value
    raise RuntimeError(f"missing env: {name}")
