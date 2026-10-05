# ======================================================
# [remote.py → LLM 서버(DEVELOP_SSH_TARGET) 원격 실행 공통]
#   - ssh_run()   : SSH 로 고정 명령 실행 (입력은 stdin, 결과는 stdout)
#   - workspace() : 실패 커밋 코드를 /tmp/tmp_code/<pipeline_id> 에 복사 → 사용 후 삭제
#                   (파이프라인별 디렉토리 → 동시에 실패해도 섞이지 않음)
#
# [주의] 복사본은 어차피 지워지므로 제한 없음. 단, 복사본을 통해 "서버"에 닿는 것만 제외
#   - .claude, .mcp.json : 피처 브랜치가 심은 Claude hooks/MCP 가 서버에서 명령 실행하는 것 차단
#   - 링크 파일           : 복사본 밖(ALERT_PROJECT_DIR 등 서버 파일)을 가리키는 링크 차단
#   - .gitlab/logs       : 마스킹 안 된 원본 로그
#   - .git               : 불필요 (diff 는 프롬프트로 전달)
# ======================================================

from __future__ import annotations

import io
import logging
import os
import subprocess
import tarfile
from collections.abc import Iterator
from contextlib import contextmanager

logger = logging.getLogger("gitlab_cicd")

WORKSPACE_ROOT = "/tmp/tmp_code"
EXCLUDE_NAMES = {".git", ".claude", ".mcp.json"}
EXCLUDE_PREFIX = "./.gitlab/logs"


def ssh_run(command: str, stdin: bytes = b"", timeout: int = 120) -> str:
    result = subprocess.run(
        ["ssh", os.environ["DEVELOP_SSH_TARGET"], command], 
        input=stdin, 
        capture_output=True, 
        timeout=timeout
    )
    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace").strip()[:500]
        raise RuntimeError(f"원격 명령 실패 (rc={result.returncode}): {stderr}")
    return result.stdout.decode("utf-8", errors="replace")


@contextmanager
def workspace() -> Iterator[str]:
    pipeline_id = os.environ["CI_PIPELINE_ID"]
    if not pipeline_id.isdigit():  # rm -rf 대상이 /tmp/tmp_code/<숫자> 밖으로 못 나가게
        raise ValueError(f"잘못된 CI_PIPELINE_ID: {pipeline_id!r}")
    
    path = f"{WORKSPACE_ROOT}/{pipeline_id}"

    ssh_run(
        f"rm -rf {path} && mkdir -p {path} && tar -xzf - -C {path}",
        _pack(os.environ["CI_PROJECT_DIR"]), timeout=300
    )
    try:
        yield path
    finally:
        # 정리 실패가 분석 결과를 덮지 않도록 경고만 남김
        try:
            ssh_run(f"rm -rf {path}")
        except Exception as e:
            logger.warning("%s 정리 실패: %r", path, e)

# --------------------------------
# [실패 코드 베이스 압축]
# --------------------------------
# CI 체크아웃(= 실패 커밋) → tar.gz 바이트
def _pack(src: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(src, arcname=".", filter=_exclude)
    return buf.getvalue()

# 특정 경로 제외하고 압축
def _exclude(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
    if info.issym() or info.islnk():
        return None
    if EXCLUDE_NAMES & set(info.name.split("/")) or info.name.startswith(EXCLUDE_PREFIX):
        return None
    return info
