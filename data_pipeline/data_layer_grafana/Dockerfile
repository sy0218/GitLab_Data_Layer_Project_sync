# ===============================================
# [Grafana]
#   - Prometheus 데이터를 대시보드로 시각화
#   - 기본 대시보드 / 알림 설정(규칙 / 연락처 / 정책)은 이미지에 포함
#   - 데이터소스 설정은 Helm ConfigMap에서 주입
#
# - 대시보드 / 알림 변경 → 이미지 재빌드 후 Rollout 필요
# - Grafana 데이터는 Longhorn PVC에 저장
# ===============================================
FROM grafana/grafana:12.0.2

# 기본 대시보드 자동 로드
COPY provisioning/dashboards /etc/grafana/provisioning/dashboards

# 알림 규칙 / 연락처 / 정책 자동 로드 (깨진 파일이면 Grafana 가 기동하지 못한다)
COPY provisioning/alerting /etc/grafana/provisioning/alerting
