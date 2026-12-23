"""
============================================================
[Airflow Task 리소스 모니터링]

1. 리소스 측정
   ├─ _rss_bytes()    : 현재 메모리 사용량
   ├─ _peak_bytes()   : 최대 메모리 사용량
   └─ _cpu_seconds() : 누적 CPU 사용 시간

2. OpenTelemetry 초기화
   └─ start_task_metrics()
       ├─ 워커 파드 확인 및 중복 실행 방지
       ├─ MeterProvider / Meter 생성
       └─ 메트릭 수집 콜백 등록
           ├─ memory.rss
           ├─ memory.peak
           ├─ cpu.time
           └─ cpu.cores

3. 메트릭 수집 및 전송
   └─ PeriodicExportingMetricReader
       └─ 지정된 주기마다 메트릭 수집
           └─ OTLPMetricExporter
               └─ OTLP Endpoint로 전송

============================================================
"""

import os
import resource
import time

# ===============================================
# 태스크 리소스 모니터링 (on_execute_callback)
#   → Task 실행 중 N초마다 CPU / 메모리 사용량을 Prometheus로 전송 (OTLP)
#   → OOM 등으로 강제 종료되더라도 마지막 전송 시점까지의 데이터 확보
#   → 정상 종료 시 프로세스 종료 직전에 최종 메트릭 전송
#   → 수집 주기: AIRFLOW_TASK_METRICS_INTERVAL (초)
#   → 전송 주소: AIRFLOW_TASK_METRICS_ENDPOINT (ConfigMap: data-layer-env)
# ===============================================

_provider = None  # 태스크 프로세스 하나에 하나 (태스크 1개 = 워커 파드 1개)

# ===============================================
# [함수 정의 영역]
# ===============================================
# -----------------------------------------------
# [현재 프로세스 실제 메모리 사용량]
#   → 반환 = Byte
# -----------------------------------------------
def _rss_bytes() -> int:
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    return 0


# -----------------------------------------------
# [프로세스 시작 이후 최대 메모리 사용량 반환]
#   → 반환 = Byte
# -----------------------------------------------
def _peak_bytes() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024


# -----------------------------------------------
# [현재 프로세스 누적 CPU 사용 시간 반환]
#   → User CPU 시간 + System CPU 시간 = 전체 CPU 사용 시간
# -----------------------------------------------
def _cpu_seconds() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime


# ===============================================
# [OpenTelemetry 메트릭 등록]
# ==============================================
def start_task_metrics(context) -> None:
    global _provider
    # K8s 태스크 Pod 또는 LocalExecutor 태스크 프로세스에서만 실행
    # dag-processor 등 태스크 실행 프로세스가 아닌 경우 제외
    local = os.environ.get("AIRFLOW_TASK_METRICS_LOCAL") == "True"
    if (os.environ.get("AIRFLOW_IS_K8S_EXECUTOR_POD") != "True" and not local) or _provider is not None:
        return

    # DAG 파싱(dag-processor) 때는 OTel 을 불러오지 않도록 함수 안에서 import
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.metrics import Observation
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    
    ti = context["ti"] # Task 정보 저장 객체
    attrs = {"dag_id": ti.dag_id, "task_id": ti.task_id, "run_id": ti.run_id, "map_index": str(ti.map_index)}
    attrs["executor"] = "local" if local else "k8s"
    
    # 메모리 기준선 설정
    # K8s = 0 (독립 Pod이므로 전체 RSS 측정)
    # LocalExecutor = 태스크 시작 시 RSS (fork로 상속된 메모리 제외)
    base = _rss_bytes() if local else 0

    # -------------------------------------------------------
    # 메트릭을 지정된 주소로 N초마다 주기적으로 전송하도록 설정
    #   → endpoint: 메트릭 수신 주소
    #   → timeout: 전송 대기 시간 (초)
    #   → export_interval_millis: 전송 주기 (밀리초)
    # -------------------------------------------------------
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(
            endpoint = os.environ["AIRFLOW_TASK_METRICS_ENDPOINT"], 
            timeout  = 10
        ),
        export_interval_millis=float(os.environ["AIRFLOW_TASK_METRICS_INTERVAL"]) * 1000,
    )
    
    # -------------------------------------------------------
    # OpenTelemetry 메트릭 수집 환경 생성
    #   → 서비스 이름을 airflow-task로 지정
    #   → 앞에서 설정한 Reader 연결
    # -------------------------------------------------------
    _provider = MeterProvider(
        resource=Resource.create({"service.name": "airflow-task"}),
        metric_readers=[reader],
    )
    
    # 메트릭 기록할 "Meter" 생성 
    meter = _provider.get_meter("airflow.task")
    
    # CPU 사용량 측정을 위한 최초 기준값 저장
    last = {"t": time.monotonic(), "cpu": _cpu_seconds()}
    
    # 이전 측정 이후의 평균 CPU 코어 사용량 계산
    def _cores(_options):
        now, cpu = time.monotonic(), _cpu_seconds()
        cores = (cpu - last["cpu"]) / (now - last["t"]) if now > last["t"] else 0.0
        last.update(t=now, cpu=cpu)
        yield Observation(cores, attrs)

    meter.create_observable_gauge("airflow.task.memory.rss",  [lambda _o: [Observation(max(0, _rss_bytes() - base), attrs)]], unit="By")
    meter.create_observable_gauge("airflow.task.memory.peak", [lambda _o: [Observation(max(0, _peak_bytes() - base), attrs)]], unit="By")
    meter.create_observable_counter("airflow.task.cpu.time", [lambda _o: [Observation(_cpu_seconds(), attrs)]], unit="s")
    meter.create_observable_gauge("airflow.task.cpu.cores", [_cores])