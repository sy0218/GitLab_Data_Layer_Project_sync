# ===============================================
# [main.py → GitLab CI/CD Pipeline Alert 진입점]
#   - 사용법: PYTHONPATH=.gitlab/python python -m alert.main success|failed
#
#  - env (.gitlab-ci.yml variables)
#    → Webhook URL/DEVELOP_SSH_TARGET 만 GitLab CI/CD Variables)
#    1) ALERT_CHANNELS            = 전송할 채널 (예시: "teams, discord..")
#    2) ALERT_WEBHOOK_<CHANNEL>   = 채널별 Webhook URL (masked)
#    3) ALERT_LLM                 = 실패 원인 분석 LLM (예시: "ollama" | "claude")
#    4) OLLAMA_MODEL              = Ollama 모델 (예시: "gpt-oss:20b", ollama 전용)
#    5) DEVELOP_SSH_TARGET        = LLM 이 떠 있는 서버 (예시: "root@10.0.0.10", claude 설치 계정)
#    6) ANALYZER_TIMEOUT          = 분석 타임아웃 초 (예시: "1800")
#    7) ALERT_PROJECT_DIR         = LLM 이 절대 건드리면 안 되는 서버 코드 경로 (예시: "/data_layer_project")
#    8) CLAUDE_MODEL              = Claude 모델 (예시: "claude-opus-5-5" | "claude-opus-5-5[1m]", claude 전용, 필수)
#    9) CLAUDE_EFFORT             = Claude effort (예시: "low" | "medium" | "high" | "xhigh" | "max", claude 전용, 미설정 시 CLI 기본값)
# ===============================================
from __future__ import annotations

import os
import sys

# ===============================================
# DTO 관련
# ===============================================
# -----------------------------------------------
# dataclass 객체를 복사하면서 특정 값만 바꿔주는 메서드
# -----------------------------------------------
from dataclasses import replace 

# -----------------------------------------------
# DTO 클래스를 가져옵니다.
# -----------------------------------------------
from .dto import PipelineAlert

# ===============================================
# [레지스트리 등록된 객체 가져오기]
#   - CHANNELS = 알람 채널 레지스트리 ( 추상 클래스 모음 )
#   - LLMS     = AI 도구 레지스트리 ( 추상 클래스 모음 )
# ===============================================
from .channels import CHANNELS
from .llms import LLMS

import logging
logger = logging.getLogger("gitlab_cicd")


# ===============================================
# [AI 에러 원인 분석이 실패해도]
#   - 알림은 반드시 전송 → 에러 시 안내 문구로 대체 (원인 분석 실패..)
# ===============================================
def _analyze(alert: PipelineAlert) -> str:
    try:
        return LLMS[os.environ["ALERT_LLM"]]().analyze(alert)
    except Exception as e:
        logger.error("AI 원인 분석 실패: %r", e)
        return f"[주의] AI 원인 분석 실패 ({type(e).__name__}) → Pipeline 로그 확인 필요"


# ===============================================
# [메인 함수]
#   - AI 에러 원인 분석 + 알림 채널 전송
# ===============================================
def main(status: str) -> int:
    channels = [channel.strip() for channel in os.environ.get("ALERT_CHANNELS", "").split(",") if channel.strip()]
    if not channels:
        logger.error("GitLab CI/CD Variables 의 ALERT_CHANNELS 미설정 → 전송할 채널 없음")
        return 1

    alert = PipelineAlert.from_env(status)

    # -----------------------------------------------
    # [CI/CD Pipeline 실패 시]
    #   - AI 원인 분석 결과를 → reason 에 담는다
    # -----------------------------------------------
    if not alert.is_success:
        alert = replace(alert, reason=_analyze(alert))

    # -----------------------------------------------
    # 한 채널이 실패해도 나머지는 전송
    # → 실패가 있으면 마지막에 exit 1
    # -----------------------------------------------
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