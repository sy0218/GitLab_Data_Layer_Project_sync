"""라우터 공용 헬퍼 — jobs / realtime / cdc 세 라우터가 공유한다."""

from typing import Any

from fastapi import HTTPException, status

from data_layer_api.service import PasswordPolicyError, to_stored_config


def stored_config(
    config: dict[str, Any], existing: dict[str, Any] | None = None, key: str = "password"
) -> dict[str, Any]:
    """to_stored_config 의 라우터용 래퍼 — 정책 위반(PasswordPolicyError)을 422 로 변환."""
    try:
        return to_stored_config(config, existing, key)
    except PasswordPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
