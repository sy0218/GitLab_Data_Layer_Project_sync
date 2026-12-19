from __future__ import annotations

import json
import logging
import os
import re
import sys
import traceback
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .env import _env

log = logging.getLogger(__name__)

_RUN_ID_UNSAFE = re.compile(r"[^A-Za-z0-9_.~:+-]")  # Airflow run_id 허용 문자 외 치환


# =============================================================================
# [Failure DTO]
#   - 엔진 공통 장애 정보 → Airflow DAG conf 전달
# =============================================================================
@dataclass(frozen=True)
class Failure:
    engine: str        # 엔진 종류
    instance: str      # 토픽 / 테넌트 / 그룹
    pod: str           # 파드 이름
    error_type: str    # 예외 클래스명
    message: str       # 예외 메시지
    where: str         # 발생 위치 (파일:줄 in 함수)
    occurred_at: str   # 발생 시각 (KST)


# =============================================================================
# [원인 예외 추출]
#   - SystemExit 로 감싸진 경우 실제 원인 예외를 추출한다.
# =============================================================================
def _root_cause(exc: BaseException) -> BaseException:
    while isinstance(exc, SystemExit):
        inner = exc.__cause__ or exc.__context__
        if inner is None:
            break
        exc = inner
    return exc


# 정상 종료는 장애로 보고하지 않는다.
def _is_normal_exit(exc: BaseException) -> bool:
    return isinstance(exc, KeyboardInterrupt) or (isinstance(exc, SystemExit) and exc.code in (0, None))


# =============================================================================
# [Failure DTO 생성]
#   - 예외 정보와 발생 위치를 추출하고 KST 시각을 기록한다.
# =============================================================================
def build_failure(engine: str, instance: str, exc: BaseException,
                  now: datetime | None = None) -> Failure:
    cause = _root_cause(exc)
    frames = traceback.extract_tb(cause.__traceback__)
    # 라이브러리(파이썬 설치 경로) 안 프레임은 건너뛰고 코드의 마지막 줄을 고름 → 없으면 맨 마지막 줄
    ours = [f for f in frames if not f.filename.startswith((sys.prefix, sys.base_prefix))]
    last = (ours or frames)[-1] if frames else None
    now = now or datetime.now(ZoneInfo(_env("CDM_TZ")))
    return Failure(
        engine=engine,
        instance=instance,
        pod=os.getenv("HOSTNAME", "-"),
        error_type=type(cause).__name__,
        message=(str(cause) or repr(cause))[:int(_env("FAILURE_REPORT_MESSAGE_LIMIT"))],
        where=f"{os.path.basename(last.filename)}:{last.lineno} in {last.name}" if last else "-",
        occurred_at=now.isoformat(timespec="seconds"),
    )


# 10분 단위 run_id → 동일 엔진 / 인스턴스의 중복 보고 방지
def _run_id(failure: Failure) -> str:
    slot = datetime.fromisoformat(failure.occurred_at).strftime("%Y%m%d%H%M")[:-1] + "0"
    return _RUN_ID_UNSAFE.sub("_", f"{failure.engine}-{failure.instance}-{slot}")


# =============================================================================
# [HTTP POST]
#   - JSON 요청 전송 및 응답 반환
#   - Airflow 인증 / DAG 실행 공통 사용
# =============================================================================
def _post(url: str, body: dict, token: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=float(_env("FAILURE_REPORT_TIMEOUT"))) as resp:
        return json.loads(resp.read() or b"{}")


# =============================================================================
# [장애 보고]
#   - 장애 DTO 생성 → Airflow 인증 → 보고 DAG 실행
#   - 동일 run_id 의 409 응답은 중복 보고로 처리한다.
#   - 그 밖의 거절(400 = DTO 계약 위반 등)은 응답 본문(필드 / 사유)을 로그에 남긴다.
#   - 보고 실패는 로그만 남기고 원래 예외를 유지한다.
# =============================================================================
def report_failure(engine: str, instance: str, exc: BaseException) -> None:
    if _is_normal_exit(exc):
        return
    try:
        failure = build_failure(engine, instance, exc)
        log.error("[failure report] %s", json.dumps(asdict(failure), ensure_ascii=False))

        base, dag = os.getenv("AIRFLOW_API_URL"), os.getenv("FAILURE_REPORT_DAG")
        user, password = os.getenv("FAILURE_REPORT_USERNAME"), os.getenv("FAILURE_REPORT_PASSWORD")
        if not (base and dag and user and password):
            log.warning("[failure report] env 없음 → Airflow 보고 건너뜀")
            return

        token = _post(f"{base}/auth/token", {"username": user, "password": password})["access_token"]
        run_id = _run_id(failure)
        try:
            _post(f"{base}/api/v2/dags/{dag}/dagRuns",
                  {"dag_run_id": run_id, "logical_date": None, "conf": asdict(failure)}, token)
        except urllib.error.HTTPError as e:
            if e.code != 409:
                # 400 이면 DagRun 이 안 생겨 Airflow 엔 기록이 없다 → 사유는 이 로그가 유일
                log.error("[failure report] Airflow 거절 %s → %s", e.code, e.read().decode("utf-8", "replace"))
                raise
            log.info("[failure report] 같은 구간에 이미 보고됨 → %s", run_id)
            return
        log.info("[failure report] Airflow 보고 완료 → %s", run_id)
    except Exception:
        log.exception("[failure report] 보고 실패 → 원래 예외만 올린다")