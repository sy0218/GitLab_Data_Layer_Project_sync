#!/bin/sh
# ================================================================
# [API 이미지 태그]
#   - Dockerfile COPY 대상만 해시 → 관련 소스 변경 시 태그 변경
#   - 해시 대상 = Dockerfile COPY = rules.yml changes-api
#   - __pycache__ / *.pyc 제외 → Git 비추적 캐시 제외
#   - 파일 경로 + 내용 → SHA256 → 12자리 태그 (dir-hash.sh 와 동일)
#   - CI/CD 전체에서 동일한 태그 사용 (lint / build / deploy)
#
# 사용: api-tag.sh <data_layer_api 디렉토리>
#       해시 기준 디렉토리 = data_pipeline
# ================================================================
set -eu

cd "${1}/.."

INPUTS="
.dockerignore
__init__.py
models.py
env.py
objstore.py
register_data_quality_schemas.py
quality_admin.py
config_admin.py
data_layer_mappers/__init__.py
data_layer_mappers/mapper.py
data_layer_mappers/transform.py
data_layer_api
data_layer_frontend/html
data_layer_airflow/processor
"

# 해시 대상 누락 시 중단
for p in ${INPUTS}; do
  [ -e "${p}" ] || { echo "[ERROR] ${PWD}/${p} 없음 → 태그 계산 중단" >&2; exit 1; }
done

find ${INPUTS} -name __pycache__ -prune -o -type f ! -name '*.py[co]' -exec sha256sum {} + \
  | LC_ALL=C sort | sha256sum | cut -c1-12
