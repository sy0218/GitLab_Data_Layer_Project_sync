#!/bin/sh
# ================================================================
# [이미지 태그 검사] 디렉토리 해시 == values.yaml 의 imageTag
#   - 다르면 정답 해시를 출력하고 실패 → 그대로 복사해 넣으면 된다
# 사용: check-image-tag.sh <이미지 디렉토리> <values.yaml>
# ================================================================
set -eu
WANT=$(sh "$(dirname "$0")/dir-hash.sh" "${1}")
HAVE=$(sed -n 's/^imageTag: *"\(.*\)".*/\1/p' "${2}")

if [ "${WANT}" != "${HAVE}" ]; then
  echo "[ERROR] $2 의 imageTag 를 \"$WANT\" 로 바꿔야 한다 (현재 \"$HAVE\")" >&2
  exit 1
fi

echo "[tag-check] imageTag = $WANT 일치"