import logging

from psycopg2.extras import RealDictCursor
from airflow.sdk import Variable

from utils.crypto import try_decrypt

# =====================================
# logging 표준화
# =====================================
# 레벨/포맷은 Airflow 가 관리한다(airflow.env 의 AIRFLOW__LOGGING__*).
# → Airflow 가 root 로거를 선점하므로 logging.basicConfig() 는 여기서 무시된다.
logger = logging.getLogger(__name__)


class JobRepository:
    def __init__(self):
        # postgres provider 는 import 만으로 약 0.1초 → DAG 파싱(dag-processor, 30초마다) 때 안 읽도록 여기서 import
        from airflow.providers.postgres.hooks.postgres import PostgresHook

        self.hook = PostgresHook(postgres_conn_id="collector_db")
        self.query = Variable.get("collector_db_query")

    def get_jobs(self, current_hour):
        with self.hook.get_conn().cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(self.query, (current_hour,))
            jobs = cur.fetchall()

        logger.info("현재 시간(%s시) 기준 조회된 작업 수: %d건", current_hour, len(jobs))

        for job in jobs:
            cfg = job["config"]
            if not cfg or not cfg.get("password"):
                logger.info(
                    "job_id=%s | %s → config 또는 password가 없어 패스워드 복호화를 건너뜀.",
                    job["job_id"], job["job_name"],
                )
                continue

            cfg["password"], was_encrypted = try_decrypt(cfg["password"])
            if not was_encrypted:
                logger.warning(
                    "[SECURITY] job_id=%s | %s → 패스워드가 암호화되어 있지 않아 "
                    "그대로(평문 취급) 처리함. "
                    "data-layer-api 의 POST /api/migration/encrypt-passwords?dry_run=false "
                    "를 실행할 것(dry_run 기본값이 true 라 빼먹으면 집계만 되고 암호화되지 않는다). "
                    "※ 암호화했는데도 이 로그가 뜨면 Variable collector_crypto_key 가 "
                    ".env 의 COLLECTOR_CRYPTO_KEY 와 다른 경우다",
                    job["job_id"], job["job_name"],
                )

        return jobs
