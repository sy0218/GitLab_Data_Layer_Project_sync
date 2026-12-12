import logging
import os

from datetime import datetime
from airflow.sdk import dag, task

from collector.repository import JobRepository
from collector.factory import CollectorFactory
from processor.factory import ProcessorFactory
from publisher.kafka import KafkaPublisher
from utils.cdm_config import topic_id_columns
from utils.task_metrics import start_task_metrics

# ===============================================
# logging 표준화
# ===============================================
# 레벨/포맷은 Airflow 가 관리한다(airflow.env 의 AIRFLOW__LOGGING__*).
# → Airflow 가 root 로거를 선점하므로 logging.basicConfig() 는 무시된다.
logger = logging.getLogger(__name__)

# ===============================================
# DAG 기본 옵션
# ===============================================
default_args = {
    'owner': 'data_platform',
    'retries': 0,  # 테스트 중에는 디버깅을 빠르게 하기 위해 0으로 설정합니다. → [운영 시 변경]
    'on_execute_callback': start_task_metrics
}


# ===============================================
# config의 문자열 값에 들어있는 {date}, {hour} 등
# → placeholder를 런타임 값으로 치환
# ===============================================
def render_config(config: dict, template_vars: dict):
    if not isinstance(config, dict):
        return
    for key, value in config.items():
        config[key] = _render(value, template_vars)


def _render(value, template_vars: dict):
    """문자열이면 치환하고, 리스트/딕셔너리면 원소까지 내려간다.

    리스트를 훑는 게 핵심이다 — PROCEDURE 의 parameters 는 ["{date}"] 처럼 배열로 저장된다
    (등록 화면이 쉼표 구분 입력을 배열로 만든다). 문자열만 보면 치환이 통째로 누락돼
    프로시저가 '{date}' 를 날짜로 받아 터진다.
    """
    if isinstance(value, str):
        for name, repl in template_vars.items():
            value = value.replace("{" + name + "}", repl)
        return value
    if isinstance(value, list):
        return [_render(item, template_vars) for item in value]
    if isinstance(value, dict):
        return {k: _render(v, template_vars) for k, v in value.items()}
    return value

@dag(
    dag_id="Batch_Data_Collector",
    default_args=default_args,
    schedule="@hourly",  # 매시 정각(00분)마다 자동 실행
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["collector"]
)

def collector_pipeline():

    # ===============================================
    # Airflow 실행 Context 기반 수집 대상 Job 조회
    # → [Airflow Context = 현재 실행 중인 DAG/Task의 실행 정보가 담긴 환경 정보]
    #   - Airflow가 전달하는 context에서 logical_date(배치 기준 시간) 추출
    #   - Airflow 논리적 실행 시간을 → KST로 변환 후 실행 시간 계산
    #   - 현재 시간에 실행해야 하는 Job 목록 조회
    #   - Job config 내부 placeholder({date}, {hour})를 실행 시점 값으로 치환
    # ===============================================
    @task
    def fetch_active_jobs(**context):
        # logical_date는 항상 UTC로 들어오므로 KST로 변환 후 시각 추출
        logical_date_kst = context['logical_date'].in_timezone("Asia/Seoul")
        target_hour = logical_date_kst.hour

        logger.info(
            "[배치 가동] 로지컬 타임(KST): %s | 타겟 시각: %s시",
            logical_date_kst, target_hour,
        )

        # config 내 placeholder 치환용 변수 (날짜 하드코딩 제거)
        template_vars = {
            "date": logical_date_kst.strftime("%Y%m%d"),  # 예: 20260621
            "hour": f"{target_hour:02d}",                 # 예: 18
        }

        repo = JobRepository()
        jobs = repo.get_jobs(current_hour=target_hour)
        for job in jobs:
            render_config(job.get("config"), template_vars)
        # job 전체를 찍으면 복호화된 패스워드가 task 로그에 남으므로 식별자만 출력
        logger.info(
            "[조회결과] %d건: %s",
            len(jobs), [(j["job_id"], j["job_name"]) for j in jobs],
        )
        return jobs

    @task(max_active_tis_per_dag=5)
    def execute_collection_job(job: dict):
        logger.info("[START] ID: %s | Name: %s", job["job_id"], job["job_name"])


        # 1. 수집기/프로세서/퍼블리셔 로드 (collector_type / processor_name 은 팩토리 디스패치 키)
        collector = CollectorFactory.get(job["collector_type"])
        processor = ProcessorFactory.get(job["processor_name"])
        publisher = KafkaPublisher()

        # 2. 수집 실행 → /tmp에 파일을 받고 그 경로를 리턴
        raw_path = collector.collect(job["config"])

        # 3. 데이터가 잘 도달했는지 검증 → 존재/크기.
        if not os.path.exists(raw_path):
            raise FileNotFoundError(f"수집 파일 없음: {raw_path}")

        logger.info("[수집완료] %s (%d bytes)", raw_path, os.path.getsize(raw_path))

        # 4. 가공(Processor) 실행 및 결과 검증
        refined_json = processor.process(raw_path)
        logger.info("[가공결과] %d건", len(refined_json))
        logger.debug("[가공결과 샘플 상위 3건] %s", refined_json[:3])

        # 5. 가공 결과를 Kafka 토픽으로 발행 (출처 = airflow.<수집방식>, 예: airflow.sftp)
        if refined_json:
            origin = f"airflow.{job['collector_type'].lower()}"
            # 메시지 키 컬럼의 단일 원본은 config/topics/<토픽>.yaml 의 kafka_key 다 (job.config 쪽 override 는 없앴다 →
            # 같은 값을 두 곳에 두면 조용히 어긋난다).
            # kafka_key: [] 는 의도한 키 off → 빈 목록이면 publisher 가 키 없이 보낸다(파티션 무작위, 순서 보장 없음).
            # 미등록 토픽(None)만 막는다.
            key_columns = topic_id_columns("kafka_key").get(job["topic"])
            if key_columns is None:
                raise ValueError(
                    f"[KEY] {job['topic']}: kafka_key 를 찾지 못했습니다 "
                    "→ config/topics/<토픽>.yaml 을 등록할 것"
                )
            publisher.publish(job["topic"], refined_json, origin, key_columns=key_columns)

        logger.info("[END] %s 수집 완료", job["job_name"])

    active_jobs = fetch_active_jobs()
    execute_collection_job.expand(job=active_jobs)

collector_dag = collector_pipeline()
