"""데이터 퀄리티 규칙 관리 — data-layer-api /api/quality/* 의 백엔드 로직.

관리 화면에서 MinIO 설정 버킷의 schemas/raw/*.schema.json 을 읽고/쓰고, '적용' 시
register_data_quality_schemas 의 검증·등록 로직을 그대로 재사용해 SR 에 올린 뒤
매퍼 Pod 을 Kubernetes API 로 재기동한다 (게이트는 기동 시 1회 로드 → 재기동 = 반영).

전제 (Kubernetes data-layer-api Deployment):
    - CDM_OBJSTORE_* env (규칙 / 토픽 설정의 단일 원본 → 바인드 마운트 없음)
    - 인클러스터 ServiceAccount + Role(pods: get/list/delete) 자동 마운트 (매퍼 재기동)
      + deployments: list / deployments/scale: patch (매퍼 ON/OFF → routers/mappers.py)
    - SCHEMA_REGISTRY_URL env

노드 런타임이 containerd 라 docker socket 자체가 없다 → 컨테이너 재기동은 'Pod 삭제 후
ReplicaSet 재생성'으로 대체한다. 삭제는 SIGTERM + gracePeriodSeconds 이므로 드레인
의미는 docker restart -t 와 동일하다.

적용 순서 = 검증 → 변경분만 등록 → 그 토픽의 매퍼만 재기동. 검증 실패 시 아무것도
등록하지 않는다 (UI 는 ok:false + errors 를 알람으로 표시). 적용 대상은 화면에서 고른
토픽 하나로 좁힐 수 있고(apply_all(topics=[...])), 생략하면 전체가 대상이다.

'변경분' 기준은 오브젝트 ↔ SR 최신 등록본의 내용 비교다. 별도 dirty 플래그를 두지 않으므로
같은 규칙으로 여러 번 적용해도 등록/재기동이 일어나지 않는다(멱등).
"""
from __future__ import annotations

import json
import logging
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from cdm.core import objstore
from data_layer_api.register_data_quality_schemas import (
    _sr_request,
    raw_schema_key,
    raw_schema_keys,
    validate_entries,
    validate_schema,
)

log = logging.getLogger("cdm.quality_admin")

# 인클러스터 자격증명 — kubelet 이 모든 Pod 에 자동 투영하는 ServiceAccount 볼륨.
# 토큰은 주기적으로 회전(projected token)하므로 캐시하지 않고 호출마다 다시 읽는다.
_SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
_SA_TOKEN = f"{_SA_DIR}/token"
_SA_CA = f"{_SA_DIR}/ca.crt"
_SA_NAMESPACE = f"{_SA_DIR}/namespace"


def _sr_url() -> str:
    return (os.environ.get("SCHEMA_REGISTRY_URL") or "").strip().rstrip("/")


# =====================================
# SR 최신 등록본 — (version, schema, sr_ok). 미등록이면 (None, None, True).
#   sr_ok=False 는 'SR 미도달' 뿐 → 변경 여부를 판정할 수 없다는 뜻(미등록과 구분해야 한다).
# =====================================
def _registered_schema(sr: str, subject: str) -> tuple[int | None, dict | None, bool]:
    if not sr:
        return None, None, False
    try:
        with urllib.request.urlopen(
            f"{sr}/subjects/{urllib.parse.quote(subject)}/versions/latest", timeout=5
        ) as resp:
            payload = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return None, None, exc.code == 404  # 404 = 아직 등록 안 된 subject (SR 자체는 정상)
    except Exception:
        return None, None, False
    raw = payload.get("schema")
    try:
        # SR 은 스키마를 문자열로 보관한다 → dict 로 되돌려야 파일과 내용 비교가 된다
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        parsed = None
    return payload.get("version"), parsed, True


