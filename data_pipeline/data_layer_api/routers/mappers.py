"""매퍼 엔진 ON/OFF → 매퍼 Deployment 의 replicas 를 0 / 1 로 바꾼다.

매퍼는 설정을 기동 시 1번 읽고 무한 루프를 돈다 → 수집(jobs / realtime / cdc)처럼 DB 플래그를
다시 읽게 하지 않고, Deployment 크기 자체를 ON/OFF 상태로 쓴다 (상태의 원천이 하나).
    OFF → replicas 0 → SIGTERM → 지금 배치 flush + commit 후 종료 → raw 는 Kafka 에 쌓인다
    ON  → replicas 1 → 같은 컨슈머 그룹으로 기동 → 커밋된 오프셋부터 이어서 처리
OFF 동안 raw 가 들어오면 Kafka L1 알림(컨슈머가 30분 안에 못 따라잡음)이 울린다 → 일부러 그대로 둔다
(꺼 둔 걸 잊지 않게 하는 알림 + raw 보존 기간 7일 안에 다시 켜라는 신호).

⚠ argocd/pipeline.yaml 의 ignoreDifferences(매퍼 /spec/replicas) + RespectIgnoreDifferences 와 짝이다
  → 없으면 307 배포(argocd app sync) 때 차트 값 replicas 1 로 되돌아가 꺼 둔 매퍼가 다시 켜진다.

K8s API 클라이언트 / 매퍼 라벨 셀렉터 / 토픽 → 모듈 규칙은 quality_admin 의 것을 그대로 쓴다
(DQ 재기동과 판정이 갈라지면 안 된다).
"""

from fastapi import APIRouter, HTTPException, status

from data_layer_api import job_options, quality_admin
from data_layer_api.schemas import MapperOut, MapperToggleIn

router = APIRouter(prefix="/mappers", tags=["mappers"])

# ON 일 때 replicas → 307 values mapper.replicas 와 같은 값
# (ignoreDifferences 때문에 values 를 바꿔도 이미 있는 Deployment 엔 안 들어간다 → 여기가 기준)
_ON_REPLICAS = 1
_MODULE_LABEL = "cdm.mapper/module"


def _module_of(obj: dict) -> str | None:
    return ((obj.get("metadata") or {}).get("labels") or {}).get(_MODULE_LABEL)


def _list_mappers() -> list[MapperOut]:
    """매퍼 Deployment + 파드 → 화면 행. 식별은 이름이 아니라 라벨(cdm.mapper/module)로 한다."""
    selector = quality_admin._mapper_label_selector()
    try:
        deployments = quality_admin.list_deployments(selector)
        pods = quality_admin.list_pods(selector)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"k8s 조회 실패(ServiceAccount/RBAC 확인): {exc}"
        ) from exc

    # 모듈 → raw 토픽 (토픽 설정을 못 읽으면 빈 목록 → 토픽 칸만 비고 ON/OFF 는 그대로 된다)
    topic_of = {quality_admin._mapper_module(t): t for t in job_options.topics()}

    rows = []
    for dep in deployments:
        module = _module_of(dep)
        if not module:
            continue
        mine = [p for p in pods if _module_of(p) == module]
        live = [p for p in mine if not (p.get("metadata") or {}).get("deletionTimestamp")]
        replicas = int((dep.get("spec") or {}).get("replicas") or 0)
        rows.append(MapperOut(
            module=module,
            deployment=(dep.get("metadata") or {}).get("name") or "",
            topic=topic_of.get(module),
            enabled=replicas > 0,
            replicas=replicas,
            ready=sum(1 for p in live if quality_admin.pod_ready(p)),
            pods=len(mine),
        ))
    return sorted(rows, key=lambda r: r.module)


@router.get("", response_model=list[MapperOut])
def list_mappers() -> list[MapperOut]:
    """매퍼 목록 → ON/OFF(spec.replicas) + 실제 파드 상태(Ready / 종료 중)."""
    return _list_mappers()


@router.put("/{module}", response_model=MapperOut)
def toggle_mapper(module: str, body: MapperToggleIn) -> MapperOut:
    """매퍼 ON/OFF → scale 만 하고 바로 반환한다 (기동 / 종료 완료는 화면이 다시 읽어서 본다)."""
    row = next((r for r in _list_mappers() if r.module == module), None)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"매퍼 '{module}' 의 Deployment 가 없습니다")

    replicas = _ON_REPLICAS if body.enabled else 0
    try:
        quality_admin.scale_deployment(row.deployment, replicas)
    except Exception as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"k8s scale 실패: {exc}") from exc
    return row.model_copy(update={"enabled": body.enabled, "replicas": replicas})
