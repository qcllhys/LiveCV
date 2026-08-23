"""清晰可读的多专家协作。

这里的“Agent”是固定职责函数，不引入复杂编排框架。并发池只负责限制同时运行
的任务数，便于初学者理解和调试。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from .career_tools import ability_radar, analyze_resume, match_jd
from .config import settings


class SpecialistTeam:
    def __init__(self, concurrency: int | None = None) -> None:
        self.semaphore = asyncio.Semaphore(concurrency or settings.agent_concurrency)

    async def _run(self, name: str, function: Callable[[], Any]) -> tuple[str, Any]:
        async with self.semaphore:
            # 当前专家都是毫秒级规则任务，无需维护额外线程池。先交还一次事件循环，
            # 多个专家即可通过 gather 统一调度；未来接远程模型时在这里直接 await。
            await asyncio.sleep(0)
            return name, function()

    async def candidate_overview(self, candidate: dict[str, Any]) -> dict[str, Any]:
        tasks = [
            self._run("resume_specialist", lambda: analyze_resume(candidate["resume_text"])),
            self._run("radar_specialist", lambda: ability_radar(candidate["id"])),
        ]
        if candidate.get("jd_text"):
            tasks.append(
                self._run(
                    "jd_specialist",
                    lambda: match_jd(candidate["resume_text"], candidate["jd_text"]),
                )
            )
        results = await asyncio.gather(*tasks)
        return {
            "candidate_id": candidate["id"],
            "agents": {name: value for name, value in results},
            "execution": {
                "mode": "parallel",
                "concurrency_limit": settings.agent_concurrency,
                "agent_count": len(results),
            },
        }


specialist_team = SpecialistTeam()
