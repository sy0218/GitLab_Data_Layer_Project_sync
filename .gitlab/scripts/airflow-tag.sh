#!/bin/sh
# ================================================================
# [Airflow 이미지 태그]
#   — 이미지 빌드에 사용되는 3개 파일의 해시
#   - DAG / 패키지 코드는 hostPath 마운트 → 이미지 빌드 대상이 아니다
#   - Dockerfile, Dockerfile.dockerignore, requirements.txt만 해시한다
#     (dir-hash.sh 로 폴더 전체를 해시하면 DAG 만 고쳐도 태그가 바뀌어 재빌드·롤링이 일어나고,
#      손으로 계산하면 git 에 없는 파일(airflow.env·DAG)까지 섞여 CI 와 값이 달라진다)
#   - .gitlab/rules.yml의 Airflow 변경 감지 파일 목록과 동일하게 유지
#   - Dockerfile의 COPY 대상이 바뀌면 두 파일 목록도 함께 수정
#   - 해시 방식: 파일 경로 + 내용 → SHA256 → 12자리 태그 (dir-hash.sh 와 같은 방식 → 3파일만 있는 CI 체크아웃에선 같은 값)
#   - CI/CD 에서는 APP_IMAGE_TAG_SCRIPT 로 지정 → lint · build · deploy 가 같은 태그를 본다
#
# 사용: airflow-tag.sh <data_layer_airflow 디렉토리>
# ================================================================
set -eu
cd "${1}"

# 빌드 입력 파일이 하나라도 없으면 태그 계산 중단
#   - 파이프 첫 명령(sha256sum)의 실패는 set -e 가 못 잡는다 → 남은 파일만으로 그럴듯한 태그가 나온다
for f in Dockerfile Dockerfile.dockerignore requirements.txt; do
  [ -f "${f}" ] || { echo "[ERROR] ${1}/${f} 없음 → 태그 계산 중단" >&2; exit 1; }
done

sha256sum ./Dockerfile ./Dockerfile.dockerignore ./requirements.txt | LC_ALL=C sort | sha256sum | cut -c1-12