# =====================================
# 목록 — 등록된 규칙 + SR 등록 상태(latest version) + 적용 대기 여부
# =====================================
def list_schemas() -> dict:
    sr = _sr_url()
    sr_reachable = bool(sr)
    items = []
    for topic, key in sorted(raw_schema_keys().items()):
        subject = f"{topic}-value"
        schema, parse_error = None, None
        try:
            schema = objstore.get_json(key)
        except Exception as exc:  # 규칙이 깨져 있어도 목록은 내려준다 (UI 에서 고치게)
            parse_error = str(exc)

        version, registered, sr_ok = _registered_schema(sr, subject)
        if not sr_ok:
            sr_reachable = False

        items.append({
            "topic": topic,
            "subject": subject,
            "schema": schema,
            "parse_error": parse_error,
            "registered_version": version,
            # 규칙이 SR 등록본과 다름 = 적용 대기. 적용 시 이 토픽의 매퍼만 재기동된다.
            # SR 미도달/규칙 파싱 실패로 판정 불가면 null (UI 는 표시하지 않는다).
            "changed": None if (not sr_ok or schema is None) else registered != schema,
        })
    return {"reachable": True, "sr_reachable": sr_reachable, "items": items}


# =====================================
# 저장 — 등록 스크립트와 동일 규칙으로 검증 후 오브젝트 교체 (실패 시 원본 불변)
# =====================================
def save_schema(topic: str, schema: dict) -> dict:
    if not isinstance(schema, dict):
        return {"ok": False, "errors": ["본문이 JSON 객체가 아님"]}
    errors = validate_schema(topic, schema, objstore.topic_raw_id_columns())
    if errors:
        return {"ok": False, "errors": errors}

    if topic not in raw_schema_keys():  # 이미 있는 토픽만 (신규는 버킷에 오브젝트 추가로)
        return {"ok": False, "errors": [f"규칙 없음: {topic}"]}
    key = raw_schema_key(topic)
    objstore.put_json(key, schema)
    log.info("DQ 규칙 저장 %s", key)
    return {"ok": True, "topic": topic}


# =====================================
# 적용 — 검증 → 변경분만 SR 등록 → 그 토픽의 매퍼만 재기동.
#   topics=None : 전체 규칙이 대상 (검증도 전수 — 하나라도 실패하면 아무것도 등록 안 함)
#   topics=[..] : 지정한 토픽만 대상 (그 토픽의 검증만 통과하면 된다)
#   검증 실패 = 등록/재기동 없음. 변경 없음 = 등록/재기동 없음(멱등).
# =====================================
def apply_all(topics: list[str] | None = None) -> dict:
    entries, errors = validate_entries(set(topics) if topics is not None else None)
    if errors:
        return {"ok": False, "stage": "validate", "errors": errors}

    sr = _sr_url()
    if not sr:
        return {"ok": False, "stage": "register", "errors": ["SCHEMA_REGISTRY_URL 미설정"]}

    registered: list[dict] = []
    unchanged: list[str] = []
    changed: list[str] = []
    for topic, schema in entries:
        subject = f"{topic}-value"
        _, current, sr_ok = _registered_schema(sr, subject)
        if sr_ok and current == schema:
            unchanged.append(topic)  # 등록본과 동일 → 등록도 재기동도 하지 않는다
            continue
        try:
            _sr_request(f"{sr}/config/{urllib.parse.quote(subject)}", "PUT", {"compatibility": "NONE"})
            res = _sr_request(
                f"{sr}/subjects/{urllib.parse.quote(subject)}/versions", "POST",
                {"schemaType": "JSON", "schema": json.dumps(schema, ensure_ascii=False)},
            )
            registered.append({"subject": subject, "topic": topic, "schema_id": res.get("id")})
            changed.append(topic)
        except Exception as exc:  # 등록 도중 실패 — 이미 등록된 subject 목록과 함께 보고
            return {"ok": False, "stage": "register",
                    "errors": [f"{subject}: {exc}"], "registered": registered}

    restarted, skipped, restart_errors = _restart_mappers(changed)
    return {
        "ok": not restart_errors,
        "stage": "done" if not restart_errors else "restart",
        "registered": registered,
        "unchanged": unchanged,
        "restarted": restarted,
        # 규칙은 SR 에 올라갔지만 매퍼가 안 떠 있어 재기동하지 못한 토픽 (다음 기동 때 반영된다)
        "skipped": skipped,
        "errors": restart_errors,
    }


