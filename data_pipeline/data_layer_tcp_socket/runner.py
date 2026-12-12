"""TCP 소켓 수집 워커 — 개행 구분 스트림 한 줄 = raw.* 토픽 메시지 1건.

수신 대상은 DB 가 정한다 — 화면(data-layer-api '수집 › 실시간 등록')이 등록한
`realtime_source` 의 enabled + source_type='TCP_SOCKET' 행마다 리스너 하나를 연다
(config = {port, format, fields?}). Airflow 배치가 `collect_job` 을 읽는 것과 같은 구조다.

    ⚠ 이 테이블을 TCP_SOCKET_REFRESH_INTERVAL 초마다 다시 읽어 리스너를 맞춘다 —
      등록 → 열기 / 삭제·OFF → 닫기 / 포트·토픽·포맷 변경 → 닫고 다시 열기. 재기동 불필요.
      닫을 때는 진행 중인 커넥션 소켓까지 shutdown 한다("껐는데 계속 들어온다"를 막는다).
    ⚠ 소스 하나의 설정 오류(미등록 토픽 / 포트 충돌)는 그 소스만 건너뛴다. 하나 때문에
      전체가 안 뜨면 이미 잘 받던 다른 장비까지 멈춘다. DB 조회 자체가 실패하면 아무것도
      닫지 않고 현재 리스너를 그대로 둔다(DB 순단이 수신 중단이 되면 안 된다).

흐름(커넥션 단위, 스레드 1개):
    accept → readline → decode(줄 포맷) → key(id_columns) → produce(raw.*) → poll
             └ 불량 줄(파싱/인코딩/키 결측) → DLQ(원본 바이트 + reason 헤더) → 다음 줄

줄 포맷(config.format) — 화면의 '구분자' 선택과 1:1:
    ndjson  한 줄 = JSON 객체 1개
    json    한 줄 = JSON 객체 1개 또는 객체 배열(한 줄에 여러 건)
    comma / tab / pipe
            구분자로 나눈 값. config.fields(쉼표로 구분한 필드명)가 순서대로 붙는다.
            값은 전부 문자열이 된다(배치 CSV 경로와 동일) — 타입 변환은 consumer 담당.

배치 수집(Airflow SFTP/PROCEDURE)과 '토픽 · 메시지 키 · origin 헤더' 규약이 같다.
그래서 뒤쪽(mapper → consumer → lineage)은 이 워커가 붙어도 무변경이다. 다른 건 트리거뿐:

    배치 : @hourly DAG 가 파일을 끌어온다(pull)  → origin=airflow.sftp
    소켓 : 장비가 아무 때나 밀어 넣는다(push)     → origin=socket.tcp

    ※ mapper 는 origin 헤더를 lineage 엣지의 출처로 쓴다
      (src_type=origin.split(".")[0], src_detail=origin) → "socket" / "socket.tcp".

프로토콜(의도적으로 최소):
    - 프레이밍은 개행(\\n) 하나. CRLF 도 받는다. 빈 줄은 keepalive 로 보고 무시한다.
    - 한 줄이 TCP_SOCKET_MAX_LINE 을 넘으면 그 줄만 버리고 다음 개행까지 흘린다
      (장비가 프레이밍을 깨도 프로세스 메모리는 안 터진다).
    - ACK 을 돌려주지 않는다. 재전송 책임은 장비에 있다 — 소켓 수집은 at-most-once 다.
      유실이 허용 안 되면 장비 쪽에 버퍼/재시도를 두거나 Kafka 로 직접 produce 할 것.

배치 워커(mapper/consumer/dlq_replay)와 의도적으로 다른 두 가지:
    1. DLQ produce 실패 시 STOP 하지 않는다. 배치는 멈추면 재기동 후 오프셋부터 재처리되지만,
       push 스트림은 멈춘 동안 들어오는 데이터가 통째로 사라진다(재처리할 오프셋이 없다).
       → ERROR 로그 + dlq_produce_failed 카운터로 드러내고 계속 받는다.
    2. 커밋 경계가 없어 배달 성공/실패를 on_delivery 콜백으로만 판정한다.

설정은 전부 .env (누락 시 기동 실패). 실행: `python -m cdm.data_layer_tcp_socket.runner`
"""
from __future__ import annotations

import contextlib
import csv
import json
import logging
import os
import signal
import socket
import socketserver
import threading
import time
from collections import Counter

import psycopg
from confluent_kafka import Producer
from psycopg import sql
from psycopg.rows import dict_row

