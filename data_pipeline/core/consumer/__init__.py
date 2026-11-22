"""CDM Consumer 공통 코드 — 세 컨슈머(cdm_consumer_rdb/graph/warehouse)가 공유하는 최소한.

consumer.py   : 공통 소비 루프 (bulk → 단건 fallback → DLQ → lineage → commit)
preprocess.py : 전처리 칸 레지스트리(prep/resolve) + 기동 시 YAML↔칸 정합성 검증
_tz.py        : 시각 파싱 헬퍼 (KST, env CDM_TZ)
_val.py       : 값 정규화 헬퍼 (결측/코드 리스트)

봉투 계약(models)·env·kafka 훅은 mapper 등 다른 워커와도 공유하므로 한 칸 위 core/ 에 둔다.
"""
from __future__ import annotations
