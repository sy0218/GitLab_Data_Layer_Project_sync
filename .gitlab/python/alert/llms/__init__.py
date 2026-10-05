# ================================================
# [llms.__init__.py]
#   - LLM 레지스트리
#   
# - 새 LLM 추가 시 
#   1) Analyzer 구현(ask)
#   2) LLM 레지스트리 (LLMS) 등록
#   3) CI 변수 ALERT_LLM 변경
# ================================================

from .claude import ClaudeAnalyzer
from .ollama import OllamaAnalyzer

LLMS = {
    "ollama": OllamaAnalyzer,
    "claude": ClaudeAnalyzer,
}