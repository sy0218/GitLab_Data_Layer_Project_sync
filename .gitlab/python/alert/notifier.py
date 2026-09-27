# ===================================
# [notifier.py → 알림 채널 베이스 (DAO)]
#   - 채널마다 다른 것은 build_payload()(메시지 포맷) 하나뿐이고,
#   - 전송(send)은 모든 채널이 "Webhook URL 로 JSON POST" 라 여기서 공통 처리한다.
# 
# [주의] 추후, 전송 방식이 다른 채널이 생기면 그 채널에서 send() 만 override.
# ===================================

from __future__ import annotations

import json
import urllib.request
from abc import ABC, abstractmethod

from .dto import PipelineAlert


class Notifier(ABC):

    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    # DTO → 채널 전용 payload
    @abstractmethod
    def build_payload(self, alert: PipelineAlert) -> dict: ...

    def send(self, alert: PipelineAlert) -> None:
        req = urllib.request.Request(
            self.webhook_url,
            data=json.dumps(self.build_payload(alert)).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "gitlab-cicd-alert"},
            method="POST"
        )
        # 2xx 외 응답은 HTTPError 로 raise
        with urllib.request.urlopen(req, timeout=60):
            pass
