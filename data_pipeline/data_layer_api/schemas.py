"""요청/응답 DTO. 쓰기는 엄격하게, 읽기는 관대하게(기존 row 값 때문에 조회가 깨지지 않도록)."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# 응답에서 패스워드를 가릴 값. 수정 요청에 이 값이 오면 "기존 값 유지"로 해석한다.
PASSWORD_MASK = "***"


class JobIn(BaseModel):
    job_name: Annotated[str, Field(min_length=1)]
    # CollectorFactory 는 정적 딕셔너리(data_layer_airflow/collector/factory.py) — 오타를 여기서 잡는다
    collector_type: Literal["SFTP", "PROCEDURE"]
    # ProcessorFactory 는 디렉토리 동적 스캔이라 값을 고정하지 않음
    # (현재: csv_to_ndjson, ndjson_to_ndjson)
    processor_name: Annotated[str, Field(min_length=1)]
    topic: Annotated[str, Field(min_length=1)]
    # {date}/{hour} placeholder 는 DAG 런타임이 치환 — API 는 원문 그대로 저장한다
    config: dict[str, Any]
    enabled: bool = True
    run_hours: Annotated[list[int], Field(min_length=1)]

    @field_validator("config")
    @classmethod
    def _validate_config(cls, config: dict[str, Any]) -> dict[str, Any]:
        # 숫자 패스워드(예: 1234 — 따옴표 빼먹은 경우)는 암호화할 수 없으므로 입구에서 막는다
        password = config.get("password")
        if password is not None and not isinstance(password, str):
            raise ValueError('config.password 는 문자열이어야 합니다 (예: "1234")')
        return config

    @field_validator("run_hours")
    @classmethod
    def _validate_hours(cls, hours: list[int]) -> list[int]:
        if any(h < 0 or h > 23 for h in hours):
            raise ValueError("run_hours 는 0~23 범위여야 합니다")
        if len(set(hours)) != len(hours):
            raise ValueError("run_hours 에 중복 값이 있습니다")
        return sorted(hours)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: int
    job_name: str
    collector_type: str  # 읽기는 Literal 로 좁히지 않는다 (레거시 값이 있어도 조회는 되어야 함)
    processor_name: str
    topic: str
    config: dict[str, Any]  # password 는 항상 마스킹된 상태로 내려감
    enabled: bool
    run_hours: list[int]


class JobOptions(BaseModel):
    """배치 등록 화면이 필요로 하는 부수 정보 — 선택지 + 바로가기.

    목록이 비어 있으면 그 출처(토픽 설정 / 프로세서 디렉토리 마운트)를 확인해야 한다.
    """

    collector_types: list[str]
    processors: list[str]
    topics: list[str]
    airflow_url: str | None = None  # 'Airflow UI 열기' — 미설정이면 버튼이 숨는다


# =======================================================
# 수집 — 실시간 등록 (realtime_source)
# =======================================================
# 배치(collect_job)와 다른 점: 상주형이라 run_hours 가 없고, 프로세서도 없다
# (스트림 한 줄 = 메시지 1건 — 파일을 쪼개는 단계가 없다).
#
# 유형 목록을 화면에 하드코딩하지 않고 여기서 내려주는 이유 — '개발 중' 상태를 한 곳에서
# 관리해야 화면과 검증이 어긋나지 않는다. available=False 면 화면은 비활성으로 그리고
# API 는 저장을 거부한다(동작하지 않는 소스가 등록돼 "등록했는데 왜 안 들어오지" 가 되는 걸 막는다).
REALTIME_TYPES: list[dict[str, Any]] = [
    {
        "value": "TCP_SOCKET",
        "label": "TCP 소켓",
        "description": "장비가 개행 구분 스트림을 밀어 넣습니다 (push)",
        "available": True,
    },
    # CDC 는 여기 없다 — 폼 필드가 아니라 커넥터 JSON 을 통째로 받아야 해서
    # 전용 화면(수집 › CDC 등록, routers/cdc.py)으로 분리했다.
]
_AVAILABLE_TYPES = {t["value"] for t in REALTIME_TYPES if t["available"]}


# 화면의 '구분자' 선택 = config.format.
# ⚠ data_layer_tcp_socket/runner.py 의 _FORMATS 와 같은 값이어야 한다 — 갈리면 "등록은 됐는데
#   수신은 안 되는"(수집기 로그에만 남는) 상태가 된다.
_DELIMITED_FORMATS = ("comma", "tab", "pipe")
REALTIME_FORMATS = ("ndjson", "json", *_DELIMITED_FORMATS)


def _validate_tcp_socket_config(config: dict[str, Any]) -> None:
    """data_layer_tcp_socket/runner.py 가 이 세 키를 읽는다 — 오타를 등록 시점에 잡는다.

    수집기는 잘못된 소스를 조용히 건너뛰므로(그 소스만), 여기서 안 걸리면
    "등록은 됐는데 안 들어온다"를 수집기 로그로만 알게 된다.
    """
    port = config.get("port")
    # bool 은 int 의 서브클래스라 따로 배제한다 (true → 1 로 통과하면 안 됨)
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError("config.port 는 1024~65535 정수여야 합니다")

    fmt = config.get("format")
    if fmt not in REALTIME_FORMATS:
        raise ValueError(f"config.format 은 {' | '.join(REALTIME_FORMATS)} 중 하나여야 합니다")

    # 필드명 — 구분자 계열은 필수다(스트림엔 헤더 줄이 없다), JSON 계열은 키가 곧 필드명이라 무시된다
    fields = config.get("fields")
    if fmt in _DELIMITED_FORMATS:
        if not isinstance(fields, str) or not any(f.strip() for f in fields.split(",")):
            raise ValueError(
                "config.fields 는 쉼표로 구분한 필드명이어야 합니다 (예: id,num,passwd)"
            )
    elif fields is not None and not isinstance(fields, str):
        raise ValueError("config.fields 는 문자열이어야 합니다")


class RealtimeIn(BaseModel):
    source_name: Annotated[str, Field(min_length=1)]
    source_type: Literal["TCP_SOCKET"]
    topic: Annotated[str, Field(min_length=1)]
    config: dict[str, Any]
    enabled: bool = True

    @model_validator(mode="after")
    def _validate(self) -> "RealtimeIn":
        if self.source_type not in _AVAILABLE_TYPES:
            raise ValueError(f"{self.source_type} 는 아직 개발 중이라 등록할 수 없습니다")
        if self.source_type == "TCP_SOCKET":
            _validate_tcp_socket_config(self.config)
        return self


class RealtimeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: int
    source_name: str
    source_type: str  # 읽기는 좁히지 않는다 (JobOut 과 같은 이유)
    topic: str
    config: dict[str, Any]  # password 는 항상 마스킹된 상태로 내려감
    enabled: bool


class RealtimeTypeOption(BaseModel):
    value: str
    label: str
    description: str
    available: bool  # False = 화면에서 비활성 + 저장 거부


class RealtimeOptions(BaseModel):
    source_types: list[RealtimeTypeOption]
    topics: list[str]


# =======================================================
# 수집 — CDC 등록 (realtime_source 의 source_type='CDC' 행)
# =======================================================
# TCP 소켓과 달리 입력 폼이 없다 — Debezium 커넥터 JSON 을 그대로 받아 Kafka Connect 에 넘긴다.
# 커넥터 옵션은 종류(Postgres/MySQL/Oracle…)마다 다르고 수십 개라, 폼으로 좁히면
# 그때마다 화면을 고쳐야 한다. 검증은 Connect 가 등록 시점에 해준다(오류 메시지도 그쪽 것을 쓴다).
#
# 커넥터 config 안에서 패스워드가 든 필드명 — 배치/TCP 의 "password" 에 해당한다.
CDC_PASSWORD_KEY = "database.password"
# realtime_source 를 TCP 소켓과 나눠 쓰는 구분값 — 라우터(cdc.py)와 마이그레이션이 함께 쓴다.
CDC_SOURCE_TYPE = "CDC"


class CdcIn(BaseModel):
    source_name: Annotated[str, Field(min_length=1)]
    # 커넥터 JSON. {"name":..,"config":{..}} 래퍼와 config 알맹이를 모두 받는다
    # → 레포의 data_layer_debezium/connect_json/*.json 을 그대로 붙여넣을 수 있다.
    connector: dict[str, Any]
    enabled: bool = True

    @field_validator("connector")
    @classmethod
    def _unwrap(cls, raw: dict[str, Any]) -> dict[str, Any]:
        config = raw.get("config") if isinstance(raw.get("config"), dict) else raw
        if not config.get("connector.class"):
            raise ValueError(
                "connector.class 가 없습니다 — Debezium 커넥터 JSON 인지 확인하세요 "
                "('예시 보기' 버튼 참고)"
            )
        # 커넥터명은 source_name 하나로 통일한다(라우터가 다시 넣는다) — 두 이름이
        # 어긋나면 어느 커넥터를 지워야 할지 알 수 없어진다.
        return {k: v for k, v in config.items() if k != "name"}


class CdcOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: int
    source_name: str
    topic: str  # 라우터가 커넥터 JSON 에서 뽑아 채운다 (도착 토픽)
    config: dict[str, Any]  # database.password 는 항상 마스킹된 상태로 내려감
    enabled: bool


class ConnectStatus(BaseModel):
    """Kafka Connect 도달 여부 — CollectorStatus(TCP 수집기)와 같은 역할이다.

    ⚠ 목록의 '수집 중' 은 Connect 를 읽어 판정한다. 못 읽으면 판정을 보류하고 DB 값을
      그대로 두므로, 화면이 그 사실을 표시해야 사용자가 상태를 오해하지 않는다.
    """

    url: str
    ok: bool
    count: int | None = None  # Connect 에 떠 있는 커넥터 수 (조회 실패 시 None)
    error: str | None = None


class CollectorStatus(BaseModel):
    """수집기 Pod 상태 — 등록(DB)과 실제 수신(Pod)이 다를 수 있어서 함께 보여준다.

    ⚠ 소스 단위가 아니라 Pod 단위다. Pod 이 Running 이어도 개별 소스가
      설정 오류로 건너뛰어졌을 수 있다(그건 수집기 로그의 '[소스 건너뜀]' 에만 남는다).
    ⚠ 필드 이름은 화면(page_realtime.js) 호환을 위해 docker 시절 그대로 두되, 의미는
      K8s 기준으로 바뀌었다 — 아래 주석 참조.
    """

    container: str  # 찾은 Pod 이름 (없으면 조회에 쓴 app 라벨 값)
    found: bool  # 그 라벨을 가진 Pod 이 있는지
    running: bool  # phase=Running 이면서 Ready 컨디션이 True
    state: str  # Pod phase: Running | Pending | Succeeded | Failed | absent | unknown
    status_text: str | None = None  # 사람용 문구 ("Running · Ready · node=s1")
    error: str | None = None  # 조회 실패 이유 (ServiceAccount/RBAC 누락 등)


class MigrationReport(BaseModel):
    """패스워드 암호화 점검/실행 결과 — 대상 목록이 배치든 CDC든 같은 모양으로 답한다."""

    target: str  # jobs | cdc — 어느 목록을 훑었는지 (요청한 값 그대로)
    dry_run: bool
    total_rows: int  # 훑은 행 수 (jobs = collect_job, cdc = realtime_source 의 CDC 행)
    with_password: int
    already_encrypted: int
    empty_password: int
    invalid_password: int  # 문자열이 아닌 값 — 암호화 불가, 사람이 고쳐야 함
    plaintext_found: int
    encrypted: int  # 실제 암호화한 건수 (dry_run 이면 항상 0)
    plaintext_ids: list[int]  # 평문이 남아 있는 행의 job_id / source_id


# =======================================================
# 데이터 저장소 — Kafka 토픽 조회 (읽기 전용)
# → 여기 DTO 는 전부 응답 전용. 저장소가 늘면(ES 인덱스 등) 같은 방식으로 섹션을 추가한다.
# =======================================================


class BrokerInfo(BaseModel):
    id: int
    host: str
    port: int
    is_controller: bool


class ClusterInfo(BaseModel):
    bootstrap: str
    cluster_id: str | None = None
    controller_id: int | None = None
    brokers: list[BrokerInfo] = []
    ui_url: str | None = None  # Kafka UI 바로가기. None 이면 화면에서 버튼이 숨는다


class TopicSummary(BaseModel):
    name: str
    category: str  # raw | cdm | dlq | lineage | internal | etc — kafka_admin.categorize
    internal: bool
    partition_count: int
    replication_factor: int
    min_isr: int  # 파티션 중 가장 적은 ISR 수 — 복제 상태 판단 근거
    status: str  # ok | under_replicated | offline | error
    message_count: int | None = None  # 보관 중인 메시지 수(오프셋 차). 조회 실패 시 None
    error: str | None = None


class TopicListOut(BaseModel):
    cluster: ClusterInfo
    topics: list[TopicSummary]


class PartitionInfo(BaseModel):
    partition: int
    leader: int | None  # 리더 없는(오프라인) 파티션이면 None
    replicas: list[int]
    isrs: list[int]
    earliest: int | None
    latest: int | None
    message_count: int | None


class TopicConfigEntry(BaseModel):
    name: str
    value: str | None  # is_sensitive 면 브로커가 값을 내려주지 않는다 → None
    source: str  # DEFAULT_CONFIG / DYNAMIC_TOPIC_CONFIG / STATIC_BROKER_CONFIG ...
    is_default: bool
    is_sensitive: bool


class ConsumerGroupPartitionLag(BaseModel):
    partition: int
    committed: int
    latest: int | None
    lag: int | None


class ConsumerGroupLag(BaseModel):
    group_id: str
    state: str | None  # STABLE / EMPTY / DEAD ...
    total_lag: int | None
    partitions: list[ConsumerGroupPartitionLag]


class TopicDetail(TopicSummary):
    """목록의 TopicSummary + 상세 전용 3필드. 상속이라 응답 JSON 의 앞 9필드는 목록과 동일."""

    partitions: list[PartitionInfo]
    configs: list[TopicConfigEntry]  # 설정 조회 실패 시 빈 배열 (상세는 계속 보여준다)
    consumer_groups: list[ConsumerGroupLag]  # 이 토픽에 커밋 오프셋이 있는 그룹만


# =====================================
# 데이터레이어 객체 (설정 버킷 브라우저 + 토픽 설정 YAML 편집)
#   kind 는 config_admin._KINDS(+codes_config 특례)와 1:1 → 한쪽만 늘리면
#   화면에서 'other' 로 떨어진다.
# =====================================
ObjectKind = Literal[
    "topic_config", "codes_config", "raw_rule", "avro_schema", "connector_json", "other"
]


class ObjectSummary(BaseModel):
    key: str            # 버킷 안 전체 키 (예: config/topics/raw.qm.qm-chemical.batches.yaml)
    kind: ObjectKind
    editable: bool      # 화면에서 저장 가능한가 (topic_config 만 true)
    size: int
    modified: str       # ISO8601. 조회 실패 시 빈 문자열


class ObjectListOut(BaseModel):
    bucket: str
    items: list[ObjectSummary]


class ObjectContent(ObjectSummary):
    """목록 항목 + 본문. size/modified 는 본문 조회 시 의미가 없어 0/"" 로 내려간다."""

    text: str


class TopicConfigIn(BaseModel):
    # 토픽 설정 YAML 원문 그대로 받는다 → 주석/순서를 보존해야 편집기가 왕복해도 파일이 안 뭉개진다
    text: Annotated[str, Field(min_length=1)]


class TopicCreateIn(BaseModel):
    # 오브젝트 키의 파일명이자 매퍼 워커의 RAW_TOPIC → 실제 판정은 config_admin._TOPIC_RE 가 한다
    # 249 = Kafka 토픽 이름 최대 길이
    topic: Annotated[str, Field(min_length=1, max_length=249)]


class SaveResult(BaseModel):
    ok: bool
    topic: str | None = None
    key: str | None = None  # 생성 시에만 채워진다 (화면이 바로 그 객체를 연다)
    errors: list[str] = []



# =====================================
# 데이터 처리 → 매퍼 엔진 ON/OFF (매퍼 Deployment 의 replicas 0 / 1)
#   토글 = 설정(spec.replicas) / 상태 글씨 = 실제 파드 → 기동 / 종료는 시간이 걸려서 둘을 따로 내려준다
# =====================================
class MapperOut(BaseModel):
    module: str              # Deployment 라벨 cdm.mapper/module = python -m cdm.data_layer_mappers.<모듈>
    deployment: str
    topic: str | None        # 그 매퍼가 읽는 raw 토픽 (토픽 설정을 못 읽으면 None)
    enabled: bool            # spec.replicas > 0
    replicas: int
    ready: int               # 종료 중이 아닌 Ready 파드 수
    pods: int                # 종료 중 파드까지 센 수 → OFF 인데 0 이 아니면 '지금 배치 마무리 중'


class MapperToggleIn(BaseModel):
    enabled: bool
