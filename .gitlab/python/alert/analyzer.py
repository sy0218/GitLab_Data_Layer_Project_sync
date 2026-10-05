# ===================================
# [analyzer.py → AI 원인 분석 추상 클래스 베이스 (DAO)]
#   - LLM 마다 다른 것은 ask() (호출 방식)
#   - 프롬프트 조립 + 결과 정리는 모든 LLM 이 같아서 여기서 공통 처리한다.
#
# [주의] 읽기 전용 규칙(build_rules)은 analyze() 가 강제로 넣는다.
# → 새 LLM 구현체는 ask() 만 구현 (규칙 누락 불가)
# ===================================

from __future__ import annotations

import os
from abc import ABC, abstractmethod

from .dto import PipelineAlert
from .prompt import build_prompt, build_rules

MAX_REASON_CHARS = 3500     # Discord embed description 한도(4096) 대비


class Analyzer(ABC):

    def __init__(self):
        self.timeout = int(os.environ.get("ANALYZER_TIMEOUT"))

    def analyze(self, alert: PipelineAlert) -> str:
        answer = self.ask(build_rules(), build_prompt(alert))
        return answer.strip()[:MAX_REASON_CHARS]

    # system(읽기 전용 규칙) + user(로그/diff) → LLM 답변 텍스트
    @abstractmethod
    def ask(self, system: str, user: str) -> str: ...
