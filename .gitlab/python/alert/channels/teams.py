# ===============================================
# [Teams]
#   - Workflows(Power Automate) Webhook + Adaptive Card.
# ===============================================
from __future__ import annotations

from ..dto import PipelineAlert
from ..notifier import Notifier


class TeamsNotifier(Notifier):

    def build_payload(self, alert: PipelineAlert) -> dict:
        body = [
            {
                "type": "TextBlock",
                "text": alert.title,
                "weight": "Bolder",
                "size": "Medium",
                "color": "Good" if alert.is_success else "Attention",
            },
            {"type": "FactSet", "facts": [{"title": k, "value": v} for k, v in alert.facts.items()]},
        ]
        if alert.reason:
            body.append({"type": "TextBlock", "text": alert.reason, "wrap": True})

        return {
            "type": "message",
            "attachments": [{
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": body,
                    "actions": [{"type": "Action.OpenUrl", "title": "Pipeline 보기", "url": alert.pipeline_url}],
                },
            }],
        }
