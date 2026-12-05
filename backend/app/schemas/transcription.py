"""API data transfer objects for transcription jobs and records."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict


class PresetType(str, Enum):
    study = "study"
    summary = "summary"
    interview = "interview"
    raw = "raw"


class ProviderType(str, Enum):
    auto = "auto"
    groq = "groq"
    google = "google"
    none = "none"


class SourceType(str, Enum):
    youtube = "youtube"
    local_file = "local_file"


class JobStatus(str, Enum):
    queued = "queued"
    ingesting = "ingesting"
    transcribing = "transcribing"
    refining = "refining"
    cancelling = "cancelling"
    cancelled = "cancelled"
    done = "done"
    error = "error"


class YoutubeBatchRequest(BaseModel):
    urls: list[str]
    preset: PresetType = PresetType.study
    provider: ProviderType = ProviderType.auto
    force_whisper: bool = False
    language: str | None = None
    keywords: str | None = None


class ReprocessRequest(BaseModel):
    preset: PresetType = PresetType.study
    provider: ProviderType = ProviderType.auto


class JobState(BaseModel):
    job_id: str
    title: str
    status: JobStatus
    progress: int
    message: str
    transcription_id: str | None = None
    error: str | None = None


class TranscriptionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    source_type: SourceType
    source_url: str | None
    duration_seconds: int | None
    language: str | None
    preset: PresetType
    metadata: dict[str, Any]
    created_at: datetime


class TranscriptionDetail(TranscriptionSummary):
    raw_transcript: str
    processed_markdown: str | None
