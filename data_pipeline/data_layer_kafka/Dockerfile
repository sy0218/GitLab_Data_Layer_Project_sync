# ===============================================
# [Kafka Broker Image → KRaft]
#   - apache/kafka 기반에 JMX Prometheus Java Agent만 추가
#   - Kafka 설정과 JMX Rule은 Helm Chart에서 주입
# ===============================================

FROM apache/kafka:4.0.1
ENV PATH="/opt/kafka/bin:${PATH}"
ARG JMX_EXPORTER_VERSION=1.0.1

# JMX Agent 설치를 위해 root 사용
# 설치 후 다시 appuser로 실행
USER 0

# JMX Prometheus Java Agent 설치
# Broker JVM 내부에서 JMX Metric을 Prometheus 형식으로 노출
ADD https://repo1.maven.org/maven2/io/prometheus/jmx/jmx_prometheus_javaagent/${JMX_EXPORTER_VERSION}/jmx_prometheus_javaagent-${JMX_EXPORTER_VERSION}.jar \
    /opt/jmx/jmx_prometheus_javaagent.jar

# appuser가 Agent JAR을 읽을 수 있도록 권한 설정
RUN chmod 0644 /opt/jmx/jmx_prometheus_javaagent.jar

USER 1000:1000

# 롤링 배포 검증 (2026-10-17) — 이미지 태그(디렉토리 해시) 갱신용