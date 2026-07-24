"""LiveCV 统一启动入口。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import aiohttp
from livekit.agents import AgentServer, JobContext, cli, room_io

from livecv.agent.assistant import VoiceAssistant
from livecv.agent.metrics_hooks import (
    MetricsState,
    register_session_metrics_hooks,
    start_network_probe_task,
)
from livecv.agent.providers import build_agent_session
from livecv.agent.tool import RagClient
from livecv.config.settings import load_app_settings, load_environment, public_voice_config
from livecv.context.history import HistoryCompactor
from livecv.context.manager import ContextManager
from livecv.context.renderer import SessionPromptRenderer
from livecv.context.store import ContextStore
from livecv.interview import InterviewClient, InterviewRuntimeStore
from livecv.logging.events import EventLogger
from livecv.logging.setup import setup_logging
from livecv.rag.metadata_store import MetadataStore
from livecv.rag.service import wait_for_rag_ready
from livecv.runtime.paths import build_runtime_paths

load_environment()
setup_logging()
logger = logging.getLogger("agent")
server = AgentServer()


@server.rtc_session(agent_name="my-agent")
async def my_agent(ctx: JobContext) -> None:
    """my-agent 在线语音会话入口。"""

    settings = load_app_settings()
    paths = build_runtime_paths(settings.user_data_dir)
    store = ContextStore(paths)
    store.initialize(reset_session=False)
    store.clear_session()
    interview_config = InterviewRuntimeStore(paths.user_data_dir).read()
    await asyncio.to_thread(wait_for_rag_ready, timeout_ms=settings.api.rag_ready_timeout_ms)
    metadata_store = MetadataStore(paths.db_file, paths.rag_knowledge_bases_dir)
    metadata_store.initialize()
    knowledge_base = await _resolve_knowledge_base(settings, metadata_store)

    session_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    metrics_log_path = paths.logs_dir / f"{session_stamp}_metrics_{ctx.job.id}_{ctx.job.room.sid}.jsonl"
    event_logger = EventLogger(
        metrics_log_path,
        room=ctx.room.name if ctx.room else None,
        room_id=ctx.job.room.sid if ctx.job and ctx.job.room else None,
        job_id=ctx.job.id if ctx.job else None,
        agent_name="my-agent",
    )

    session = build_agent_session(settings)
    rag_client = RagClient(
        settings.rag,
        store,
        user_data_dir=settings.user_data_dir,
        kb_id=knowledge_base["kb_id"],
        kb_name=knowledge_base["name"],
    )
    prompt_result = SessionPromptRenderer(store=store, history_limit=settings.history_limit).render(
        kb_id=knowledge_base["kb_id"],
        kb_name=knowledge_base["name"],
        rag_tool_mode=settings.rag.rag_tool_mode,
    )
    overview_state = {
        "generated": False,
        "fallback": False,
        "reason": "startup_read_only",
        "meta": store.read_knowledge_overview_meta(knowledge_base["kb_id"]),
    }

    active_voice = public_voice_config(settings.voice, effective="active_session")
    state = store.read_runtime_state()
    state.update(
        {
            "active_session": {
                "started_at": datetime.now(timezone.utc).isoformat(),
                "job_id": ctx.job.id if ctx.job else None,
                "room_id": ctx.job.room.sid if ctx.job and ctx.job.room else None,
                "room": ctx.room.name if ctx.room else None,
                "voice": active_voice,
                "knowledge_base": {
                    "kb_id": knowledge_base["kb_id"],
                    "name": knowledge_base["name"],
                    "locked_at": datetime.now(timezone.utc).isoformat(),
                    "job_id": ctx.job.id if ctx.job else None,
                    "room_id": ctx.job.room.sid if ctx.job and ctx.job.room else None,
                },
                "interview": {
                    "mode": interview_config.mode,
                    "candidate_id": interview_config.candidate_id,
                    "candidate_session_id": interview_config.candidate_session_id,
                    "candidate_name": interview_config.candidate_name,
                    "target_role": interview_config.target_role,
                    "rag_grounding": interview_config.rag_grounding,
                },
                "session_prompt_chars": prompt_result.prompt_chars,
                "history_count": prompt_result.history_count,
                "knowledge_overview": overview_state,
            },
            "active_voice_model": active_voice,
            "model_pending_reconnect": False,
            "rag_tool_mode": settings.rag.rag_tool_mode,
        }
    )
    store.write_runtime_state(state)
    event_logger.append("model.active_session", {"voice": active_voice})
    event_logger.append("knowledge_base.active_session", knowledge_base)
    event_logger.append(
        "context.session_prompt.rendered",
        {
            "kb_id": prompt_result.kb_id,
            "kb_name": prompt_result.kb_name,
            "prompt_chars": prompt_result.prompt_chars,
            "history_count": prompt_result.history_count,
            "rag_tool_mode": prompt_result.rag_tool_mode,
            "overview_generated": False,
            "overview_fallback": False,
            "overview_generation_timing": "index_completed_only",
        },
    )

    context_manager = ContextManager(store=store, rag_client=rag_client)
    interview_client = None
    if interview_config.candidate_mode_ready:
        interview_client = InterviewClient(
            base_url=interview_config.base_url,
            api_key=interview_config.api_key,
        )
    assistant = VoiceAssistant(
        context_manager=context_manager,
        session_system_prompt=prompt_result.prompt,
        rag_tool_mode=settings.rag.rag_tool_mode,
        event_logger=event_logger,
        interview_client=interview_client,
        candidate_session_id=interview_config.candidate_session_id,
        candidate_model=interview_config.model,
        candidate_rag_grounding=interview_config.rag_grounding,
    )
    history_compactor = HistoryCompactor(store=store, settings=settings.context_model)

    await ctx.connect()
    metrics_state = MetricsState()
    register_session_metrics_hooks(session, logger, event_logger, metrics_state)
    probe_task = start_network_probe_task(
        livekit_url=settings.voice.livekit_url,
        state=metrics_state,
        logger=logger,
        metrics_logger=event_logger,
    )

    async def _finalize_session(reason: str = "") -> None:
        """LiveKit job 结束后收尾并压缩当前通话 history。"""

        if probe_task is not None:
            probe_task.cancel()
            with suppress(asyncio.CancelledError):
                await probe_task
        history_result = await history_compactor.compact_after_call(
            kb_id=knowledge_base["kb_id"],
            kb_name=knowledge_base["name"],
        )
        store.clear_session_messages()
        state = store.read_runtime_state()
        active_session = state.get("active_session")
        if isinstance(active_session, dict):
            active_session["ended_at"] = datetime.now(timezone.utc).isoformat()
            active_session["history_compaction"] = history_result
            state["active_session"] = active_session
            store.write_runtime_state(state)
        event_logger.append("history.compact.finalized", {"result": history_result, "reason": reason})

    ctx.add_shutdown_callback(_finalize_session)
    await session.start(
        agent=assistant,
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(sample_rate=16000),
        ),
    )


async def _resolve_knowledge_base(settings: Any, metadata_store: MetadataStore) -> dict[str, str]:
    """读取并预热本次通话锁定的知识库。"""

    configured = metadata_store.get_session_config("knowledge_base")
    kb_id = str(configured.get("kb_id") or "default").strip() or "default"
    detail = await _fetch_knowledge_base(settings, kb_id)
    if detail is None and kb_id != "default":
        kb_id = "default"
        detail = await _fetch_knowledge_base(settings, kb_id)
    if detail is None:
        detail = {"kb_id": "default", "name": "默认知识库"}
    await _preheat_knowledge_base(settings, str(detail["kb_id"]))
    metadata_store.set_session_config("knowledge_base", {"kb_id": str(detail["kb_id"]), "name": str(detail["name"])})
    return {"kb_id": str(detail["kb_id"]), "name": str(detail["name"])}


async def _fetch_knowledge_base(settings: Any, kb_id: str) -> dict[str, Any] | None:
    """从内部 RAG 服务读取知识库详情。"""

    data = await _rag_get(settings, f"/v1/knowledge-bases/{quote(kb_id, safe='')}")
    if not isinstance(data, dict) or data.get("status") != "ok":
        return None
    payload = data.get("data")
    return payload if isinstance(payload, dict) else None


async def _preheat_knowledge_base(settings: Any, kb_id: str) -> None:
    """预热本次通话要使用的知识库 engine。"""

    await _rag_get(settings, f"/v1/knowledge-bases/{quote(kb_id, safe='')}/ready")


async def _rag_get(settings: Any, path: str) -> dict[str, Any] | None:
    """对内部 RAG 服务执行一次 GET 请求。"""

    headers = {"X-API-Key": settings.rag.api_key} if settings.rag.api_key else {}
    url = f"{settings.rag.base_url.rstrip('/')}{path}"
    timeout = aiohttp.ClientTimeout(total=max(settings.api.rag_ready_timeout_ms, 1000) / 1000.0)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session, session.get(url, headers=headers) as response:
            if response.status != 200:
                return None
            payload = await response.json()
    except Exception as exc:
        logger.warning("knowledge_base.resolve_failed", extra={"path": path, "error": str(exc)})
        return None
    return payload if isinstance(payload, dict) else None


def main() -> None:
    """运行 LiveKit Agent CLI。"""

    cli.run_app(server)


if __name__ == "__main__":
    main()
