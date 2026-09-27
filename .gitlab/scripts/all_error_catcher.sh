#!/bin/sh

# ================================================================
# GitLab CI/CD 실패 Job → 로그 저장
#   - 모든 Job의 after_script에서 실행
#   - 실패한 Job의 로그를 fail_reason 파일로 저장
# ================================================================

set -u

# 로그 수집 제외
[ "${ERROR_CATCH_SKIP:-}" = "true" ] && exit 0

# Job 로그 파일
TARGET_JOB_LOG="${GITLAB_LOG_DIR}/${CI_PIPELINE_ID}_${CI_JOB_NAME}.log"

# 실패 로그 파일
# → Pipeline + Job별로 생성하여 파일 충돌 방지
FINAL_ALERT_LOG="${GITLAB_LOG_DIR}/fail_reason_${CI_PIPELINE_ID}_${CI_JOB_NAME}.log"


# 실패한 Job만 로그 수집
if [ "${CI_JOB_STATUS:-}" = "failed" ]; then

    echo "[ERROR Catcher] Job(${CI_JOB_NAME}) 실패 감지 → 로그 수집"

    mkdir -p "${GITLAB_LOG_DIR}"

    # 원본 Job 로그가 있으면 실패 로그로 저장
    if [ -f "${TARGET_JOB_LOG}" ]; then
        {
            printf '\n========================================\n'
            echo "FAILED JOB: ${CI_JOB_NAME}"
            cat "${TARGET_JOB_LOG}"
            echo "========================================"
        } > "${FINAL_ALERT_LOG}"

        echo "${CI_JOB_NAME} 로그 저장 완료: ${FINAL_ALERT_LOG}"

    # 원본 로그가 없으면 누락 정보만 기록
    else
        {
            printf '\n========================================\n'
            echo "FAILED JOB: ${CI_JOB_NAME} (에러 로그 없음)"
            echo "========================================"
        } > "${FINAL_ALERT_LOG}"
    fi
fi