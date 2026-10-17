#!/bin/sh
# ================================================================
# [Kafka GREEN 확인]
#   1) 브로커 JMX      = 표의 브로커 전부 응답 (노드IP:JMX 포트)
#   2) KRaft 컨트롤러  = Active 정확히 1
#   3) 브로커 등록     = Fenced 0
#   4) 파티션          = Offline 0 / UnderReplicated 합 0
#
# 입력: KAFKA_GREEN_RETRIES
# ================================================================
set -u

# 브로커 주소·JMX 포트는 301-kafka 렌더에서 꺼낸다 (노드 표는 values.common.yaml 한 곳에만)
#   주소 = 토픽 Job 의 BS="<ip>:<port>,…" / JMX 포트 = javaagent 인자 "=<port>:"
#   imageTags 는 스키마 필수라 형식만 맞춘 값을 넣는다 (렌더 결과의 주소와 무관)
IAC="${CI_PROJECT_DIR}/Infrastructure-as-Code-Terraform.kubernetes"
DUMMY=000000000000
RENDER=$(helm template kafka "${IAC}/301-kafka" -f "${IAC}/values.common.yaml" \
  --set-string imageTags.kafka=$DUMMY --set-string imageTags.schemaRegistry=$DUMMY \
  --set-string imageTags.kafkaUi=$DUMMY --set-string imageTags.kafkaExporter=$DUMMY \
  -s templates/kafka-topics-job.yaml -s templates/kafka-statefulset.yaml)
IPS=$(echo "$RENDER" | sed -n 's/.*BS="\([^"]*\)".*/\1/p' | tr ',' ' ' | sed 's/:[0-9]*//g')
JMX=$(echo "$RENDER" | sed -n 's/.*jmx_prometheus_javaagent\.jar=\([0-9]*\):.*/\1/p' | head -1)
[ -n "$IPS" ] && [ -n "$JMX" ] || { echo "[ERROR] 301-kafka 렌더에서 브로커 주소를 못 찾음" >&2; exit 1; }

# 브로커 전부의 메트릭에서 이름이 정확히 같은 줄의 값을 더한다
total() { echo "$ALL" | awk -v m="$1" '$1 == m { s += $2 } END { printf "%d", s }'; }

check() {
  ALL=""
  for ip in ${IPS}; do
    M=$(curl -sf -m 5 "http://${ip}:${JMX}/metrics") || { echo "① 브로커 ${ip}:${JMX} 응답 없음"; return 1; }
    ALL="${ALL}
${M}"
  done

  ACTIVE=$(total kafka_controller_kafkacontroller_activecontrollercount)
  [ "$ACTIVE" -eq 1 ] || { echo "② Active 컨트롤러 ${ACTIVE}개"; return 1; }

  FENCED=$(total kafka_controller_kafkacontroller_fencedbrokercount)
  [ "$FENCED" -eq 0 ] || { echo "③ Fenced 브로커 ${FENCED}"; return 1; }

  OFFLINE=$(total kafka_controller_kafkacontroller_offlinepartitionscount)
  URP=$(total kafka_server_replicamanager_underreplicatedpartitions)
  [ "$OFFLINE" -eq 0 ] && [ "$URP" -eq 0 ] || { echo "④ 파티션 offline=${OFFLINE} URP=${URP}"; return 1; }

  echo "[kafka] GREEN — brokers=$(echo ${IPS} | wc -w) / active controller=1 / URP=0"
}

i=1
while :; do
  check && exit 0
  [ "$i" -ge "$KAFKA_GREEN_RETRIES" ] && break
  echo "[kafka] NOT GREEN (${i}/${KAFKA_GREEN_RETRIES}) → 10초 후 재시도"
  sleep 10; i=$((i + 1))
done
echo "[ERROR] Kafka 가 green 이 아니다" >&2
exit 1
