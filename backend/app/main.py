"""LiveCV v1.3 HTTP API。

运行：
    uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import quote

import httpx
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse

from valid_agent.errors import ValidError

from .candidate_agent import (
    conversation_detail,
    create_candidate,
    delete_candidate,
    get_candidate,
    list_candidates,
    stream_candidate_answer,
    update_candidate,
)
from .career_tools import ability_radar, analyze_resume, match_jd
from .config import settings
from .database import init_database
from .diagnosis import diagnose, save_diagnosis
from .interview import answer_interview, get_interview, interview_report, start_interview
from .llm import model_gateway
from .models import (
    CandidateCreate,
    CandidateUpdate,
    ChatRequest,
    DiagnosisRequest,
    InterviewAnswerRequest,
    InterviewStartRequest,
    JdMatchRequest,
    KnowledgeDocument,
    ModelSettingsUpdate,
    ModelTestRequest,
    ResumeDraftCreate,
    ResumeDraftMessage,
    SearchRequest,
    SpeechRequest,
)
from .reports import interview_markdown
from .responsibility import responsibility
from .resume_parser import extract_text
from .resume_rag import add_document, list_chunks, search
from .resume_studio import (
    add_draft_message,
    create_draft,
    finalize_draft,
    get_draft,
    list_drafts,
)
from .runtime_models import (
    public_model_settings,
    update_runtime_model_settings,
)
from .specialists import specialist_team

logger = logging.getLogger(__name__)
RESUME_UPLOAD_LIMIT = 10 * 1024 * 1024
AUDIO_UPLOAD_LIMIT = 25 * 1024 * 1024
UPLOAD_CHUNK_SIZE = 1024 * 1024


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_database()
    responsibility.initialize()
    try:
        yield
    finally:
        responsibility.close()


app = FastAPI(
    title="LiveCV API",
    version="1.3.0",
    description="对话生成简历，让每份简历成为可面试、可追溯的候选人 Agent。",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    # The application does not use cookie authentication. Disabling credentialed
    # CORS avoids accidentally authorizing ambient browser credentials.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ValidError)
async def valid_error_handler(_: Request, error: ValidError) -> JSONResponse:
    if error.code == "not_found":
        status = 404
    elif error.code in {
        "authorization_denied",
        "capability_denied",
        "resource_denied",
        "agent_not_bound",
    }:
        status = 403
    else:
        status = 409
    return JSONResponse(status_code=status, content={"detail": str(error), "code": error.code})


def _not_found(error: KeyError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(error).strip("'"))


@app.get("/health")
def health() -> dict:
    models = public_model_settings()
    return {
        "status": "ok",
        "version": "1.3.0",
        "llm_configured": model_gateway.enabled,
        "embeddings_enabled": settings.enable_embeddings and model_gateway.enabled,
        "models": models["status"],
        # A health endpoint is commonly exposed to infrastructure. Do not leak
        # the host user's absolute data path in its public response.
        "database": "ready",
        "responsibility": responsibility.health(),
    }


def _principal(external_subject: str | None) -> str:
    """单机默认归属 local-user；只在显式信任前置网关时接受 subject。"""

    subject = external_subject if settings.trust_principal_header else None
    return responsibility.ensure_principal(subject or "local-user")


async def _read_upload_limited(
    file: UploadFile,
    limit: int,
    *,
    label: str,
) -> bytes:
    """Read an upload incrementally and stop as soon as its limit is exceeded."""

    content = bytearray()
    while True:
        remaining = limit + 1 - len(content)
        chunk = await file.read(min(UPLOAD_CHUNK_SIZE, remaining))
        if not chunk:
            return bytes(content)
        content.extend(chunk)
        if len(content) > limit:
            size_mb = limit // 1024 // 1024
            raise HTTPException(
                status_code=413,
                detail=f"{label}不能超过 {size_mb} MB。",
            )


def _ensure_career_agent(candidate: dict) -> None:
    if responsibility.binding("candidate", candidate["id"], "career_coach"):
        return
    responsibility.bind_agent(
        entity_type="candidate",
        entity_id=candidate["id"],
        role="career_coach",
        name=f"职业分析 Agent · {candidate['name']}",
        capabilities=[
            "career:analyze",
            "career:diagnose",
            "career:match",
            "career:radar",
            "career:overview",
        ],
        resources=[f"candidate://{candidate['id']}/*"],
        purpose="分析简历质量、岗位匹配、能力差距和面试表现",
    )


@app.get("/api/settings/models")
def model_settings_get() -> dict:
    """读取脱敏后的运行时模型配置。"""

    return public_model_settings()


@app.put("/api/settings/models")
def model_settings_put(request: ModelSettingsUpdate) -> dict:
    """保存模型配置；空 API Key 表示继续使用已经保存的密钥。"""

    try:
        config = update_runtime_model_settings(
            request.model_dump(exclude_none=True)
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return public_model_settings(config)


@app.post("/api/settings/models/test")
async def model_settings_test(request: ModelTestRequest) -> dict:
    """对指定服务发起最小请求，验证地址、模型与密钥是否可用。"""

    try:
        return await model_gateway.test_service(request.service)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        raise HTTPException(
            status_code=502,
            detail=f"{request.service.upper()} 服务返回 HTTP {status}",
        ) from error
    except (httpx.HTTPError, RuntimeError) as error:
        raise HTTPException(
            status_code=502,
            detail=f"{request.service.upper()} 连通测试失败：{error}",
        ) from error


@app.get("/api/candidates")
def candidates_list() -> dict:
    return {"items": list_candidates()}


@app.post("/api/candidates", status_code=201)
async def candidates_create(
    request: CandidateCreate,
    x_livecv_principal: Annotated[
        str | None, Header(alias="X-LiveCV-Principal")
    ] = None,
) -> dict:
    try:
        return await create_candidate(
            request.resume_text,
            request.name,
            request.target_role,
            request.jd_text,
            _principal(x_livecv_principal),
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/api/candidates/import", status_code=201)
async def candidates_import(
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form()] = "",
    target_role: Annotated[str, Form()] = "",
    jd_text: Annotated[str, Form()] = "",
    x_livecv_principal: Annotated[
        str | None, Header(alias="X-LiveCV-Principal")
    ] = None,
) -> dict:
    content = await _read_upload_limited(file, RESUME_UPLOAD_LIMIT, label="文件")
    try:
        text = extract_text(file.filename or "resume.txt", content)
        return await create_candidate(
            text, name, target_role, jd_text, _principal(x_livecv_principal)
        )
    except (ValueError, OSError) as error:
        raise HTTPException(status_code=400, detail=f"简历解析失败：{error}") from error


@app.get("/api/candidates/{candidate_id}")
def candidates_get(candidate_id: str) -> dict:
    try:
        return get_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error


@app.patch("/api/candidates/{candidate_id}")
def candidates_update(candidate_id: str, request: CandidateUpdate) -> dict:
    try:
        return update_candidate(candidate_id, request.name, request.target_role, request.jd_text)
    except KeyError as error:
        raise _not_found(error) from error


@app.delete("/api/candidates/{candidate_id}", status_code=204)
def candidates_delete(candidate_id: str) -> None:
    try:
        delete_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@app.post("/api/candidates/{candidate_id}/chat")
async def candidate_chat(candidate_id: str, request: ChatRequest) -> StreamingResponse:
    async def event_stream() -> AsyncIterator[str]:
        try:
            async for event in stream_candidate_answer(
                candidate_id, request.question, request.conversation_id
            ):
                yield _sse(event)
        except KeyError as error:
            yield _sse({"type": "error", "message": str(error).strip("'")})
        except Exception:
            logger.exception("Candidate chat stream failed", extra={"candidate_id": candidate_id})
            yield _sse({"type": "error", "message": "回答生成失败，请稍后重试。"})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/conversations/{conversation_id}")
def conversations_get(conversation_id: str) -> dict:
    try:
        return conversation_detail(conversation_id)
    except KeyError as error:
        raise _not_found(error) from error


@app.get("/api/candidates/{candidate_id}/knowledge")
def knowledge_list(candidate_id: str) -> dict:
    try:
        candidate = get_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error
    return {
        "candidate_id": candidate_id,
        "candidate_name": candidate["name"],
        "items": list_chunks(candidate_id),
    }


@app.post("/api/candidates/{candidate_id}/knowledge/search")
async def knowledge_search(candidate_id: str, request: SearchRequest) -> dict:
    try:
        get_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error
    return {"items": await search(candidate_id, request.query, request.limit)}


@app.post("/api/candidates/{candidate_id}/knowledge/documents", status_code=201)
async def knowledge_add(candidate_id: str, request: KnowledgeDocument) -> dict:
    try:
        get_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error
    count = await add_document(candidate_id, request.title, request.content)
    return {"status": "indexed", "chunk_count": count}


@app.post("/api/diagnoses", status_code=201)
def diagnosis_create(request: DiagnosisRequest) -> dict:
    decision = None
    if request.candidate_id:
        try:
            candidate = get_candidate(request.candidate_id)
        except KeyError as error:
            raise _not_found(error) from error
        _ensure_career_agent(candidate)
        decision = responsibility.authorize(
            entity_type="candidate",
            entity_id=request.candidate_id,
            role="career_coach",
            action="career:diagnose",
            resource=f"candidate://{request.candidate_id}/diagnoses",
            body={"question": request.question, "answer": request.answer},
        )
    result = diagnose(request.question, request.answer)
    result["id"] = save_diagnosis(
        request.question,
        request.answer,
        result,
        request.candidate_id,
        request.session_id,
    )
    if decision:
        responsibility.record(decision, outcome="completed", output=result)
    return result


@app.get("/api/candidates/{candidate_id}/resume-analysis")
def resume_analysis(candidate_id: str) -> dict:
    try:
        candidate = get_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error
    _ensure_career_agent(candidate)
    decision = responsibility.authorize(
        entity_type="candidate",
        entity_id=candidate_id,
        role="career_coach",
        action="career:analyze",
        resource=f"candidate://{candidate_id}/resume-analysis",
        body={"resume_text": candidate["resume_text"]},
    )
    result = analyze_resume(candidate["resume_text"])
    responsibility.record(decision, outcome="completed", output=result)
    return result


@app.post("/api/candidates/{candidate_id}/jd-match")
def jd_match(candidate_id: str, request: JdMatchRequest) -> dict:
    try:
        candidate = update_candidate(candidate_id, jd_text=request.jd_text)
    except KeyError as error:
        raise _not_found(error) from error
    _ensure_career_agent(candidate)
    decision = responsibility.authorize(
        entity_type="candidate",
        entity_id=candidate_id,
        role="career_coach",
        action="career:match",
        resource=f"candidate://{candidate_id}/jd-match",
        body={"jd_text": request.jd_text},
    )
    result = match_jd(candidate["resume_text"], request.jd_text)
    responsibility.record(decision, outcome="completed", output=result)
    return result


@app.get("/api/candidates/{candidate_id}/radar")
def radar(candidate_id: str) -> dict:
    try:
        candidate = get_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error
    _ensure_career_agent(candidate)
    decision = responsibility.authorize(
        entity_type="candidate",
        entity_id=candidate_id,
        role="career_coach",
        action="career:radar",
        resource=f"candidate://{candidate_id}/radar",
        body={"candidate_id": candidate_id},
    )
    result = ability_radar(candidate_id)
    responsibility.record(decision, outcome="completed", output=result)
    return result


@app.post("/api/candidates/{candidate_id}/overview")
async def overview(candidate_id: str) -> dict:
    try:
        candidate = get_candidate(candidate_id)
    except KeyError as error:
        raise _not_found(error) from error
    _ensure_career_agent(candidate)
    decision = responsibility.authorize(
        entity_type="candidate",
        entity_id=candidate_id,
        role="career_coach",
        action="career:overview",
        resource=f"candidate://{candidate_id}/overview",
        body={"candidate_id": candidate_id},
    )
    result = await specialist_team.candidate_overview(candidate)
    responsibility.record(decision, outcome="completed", output=result)
    return result


@app.post("/api/interviews", status_code=201)
def interviews_start(
    request: InterviewStartRequest,
    x_livecv_principal: Annotated[
        str | None, Header(alias="X-LiveCV-Principal")
    ] = None,
) -> dict:
    try:
        return start_interview(
            request.candidate_id,
            request.mode,
            request.question_count,
            interview_type=request.interview_type,
            jd_text=request.jd_text,
            difficulty=request.difficulty,
            principal_id=_principal(x_livecv_principal),
        )
    except KeyError as error:
        raise _not_found(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/interviews/{session_id}")
def interviews_get(session_id: str) -> dict:
    try:
        return get_interview(session_id)
    except KeyError as error:
        raise _not_found(error) from error


@app.post("/api/interviews/{session_id}/answers")
def interviews_answer(session_id: str, request: InterviewAnswerRequest) -> dict:
    try:
        return answer_interview(session_id, request.answer)
    except KeyError as error:
        raise _not_found(error) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.get("/api/interviews/{session_id}/report")
def interviews_report(session_id: str) -> dict:
    try:
        return interview_report(session_id)
    except KeyError as error:
        raise _not_found(error) from error


@app.get("/api/interviews/{session_id}/report.md", response_class=PlainTextResponse)
def interviews_report_markdown(session_id: str) -> PlainTextResponse:
    try:
        report = interview_report(session_id)
        session = get_interview(session_id)
        candidate = get_candidate(session["candidate_id"])
    except KeyError as error:
        raise _not_found(error) from error
    markdown = interview_markdown(candidate, report)
    filename = f"livecv-{candidate['name']}-report.md"
    encoded_filename = quote(filename, safe="")
    return PlainTextResponse(
        markdown,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                'attachment; filename="livecv-interview-report.md"; '
                f"filename*=UTF-8''{encoded_filename}"
            )
        },
    )


@app.get("/api/resume-drafts")
def resume_drafts_list(
    x_livecv_principal: Annotated[
        str | None, Header(alias="X-LiveCV-Principal")
    ] = None,
) -> dict:
    return {"items": list_drafts(_principal(x_livecv_principal))}


@app.post("/api/resume-drafts", status_code=201)
def resume_drafts_create(
    request: ResumeDraftCreate,
    x_livecv_principal: Annotated[
        str | None, Header(alias="X-LiveCV-Principal")
    ] = None,
) -> dict:
    return create_draft(
        principal_id=_principal(x_livecv_principal),
        name=request.name,
        target_role=request.target_role,
        seed_text=request.seed_text,
    )


@app.get("/api/resume-drafts/{draft_id}")
def resume_drafts_get(draft_id: str) -> dict:
    try:
        return get_draft(draft_id)
    except KeyError as error:
        raise _not_found(error) from error


@app.post("/api/resume-drafts/{draft_id}/messages")
async def resume_drafts_message(draft_id: str, request: ResumeDraftMessage) -> dict:
    try:
        return await add_draft_message(draft_id, request.content)
    except KeyError as error:
        raise _not_found(error) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.post("/api/resume-drafts/{draft_id}/finalize", status_code=201)
async def resume_drafts_finalize(draft_id: str) -> dict:
    try:
        return await finalize_draft(draft_id)
    except KeyError as error:
        raise _not_found(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/responsibility/entities/{entity_type}/{entity_id}")
def responsibility_entity(entity_type: str, entity_id: str) -> dict:
    return {"items": responsibility.entity_agents(entity_type, entity_id)}


@app.get("/api/responsibility/work-orders/{work_order_id}")
def responsibility_report(work_order_id: str) -> dict:
    return responsibility.report(work_order_id)


@app.get("/api/responsibility/audit/verify")
def responsibility_verify() -> dict:
    return responsibility.verify()


@app.post("/api/audio/transcribe")
async def audio_transcribe(file: Annotated[UploadFile, File()]) -> dict:
    content = await _read_upload_limited(file, AUDIO_UPLOAD_LIMIT, label="音频")
    if not content:
        raise HTTPException(status_code=400, detail="音频文件为空。")
    try:
        text = await model_gateway.transcribe(
            file.filename or "recording.webm",
            content,
            file.content_type or "audio/webm",
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except Exception as error:
        logger.exception("ASR transcription failed")
        raise HTTPException(status_code=502, detail="ASR 转写失败，请检查服务配置。") from error
    return {"text": text}


@app.post("/api/audio/speech")
async def audio_speech(request: SpeechRequest) -> Response:
    """调用用户选择的服务端 TTS，并直接返回音频二进制。"""

    try:
        result = await model_gateway.synthesize(request.text)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=f"TTS 服务返回 HTTP {error.response.status_code}",
        ) from error
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"TTS 请求失败：{error}") from error
    return Response(
        content=result.content,
        media_type=result.content_type,
        headers={"Cache-Control": "no-store"},
    )


def main() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