# 프로듀서 '정책'만 공용 훅에서 가져온다 — 이 상수가 갈리면 같은 키가 Airflow publisher 와
# 다른 파티션으로 떨어져 엔티티 순서가 깨진다(kafka_hook 의 partitioner 주석 참조).
# 훅 클래스 자체는 쓰지 않는다: 상주 스트리밍이라 배달 콜백/poll 이 필요한데 훅의 produce()
# 는 배치 워커(flush+commit 으로 판정)용이라 on_delivery 를 받지 않는다.
from ..core import objstore
from ..core.env import LOG_FORMAT, _env
from ..core.kafka_hook import _PRODUCER_BASE_CONF, mark_ready

log = logging.getLogger("cdm.tcp_socket")

# 구분자 계열 포맷 — 값은 화면('구분자' 선택)이 저장하는 config.format 그대로다.
# ⚠ 이 목록을 바꾸면 data_layer_api/schemas.py 의 REALTIME_FORMATS 도 같이 고칠 것
#   (등록 시점 검증과 수집 시점 해석이 갈리면 "등록은 됐는데 안 들어온다"가 된다).
_DELIMITERS = {"comma": ",", "tab": "\t", "pipe": "|"}
_FORMATS = ("ndjson", "json", *_DELIMITERS)

_DB = "(db)"  # broken 딕셔너리에서 'DB 조회 실패'를 가리키는 키 (소스명과 겹치지 않게)


def _key_columns(index: dict[str, list[str]], topic: str) -> list[str]:
    """미등록 토픽은 ValueError → 호출부가 그 소스만 건너뛴다(전체 기동 실패 금지).
    빈 목록은 등록된 토픽의 kafka_key: [] (= 키 off) 라 그대로 돌려준다."""
    columns = index.get(topic)
    if columns is None:
        raise ValueError(
            "kafka_key 를 찾지 못했습니다 → config/topics/<토픽>.yaml 을 등록할 것"
        )
    return columns


# =====================================
# 수신 대상 조회 — 화면('수집 › 실시간 등록')이 관리하는 realtime_source 테이블
# =====================================
def _load_sources(dsn: str, schema: str) -> list[dict]:
    with psycopg.connect(dsn) as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            sql.SQL(
                "SELECT source_name, topic, config FROM {}.realtime_source "
                "WHERE enabled AND source_type = 'TCP_SOCKET' ORDER BY source_id"
            ).format(sql.Identifier(schema))
        )
        return cur.fetchall()


# =====================================
# 스레드 안전 카운터 — 커넥션 스레드 N개가 공유한다
# =====================================
class _Stats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._c: Counter = Counter()

    def bump(self, name: str, n: int = 1) -> None:
        with self._lock:
            self._c[name] += n

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self._c.items()))


# =====================================
# 줄 → 레코드 목록 디코더
#   상태가 없다(필드명이 등록값으로 고정) → 리스너의 커넥션 스레드 전부가 하나를 공유한다.
# =====================================
class _Decoder:
    def __init__(self, fmt: str, fields: list[str]) -> None:
        self._delim = _DELIMITERS.get(fmt)  # None = JSON 계열(ndjson/json)
        self._fields = fields

    def decode(self, text: str) -> list[dict]:
        """레코드 dict 목록. 불량이면 ValueError(호출부가 DLQ 로 보낸다)."""
        if self._delim is None:
            value = json.loads(text)
            rows = value if isinstance(value, list) else [value]
            if not all(isinstance(row, dict) for row in rows):
                raise ValueError("JSON 객체(또는 객체 배열)가 아님")
            return rows

        values = next(csv.reader([text], delimiter=self._delim))
        if len(values) != len(self._fields):
            raise ValueError(
                f"필드 수 불일치: 필드명 {len(self._fields)}개 vs 값 {len(values)}개"
            )
        return [dict(zip(self._fields, values))]


