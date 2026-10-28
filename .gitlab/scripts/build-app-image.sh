#!/bin/sh
# ================================================================
# [애플리케이션 이미지 빌드]
#   - 태그 = APP_IMAGE_DIR 디렉토리 해시 (dir-hash.sh → APP_IMAGE_TAG_SCRIPT 로 바꿀 수 있다)
#   - Harbor(data-layer)에 같은 태그가 있으면 빌드 생략 → 태그 불변
#   - 없으면 BuildKit 으로 빌드 후 Push (레이어 캐시 = Harbor)
# ================================================================
set -eu

# 태그 계산 스크립트 → 기본은 디렉토리 해시
#   - 태그 형식이 다른 이미지만 지정한다 (postgres → postgres-tag.sh)
TAG=$(sh "${GITLAB_SCRIPTS_DIR}/${APP_IMAGE_TAG_SCRIPT:-dir-hash.sh}" "${APP_IMAGE_DIR}")
IMAGE="${APP_IMAGE_BASE}/${APP_IMAGE_NAME}:${TAG}"

# 레이어 캐시 = Harbor gitlab-cicd/buildcache:<앱>
#   - buildkitd 가 잡마다 새로 떠서 로컬 캐시가 없다 → 매번 배포본을 처음부터 받는다
#   - image-manifest=true → Harbor 가 받는 OCI 이미지 매니페스트로 저장
CACHE="${CICD_IMAGE_BASE}/buildcache:${APP_IMAGE_NAME}"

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
  --output type=image,name="${IMAGE}",push=true,registry.insecure=true \
  --import-cache type=registry,ref="${CACHE}" \
  --export-cache type=registry,ref="${CACHE}",mode=max,image-manifest=true,oci-mediatypes=true

echo "[build] ${IMAGE} Push 완료"