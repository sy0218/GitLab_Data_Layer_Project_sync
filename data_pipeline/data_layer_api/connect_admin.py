"""Kafka Connect REST 호출 — 커넥터 등록/해제.

CDC 등록 화면의 저장·삭제가 곧 Connect 등록·해제여야 해서, 화면 조작 한 번이
여기서 REST 한 번으로 이어진다 (TCP 소켓처럼 워커가 DB 를 재조회해 따라오는 경로가 아니다).

⚠ 워커가 여러 대여도 주소는 하나만 있으면 된다 — 리더가 아닌 워커가 받으면
  스스로 리더에게 넘긴다. 그래서 여기서 리더를 찾는 로직이 없다.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from data_layer_api.settings import settings


class ConnectError(RuntimeError):
    """Connect 가 거부했거나 도달 불가 — 라우터가 HTTP 오류로 변환한다."""


def _call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    base = (settings.kafka_connect_url or "").strip().rstrip("/")
    if not base:
        raise ConnectError("KAFKA_CONNECT_URL 이 설정되지 않았습니다 (.env 확인)")

    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=settings.kafka_connect_timeout) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        # 지우려는 커넥터가 이미 없으면 목표 상태는 이미 달성된 것이다
        if method == "DELETE" and exc.code == 404:
            return
        raise ConnectError(_reason(exc)) from exc
    except Exception as exc:
        raise ConnectError(f"Kafka Connect 에 연결할 수 없습니다 ({base}): {exc}") from exc


def _reason(exc: urllib.error.HTTPError) -> str:
    """Connect 의 검증 오류 본문에는 사람이 읽을 message 가 들어 있다 — 그대로 화면에 올린다.

    ⚠ 잘라내는 이유: 알 수 없는 connector.class 를 보내면 Connect 가 설치된 플러그인
      전체를 메시지에 나열한다(4천 자 이상). 그대로 두면 폼의 오류 영역을 뒤덮는다.
    """
    try:
        message = json.loads(exc.read()).get("message")
    except Exception:
        message = None
    if not message:
        return f"Kafka Connect 오류 (HTTP {exc.code})"
    return message if len(message) <= _MAX_REASON else message[:_MAX_REASON] + " …(생략)"


_MAX_REASON = 400


def list_connectors() -> list[str]:
    """지금 Connect 에 떠 있는 커넥터 이름 — 화면의 '수집 중' 판정 기준이다.

    화면을 거치지 않고 curl 로 등록한 커넥터도 여기 나온다. 목록을 DB 만으로 그리면
    그런 커넥터가 화면에서 통째로 사라지므로, 이쪽을 원본으로 삼는다.
    """
    return _call("GET", "/connectors") or []


def get_config(name: str) -> dict[str, Any]:
    """등록된 커넥터의 설정 — 화면 밖에서 만든 커넥터를 목록으로 흡수할 때 쓴다."""
    return _call("GET", f"/connectors/{urllib.parse.quote(name)}/config") or {}


def register(name: str, config: dict[str, Any]) -> None:
    """생성 또는 갱신. POST /connectors 는 중복이면 409 라 PUT 으로 통일한다."""
    _call("PUT", f"/connectors/{urllib.parse.quote(name)}/config", config)


def unregister(name: str) -> None:
    """해제. 이미 없으면 성공으로 본다(위 404 처리)."""
    _call("DELETE", f"/connectors/{urllib.parse.quote(name)}")
