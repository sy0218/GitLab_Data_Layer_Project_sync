#!/bin/sh

# ================================================================
# CI/CD Job 로그 캡처
#   - stdout/stderr를 콘솔과 로그 파일에 동시에 기록
#   - templates.yml의 .log-file에서 실행
# ================================================================

# Job 로그 파일
JOB_LOG_FILE="${GITLAB_LOG_DIR}/${CI_PIPELINE_ID}_${CI_JOB_NAME}.log"
__LOG_PIPE="${JOB_LOG_FILE}.pipe"

# 로그 디렉토리 생성 (Git은 빈 디렉토리를 추적하지 않음)
mkdir -p "${GITLAB_LOG_DIR}"

# 로그 파일 초기화
: > "$JOB_LOG_FILE"


# ================================================================
# FIFO 생성
#   - 프로세스 간 로그 전달용 Pipe
# ================================================================

# 기존 FIFO 삭제
rm -f "$__LOG_PIPE"

# FIFO 생성 실패 시 로그 캡처 생략
if ! mkfifo "$__LOG_PIPE" 2>/dev/null; then
    echo "[log_setup] mkfifo 실패 → 로그 캡처 생략" >&2
    return 0 2>/dev/null || exit 0
fi

# FIFO → tee → 콘솔 + 로그 파일
tee -a "$JOB_LOG_FILE" < "$__LOG_PIPE" &
__LOG_TEE_PID=$!

# stdout/stderr를 FIFO로 전달
exec > "$__LOG_PIPE" 2>&1

# 종료 시 정리
#   - tee 종료 대기
#   - FIFO 삭제
#   - 원래 종료 코드 유지
trap '__rc=$?; exec >/dev/null 2>&1; wait "$__LOG_TEE_PID" 2>/dev/null; rm -f "$__LOG_PIPE"; exit $__rc' EXIT