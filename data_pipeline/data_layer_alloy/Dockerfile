# ===============================================
# [Grafana Alloy]
#   - Node 및 Container 메트릭을 수집해 Prometheus에 제공
#   - 메트릭 저장/스크랩은 Prometheus가 담당
#   - 설정은 302-monitoring ConfigMap에서 주입
#   - 실행 명령은 DaemonSet에서 지정
#
# - 별도 패키지 설치 없이 공식 이미지만 사용
# - Harbor에서 사용할 수 있도록 미러링된 이미지를 사용
# ===============================================
FROM grafana/alloy:v1.17.0