# =====================================
# Kubernetes API — 표준 라이브러리만.
#   kubernetes 클라이언트 패키지를 넣지 않는 이유: 여기서 쓰는 건 pods list/delete 와
#   deployments list/scale 뿐이라 의존성(그리고 그 전이 의존성의 CVE 추적 비용)이 이득보다 크다. 인증도
#   인클러스터 토큰 + CA 파일 두 개가 전부라 urllib 로 충분하다 —
#   docker socket 시절에도 같은 이유로 표준 라이브러리만 썼다.
# =====================================
def _k8s_namespace() -> str:
    """대상 네임스페이스 — env 우선, 없으면 자기 자신이 뜬 네임스페이스.

    매퍼는 API 와 같은 네임스페이스(data-layer)에 있으므로 SA 파일이 사실상 정답이지만,
    env 를 우선해 두면 다른 네임스페이스를 관리하는 배치도 코드 수정 없이 가능하다.
    """
    ns = (os.environ.get("DATA_LAYER_NAMESPACE") or "").strip()
    if ns:
        return ns
    try:
        with open(_SA_NAMESPACE, encoding="utf-8") as fp:
            return fp.read().strip()
    except OSError:
        return "default"


def _k8s_request(method: str, path: str, timeout: float = 10.0, body: dict | None = None):
    """API 서버 호출 → 파싱된 JSON. 2xx 가 아니면 RuntimeError.

    body 는 PATCH 용이다 → merge-patch 로 보내서 적은 필드만 바뀐다 (scale 의 spec.replicas).

    KUBERNETES_SERVICE_HOST/PORT 는 kubelet 이 모든 Pod 에 넣어주는 값이고, 서버 인증서는
    SA 의 ca.crt 로만 검증한다(클러스터 CA 는 공인 CA 가 아니라 기본 신뢰 저장소로는 못 푼다).
    """
    host = (os.environ.get("KUBERNETES_SERVICE_HOST") or "").strip()
    port = (os.environ.get("KUBERNETES_SERVICE_PORT") or "443").strip()
    if not host:
        raise RuntimeError("KUBERNETES_SERVICE_HOST 없음 — 클러스터 밖에서 실행 중")
    if ":" in host:  # IPv6 는 대괄호로 감싸야 URL 이 된다
        host = f"[{host}]"
    try:
        with open(_SA_TOKEN, encoding="utf-8") as fp:
            token = fp.read().strip()
    except OSError as exc:
        raise RuntimeError(f"ServiceAccount 토큰 없음({_SA_TOKEN}): {exc}") from exc

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/merge-patch+json"
        data = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(
        f"https://{host}:{port}{path}",
        data=data,
        method=method,
        headers=headers,
    )
    ctx = ssl.create_default_context(cafile=_SA_CA)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        # 403 은 대부분 Role/RoleBinding 누락 → 본문 앞부분을 그대로 보여주는 게 가장 빠른 진단
        raise RuntimeError(f"k8s api {exc.code}: {exc.read()[:200]!r}") from exc
    return json.loads(body) if body else None


def list_pods(label_selector: str, timeout: float = 10.0) -> list[dict]:
    """라벨 셀렉터로 Pod 목록 조회 (매퍼 재기동·수집기 상태 조회 공용 진입점).

    Pod 이름은 ReplicaSet 해시 접미사가 붙어 예측 불가하므로, 이 모듈은 어디서도
    이름 규칙에 의존하지 않는다 — 식별은 항상 라벨로 한다.
    """
    ns = _k8s_namespace()
    query = urllib.parse.urlencode({"labelSelector": label_selector})
    payload = _k8s_request(
        "GET", f"/api/v1/namespaces/{urllib.parse.quote(ns)}/pods?{query}", timeout=timeout
    )
    return (payload or {}).get("items") or []


def list_deployments(label_selector: str, timeout: float = 10.0) -> list[dict]:
    """라벨 셀렉터로 Deployment 목록 조회 (매퍼 ON/OFF → spec.replicas 가 곧 ON/OFF 상태)."""
    ns = _k8s_namespace()
    query = urllib.parse.urlencode({"labelSelector": label_selector})
    payload = _k8s_request(
        "GET", f"/apis/apps/v1/namespaces/{urllib.parse.quote(ns)}/deployments?{query}",
        timeout=timeout,
    )
    return (payload or {}).get("items") or []


