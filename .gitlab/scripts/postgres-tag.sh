#!/bin/sh
# ================================================================
# [PostgreSQL 이미지 태그 = <PG 버전>-<디렉토리 해시>]
# - CNPG 는 태그 앞 숫자를 PG 버전으로 읽는다 → 해시만 쓰면 글자로 시작할 땐 거부, 숫자로 시작할 땐 메이저로 오인
# - PG 버전은 Dockerfile의 FROM postgres:<버전>-… 에서 읽음 → 버전은 Dockerfile 한 곳에서만 관리
# - 디렉토리 해시는 dir-hash.sh로 계산
# - 예: 16.15-7ff9ffc677b8 (이미지 = postgres:<이 값>)
# - CI/CD에서는 APP_IMAGE_TAG_SCRIPT로 이 스크립트를 지정
# ================================================================
set -eu

# Dockerfile에서 PostgreSQL 버전 추출
PG=$(sed -n 's/^FROM postgres:\([0-9][0-9.]*\)-.*/\1/p' "${1}/Dockerfile")
[ -n "${PG}" ] || { echo "[ERROR] ${1}/Dockerfile 의 FROM 에서 PG 버전을 못 읽음" >&2; exit 1; }

# 디렉토리 해시 계산
#   - dir-hash.sh 는 이 파일 옆에서 찾는다 → GITLAB_SCRIPTS_DIR 없이 손으로도 실행된다
#   - 변수로 먼저 받는다 → echo 안에서 바로 $(…) 하면 실패해도 "16.15-" 가 출력된다 (set -e 가 못 잡음)
HASH=$(sh "$(dirname "$0")/dir-hash.sh" "${1}")

# <PG 버전>-<해시> 출력
echo "${PG}-${HASH}"