# =====================================
# 수집 본체 — 한 리스너의 커넥션 스레드 전부가 이 인스턴스 하나를 공유한다
#   (confluent Producer 는 스레드 안전. 상태는 stats 뿐이고 그건 락으로 보호한다)
# =====================================
class SocketIngest:
    def __init__(self, producer: Producer, topic: str, key_columns: list[str],
                 origin: str, dlq_topic: str, decoder: _Decoder, stats: _Stats) -> None:
        self.producer = producer
        self.topic = topic
        self.key_columns = key_columns
        self.dlq_topic = dlq_topic
        self.decoder = decoder
        self.stats = stats
        # 출처(origin)는 payload 를 건드리지 않고 헤더로만 전달한다(배치 publisher 와 동일).
        self._headers = [("origin", origin.encode("utf-8"))]

    # =====================================
    # 메시지 키 — key_columns 값을 ':' 로 연결 (배치 publisher._row_key 와 같은 규칙).
    # 'YYYY-MM-DD HH:MM:SS' 의 공백은 'T' 로 바꾼다.
    # 값이 비었는지는 보지 않는다 — 그 판정은 DQ 게이트(required)와 consumer 몫이고,
    # 여기서 더 엄격하게 굴면 배치 경로와 판정이 갈린다.
    # key_columns 가 비었으면(kafka_key: []) 키 없이 보낸다 → 파티션 무작위.
    # =====================================
    def _row_key(self, row: dict) -> str | None:
        if not self.key_columns:
            return None
        missing = [col for col in self.key_columns if col not in row]
        if missing:
            raise ValueError(
                f"key_columns {missing} 가 데이터에 없습니다 (현재 컬럼: {sorted(row)})"
            )
        return ":".join(str(row[col]).replace(" ", "T") for col in self.key_columns)

    def _on_delivery(self, err, _msg) -> None:
        if err is None:
            self.stats.bump("produced")
            return
        # librdkafka 가 내부 재시도까지 마친 뒤의 '영구 실패'다 — 이 건은 유실이다.
        self.stats.bump("delivery_failed")
        log.error("[배달 실패] %s", err)

    def _produce(self, topic: str, value: bytes, key: str | None, headers) -> None:
        while True:
            try:
                self.producer.produce(topic, value=value, key=key, headers=headers,
                                      on_delivery=self._on_delivery)
                break
            except BufferError:
                # 내부 전송 큐 포화 = 브로커가 못 따라오는 상태. 배달 이벤트를 처리해
                # 자리를 비우고 재시도한다(= 소켓 읽기가 멈추므로 TCP 로 backpressure 전달).
                self.stats.bump("queue_full")
                self.producer.poll(1.0)
        self.producer.poll(0)  # 배달 콜백 소진 (비블로킹)

    # =====================================
    # 불량 줄 격리 — 원본 바이트 그대로 DLQ. 헤더 이름은 mapper._send_dlq 와 맞춘다
    # (dlq_replay / DLQ 조회 도구가 같은 계약으로 읽는다).
    # =====================================
    def _to_dlq(self, line: bytes, reason: str, peer: str) -> None:
        self.stats.bump("rejected")
        log.warning("[불량 줄] %s → %s", peer, reason)
        if not self.dlq_topic:
            self.stats.bump("dropped")  # DLQ 비활성 = 그냥 버림
            return
        try:
            self._produce(self.dlq_topic, line, None, [
                # 이 줄은 토픽에 실린 적이 없다 → '갔어야 할 목적지'를 적는다(재투입 대상).
                ("origin_topic", self.topic.encode("utf-8")),
                ("peer", peer.encode("utf-8")),
                ("reason", reason.encode("utf-8")),
            ])
        except Exception as exc:
            # 배치 워커라면 여기서 STOP 이지만, push 스트림은 멈추면 그동안 들어오는 걸
            # 통째로 잃는다(모듈 docstring 참조) → 드러내고 계속 받는다.
            self.stats.bump("dlq_produce_failed")
            log.exception("[DLQ produce 실패 — 계속 수신]: %s", exc)

    # =====================================
    # 줄 1개 처리 (커넥션 스레드에서 호출)
    # =====================================
    def handle_line(self, line: bytes, peer: str) -> None:
        self.stats.bump("lines")
        try:
            rows = self.decoder.decode(line.decode("utf-8"))
        except UnicodeDecodeError as exc:
            return self._to_dlq(line, f"UTF-8 디코딩 실패: {exc}", peer)
        except Exception as exc:
            return self._to_dlq(line, f"파싱 실패: {exc}", peer)

        for row in rows:
            try:
                key = self._row_key(row)
            except ValueError as exc:
                # json 배열 한 줄에 불량이 섞이면 그 건만 건너뛴다(DLQ 원본은 줄 전체).
                self._to_dlq(line, str(exc), peer)
                continue

            # payload 는 파싱 결과를 다시 직렬화한다 — 원본을 그대로 흘리면 잘못된
            # 공백/인코딩이 raw 토픽에 남는다. 배치 publisher 와 같은 dumps 옵션.
            self._produce(
                self.topic,
                json.dumps(row, ensure_ascii=False).encode("utf-8"),
                key,
                self._headers,
            )


