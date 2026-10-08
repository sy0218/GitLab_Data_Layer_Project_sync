#!/bin/sh

# ================================================================
# [CI/CD 이미지 준비]
#   - Dockerfile 디렉토리 내용으로 이미지 태그(hash) 생성
#   - 동일 태그가 Harbor에 있으면 기존 이미지 재사용
#   - 없으면 BuildKit으로 빌드 후 Harbor Push
#   - 이미지 경로를 dotenv(${SETUP_IMAGE_NAME})로 후속 Job에 전달
# ================================================================

set -eu

# 후속 Job에서 사용할 dotenv 파일
DOTENV_FILE="${CI_PROJECT_DIR}/setup-${SETUP_IMAGE_NAME}-image.env"

# SETUP_IMAGE_NAME = dotenv 변수명으로 사용 → 영문/숫자/_ 만 허용
case "${SETUP_IMAGE_NAME}" in
  ''|[0-9]*|*[!A-Za-z0-9_]*)
    echo "[ERROR] SETUP_IMAGE_NAME(${SETUP_IMAGE_NAME}) → 영문/숫자/_ 만 가능 (숫자 시작 불가)" >&2
    exit 1
    ;;
esac

# Dockerfile 존재 여부 확인
if [ ! -f "${SETUP_IMAGE_DIR}/Dockerfile" ]; then
  echo "[ERROR] ${SETUP_IMAGE_DIR}/Dockerfile 없음" >&2
  exit 1
fi


# ================================================================
# 이미지 태그 생성
# - 파일 경로 + 내용을 해시하여 태그 생성
# - 파일 변경 시 태그 변경
# - 내용이 같으면 동일 태그 → 기존 이미지 재사용
# ================================================================

TAG=$(
  cd "${SETUP_IMAGE_DIR}"
  find . -type f -exec sha256sum {} + | LC_ALL=C sort | sha256sum | cut -c1-12
)

CICD_IMAGE="${CICD_IMAGE_BASE}/${SETUP_IMAGE_NAME}:${TAG}"


# ================================================================
# Harbor 이미지 확인
# - 존재하면 빌드 생략
# - 없으면 BuildKit으로 빌드 후 Push
# ================================================================

HARBOR_AUTH=$(printf '%s:%s' "${HARBOR_USER}" "${HARBOR_PASSWORD}" | base64 -w0)

ARTIFACT_API="http://${HARBOR_URL}/api/v2.0/projects/${HARBOR_CICD_PROJECT}/repositories/${SETUP_IMAGE_NAME}/artifacts/${TAG}"

if wget -q -O /dev/null \
  --header "Authorization: Basic ${HARBOR_AUTH}" \
  "${ARTIFACT_API}" 2>/dev/null; then

  echo "[setup-image] ${CICD_IMAGE} 존재 → 빌드 생략"

else

  echo "[setup-image] ${CICD_IMAGE} 없음 → 빌드 후 Push"

  # Harbor가 HTTP이므로 BuildKit Registry를 insecure로 설정
  BUILDKITD_CONFIG="/tmp/buildkitd.toml"

  cat > "${BUILDKITD_CONFIG}" <<EOF
[registry."${HARBOR_URL}"]
  http = true
  insecure = true
EOF

  # BuildKit으로 빌드 및 Harbor Push
  BUILDKITD_FLAGS="--config=${BUILDKITD_CONFIG}" \
  buildctl-daemonless.sh build \
    --frontend dockerfile.v0 \
    --local context="${SETUP_IMAGE_DIR}" \
    --local dockerfile="${SETUP_IMAGE_DIR}" \
    --output type=image,name="${CICD_IMAGE}",push=true,registry.insecure=true

  echo "[setup-image] ${CICD_IMAGE} Push 완료"
fi


# 후속 Job에 이미지 경로 전달
echo "${SETUP_IMAGE_NAME}=${CICD_IMAGE}" > "${DOTENV_FILE}"
echo "[setup-image] ${SETUP_IMAGE_NAME}=${CICD_IMAGE}"