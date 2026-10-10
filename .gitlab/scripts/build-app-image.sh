#!/bin/sh
# ================================================================
# [애플리케이션 이미지 빌드]
#   - 태그 = APP_IMAGE_DIR 디렉토리 해시 (dir-hash.sh)
#   - Harbor(data-layer)에 같은 태그가 있으면 빌드 생략 → 태그 불변
#   - 없으면 BuildKit 으로 빌드 후 Push
# ================================================================
set -eu

TAG=$(sh "${GITLAB_SCRIPTS_DIR}/dir-hash.sh" "${APP_IMAGE_DIR}")
IMAGE="${APP_IMAGE_BASE}/${APP_IMAGE_NAME}:${TAG}"

HARBOR_AUTH=$(printf '%s:%s' "${HARBOR_USER}" "${HARBOR_PASSWORD}" | base64 -w0)
ARTIFACT_API="http://${HARBOR_URL}/api/v2.0/projects/${HARBOR_DATA_LAYER_PROJECT}/repositories/${APP_IMAGE_NAME}/artifacts/${TAG}"

if wget -q -O /dev/null --header "Authorization: Basic ${HARBOR_AUTH}" "${ARTIFACT_API}" 2>/dev/null; then
  echo "[build] ${IMAGE} 존재 → 빌드 생략"
  exit 0
fi

# Harbor 가 HTTP 라 insecure 레지스트리로 설정
BUILDKITD_CONFIG="/tmp/buildkitd.toml"
cat > "${BUILDKITD_CONFIG}" <<EOF
[registry."${HARBOR_URL}"]
  http = true
  insecure = true
EOF

BUILDKITD_FLAGS="--config=${BUILDKITD_CONFIG}" \
buildctl-daemonless.sh build \
  --frontend dockerfile.v0 \
  --local context="${APP_IMAGE_DIR}" \
  --local dockerfile="${APP_IMAGE_DIR}" \
  --output type=image,name="${IMAGE}",push=true,registry.insecure=true

echo "[build] ${IMAGE} Push 완료"