# =====================================
# 커넥션 핸들러 — 커넥션 1개당 스레드 1개
# =====================================
class _Handler(socketserver.StreamRequestHandler):
    # setup() 이 소켓 타임아웃으로 걸어준다 → 죽은 피어가 스레드를 영구 점유하지 않는다.
    # 값은 run() 에서 클래스 속성으로 주입한다(env 기반).
    timeout = 300

    def handle(self) -> None:
        server = self.server
        peer = f"{self.client_address[0]}:{self.client_address[1]}"

        # 동시 커넥션 상한 — 초과분은 받자마자 끊는다(무한 스레드 증식 방지).
        if not server.slots.acquire(blocking=False):
            server.ingest.stats.bump("conn_rejected")
            log.warning("[접속 거절] %s — 동시 커넥션 상한 초과", peer)
            return

        # 리스너를 닫을 때 이 소켓을 shutdown 해서 readline 을 깨운다(_close 참조).
        server.conns.add(self.connection)
        server.ingest.stats.bump("conn_opened")
        rows = 0
        try:
            for line in _iter_lines(self.rfile, server.max_line, server.ingest.stats, peer):
                if server.stop.is_set():
                    log.info("[종료 중] %s — 커넥션 정리", peer)
                    break
                if not line:  # 빈 줄 = keepalive
                    continue
                server.ingest.handle_line(line, peer)
                rows += 1
        except TimeoutError:
            log.info("[유휴 타임아웃] %s (%d줄 수신 후)", peer, rows)
        except OSError as exc:
            # 피어가 끊었거나, 리스너가 닫히며 이 소켓을 shutdown 한 경우(_close)
            log.info("[커넥션 끊김] %s: %s (%d줄 수신 후)", peer, exc, rows)
        except Exception:
            server.ingest.stats.bump("conn_error")
            log.exception("[커넥션 오류] %s (%d줄 수신 후)", peer, rows)
        finally:
            server.conns.discard(self.connection)
            server.slots.release()
            server.ingest.stats.bump("conn_closed")
            # 0줄 커넥션은 헬스체크다 → INFO 를 더럽히지 않는다.
            log.log(logging.INFO if rows else logging.DEBUG,
                    "[커넥션 종료] %s — %d줄", peer, rows)


# =====================================
# 개행 프레이밍 — 완성된 줄만 내보낸다(개행/CR 제거).
#   readline(max_bytes) 가 개행 없이 max_bytes 를 꽉 채워 돌아오면 '과대 줄'이다
#   → 그 줄은 버리고 다음 개행까지 흘린다(프레이밍이 깨져도 메모리는 안 터진다).
# =====================================
def _iter_lines(rfile, max_bytes: int, stats: _Stats, peer: str):
    while True:
        chunk = rfile.readline(max_bytes)
        if not chunk:
            return  # 피어가 정상 종료(EOF)

        if chunk.endswith(b"\n"):
            yield chunk[:-1].rstrip(b"\r")
            continue

        if len(chunk) >= max_bytes:
            stats.bump("oversize")
            log.warning("[과대 줄] %s — %d바이트 안에 개행 없음, 다음 개행까지 폐기",
                        peer, max_bytes)
            while True:
                tail = rfile.readline(max_bytes)
                if not tail or tail.endswith(b"\n"):
                    break
            continue

        # 개행 없이 EOF → 마지막 줄. 처리하고 끝낸다.
        yield chunk.rstrip(b"\r")
        return


# =====================================
# 서버 — 커넥션당 스레드. 공유 상태(ingest/slots/stop/conns/max_line)는 인스턴스 속성으로 단다.
# =====================================
class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True   # 재기동/재조회 시 TIME_WAIT 로 bind 실패 방지
    daemon_threads = True        # 종료 시 커넥션 스레드를 기다리지 않는다
    request_queue_size = 128     # listen backlog — 동시 접속 몰릴 때 커널 큐


class _Listener:
    """열려 있는 리스너 1개. spec 이 바뀌면 닫고 다시 연다(run() 의 재조회 루프)."""

    def __init__(self, spec: tuple, server: _Server, stats: _Stats) -> None:
        self.spec = spec
        self.server = server
        self.stats = stats


