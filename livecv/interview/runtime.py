"""面试模式运行时配置。"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

InterviewMode = Literal["assistant", "human_interviewer"]


@dataclass(frozen=True)
class InterviewRuntimeConfig:
    """描述下一次实时通话采用的面试角色和远端会话。"""

    mode: InterviewMode = "assistant"
    base_url: str = "http://interview-engine:3001"
    api_key: str = ""
    candidate_id: str = ""
    candidate_session_id: str = ""
    candidate_name: str = ""
    target_role: str = ""
    rag_grounding: bool = True
    model: str = ""

    @property
    def candidate_mode_ready(self) -> bool:
        """当前配置是否足以启动候选人扮演模式。"""

        return bool(
            self.mode == "human_interviewer"
            and self.base_url.strip()
            and self.candidate_session_id.strip()
        )


class InterviewRuntimeStore:
    """在用户数据目录中原子读写面试运行时配置。"""

    def __init__(self, user_data_dir: Path) -> None:
        self.directory = user_data_dir / "interview"
        self.path = self.directory / "runtime.json"

    def read(self) -> InterviewRuntimeConfig:
        """读取配置；文件损坏时安全降级到普通助手模式。"""

        if not self.path.exists():
            return self._defaults()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self._defaults()
        if not isinstance(payload, dict):
            return self._defaults()
        allowed = InterviewRuntimeConfig.__dataclass_fields__
        values = {key: value for key, value in payload.items() if key in allowed}
        try:
            config = InterviewRuntimeConfig(**values)
        except TypeError:
            return self._defaults()
        if config.mode not in {"assistant", "human_interviewer"}:
            return self._defaults()
        return config

    def write(self, config: InterviewRuntimeConfig) -> None:
        """原子保存配置，避免通话启动时读到半份 JSON。"""

        self.directory.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps(asdict(config), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp_path.replace(self.path)

    @staticmethod
    def _defaults() -> InterviewRuntimeConfig:
        """从环境变量构造首次启动配置。"""

        return InterviewRuntimeConfig(
            base_url=os.getenv("LIVECV_INTERVIEW_BASE_URL", "http://127.0.0.1:3001"),
            api_key=os.getenv("LIVECV_INTERVIEW_API_KEY", ""),
        )
