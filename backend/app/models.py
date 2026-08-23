"""HTTP 接口使用的数据模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class APIModel(BaseModel):
    """Shared request hardening for all public API payloads."""

    model_config = ConfigDict(str_strip_whitespace=True)


class CandidateCreate(APIModel):
    name: str = Field(default="", max_length=80)
    target_role: str = Field(default="", max_length=120)
    resume_text: str = Field(min_length=20, max_length=2_000_000)
    jd_text: str = Field(default="", max_length=100_000)


class CandidateUpdate(APIModel):
    name: str | None = Field(default=None, max_length=80)
    target_role: str | None = Field(default=None, max_length=120)
    jd_text: str | None = Field(default=None, max_length=100_000)


class ChatRequest(APIModel):
    question: str = Field(min_length=1, max_length=20_000)
    conversation_id: str | None = Field(default=None, max_length=128)


class SearchRequest(APIModel):
    query: str = Field(min_length=1, max_length=2_000)
    limit: int = Field(default=5, ge=1, le=20)


class DiagnosisRequest(APIModel):
    question: str = Field(min_length=1, max_length=20_000)
    answer: str = Field(min_length=1, max_length=100_000)
    candidate_id: str | None = Field(default=None, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)


class JdMatchRequest(APIModel):
    jd_text: str = Field(min_length=10, max_length=100_000)


class InterviewStartRequest(APIModel):
    candidate_id: str = Field(min_length=1, max_length=128)
    mode: Literal["ai_interviewer", "user_interviewer"] = "ai_interviewer"
    interview_type: Literal["resume", "job"] = "resume"
    jd_text: str = Field(default="", max_length=100_000)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    question_count: int = Field(default=5, ge=1, le=12)


class InterviewAnswerRequest(APIModel):
    answer: str = Field(min_length=1, max_length=100_000)


class KnowledgeDocument(APIModel):
    title: str = Field(default="补充材料", min_length=1, max_length=200)
    content: str = Field(min_length=10, max_length=1_000_000)


class ModelServiceUpdate(APIModel):
    provider: str = Field(min_length=1, max_length=64)
    base_url: str = Field(default="", max_length=2048)
    api_key: str | None = Field(default=None, max_length=8192)
    model: str = Field(default="", max_length=256)
    voice: str = Field(default="", max_length=256)
    clear_api_key: bool = False


class ModelSettingsUpdate(APIModel):
    llm: ModelServiceUpdate | None = None
    asr: ModelServiceUpdate | None = None
    tts: ModelServiceUpdate | None = None


class ModelTestRequest(APIModel):
    service: Literal["llm", "asr", "tts"]


class SpeechRequest(APIModel):
    text: str = Field(min_length=1, max_length=5000)


class ResumeDraftCreate(APIModel):
    name: str = Field(default="", max_length=80)
    target_role: str = Field(default="", max_length=120)
    seed_text: str = Field(default="", max_length=100_000)


class ResumeDraftMessage(APIModel):
    content: str = Field(min_length=1, max_length=20_000)


JsonDict = dict[str, Any]
