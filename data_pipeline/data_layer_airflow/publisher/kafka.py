import json
import logging
from confluent_kafka import Producer
from airflow.sdk.bases.hook import BaseHook
from airflow.sdk import Variable

logger = logging.getLogger(__name__)

class KafkaPublisher:
    def __init__(self):
        # 접속 대상(bootstrap)은 → Airflow Connection
        # 동작 튜닝(acks/retries)은 → Airflow Variable
        conn = BaseHook.get_connection("collector_kafka")
        cfg = Variable.get("collector_kafka_config", deserialize_json=True)

        self.producer = Producer({
            "bootstrap.servers": conn.host,
            # Kafka 프로듀서의 모든 파티션 해시 알고리즘 통일 필요 (순서 보장 —
            # cdm core/kafka_hook._PRODUCER_BASE_CONF, core/lineage/lineage.py 와 동일 값)
            "partitioner": "murmur2_random",
            "acks": cfg.get("acks"),
            "retries": cfg.get("retries"),

            # 이전 메시지의 전송 결과를 확인한 뒤 다음 메시지를 보내기
            # 한 번에 1건씩만 전송하여, 재시도 시에도 같은 Key의 메시지 순서가 바뀌지 않도록 한다.
            "max.in.flight.requests.per.connection": 1,
        })

    # =====================================
    # Kafka 메시지 Key 생성
    #
    # key_columns 컬럼 값을 ':' 로 연결하여 생성한다.
    # 예:
    #   key_columns = ["factory", "equipment"]
    #   row = {"factory": "A", "equipment": "EQ01"}
    #
    #   결과: "A:EQ01"
    #
    # mapper의 id_part 생성 규칙과 동일해야
    # 같은 논리 Key가 같은 Partition으로 이동한다.
    # =====================================
    @staticmethod
    def _row_key(row: dict, key_columns: list[str] | None) -> str | None:
        if not key_columns:
            return None

        missing = [col for col in key_columns if col not in row]
        if missing:
            raise ValueError(
                f"key_columns {missing} 가 데이터에 없습니다 "
                f"(현재 컬럼: {sorted(row)})"
            )

        return ":".join(
            str(row[col]).replace(" ", "T")
            for col in key_columns
        )

    def publish(
        self,
        topic: str,
        data: list[dict],
        origin: str,
        key_columns: list[str] | None = None,
    ):
        logger.info(
            "%s 토픽으로 %d건 발행 시작... (key_columns=%s)",
            topic,
            len(data),
            key_columns,
        )

        # 출처(origin)는 payload를 변경하지 않고 Kafka Header로 전달한다.
        # 예: origin="airflow.sftp"
        headers = [
            ("origin", origin.encode("utf-8"))
        ]

        # 비동기 produce 결과를 callback으로 수집 후 flush 이후 판정한다.
        errors = []

        def _on_delivery(err, _msg):
            if err is not None:
                errors.append(err)

        for row in data:
            while True:
                try:
                    self.producer.produce(
                        topic,
                        value=json.dumps(row, ensure_ascii=False).encode("utf-8"),
                        key=self._row_key(row, key_columns),
                        headers=headers,
                        on_delivery=_on_delivery
                    )
                    break

                except BufferError:
                    # Producer 내부 전송 큐가 가득 찬 경우,
                    # 배달 완료 이벤트를 처리하여 큐 공간을 확보한다.
                    # 이벤트 발생 시 즉시 반환하며 최대 10초까지 대기한다.
                    self.producer.poll(10.0)

        # 모든 메시지가 Kafka Broker로 전달될 때까지 대기한다.
        # 반환값은 아직 처리되지 않은 메시지 개수이다.
        remaining = self.producer.flush(120)

        if remaining:
            raise RuntimeError(
                f"{topic}: {remaining}건이 flush(120s) 안에 전송되지 않음"
            )

        # 전송 실패를 조용히 무시하지 않고 Task 실패 처리한다.
        if errors:
            raise RuntimeError(
                f"{topic}: {len(errors)}건 전송 실패 →"
                f"첫 오류: {errors[0]}"
            )

        logger.info(
            "%s 토픽으로 %d건 발행 완료",
            topic,
            len(data)
        )
