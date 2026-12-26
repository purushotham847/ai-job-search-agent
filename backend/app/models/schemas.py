from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

JobStatus = Literal["new", "approved", "skipped", "applied"]
AppStatus = Literal[
    "saved",
    "tailoring",
    "ready_for_review",
    "submitted",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
]
AnswerSource = Literal["bank", "ai", "fallback", "manual"]
SourceType = Literal["greenhouse", "lever", "ashby", "rss"]


class ProfileUpdate(BaseModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    headline: str = ""
    summary: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    target_roles: str = ""
    target_locations: str = ""
    skills: List[str] = Field(default_factory=list)
    master_resume_text: str = ""
    preferences: dict = Field(default_factory=dict)


class QABankItemCreate(BaseModel):
    question_key: str = Field(min_length=1, max_length=120)
    question_text: str = Field(min_length=1)
    answer_text: str = Field(min_length=1)
    tags: str = ""


class QABankItemUpdate(BaseModel):
    question_text: Optional[str] = None
    answer_text: Optional[str] = None
    tags: Optional[str] = None


class JobSourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    source_type: SourceType
    identifier: str = Field(min_length=1, max_length=500)
    enabled: bool = True


class JobSourceUpdate(BaseModel):
    name: Optional[str] = None
    identifier: Optional[str] = None
    enabled: Optional[bool] = None


class JobCreateManual(BaseModel):
    company: str = Field(min_length=1)
    title: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    location: str = ""
    work_mode: str = "unknown"
    description: str = ""
    auto_score: bool = True


class JobImportUrl(BaseModel):
    url: str = Field(min_length=1)
    company: str = ""
    title: str = ""
    auto_score: bool = True


class JobUpdate(BaseModel):
    status: Optional[JobStatus] = None
    company: Optional[str] = None
    title: Optional[str] = None
    location: Optional[str] = None
    work_mode: Optional[str] = None
    description: Optional[str] = None


class ApplicationCreate(BaseModel):
    job_id: int
    status: AppStatus = "saved"
    notes: str = ""


class ApplicationUpdate(BaseModel):
    status: Optional[AppStatus] = None
    confirmation_ref: Optional[str] = None
    notes: Optional[str] = None
    applied_at: Optional[str] = None
    cover_letter_text: Optional[str] = None


class ApplicationAnswerUpsert(BaseModel):
    question_text: str = Field(min_length=1)
    answer_text: str = ""
    source: AnswerSource = "manual"


class DraftAnswersRequest(BaseModel):
    questions: List[str] = Field(min_length=1)


class BatchPrepareRequest(BaseModel):
    job_ids: List[int] = Field(default_factory=list)
    top_n: int = Field(default=5, ge=1, le=20)
    min_score: int = Field(default=0, ge=0, le=100)
    tier_filter: int = Field(default=0, ge=0, le=3)


class AssistQueueRequest(BaseModel):
    application_ids: List[int] = Field(default_factory=list)
    limit: int = Field(default=5, ge=1, le=15)


class SettingsUpdate(BaseModel):
    ollama_base_url: Optional[str] = None
    ollama_model: Optional[str] = None
    auto_score_on_discover: Optional[bool] = None
    llm_provider: Optional[Literal["ollama", "openai_compatible"]] = None
    llm_api_base_url: Optional[str] = None
    llm_api_key: Optional[str] = None
