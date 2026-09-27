# ================================================================
# [GitLab CI/CD 공통 이미지]
# - Lint / Unit Test / Integration Test / E2E 실행 환경
# - .setup-cicd-image에서 빌드 후 Harbor에 Push
# - 디렉토리 해시를 이미지 태그로 사용
# ================================================================

# 버전 고정
ARG ALPINE_VERSION=3.24
ARG HADOLINT_VERSION=v2.15.1


# ================================================================
# 1단계: Hadolint 준비
# - 공식 이미지에서 Hadolint 바이너리만 추출
# ================================================================

FROM hadolint/hadolint:${HADOLINT_VERSION} AS hadolint


# ================================================================
# 2단계: CI 실행 이미지
# - Alpine 기반의 경량 CI 환경
# - 셸 및 기본 CI 도구는 Alpine/BusyBox 활용
# ================================================================

FROM alpine:${ALPINE_VERSION}

# Dockerfile 정적 검사 도구
COPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint