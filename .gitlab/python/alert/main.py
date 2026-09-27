# ===============================================
# [main.py → GitLab CI/CD Pipeline Alert 진입점]
#   - 사용법: PYTHONPATH=.gitlab/python python -m alert.main success|failed
#
#  - env (GitLab CI/CD Variables)
#    1) ALERT_CHANNELS            : 전송할 채널 (예시: "teams, discord..")
#    2) ALERT_WEBHOOK_<CHANNEL>   : 채널별 Webhook URL (masked)
# ===============================================
from __future__ import annotations

import logging
import os
import sys

from .channels import CHANNELS
from .dto import PipelineAlert

logger = logging.getLogger("gitlab_cicd")


def main(status: str) -> int:
    channels = [channel.strip() for channel in os.environ.get("ALERT_CHANNELS", "").split(",") if channel.strip()]
    if not channels:
        logger.error("GitLab CI/CD Variables 의 ALERT_CHANNELS 미설정 → 전송할 채널 없음")
        return 1

    alert = PipelineAlert.from_env(status)

    # 한 채널이 실패해도 나머지는 전송 → 실패가 있으면 마지막에 exit 1
    failed = []
    for name in channels:
        try:
            # Webhook Notifier 객체 생성 + 전송
            # 생성한 alert(DTO) 를 Webhook Notifier 파라미터로 전달해 알람 전송
            CHANNELS[name](os.environ[f"ALERT_WEBHOOK_{name.upper()}"]).send(alert)
            logger.info("%s 전송 완료", name)
        except Exception as e:
            logger.error("%s 전송 실패: %r", name, e)
            failed.append(name)

    return 1 if failed else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s - %(message)s")
    sys.exit(main(sys.argv[1]))