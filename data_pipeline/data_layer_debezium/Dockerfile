# ===============================================
# [Kafka Connect(Debezium) 이미지]
# - 306-cdc Connect 워커 전용 이미지 (Harbor: kafka-connect)
# - 태그는 Dockerfile 해시로 관리한다. (cdc-tag.sh)
# - connect_json/ 은 관리 화면 등록용 예시이므로 이미지에 포함하지 않는다.
#   → JSON 변경은 이미지 재빌드 대상이 아니다.
# - COPY 추가 시 cdc-tag.sh / .gitlab/rules.yml 의 변경 감지 경로도 갱신한다.
# ===============================================
FROM quay.io/debezium/connect:3.5.2.Final

# 컨테이너 타임존 설정
ENV TZ=Asia/Seoul
