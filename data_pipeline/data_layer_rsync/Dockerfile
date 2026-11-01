# ===============================================
# [rsync 동기화 이미지]
# - 304-airflow-rsync Sync Pod 전용
# - inotifywait로 변경 감지 → rsync/SSH로 파일 동기화
# - 스크립트·대상 서버 설정은 ConfigMap/values로 주입
# - Airflow 이미지 대신 Alpine 사용 → 동기화에 필요한 도구만 포함
# - Harbor 경유 배포를 위해 베이스 이미지 버전 고정
# ===============================================
FROM alpine:3.24.1

# apk 패키지 버전 고정 X
# hadolint ignore=DL3018
RUN apk add --no-cache rsync openssh-client inotify-tools
