# =================================
# 내부망 전용 정적 X-API-Key 인증.
# =================================

import secrets
from fastapi import Header, HTTPException, status
from data_layer_api.settings import settings


def require_api_key(x_api_key: str = Header(default="")) -> None:
    # 상수 시간 비교로 API Key 검증
    if not secrets.compare_digest(
        x_api_key.encode(),
        settings.data_layer_api_key.encode()):

        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "X-API-Key 헤더가 없거나 올바르지 않습니다"
        )
