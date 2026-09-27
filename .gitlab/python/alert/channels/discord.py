# ======================================================
# [Discord → Webhook + Embed]
#   - Discord 는 빈 문자열 필드를 거부하므로 reason 은 있을 때만 넣는다.
# ======================================================

from __future__ import annotations

from ..dto import PipelineAlert
from ..notifier import Notifier


class DiscordNotifier(Notifier):

    def build_payload(self, alert: PipelineAlert) -> dict:
        embed = {
            "title": alert.title,
            "url": alert.pipeline_url,
            "color": 0x2EB67D if alert.is_success else 0xE01E5A,
            "fields": [
                {"name": "Branch", "value": f"`{alert.branch}`", "inline": True},
                {"name": "Commit", "value": f"[`{alert.commit_sha}`]({alert.commit_url})", "inline": True},
                {"name": "Author", "value": alert.author, "inline": True},
                {"name": "Message", "value": f"```\n{alert.commit_message[:1000] or '-'}\n```", "inline": False}
            ]
        }
        if alert.reason:
            embed["description"] = alert.reason

        return {"embeds": [embed]}
