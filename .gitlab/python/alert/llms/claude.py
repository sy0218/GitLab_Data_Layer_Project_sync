# ======================================================
# [Claude → SSH + Claude Code CLI (headless)]
#   - 실패 커밋 코드를 서버의 /tmp/tmp_code/<pipeline_id> 에 복사 → 그 안에서 claude -p 실행
#   - Claude 가 직접 파일을 읽으며 분석 (읽기 + WebSearch 외 도구는 전부 차단)
#   - 읽기 전용 규칙은 system 프롬프트에 추가, 로그/diff 는 stdin 으로 전달
# ======================================================

from __future__ import annotations

import os
import shlex

from ..analyzer import Analyzer
from .remote import ssh_run, workspace

# 서버 보호 (프롬프트와 별개로 도구 자체를 막음)
#   --permission-mode default : 서버 계정 설정에 bypassPermissions 등이 있어도 무시
#   --allowedTools WebSearch  : 헤드리스(-p)는 승인 불가 → 명시 허용해야 동작 (disallowed 에서 빼기만 하면 거부됨)
#   --disallowedTools
#     - Bash / Edit / Write / NotebookEdit : 서버 파일(ALERT_PROJECT_DIR 포함)을 바꿀 수 있는 도구 제거
#     - WebFetch                           : 임의 URL 요청 = 데이터 유출 경로 → 차단 (검색은 WebSearch 로만)
#     - Read(/<ALERT_PROJECT_DIR>/**)      : 개발 서버 실제 코드는 읽기도 금지 (분석은 복사본으로만)
#     - Read(~/**)                         : 서버 계정 홈(SSH 키, Claude 인증 정보) 읽기 차단
#   --strict-mcp-config       : 서버 계정에 등록된 MCP 서버를 로드하지 않음
READ_ONLY_FLAGS = (
    "--permission-mode default "
    "--allowedTools WebSearch "
    "--disallowedTools Bash Edit Write NotebookEdit WebFetch {deny_project} 'Read(~/**)' "
    "--strict-mcp-config"
)

CODEBASE_HINT = (
    "\n## 코드베이스\n"
    "현재 작업 디렉토리가 실패한 커밋의 코드다. 근거 확인이 필요하면 파일을 읽어도 된다 (읽기만).\n"
)


class ClaudeAnalyzer(Analyzer):

    def __init__(self):
        super().__init__()
        
        # 상대 경로면 Claude 가 다른 위치로 해석
        # → 보호가 안 걸리므로 절대 경로만 허용
        project_dir = os.environ["ALERT_PROJECT_DIR"].rstrip("/")
        if not project_dir.startswith("/"):
            raise ValueError(f"ALERT_PROJECT_DIR 는 절대 경로여야 함: {project_dir!r}")
        
        # Claude 권한 규칙에서 절대 경로 = // 로 시작
        self.flags = READ_ONLY_FLAGS.format(deny_project=shlex.quote(f"Read(/{project_dir}/**)"))

        # Claude 모델 / effort (CI 변수 → SSH 명령에 직접 삽입, 서버에서는 env 안 보임)
        #   - CLAUDE_MODEL  : 필수 (미설정 → --model '' → API 400 → 분석 실패)
        #   - CLAUDE_EFFORT : 선택 (미설정 → CLI 경고 후 기본 effort)
        self.flags += f" --model {shlex.quote(os.environ.get('CLAUDE_MODEL'))}"
        self.flags += f" --effort {shlex.quote(os.environ.get('CLAUDE_EFFORT'))}"


    def ask(self, system: str, user: str) -> str:
        with workspace() as path:
            # ~/.local/bin = claude 기본 설치 경로 (비대화형 SSH 에서는 PATH 에 없음)
            command = (
                f"cd {path} && PATH=$HOME/.local/bin:$PATH timeout {self.timeout} "
                f"claude -p --append-system-prompt {shlex.quote(system)} {self.flags}"
            )
            return ssh_run(command, (user + CODEBASE_HINT).encode(), self.timeout)
