# ======================================================
# [Ollama → SSH + Chat API]
#   - CI Job(K8s Pod) → SSH → 개발 서버에서 localhost:11434 로 curl
#     → Ollama 포트를 외부에 열 필요 없음
#   - tools 를 넘기지 않음 → LLM 은 텍스트 생성만 가능 (실행 능력 없음)
#   - 요청 JSON 은 stdin 으로 전달 (로그의 따옴표/개행/$ 이스케이프 문제 회피)
# ======================================================

from __future__ import annotations

import json
import os

from ..analyzer import Analyzer
from .remote import ssh_run

OLLAMA_URL = "http://localhost:11434/api/chat"
NUM_CTX = 32768     # Ollama 기본 컨텍스트가 작아서 긴 로그가 조용히 잘리는 것 방지


class OllamaAnalyzer(Analyzer):

    def __init__(self):
        super().__init__()
        self.model = os.environ.get("OLLAMA_MODEL", "gpt-oss:20b")

    def ask(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user}
            ],
            "stream": False,
            "options": {"num_ctx": NUM_CTX}
        }
        # 원격에서 실행되는 명령은 이 고정 curl 하나뿐 (LLM 답변은 문자열로만 사용, 실행 X)
        output = ssh_run(
            f"curl -sS --max-time {self.timeout} {OLLAMA_URL} -d @-",
            json.dumps(payload).encode(), self.timeout + 30
        )
        response = json.loads(output)
        if "error" in response:
            raise RuntimeError(f"Ollama 에러: {response['error']}")
        return response["message"]["content"]
