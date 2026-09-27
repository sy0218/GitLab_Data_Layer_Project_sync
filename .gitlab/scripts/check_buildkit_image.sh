#!/bin/sh

# ================================================================
# [BuildKit 이미지 사전 확인]
#   - Harbor에 BUILDKIT_IMAGE가 존재하는지 확인
#   - 존재하면 통과, 없으면 Job 실패
#   - BuildKit 이미지는 사전에 Harbor에 Push해야 함
# ================================================================

set -eu

# data-layer-harbor:80/cicd/buildkit:latest → buildkit:latest
NAME_TAG="${BUILDKIT_IMAGE##*/}"

# Harbor API 조회 (없으면 404 → curl 실패)
if ! curl -sSf -o /dev/null -u "${HARBOR_USER}:${HARBOR_PASSWORD}" \
  "http://${HARBOR_URL}/api/v2.0/projects/${HARBOR_CICD_PROJECT}/repositories/${NAME_TAG%:*}/artifacts/${NAME_TAG#*:}"; then
  echo "[ERROR] ${BUILDKIT_IMAGE} 없음 → Harbor에 BuildKit 이미지 Push 필요" >&2
  exit 1
fi

echo "[buildkit] ${BUILDKIT_IMAGE} 확인 완료"