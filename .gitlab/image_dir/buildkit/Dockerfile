# ================================================================
# [GitLab CI BuildKit 이미지]
#   - Docker Socket 없이 컨테이너 내부에서 이미지 빌드
#   - buildkitd / buildctl 포함
#   - .gitlab-ci.yml의 BUILDKIT_IMAGE로 사용
# ================================================================

# BuildKit 버전 고정
ARG BUILDKIT_VERSION=v0.23.2

# 공식 BuildKit 이미지 사용
FROM moby/buildkit:${BUILDKIT_VERSION}