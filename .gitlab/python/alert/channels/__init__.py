# ================================================
# [channels.__init__.py]
#   - 채널 레지스트리
# 
# - 채널별 Notifier를 등록
# - 외부에서는 CHANNELS만 사용
#   → 새 채널 추가 시 Notifier 구현 + CHANNELS 등록 + CI Webhook 변수 추가
# ================================================

from .discord import DiscordNotifier
from .slack import SlackNotifier
from .teams import TeamsNotifier

CHANNELS = {
    "teams": TeamsNotifier,
    "slack": SlackNotifier,
    "discord": DiscordNotifier,
}
