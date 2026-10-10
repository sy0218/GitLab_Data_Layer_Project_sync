# ================================================================
# [GitLab CI/CD 공통 이미지]
# - Lint / Unit Test / Integration Test / E2E / CD 실행 환경
# - .setup-image에서 빌드 후 Harbor에 Push
# - 디렉토리 해시를 이미지 태그로 사용
# ================================================================

# 버전 고정
ARG ALPINE_VERSION=3.24
ARG HADOLINT_VERSION=v2.15.1
# 클러스터 작업 머신과 같은 Helm
ARG HELM_VERSION=v3.19.0
# Argo CD 서버(104-argocd)와 같은 버전
ARG ARGOCD_VERSION=v3.5.4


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

# FROM 뒤에서 다시 선언해야 위 값이 보인다
ARG HELM_VERSION
ARG ARGOCD_VERSION

# Dockerfile 정적 검사 도구
COPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint

# 차트 정적 검사(helm) + CD 동기화(argocd) + ES 상태 확인(curl)
RUN apk add --no-cache curl \
 && curl -fsSL "https://get.helm.sh/helm-${HELM_VERSION}-linux-amd64.tar.gz" | tar -xz -C /tmp \
 && mv /tmp/linux-amd64/helm /usr/local/bin/helm \
 && rm -rf /tmp/linux-amd64 \
 && curl -fsSL -o /usr/local/bin/argocd \
      "https://github.com/argoproj/argo-cd/releases/download/${ARGOCD_VERSION}/argocd-linux-amd64" \
 && chmod +x /usr/local/bin/argocd