def scale_deployment(name: str, replicas: int, timeout: float = 10.0) -> None:
    """Deployment 의 replicas 만 바꾼다 (scale 서브리소스 → 다른 spec 은 안 건드림).

    줄이면 ReplicaSet 이 파드를 지운다 → SIGTERM → 매퍼가 지금 배치를 flush + commit 하고 종료.
    호출은 바로 반환한다 → 파드 종료 / 기동은 기다리지 않는다 (화면이 다시 읽어서 보여준다).
    """
    ns = urllib.parse.quote(_k8s_namespace())
    _k8s_request(
        "PATCH",
        f"/apis/apps/v1/namespaces/{ns}/deployments/{urllib.parse.quote(name)}/scale",
        timeout=timeout,
        body={"spec": {"replicas": replicas}},
    )


def pod_ready(pod: dict) -> bool:
    """Ready 컨디션이 True 인가 = 트래픽/컨슘을 실제로 받을 수 있는 상태.

    phase=Running 만으로는 부족하다 — 컨테이너가 CrashLoopBackOff 재시도 중에도
    Running 으로 보이는 구간이 있다.
    """
    for cond in (pod.get("status") or {}).get("conditions") or []:
        if cond.get("type") == "Ready":
            return cond.get("status") == "True"
    return False


def _restart_drain_timeout() -> float:
    """SIGTERM 후 매퍼가 현재 배치를 드레인(flush+commit)하고 스스로 종료하기를 기다리는
    시간(초) = Pod 삭제의 gracePeriodSeconds. 이 시간을 넘기면 kubelet 이 SIGKILL 한다.
    기본 3분(180초) — 그 위 적용 타임아웃(프론트/backend/ingress 5분) 안에 재기동 완료
    응답이 오도록 남긴 여유. .env 의 DATA_QUALITY_RESTART_DRAIN_TIMEOUT 로 조정.

    ⚠ 매퍼 Pod 의 terminationGracePeriodSeconds(200) 보다 크면 안 된다 — 파드 spec 값이
      상한이라, 더 큰 값을 보내도 그쪽에서 잘려 드레인이 중간에 끊긴다.
    """
    raw = (os.environ.get("DATA_QUALITY_RESTART_DRAIN_TIMEOUT") or "180").strip()
    try:
        return float(raw)
    except ValueError:
        return 180.0


def _mapper_label_selector() -> str:
    """매퍼 Pod 을 고르는 라벨 셀렉터.

    DATA_QUALITY_MAPPER_PREFIX 는 docker 시절 '컨테이너 이름 접두사'였지만 K8s 에서는
    `app` 라벨 값이다(기본 cdm-mapper). 이름이 남은 이유는 .env/ConfigMap 키를 그대로
    쓰기 위해서다 — 값의 의미만 바뀌었다.
    """
    return f"app={os.environ.get('DATA_QUALITY_MAPPER_PREFIX') or 'cdm-mapper'}"


def _mapper_module(topic: str) -> str | None:
    """raw.<area>.<domain>.<entity> → 매퍼 모듈명 '<domain>_<entity>'.

    예) raw.qm.qm-chemical.control-loop-defs → qm_chemical_control_loop_defs
        (= Pod 라벨 cdm.mapper/module 의 값이자 python -m cdm.data_layer_mappers.<모듈> 의 꼬리)
    Pod '이름'(해시 접미사)이 아니라 라벨로 맞추므로 리네임/재배포에도 깨지지 않는다.
    """
    parts = topic.split(".")
    if len(parts) < 4:
        return None
    return f"{parts[2].replace('-', '_')}_{parts[3].replace('-', '_')}"


