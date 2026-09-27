# ========================================================
# [Slack → Incoming Webhook]
#   - 색 막대는 blocks 가 지원하지 않아 attachments 사용.
# ========================================================

from __future__ import annotations

from ..dto import PipelineAlert
from ..notifier import Notifier


class SlackNotifier(Notifier):

    def build_payload(self, alert: PipelineAlert) -> dict:
        attachment = {
            "color": "#2EB67D" if alert.is_success else "#E01E5A",
            "title": alert.title,
            "title_link": alert.pipeline_url,
            "fields": [{"title": k, "value": v, "short": True} for k, v in alert.facts.items()],
        }
        if alert.reason:
            attachment["text"] = alert.reason

        return {"attachments": [attachment]}