def _close(listener: _Listener) -> None:
    """accept 중단 → 진행 중 커넥션 강제 종료. OFF/삭제가 '즉시'가 되는 지점이다.

    커넥션 스레드는 readline 에 블로킹돼 있어 플래그만으로는 다음 줄이 올 때까지 안 깨어난다
    → 소켓을 shutdown 해서 EOF 로 깨운다(daemon 스레드라 join 은 하지 않는다).
    """
    listener.server.stop.set()
    listener.server.shutdown()
    listener.server.server_close()
    for conn in list(listener.server.conns):
        with contextlib.suppress(OSError):
            conn.shutdown(socket.SHUT_RDWR)


# =====================================
# 등록 행 → 리스너 사양(spec). 이 튜플이 바뀌면 리스너를 다시 연다.
# =====================================
def _spec(row: dict, topic_index: dict[str, list[str]]) -> tuple:
    cfg = row["config"] or {}
    port = int(cfg["port"])
    fmt = str(cfg.get("format") or "ndjson").strip().lower()
    if fmt not in _FORMATS:
        raise ValueError(f"format 은 {'|'.join(_FORMATS)} 만 가능: {fmt!r}")

    fields = tuple(f.strip() for f in str(cfg.get("fields") or "").split(",") if f.strip())
    if fmt in _DELIMITERS and not fields:
        raise ValueError("fields(필드명)가 필요합니다 — 화면에서 쉼표로 구분해 입력할 것")

    return (row["topic"], port, fmt, fields, tuple(_key_columns(topic_index, row["topic"])))


def _report(broken: dict[str, str], key: str, msg: str) -> None:
    """같은 오류를 재조회 주기마다 다시 찍지 않는다(로그 폭주 방지)."""
    if broken.get(key) != msg:
        broken[key] = msg
        log.error("[소스 건너뜀] %s — %s", key, msg)


def _load_specs(dsn: str, schema: str, topic_index: dict[str, list[str]],
                broken: dict[str, str]) -> dict[str, tuple] | None:
    """{소스명: spec}. None = DB 조회 실패 → 이번 주기는 아무것도 건드리지 않는다."""
    try:
        rows = _load_sources(dsn, schema)
    except Exception as exc:
        _report(broken, _DB, f"realtime_source 조회 실패 — 현재 리스너 유지: {exc}")
        return None
    broken.pop(_DB, None)

    specs: dict[str, tuple] = {}
    for row in rows:
        try:
            specs[row["source_name"]] = _spec(row, topic_index)
        except Exception as exc:
            _report(broken, row["source_name"], str(exc))

    # 목록에서 사라진 소스의 오류 기록은 지운다(다시 등록되면 새로 알린다)
    names = {row["source_name"] for row in rows}
    for name in list(broken):
        if name != _DB and name not in names:
            broken.pop(name)
    return specs


