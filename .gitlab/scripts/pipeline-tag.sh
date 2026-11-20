#!/bin/sh
# ================================================================
# [CDM 파이프라인 이미지 태그]
#   - 이미지별 빌드 입력만 해시 → 무관한 변경으로 인한 불필요한 재빌드 방지
#   - 이미지별 입력 목록의 합집합 = rules.yml 의 changes-pipeline
#     → Dockerfile COPY 변경 시 양쪽 목록도 함께 갱신
#   - __pycache__ / *.pyc 제외 → 런타임 캐시로 인한 태그 변경 방지
#   - 파일 경로 + 내용 → SHA256 → 12자리 태그 생성
#
# 사용: pipeline-tag.sh <이미지 폴더> (예: data_pipeline/data_layer_mappers)
#       해시 기준 폴더 = 이미지 폴더의 상위 (data_pipeline)
# ================================================================
set -eu

cd "${1}/.."
IMG=$(basename "${1}")

# 이미지별 공통 빌드 입력
COMMON=".dockerignore __init__.py env.py kafka_hook.py models.py"

# 소스에서 설치하는 공통 패키지
LINEAGE="data_lineage/pyproject.toml data_lineage/data_lineage"

case "${IMG}" in
  data_layer_mappers)
    INPUTS="${COMMON} objstore.py data_quality.py ${LINEAGE} data_layer_mappers" ;;
  cdm_consumer_rdb|cdm_consumer_graph|cdm_consumer_warehouse)
    INPUTS="${COMMON} objstore.py shared ${LINEAGE} ${IMG}" ;;
  data_layer_lineage_consumer)
    INPUTS="${COMMON} data_layer_lineage_consumer" ;;
  data_layer_tcp_socket)
    INPUTS="${COMMON} objstore.py data_layer_tcp_socket" ;;
  *)
    echo "[ERROR] 모르는 이미지 폴더: ${IMG} → pipeline-tag.sh 에 목록 추가" >&2
    exit 1 ;;
esac

# 해시 대상 누락 시 중단 → 불완전한 입력으로 태그 생성 방지
#   - find 실패는 파이프라인에서 set -e로 감지되지 않을 수 있음
for p in ${INPUTS}; do
  [ -e "${p}" ] || { echo "[ERROR] ${PWD}/${p} 없음 → 태그 계산 중단" >&2; exit 1; }
done

find ${INPUTS} -name __pycache__ -prune -o -type f ! -name '*.py[co]' -exec sha256sum {} + \
  | LC_ALL=C sort | sha256sum | cut -c1-12
