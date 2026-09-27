# =================================================
# [dto.py → GitLab CI/CD Pipeline Alert DTO]
#   - 파이프라인 알림 DTO 
#   - 핵심 = 채널(Teams/Slack/Discord)과 무관한 공통 메시지 모델.
#
# from_env() = GitLab CI/CD Variables 읽는 곳
# =================================================
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class PipelineAlert:
    status: str                 # success | failed
    project: str
    branch: str
    pipeline_id: str
    pipeline_url: str
    commit_sha: str
    commit_title: str
    commit_url: str
    commit_message: str
    author: str
    reason: str | None = None   # failed 전용 (AI 원인 분석 결과)

    @classmethod
    def from_env(cls, status: str, reason: str | None = None) -> PipelineAlert:
        env = os.environ.get
        return cls(
            status=status,
            project=env("CI_PROJECT_NAME", ""),
            branch=env("CI_COMMIT_REF_NAME", ""),
            pipeline_id=env("CI_PIPELINE_ID", ""),
            pipeline_url=env("CI_PIPELINE_URL", ""),
            commit_sha=env("CI_COMMIT_SHORT_SHA", ""),
            commit_title=env("CI_COMMIT_TITLE", ""),
            commit_url=f'{env("CI_PROJECT_URL", "")}/-/commit/{env("CI_COMMIT_SHA", "")}',
            commit_message=env("CI_COMMIT_MESSAGE", ""),
            author=env("GITLAB_USER_NAME", ""),
            reason=reason
        )

    # 표시용 (모든 채널 공통)
    @property
    def is_success(self) -> bool:
        return self.status == "success"

    @property
    def title(self) -> str:
        mark, result = ("🙂", "성공") if self.is_success else ("😭", "실패")
        return f"{mark} [{self.project}] Pipeline #{self.pipeline_id} {result}"

    @property
    def facts(self) -> dict[str, str]:
        return {
            "Branch": self.branch,
            "Commit": f"{self.commit_sha} {self.commit_title}",
            "Author": self.author,
        }