def run() -> None:
    # level: compose 가 ${TCP_SOCKET_LOG_LEVEL} 을 LOG_LEVEL 로 넣어준다
    logging.basicConfig(level=_env("LOG_LEVEL"), format=LOG_FORMAT)

    # =====================================
    # 환경 변수 — 소스별 값(포트/토픽/포맷)은 DB, 여기 있는 건 전 소스 공용 노브뿐이다.
    # =====================================
    bootstrap = _env("KAFKA_BOOTSTRAP")
    bind = _env("TCP_SOCKET_BIND")
    origin = _env("TCP_SOCKET_ORIGIN")
    pg_dsn = _env("TCP_SOCKET_PG_DSN")
    db_schema = _env("TCP_SOCKET_DB_SCHEMA")
    max_conn = int(_env("TCP_SOCKET_MAX_CONN"))
    max_line = int(_env("TCP_SOCKET_MAX_LINE"))
    idle_timeout = float(_env("TCP_SOCKET_IDLE_TIMEOUT"))
    stats_interval = float(_env("TCP_SOCKET_STATS_INTERVAL"))
    refresh_interval = float(_env("TCP_SOCKET_REFRESH_INTERVAL"))
    # 빈 값이 유효 = DLQ 비활성 → _env 가 아니라 os.getenv
    dlq_topic = os.getenv("TCP_SOCKET_DLQ_TOPIC", "").strip()

    # 메시지 키 컬럼의 단일 원본은 MinIO 설정 버킷의 config/topics/<토픽>.yaml 의 kafka_key (mapper/consumer 와
    # 같은 오브젝트). raw 행에 키를 싣는 쪽이므로 raw 컬럼명이다 → CDM 이름(kafka_key)을 fields
    # 역매핑으로 되돌린 objstore 인덱스를 그대로 쓴다(register_data_quality_schemas 와 같은 함수, 칸만 다름).
    # ⚠ 같은 역매핑의 사본이 data_layer_airflow/utils/cdm_config.py 에 하나 더 있다(그 이미지엔
    #   cdm 패키지 없음). mapper 의 cdm 키는 표준화 '이후'라 CDM 이름 그대로 쓴다 →
    #   규칙 변경 시 세 지점(여기 / airflow / mapper)의 전제를 같이 확인할 것.
    topic_index = objstore.topic_raw_id_columns("kafka_key")

    # =====================================
    # Kafka Producer — 정책은 kafka_hook 공유 상수, 접속만 여기서. 전 소스가 공유한다
    # (confluent Producer 는 스레드 안전).
    # =====================================
    producer = Producer({"bootstrap.servers": bootstrap, **_PRODUCER_BASE_CONF})

    # =====================================
    # 종료 시그널 — serve_forever 스레드 안에서 shutdown() 을 부르면 데드락이라
    # 수신 루프는 리스너별 스레드에 두고, 메인 스레드는 재조회/통계만 한다.
    # =====================================
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    _Handler.timeout = idle_timeout

    def open_listener(name: str, spec: tuple) -> _Listener:
        topic, port, fmt, fields, key_columns = spec
        stats = _Stats()
        server = _Server((bind, port), _Handler)
        server.ingest = SocketIngest(producer, topic, list(key_columns), origin, dlq_topic,
                                     _Decoder(fmt, list(fields)), stats)
        server.slots = threading.BoundedSemaphore(max_conn)
        server.stop = threading.Event()   # 리스너 단위 — 이 소스만 닫을 수 있어야 한다
        server.conns = set()
        server.max_line = max_line
        threading.Thread(target=server.serve_forever, name=f"accept-{name}",
                         daemon=True).start()
        log.info("[리스너 열림] %s — %s:%s → %s (format=%s, key=%s)",
                 name, bind, port, topic, fmt, list(key_columns))
        return _Listener(spec, server, stats)

    live: dict[str, _Listener] = {}      # 소스명 → 열려 있는 리스너
    broken: dict[str, str] = {}          # 소스명 → 마지막 오류 (같은 오류 반복 로그 방지)

    log.info("cdm-tcp-socket started (origin=%s, dlq=%s, 재조회 %.0fs)",
             origin, dlq_topic or "비활성", refresh_interval)

    last_stats = time.monotonic()
    try:
        while not stop.is_set():
            # =====================================
            # 재조회 — 등록 상태(DB)에 리스너를 맞춘다. 재기동 없이 여기서 반영된다.
            # =====================================
            specs = _load_specs(pg_dsn, db_schema, topic_index, broken)
            if specs is not None:
                for name in [n for n, lis in live.items() if specs.get(n) != lis.spec]:
                    reason = "설정 변경" if name in specs else "등록 해제(삭제/중지)"
                    _close(live.pop(name))
                    log.info("[리스너 닫음] %s — %s", name, reason)

                for name, spec in specs.items():
                    if name in live:
                        continue
                    try:
                        live[name] = open_listener(name, spec)
                        broken.pop(name, None)
                    except Exception as exc:
                        # 포트 충돌(OSError) 등 — 그 소스만 건너뛰고 다음 주기에 다시 시도한다
                        _report(broken, name, f"리스너 열기 실패: {exc}")
                        
                # 첫 재조회 성공 = 받을 포트를 알고 리스너를 열었다 → 준비 신호
                mark_ready()

            if time.monotonic() - last_stats >= stats_interval:
                last_stats = time.monotonic()
                if not live:
                    log.warning("열린 리스너가 없습니다 — 화면 '수집 › 실시간 등록' 에서 "
                                "소스를 등록하세요")
                for name, listener in live.items():
                    log.info("stats %s %s", name, listener.stats.snapshot())

            stop.wait(refresh_interval)
    finally:
        log.info("종료 신호 수신 — 리스너 닫고 드레인")
        for listener in live.values():
            _close(listener)
        # 이미 produce 된 건은 반드시 내보낸다. 읽었지만 아직 produce 전인 줄은 유실이다
        # (소켓 수집은 at-most-once — 모듈 docstring 참조).
        remaining = producer.flush(30)
        if remaining:
            log.error("[종료] flush(30s) 안에 못 보낸 메시지 %d건 — 유실", remaining)
        for name, listener in live.items():
            log.info("종료 — stats %s %s", name, listener.stats.snapshot())


if __name__ == "__main__":
    run()
