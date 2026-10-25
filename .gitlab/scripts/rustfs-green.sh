#!/bin/sh
# ================================================================
# [RustFS GREEN 확인]
#   1) 노드 전부 Ready = 파드마다 /health/ready 200 (자기 드라이브 + 잠금·쓰기 쿼럼 + IAM)
#   2) 클러스터 쓰기   = /minio/health/cluster 200 (쓰기 쿼럼 + 배타 잠금)
#   → 1대라도 빠져 있으면 GREEN 이 아니다
#     롤링은 1대를 일부러 내린다 → 이미 1대가 빠진 채 시작하면 2대가 빠져 전체가 멈춘다
#
# 입력: RUSTFS_GREEN_RETRIES
# ================================================================
set -u

# 노드 주소는 301-rustfs 렌더에서 꺼낸다 (노드 수는 values nodeNames 한 곳에만)
#   RUSTFS_VOLUMES = "http://rustfs-{0...N}.<headless FQDN>:<port>/data" → {0...N} 을 0..N 으로 펼친다
#   imageTag 는 스키마 필수라 형식만 맞춘 값을 넣는다 (렌더 결과의 주소와 무관)
IAC="${CI_PROJECT_DIR}/Infrastructure-as-Code-Terraform.kubernetes"
VOL=$(helm template rustfs "${IAC}/301-rustfs" -f "${IAC}/values.common.yaml" \
  --set-string imageTag=000000000000 -s templates/rustfs-statefulset.yaml \
  | sed -n '/name: RUSTFS_VOLUMES/{n;s/.*value: "\(.*\)"/\1/p;}')
LAST=$(echo "$VOL" | sed -n 's/.*{0\.\.\.\([0-9]*\)}.*/\1/p')
[ -n "$VOL" ] && [ -n "$LAST" ] || { echo "[ERROR] 301-rustfs 렌더에서 RUSTFS_VOLUMES 를 못 찾음" >&2; exit 1; }

NODES=""
i=0
while [ "$i" -le "$LAST" ]; do
  NODES="${NODES} $(echo "$VOL" | sed "s/{0\.\.\.[0-9]*}/${i}/; s#/data\$##")"
  i=$((i + 1))
done

check() {
  for n in ${NODES}; do
    curl -sf -m 5 -o /dev/null "${n}/health/ready" || { echo "① ${n} Ready 아님"; return 1; }
  done
  set -- ${NODES}
  curl -sf -m 15 -o /dev/null "$1/minio/health/cluster" || { echo "② 클러스터 쓰기 쿼럼 없음"; return 1; }
  echo "[rustfs] GREEN — nodes=$# Ready / cluster write OK"
}

i=1
while :; do
  check && exit 0
  [ "$i" -ge "$RUSTFS_GREEN_RETRIES" ] && break
  echo "[rustfs] NOT GREEN (${i}/${RUSTFS_GREEN_RETRIES}) → 10초 후 재시도"
  sleep 10; i=$((i + 1))
done
echo "[ERROR] RustFS 가 green 이 아니다" >&2
exit 1
