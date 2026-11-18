# =============================================================================
# [Data Layer API Settings]
# - 환경변수 기반 서비스 설정
# - ConfigMap / Secret에서 envFrom으로 주입
# =============================================================================

# 환경변수 기반 설정 관리
from pydantic_settings import BaseSettings, SettingsConfigDict

# DB 접속 URL 생성
from sqlalchemy import URL


class Settings(BaseSettings):

    # ------------------------------------
    # Pydantic Settings 가 환경변수를 처리하는 방식을 정하는 옵션
    #   - case_sensitive = 환경변수 이름 대소문자 구분하지 않음
    #   - extra="ignore" = 정의되지 않은 환경변수 무시
    model_config = SettingsConfigDict(
        case_sensitive=False,
        extra="ignore",
    )

    # Collector DB
    collector_db_host: str
    collector_db_port: int
    collector_db_name: str
    collector_db_user: str
    collector_db_password: str
    collector_db_schema: str

    # config.password 암호화 키
    # Airflow COLLECTOR_CRYPTO_KEY와 동일해야 함
    collector_crypto_key: str

    # Kafka 조회
    kafka_bootstrap: str
    kafka_ui_url: str = ""
    kafka_timeout: float = 10.0

    # Kafka Connect REST
    kafka_connect_url: str = ""
    kafka_connect_timeout: float = 10.0

    # Data Layer API
    data_layer_api_key: str
    data_layer_api_port: int

    # Airflow UI 바로가기
    airflow_ui_url: str = ""

    # Grafana 대시보드 주소
    grafana_url: str = ""

    # Collector Pod 라벨
    tcp_socket_container: str = "tcp-socket-collector"

    # Airflow Processor 목록
    processor_dir: str = "/app/airflow_processor"

    # 관리 UI 정적 파일
    data_layer_static_dir: str = "/app/static"

    @property
    def db_url(self) -> URL:
        # DB URL 안전 생성
        return URL.create(
            "postgresql+psycopg",
            username=self.collector_db_user,
            password=self.collector_db_password,
            host=self.collector_db_host,
            port=self.collector_db_port,
            database=self.collector_db_name,
        )


settings = Settings()
