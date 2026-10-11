#!/bin/sh
# ================================================================
# [ArgoCD 배포]
# 1) CI 빌드와 동일한 디렉토리 해시로 이미지 태그 결정
# 2) Harbor에 이미지가 없으면 배포 중단
# 3) ArgoCD imageTag에 해시 전달 (문자열 타입 보장)
# 4) 현재 커밋 배포 후 롤링 완료 및 Healthy 확인
#    → --sync 제외: develop 최신 커밋과의 revision 불일치 방지
# 입력: APP_IMAGE_DIR / APP_IMAGE_NAME / ARGOCD_APP / ARGOCD_WAIT_TIMEOUT
# ================================================================
set -eu

HASH=$(sh "${GITLAB_SCRIPTS_DIR}/dir-hash.sh" "${APP_IMAGE_DIR}")
echo "[deploy] ${ARGOCD_APP} ← ${APP_IMAGE_NAME}:${HASH} @ ${CI_COMMIT_SHORT_SHA}"

if ! curl -sf -o /dev/null -u "${HARBOR_USER}:${HARBOR_PASSWORD}" \
  "http://${HARBOR_URL}/api/v2.0/projects/${HARBOR_DATA_LAYER_PROJECT}/repositories/${APP_IMAGE_NAME}/artifacts/${HASH}"; then
  echo "[ERROR] ${APP_IMAGE_NAME}:${HASH} 가 Harbor 에 없다 → 배포 중단 (MR build 잡 / MR 이 develop 최신이었는지 확인)" >&2
  exit 1
fi

argocd app set  "${ARGOCD_APP}" --helm-set-string imageTag="${HASH}"
argocd app sync "${ARGOCD_APP}" --revision "${CI_COMMIT_SHA}" --timeout "${ARGOCD_WAIT_TIMEOUT}"
argocd app wait "${ARGOCD_APP}" --health --timeout "${ARGOCD_WAIT_TIMEOUT}"

echo "[deploy] 완료 → ${APP_IMAGE_NAME}:${HASH}"
