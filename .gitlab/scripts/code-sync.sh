#!/bin/sh
# ================================================================
# [개발 서버 코드 동기화]
# 1) SSH 로 개발 서버(DEVELOP_SSH_TARGET) 접속
# 2) 추적 파일에 커밋 안 된 수정이 있으면 중단 (서버 작업 중인 코드 보호)
# 3) develop 체크아웃 → origin/develop fast-forward pull
#    → --ff-only: 서버 develop 이 갈라져 있으면 merge 커밋 만들지 않고 실패
# 입력: DEVELOP_SSH_TARGET / DEVELOP_PROJECT_DIR
# ================================================================
set -eu

echo "[code_sync] ${DEVELOP_SSH_TARGET}:${DEVELOP_PROJECT_DIR} ← develop @ ${CI_COMMIT_SHORT_SHA}"

# 'EOF' (따옴표) = heredoc 내용은 서버에서 그대로 실행 → 값은 앞의 환경변수로만 전달
ssh "${DEVELOP_SSH_TARGET}" "PROJECT_DIR='${DEVELOP_PROJECT_DIR}' sh -s" <<'EOF'
set -eu
cd "${PROJECT_DIR}"

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "[ERROR] 서버에 커밋 안 된 수정이 있다 → 동기화 중단" >&2
  git status --short --untracked-files=no >&2
  exit 1
fi

git fetch origin develop
git checkout develop
git pull --ff-only origin develop

echo "[code_sync] 완료 → 서버 HEAD = $(git rev-parse --short HEAD)"
EOF