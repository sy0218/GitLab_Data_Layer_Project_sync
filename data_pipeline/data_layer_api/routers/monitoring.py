"""데이터 모니터링 — Grafana 대시보드 목록 (읽기 전용).

화면은 대시보드를 iframe 으로 Grafana 에서 직접 띄운다. 여기서 대신 읽어주는 건
'목록' 하나뿐이다 — 브라우저가 Grafana(:3000)를 직접 부르면 다른 출처라 CORS 에 막힌다.
그래서 이 라우터는 프록시가 아니라 목록 조회 한 건이고, 대시보드 본문은 지나가지 않는다.

⚠ GRAFANA_URL 은 '브라우저가 접속할 주소'다(NodePort 호스트명). 목록 조회는 이 파드가 같은
  주소로 나가므로 서버용/브라우저용 주소를 따로 두지 않는데, CoreDNS 는 그 이름을 못 푼다
  → 304-api 스테이지가 파드에 hostAliases(노드 IP 3줄)를 넣어 이름을 풀어 준다.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, HTTPException, status

from data_layer_api.settings import settings

router = APIRouter(prefix="/monitoring", tags=["monitoring"])

_TIMEOUT = 5.0


@router.get("/dashboards")
def list_dashboards() -> dict[str, Any]:
    """Grafana 대시보드 목록 + 화면이 iframe src 를 조립할 Grafana 주소."""
    base = (settings.grafana_url or "").strip().rstrip("/")
    if not base:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "GRAFANA_URL 이 설정되지 않았습니다 (.env 확인)",
        )

    try:
        with urllib.request.urlopen(base + "/api/search?type=dash-db", timeout=_TIMEOUT) as res:
            found = json.load(res)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        # Grafana 장애는 이 API 의 버그가 아니다 → 503 으로 내려 화면이 안내 문구를 띄우게 한다
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, f"Grafana 에 접속할 수 없습니다: {exc}"
        ) from exc

    items = [
        {"uid": d.get("uid"), "title": d.get("title"), "url": d.get("url")}
        for d in found
        if d.get("uid") and d.get("url")
    ]
    items.sort(key=lambda d: d["title"] or "")
    return {"grafana_url": base, "items": items}
