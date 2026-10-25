#!/bin/sh
# ================================================================
# [Harbor 이미지 백업 / 복원 → RustFS harbor-backup 버킷]
#   backup  [이름:태그 ...]  Harbor 이미지를 OCI tar 로 RustFS 에 올린다
#                            인자가 없으면 지금 클러스터 파드가 쓰는 Harbor 이미지 전부
#                            이미 있는 이름:태그 는 건너뛴다 (태그 불변 규칙 — 같은 태그 = 같은 내용)
#   restore [이름:태그 ...]  RustFS 의 tar 를 Harbor 로 push 한다 (인자가 없으면 버킷 전부)
#   list                     백업 목록
#
# 왜 RustFS 인가
#   → Harbor 는 s2 한 노드(local-path PVC)에만 있다. RustFS 는 EC 2+1 로 3노드에 나눠 담아 s2 를 잃어도 남는다
#   → 업스트림 이미지가 사라져도(2026-10 quay 의 MinIO) 다시 빌드하지 않고 되돌린다
#
# 실행: ap 에서 root — ctr(containerd) · kubectl · jq, 노드 /etc/hosts 가 data-layer-harbor 를 푼다
# 입력: restore 만 HARBOR_PASSWORD (= 200-harbor/secrets.auto.tfvars 의 harbor_admin_password)
# ================================================================
set -eu

REGISTRY="data-layer-harbor:80/data-layer"        # values.common global.harborRegistry + Harbor 프로젝트
BUCKET="${BUCKET:-harbor-backup}"                 # values.common global.objstore.buckets.harborBackup (버킷은 301-rustfs Job 이 만든다)
POD="${RUSTFS_POD:-rustfs-0}"
TMP_DIR="${TMP_DIR:-/var/tmp/harbor-backup}"      # 이미지 하나 크기만큼 잠시 둔다 (2026-10-25 기준 가장 큰 것 약 1.9GB)
CTR_NS="harbor-backup"                            # kubelet 의 k8s.io 와 섞지 않는다 — 이미지마다 비운다
PART="16MiB"                                      # mc pipe 기본 파트(528MiB)는 메모리에 쌓인다 → RustFS 파드 limits 1Gi 를 넘지 않게

# mc 는 rustfs 파드 안에서 돈다 (노드에는 mc 가 없다) — 설정은 쓰기 가능한 /tmp (이미지 사용자 uid 10001)
mcx() { kubectl -n data-layer exec -i "$POD" -- env MC_CONFIG_DIR=/tmp/.mc mc "$@"; }

prepare() {
  kubectl -n data-layer exec "$POD" -- sh -c \
    'MC_CONFIG_DIR=/tmp/.mc mc alias set local http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY" >/dev/null'
  mcx ls "local/${BUCKET}" >/dev/null 2>&1 \
    || { echo "[ERROR] 버킷 ${BUCKET} 이 없다 → values.common global.objstore.buckets 에 넣고 301-rustfs sync (버킷 Job)" >&2; exit 1; }
  mkdir -p "$TMP_DIR"
  trap '[ -n "${tar:-}" ] && rm -f "$tar"' EXIT     # 중간에 실패해도 임시 tar 를 남기지 않는다
}

# 지금 파드가 쓰는 Harbor 이미지 → 이름:태그 (배포하지 않은 차트의 이미지는 대상이 아니다 — 배포한 뒤 다시 돌린다)
running_images() {
  kubectl get pods -A -o jsonpath='{range .items[*]}{range .spec.initContainers[*]}{.image}{"\n"}{end}{range .spec.containers[*]}{.image}{"\n"}{end}{end}' \
    | sed -n "s#^${REGISTRY}/##p" | sort -u
}

backup_one() {
  nt=$1; name=${nt%%:*}; tag=${nt#*:}
  obj="local/${BUCKET}/${name}/${tag}.tar"
  if mcx stat "$obj" >/dev/null 2>&1; then echo "[skip] ${nt} — 이미 있음"; return 0; fi

  ref="${REGISTRY}/${nt}"; tar="${TMP_DIR}/${name}_${tag}.tar"
  ctr -n "$CTR_NS" images pull --plain-http --platform linux/amd64 "$ref" >/dev/null
  ctr -n "$CTR_NS" images export --platform linux/amd64 "$tar" "$ref"
  ctr -n "$CTR_NS" images rm --sync "$ref" >/dev/null
  mcx pipe --quiet --part-size "$PART" "$obj" < "$tar"

  # 올라간 크기 = 로컬 tar 크기 (끊긴 업로드를 백업으로 착각하지 않게)
  want=$(stat -c %s "$tar"); got=$(mcx stat --json "$obj" | jq -r '.size')
  rm -f "$tar"
  [ "$want" = "$got" ] || { echo "[ERROR] ${nt} 크기 불일치 (로컬 ${want} / RustFS ${got})" >&2; return 1; }
  echo "[ok] ${nt} — $((want / 1048576))MiB"
}

restore_one() {
  nt=$1; name=${nt%%:*}; tag=${nt#*:}
  ref="${REGISTRY}/${nt}"; tar="${TMP_DIR}/${name}_${tag}.tar"
  mcx cat "local/${BUCKET}/${name}/${tag}.tar" > "$tar"
  ctr -n "$CTR_NS" images import --no-unpack --platform linux/amd64 "$tar" >/dev/null   # tar 안의 이름(= ref)으로 들어온다
  ctr -n "$CTR_NS" images push --plain-http --platform linux/amd64 --user "admin:${HARBOR_PASSWORD}" "$ref" >/dev/null
  ctr -n "$CTR_NS" images rm --sync "$ref" >/dev/null
  rm -f "$tar"
  echo "[ok] ${nt} → Harbor"
}

# 버킷의 <이름>/<태그>.tar → 이름:태그
backed_up() { mcx ls -r --json "local/${BUCKET}" | jq -r '.key' | sed -n 's#^\([^/]*\)/\(.*\)\.tar$#\1:\2#p'; }

cmd=${1:-}; [ $# -gt 0 ] && shift
case "$cmd" in
  backup)
    prepare
    list=${*:-$(running_images)}
    [ -n "$list" ] || { echo "[ERROR] 백업할 Harbor 이미지가 없다" >&2; exit 1; }
    for nt in $list; do backup_one "$nt"; done ;;
  restore)
    : "${HARBOR_PASSWORD:?restore 는 HARBOR_PASSWORD 가 필요하다 (200-harbor secrets.auto.tfvars 의 harbor_admin_password)}"
    prepare
    list=${*:-$(backed_up)}
    for nt in $list; do restore_one "$nt"; done ;;
  list)
    prepare
    mcx ls -r "local/${BUCKET}" ;;
  *)
    echo "usage: $0 backup [이름:태그 ...] | restore [이름:태그 ...] | list" >&2; exit 2 ;;
esac
