#!/bin/sh
# ================================================================
# [Kafka Connect(CDC) 이미지 태그]
# - Dockerfile만 해시하여 이미지 태그 생성 (SHA256 12자리)
# - connect_json/ 은 이미지에 포함되지 않으므로 해시 대상에서 제외
# - 해시 대상은 .gitlab/rules.yml 의 changes-cdc 와 일치시킨다.
# - CI/CD 전체에서 동일한 태그 사용 (APP_IMAGE_TAG_SCRIPT)
#
# 사용: cdc-tag.sh <data_layer_debezium 디렉토리>
# ================================================================
set -eu
cd "${1}"

# Dockerfile 누락 시 태그 생성 중단
[ -f Dockerfile ] || { echo "[ERROR] ${1}/Dockerfile 없음 → 태그 계산 중단" >&2; exit 1; }

sha256sum ./Dockerfile | LC_ALL=C sort | sha256sum | cut -c1-12
