"""수집기 검증용 송신기 — 합성 센서 행을 TCP 로 밀어 넣는다 (표준 라이브러리만).

컨테이너 안이든 호스트든 그냥 돈다(패키지 import 없음):

    python data_pipeline/data_layer_tcp_socket/send_test.py --port 9099 --rows 100
    python data_pipeline/data_layer_tcp_socket/send_test.py --port 9099 --rows 100 --format comma
    python data_pipeline/data_layer_tcp_socket/send_test.py --port 9099 --rows 0 --rate 5   # 무한 송신

--format 은 화면('수집 › 실시간 등록')의 '구분자' 와 같은 값이어야 한다. 구분자 계열
(comma/tab/pipe)로 보낼 때는 화면의 '필드명' 에 아래 _COLUMNS 순서를 그대로 넣을 것
(실행하면 붙여넣을 문자열을 찍어준다) — 스트림에는 헤더 줄이 없다.

확인:
    docker compose logs -f tcp-socket-collector
    # raw 토픽에 실제로 들어갔는지
    docker exec -it data_layer-kafka-broker kafka-console-consumer.sh \\
      --bootstrap-server $KAFKA_BOOTSTRAP \\
      --topic raw.qm.qm-chemical.sensor-timeseries --max-messages 5

컬럼은 config/topics/raw.qm.qm-chemical.sensor-timeseries.yaml + equipment.sensor_timeseries DDL 기준이다.
--bad N 을 주면 N줄마다 불량 줄을 섞는다 → DLQ 경로(dlq.raw) 검증용.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import random
import socket
import time
from datetime import datetime, timedelta, timezone

_KST = timezone(timedelta(hours=9))
_COLUMNS = ["ts", "batch_id", "step_code", "equipment_id", "sensor_tag",
            "value", "unit_id", "unit", "sample_interval_sec"]
_TAGS = [("TI-101", "degC", 80.0), ("PI-102", "bar", 3.5), ("FI-103", "m3/h", 12.0)]


def _row(seq: int) -> dict:
    tag, unit, base = _TAGS[seq % len(_TAGS)]
    return {
        "ts": datetime.now(_KST).strftime("%Y-%m-%d %H:%M:%S"),
        "batch_id": f"B{datetime.now(_KST):%Y%m%d}-01",
        "step_code": "STEP-REACT",
        "equipment_id": "EQ-RX-01",
        "sensor_tag": tag,
        "value": round(base + random.uniform(-1.5, 1.5), 3),
        "unit_id": "U-01",
        "unit": unit,
        "sample_interval_sec": 1,
    }


_DELIMITERS = {"comma": ",", "tab": "\t", "pipe": "|"}


def _encode(row: dict, fmt: str) -> str:
    if fmt == "ndjson":
        return json.dumps(row, ensure_ascii=False)
    if fmt == "json":
        # json 은 배열 한 줄(= 여러 건)도 받는다 — 그 경로를 같이 검증한다
        return json.dumps([row], ensure_ascii=False)
    buf = io.StringIO()
    csv.writer(buf, delimiter=_DELIMITERS[fmt], lineterminator="").writerow(
        [row[c] for c in _COLUMNS]
    )
    return buf.getvalue()


def main() -> None:
    p = argparse.ArgumentParser(description="TCP 소켓 수집기 검증 송신기")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--rows", type=int, default=10, help="보낼 줄 수 (0 = 무한)")
    p.add_argument("--rate", type=float, default=0.0, help="초당 줄 수 (0 = 최대 속도)")
    p.add_argument("--format", choices=["ndjson", "json", *_DELIMITERS], default="ndjson")
    p.add_argument("--bad", type=int, default=0, help="N줄마다 불량 줄 삽입 (0 = 없음)")
    args = p.parse_args()

    if args.format in _DELIMITERS:
        print("화면의 '필드명' 에 넣을 값: " + ",".join(_COLUMNS))

    interval = 1.0 / args.rate if args.rate > 0 else 0.0
    sent = bad = 0

    with socket.create_connection((args.host, args.port), timeout=10) as sock:
        try:
            while args.rows == 0 or sent < args.rows:
                if args.bad and sent and sent % args.bad == 0:
                    sock.sendall(b"{ this is not json\n")
                    bad += 1
                sock.sendall((_encode(_row(sent), args.format) + "\n").encode("utf-8"))
                sent += 1
                if interval:
                    time.sleep(interval)
        except KeyboardInterrupt:
            pass

    print(f"전송 완료: 정상 {sent}줄, 불량 {bad}줄 → {args.host}:{args.port}")


if __name__ == "__main__":
    main()
