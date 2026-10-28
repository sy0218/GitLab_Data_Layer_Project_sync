#!/bin/sh
# ================================================================
# [PostgreSQL GREEN 확인]
#   — 배포 후 검증
#   1) Cluster phase 가 Healthy 상태인지 확인
#   2) Ready 인스턴스 수가 spec.instances 와 일치하는지 확인 (readiness = streaming → Ready = 스트리밍으로 따라잡음)
#   3) 모든 인스턴스 파드가 새 이미지로 Ready 인지 확인
#   - Argo CD 는 phase 글자만 보고 generation 비교가 없어 이전 Healthy 상태를 읽을 수 있다
#     → 3) 으로 파드 이미지까지 보고, 첫 확인은 10초 후 실행
#
# 입력: ARGOCD_APP / APP_IMAGE_DIR / APP_IMAGE_TAG_SCRIPT / POSTGRES_GREEN_RETRIES
# ================================================================
set -u

TAG=$(sh "${GITLAB_SCRIPTS_DIR}/${APP_IMAGE_TAG_SCRIPT}" "${APP_IMAGE_DIR}") || exit 1

# Helm 렌더링 결과에서 Cluster 이름 조회 (정본 = values.common.yaml 의 global.postgres.clusterName)
IAC="${CI_PROJECT_DIR}/Infrastructure-as-Code-Terraform.kubernetes"
NAME=$(helm template postgres "${IAC}/303-postgres" -f "${IAC}/values.common.yaml" \
  --set-string imageTag="${TAG}" -s templates/cluster.yaml | sed -n 's/^  name: //p' | head -1)
[ -n "${NAME}" ] || { echo "[ERROR] 303-postgres 렌더에서 Cluster 이름을 못 찾음" >&2; exit 1; }

# 필드명으로 리소스 조회 결과에서 값 추출
#   - get-resource wide 출력은 이름을 주면 "FIELD VALUE", 안 주면 "FIELD RESOURCE-NAME VALUE" (phase 값에는 공백이 있다)
field() { echo "${CLUSTER}" | awk -v f="$1" '$1 == f { $1 = ""; sub(/^ +/, ""); print }'; }

check() {
  CLUSTER=$(argocd app get-resource "${ARGOCD_APP}" --kind Cluster --resource-name "${NAME}" \
    --filter-fields spec.instances,status.phase,status.readyInstances 2>/dev/null) || { echo "① Cluster 조회 실패"; return 1; }

  WANT=$(field spec.instances)
  PHASE=$(field status.phase)
  READY=$(field status.readyInstances)

  [ "${PHASE}" = "Cluster in healthy state" ] || { echo "① phase = ${PHASE:-없음}"; return 1; }
  [ -n "${WANT}" ] && [ "${READY}" = "${WANT}" ] || { echo "② Ready ${READY:-0}/${WANT:-?}"; return 1; }

  # PostgreSQL 인스턴스 파드(<이름>-<번호>)만 검사하고 초기화·조인 Job 파드는 제외 (컨테이너는 postgres 하나라 [0])
  PODS=$(argocd app get-resource "${ARGOCD_APP}" --kind Pod --filter-fields status.containerStatuses 2>/dev/null \
    | awk -v n="${NAME}" '$2 ~ ("^" n "-[0-9]+$")')

  NEW=$(echo "${PODS}" | awk -v t=":${TAG}" '$1 == "status.containerStatuses[0].image" && substr($3, length($3) - length(t) + 1) == t { c++ } END { print c + 0 }')
  OK=$(echo "${PODS}" | awk '$1 == "status.containerStatuses[0].ready" && $3 == "true" { c++ } END { print c + 0 }')

  [ "${NEW}" -eq "${WANT}" ] && [ "${OK}" -eq "${WANT}" ] || { echo "③ 새 태그 ${NEW}/${WANT} · Ready ${OK}/${WANT}"; return 1; }

  echo "[postgres] GREEN — ${NAME} Ready ${READY}/${WANT} · 전부 ${TAG}"
}

# 오퍼레이터가 새 spec 을 반영할 시간을 주고 주기적으로 재확인
i=1
while :; do
  sleep 10
  check && exit 0
  [ "${i}" -ge "${POSTGRES_GREEN_RETRIES}" ] && break
  echo "[postgres] NOT GREEN (${i}/${POSTGRES_GREEN_RETRIES}) → 10초 후 재시도"
  i=$((i + 1))
done

echo "[ERROR] PostgreSQL 이 green 이 아니다" >&2
exit 1
