#!/bin/sh
# ================================================================
# [ArgoCD 배포]
# 1) CI 빌드와 동일한 디렉토리 해시로 이미지 태그 결정 (이미지마다)
# 2) Harbor에 이미지가 하나라도 없으면 아무것도 바꾸기 전에 배포 중단
# 3) ArgoCD 파라미터에 해시를 한 번에 전달 (문자열 타입 보장)
# 4) 현재 커밋 배포 후 롤링 완료 및 Healthy 확인
#    → --sync 제외: develop 최신 커밋과의 revision 불일치 방지
# 입력: ARGOCD_APP / ARGOCD_WAIT_TIMEOUT
#       + 이미지 1개 차트(ES·hadoop): APP_IMAGE_DIR / APP_IMAGE_NAME → 파라미터 imageTag
#       + 이미지 여러 개 차트(kafka): APP_IMAGES = "<helm 파라미터>:<Harbor 이미지 이름>:<소스 디렉토리> …"
#       + (선택) APP_IMAGE_TAG_SCRIPT = 태그 계산 스크립트 (기본 dir-hash.sh, postgres 는 postgres-tag.sh = <PG 버전>-<해시>)
# ================================================================
set -eu

# 이미지 표 — 비어 있으면 이미지 1개 차트 방식(ES·hadoop)으로 한 줄짜리 표를 만든다
APP_IMAGES="${APP_IMAGES:-imageTag:${APP_IMAGE_NAME}:${APP_IMAGE_DIR}}"

SET_ARGS=""
for spec in ${APP_IMAGES}; do
  PARAM=${spec%%:*}
  rest=${spec#*:}
  NAME=${rest%%:*}
  DIR=${rest#*:}

  HASH=$(sh "${GITLAB_SCRIPTS_DIR}/${APP_IMAGE_TAG_SCRIPT:-dir-hash.sh}" "${DIR}")
  echo "[deploy] ${ARGOCD_APP} ← ${PARAM}=${NAME}:${HASH} @ ${CI_COMMIT_SHORT_SHA}"

  if ! curl -sf -o /dev/null -u "${HARBOR_USER}:${HARBOR_PASSWORD}" \
    "http://${HARBOR_URL}/api/v2.0/projects/${HARBOR_DATA_LAYER_PROJECT}/repositories/${NAME}/artifacts/${HASH}"; then
    echo "[ERROR] ${NAME}:${HASH} 가 Harbor 에 없다 → 배포 중단 (MR build 잡 / MR 이 develop 최신이었는지 확인)" >&2
    exit 1
  fi
  SET_ARGS="${SET_ARGS} --helm-set-string ${PARAM}=${HASH}"
done

# SET_ARGS 는 따옴표 없이 — 옵션 여러 개로 나뉘어야 한다
argocd app set  "${ARGOCD_APP}" ${SET_ARGS}
argocd app sync "${ARGOCD_APP}" --revision "${CI_COMMIT_SHA}" --timeout "${ARGOCD_WAIT_TIMEOUT}"
argocd app wait "${ARGOCD_APP}" --health --timeout "${ARGOCD_WAIT_TIMEOUT}"

echo "[deploy] 완료 → ${ARGOCD_APP}"