def _wait_ready(selector: str, modules: dict[str, str], deadline: float) -> list[str]:
    """삭제한 매퍼가 '다른 UID 의 Ready Pod' 으로 돌아올 때까지 대기 → 미완료 사유 목록.

    docker restart 는 동기(재기동 완료 후 응답)였고 UI/타임아웃 설계가 거기 맞춰져 있다.
    Pod 삭제는 비동기라 그대로 두면 '적용 완료' 응답이 실제 반영보다 앞선다 → 여기서
    폴링으로 동기화한다. watch 대신 폴링인 이유는 스트리밍 파싱 코드를 들이지 않기 위함.
    """
    pending = dict(modules)  # {module: 삭제한 Pod 의 UID}
    errors: list[str] = []
    while pending:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            errors.extend(f"{m}: 재기동 대기 시간 초과" for m in sorted(pending))
            break
        time.sleep(min(3.0, remaining))
        try:
            pods = list_pods(selector)
        except Exception as exc:  # 일시적 API 오류로 대기를 포기하지 않는다
            log.warning("매퍼 Ready 폴링 실패(재시도): %s", exc)
            continue
        for pod in pods:
            meta = pod.get("metadata") or {}
            module = (meta.get("labels") or {}).get("cdm.mapper/module")
            if module not in pending:
                continue
            # 옛 UID(=삭제 대상)와 종료 중인 Pod 은 무시해야 '새로 떴다'를 오판하지 않는다
            if meta.get("uid") == pending[module] or meta.get("deletionTimestamp"):
                continue
            if pod_ready(pod):
                pending.pop(module, None)
    return errors


def _restart_mappers(topics: list[str]) -> tuple[list[str], list[str], list[str]]:
    """변경된 토픽의 매퍼만 재기동 → (재기동, 건너뜀, 오류).

    Pod 을 삭제하면 ReplicaSet 이 곧바로 새 Pod 을 만든다 = docker restart 와 같은 효과.
    매퍼가 안 떠 있는 토픽은 오류가 아니라 '건너뜀' — 규칙은 이미 SR 에 올라갔고
    게이트는 기동 시 1회 로드하므로 그 매퍼가 다음에 뜰 때 자동으로 반영된다.
    """
    if not topics:
        return [], [], []

    selector = _mapper_label_selector()
    try:
        pods = list_pods(selector)
    except Exception as exc:
        return [], [], [f"k8s Pod 조회 실패(ServiceAccount/RBAC 확인): {exc}"]

    # 라벨로 색인 — Command 파싱은 하지 않는다(컨테이너 spec 이 바뀌면 조용히 깨진다).
    # 종료 중인 Pod 은 지워봐야 의미가 없으니 후보에서 뺀다.
    by_module: dict[str, dict] = {}
    for pod in pods:
        meta = pod.get("metadata") or {}
        module = (meta.get("labels") or {}).get("cdm.mapper/module")
        if module and not meta.get("deletionTimestamp"):
            by_module[module] = meta

    restarted, skipped, errors = [], [], []
    deleted: dict[str, str] = {}
    drain = _restart_drain_timeout()
    ns = urllib.parse.quote(_k8s_namespace())
    for topic in topics:
        module = _mapper_module(topic)
        meta = by_module.get(module) if module else None
        if not meta:
            skipped.append(f"{topic}: 매퍼 Pod 없음 (selector={selector}, module={module})")
            continue
        name = meta.get("name") or "?"
        try:
            # gracePeriodSeconds=<drain>: SIGTERM 후 <drain>초 동안 배치 드레인을 기다리고,
            # 그래도 안 끝나면 kubelet 이 SIGKILL. 삭제 호출 자체는 즉시 반환하므로
            # timeout 은 짧게 두고, 실제 재기동 완료는 아래 _wait_ready 가 기다린다.
            _k8s_request(
                "DELETE",
                f"/api/v1/namespaces/{ns}/pods/{urllib.parse.quote(name)}"
                f"?gracePeriodSeconds={max(0, int(drain))}",
                timeout=15.0,
            )
            restarted.append(name)
            deleted[module] = meta.get("uid") or ""
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    if deleted:
        # 전체 대기 상한 = 드레인 + 60s (SIGKILL·이미지 pull·스케줄링 여유).
        errors.extend(_wait_ready(selector, deleted, time.monotonic() + drain + 60.0))
    return restarted, skipped, errors
