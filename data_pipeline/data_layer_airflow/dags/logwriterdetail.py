import json
import logging
import os
from datetime import datetime, timedelta

from airflow.sdk import Param, dag, task

from utils.task_metrics import start_task_metrics


# =======================================================
# [엔진 장애 알림 DAG]
#   - 엔진 장애 DTO를 전달받아 Discord 알림 발송
#   - params 로 DTO 계약 검증 → 위반 시 API 가 400 (필드 / 사유)
#   - DAG 실행 이력으로 장애 내역 관리
#   - 동일 엔진의 10분 구간 중복 실행 방지 (run_id)
# =======================================================
logger = logging.getLogger(__name__)

# Discord 메시지 길이 제한 대비
_MESSAGE_LIMIT = 1500


# =======================================================
# [DAG 기본 설정]
# =======================================================
default_args = {
    'owner': 'data_platform',
    'retries': 3,  # 알림 전송 실패 시 재시도
    'retry_delay': timedelta(seconds=30),
    'on_execute_callback': start_task_metrics
}


@dag(
    dag_id="logwriterdetail",
    default_args=default_args,
    schedule=None,  # 외부 API 호출로만 실행
    start_date=datetime(2026, 1, 1),
    catchup=False,
    is_paused_upon_creation=False,
    tags=["alert"],
    params={
        # ----------------------------------------------------
        # 필수 → 없으면 API 가 400
        
        "engine":      Param(type="string", minLength=1),
        "instance":    Param(type="string", minLength=1),
        "error_type":  Param(type="string", minLength=1),
        "message":     Param(type="string", minLength=1),
        
        # ----------------------------------------------------
        # 선택 → 없으면 "-"
        # ----------------------------------------------------
        "pod":         Param("-", type="string", minLength=1),
        "where":       Param("-", type="string", minLength=1),
        "occurred_at": Param("-", type="string", minLength=1),
    }
)
def logwriterdetail():

    # ---------------------------------------------------
    # [장애 기록 및 알림]
    #   - DAG Run Conf 에서 → 장애 DTO 수신
    #       (1) 실행 로그에 DTO 원본 기록
    #       (2) Discord 전송 실패 시 Task 재시도
    # ---------------------------------------------------
    @task(executor="LocalExecutor", pool="failure_report")
    def notify(**context):
        import requests

        # 1. 장애 DTO 수신 및 기록
        dag_run = context["dag_run"]
        dto = dag_run.conf or {}

        logger.info("failure dto: %s", json.dumps(dto, ensure_ascii=False))

        # 2. Discord 메시지 구성
        p = context["params"]
        content = (
            f"🚨 [{p['engine']}] {p['instance']}\n"
            f"pod: {p['pod']}\n"
            f"원인: {p['error_type']}: {p['message'][:_MESSAGE_LIMIT]}\n"
            f"위치: {p['where']}\n"
            f"시각: {p['occurred_at']}\n"
            f"run: {dag_run.run_id}"
        )

        # 3. Discord 알림 전송
        # HTTP 오류 발생 시 예외 → Airflow 재시도
        resp = requests.post(
            os.environ["DISCORD_WEBHOOK_URL"],
            json={"content": content},
            timeout=60,
        )
        resp.raise_for_status()

    notify()


logwriterdetail()