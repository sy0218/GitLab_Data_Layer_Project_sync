"""배치 등록 폼의 선택지 — 파이프라인이 실제로 선언한 값만 고르게 한다.

손으로 적어 넣으면 오타 하나로 조용히 죽는 자리들이다(없는 토픽으로 발행 = 아무도 안 읽음,
없는 프로세서 = DAG 런타임 실패). 그래서 세 목록 모두 '이미 있는 선언'에서 읽어온다.

    collector_type : JobIn 의 Literal — API 가 실제로 허용하는 값이 곧 목록
    processor      : data_layer_airflow/processor/*.py 의 Processor.processor_name
    topic          : config/<domain>.yaml 의 entities[].topic (매퍼가 소비하는 토픽)

프로세서는 import 하지 않고 AST 로 읽는다 — import 하려면 airflow 런타임(processor.base
패키지)이 필요한데 이 컨테이너에는 없다. 파일만 있으면 목록에 뜬다.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path
from typing import get_args

from data_layer_api.schemas import JobIn
from data_layer_api.settings import settings

logger = logging.getLogger(__name__)

# 프로세서 구현이 아닌 파일 (base = 추상 클래스, factory = 로더)
_NOT_PROCESSOR = {"base", "factory", "__init__"}


def collector_types() -> list[str]:
    """JobIn.collector_type 의 Literal 값. 검증 기준과 화면 목록이 같은 출처가 된다."""
    return [str(v) for v in get_args(JobIn.model_fields["collector_type"].annotation)]


def processors() -> list[str]:
    """data_layer_airflow/processor 디렉토리에서 processor_name 수집 (ProcessorFactory 와 같은 스캔 규칙)."""
    directory = Path(settings.processor_dir)
    if not directory.is_dir():
        logger.warning("프로세서 디렉토리 없음 — 목록 비움: %s", directory)
        return []

    names: set[str] = set()
    for path in sorted(directory.glob("*.py")):
        if path.stem in _NOT_PROCESSOR:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError) as exc:
            # 파일 하나가 깨져도 나머지 목록은 내려준다
            logger.warning("프로세서 파싱 실패 (%s): %s", path.name, exc)
            continue

        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                if not isinstance(stmt, ast.Assign):
                    continue
                if not any(
                    isinstance(target, ast.Name) and target.id == "processor_name"
                    for target in stmt.targets
                ):
                    continue
                # base.Processor 의 processor_name = None 은 문자열이 아니라 자동으로 걸러진다
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                    names.add(stmt.value.value)
    return sorted(names)


def topics() -> list[str]:
    """config/<domain>.yaml 이 선언한 raw 토픽 — DQ 규칙 검증과 같은 로더를 쓴다."""
    try:
        from cdm.core.objstore import topic_raw_id_columns

        return sorted(topic_raw_id_columns())
    except (Exception, SystemExit) as exc:  # 설정 미마운트/비어있음 → SystemExit 도 난다
        logger.warning("도메인 설정에서 토픽을 읽지 못했습니다: %s", exc)
        return []
