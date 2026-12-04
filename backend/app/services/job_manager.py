import asyncio
import json
from pathlib import Path
from typing import Any, AsyncIterator
from uuid import uuid4

from fastapi import BackgroundTasks

from app.core.config import TEMP_DIR
from app.repositories import transcription_repo
from app.schemas.transcription import JobState, JobStatus, PresetType, ProviderType
from app.services import media_service, stt_service, llm_service

JOBS: dict[str, JobState] = {}


def _set(job_id: str, **changes: Any) -> None:
    current = JOBS[job_id]
    JOBS[job_id] = current.model_copy(update=changes)


def enqueue_youtube(background: BackgroundTasks, url: str, preset: PresetType,
                    provider: ProviderType, force_whisper: bool = False,
                    language: str | None = None, keywords: str | None = None) -> JobState:
    job_id = str(uuid4())
    job = JobState(job_id=job_id, title=url, status=JobStatus.queued, progress=0, message="Na fila")
    JOBS[job_id] = job
    background.add_task(_process_youtube, job_id, url, preset, provider, force_whisper, language, keywords)
    return job


def enqueue_file(background: BackgroundTasks, uploaded_path: Path, original_filename: str,
                 preset: PresetType, provider: ProviderType, keywords: str | None = None) -> JobState:
    job_id = str(uuid4())
    JOBS[job_id] = JobState(job_id=job_id, title=original_filename, status=JobStatus.queued, progress=0, message="Na fila")
    background.add_task(_process_file, job_id, uploaded_path, original_filename, preset, provider, keywords)
    return JOBS[job_id]


def _process_youtube(job_id: str, url: str, preset: PresetType, provider: ProviderType,
                     force_whisper: bool, language: str | None, keywords: str | None) -> None:
    _process(job_id, preset, provider, keywords,
             lambda: media_service.ingest_youtube(url, job_id, force_whisper, language))


def _process_file(job_id: str, uploaded_path: Path, original_filename: str, preset: PresetType,
                  provider: ProviderType, keywords: str | None) -> None:
    _process(job_id, preset, provider, keywords,
             lambda: media_service.ingest_local_file(uploaded_path, original_filename, job_id))


def _process(job_id: str, preset: PresetType, provider: ProviderType, keywords: str | None,
             ingest: Any) -> None:
    try:
        _set(job_id, status=JobStatus.ingesting, progress=5, message="Obtendo mídia")
        media = ingest()
        text = media.native_transcript
        language = media.language
        if text is None and media.audio_path:
            _set(job_id, title=media.title, status=JobStatus.transcribing, progress=10, message="Transcrevendo áudio")
            def progress(pct: int) -> None:
                _set(job_id, progress=max(10, min(90, 10 + int(pct * 0.8))), message="Transcrevendo áudio")
            text, language = stt_service.transcribe_audio(media.audio_path, language, keywords, progress)
        if text is None:
            raise RuntimeError("Nenhuma transcrição foi produzida")
        _set(job_id, title=media.title, status=JobStatus.refining, progress=92, message="Refinando transcrição")
        if text.strip():
            processed, used_provider = llm_service.refine_transcript(text, preset, keywords, provider)
        else:
            processed, used_provider = None, "none"
        record = transcription_repo.create(title=media.title, source_type=media.source_type.value,
            source_url=media.source_url, duration_seconds=media.duration_seconds, language=language,
            preset=preset.value, raw_transcript=text, processed_markdown=processed,
            metadata={"provider": used_provider, "keywords": keywords,
                      "force_whisper": media.source_type.value == "youtube" and media.native_transcript is None,
                      "transcription_empty": not text.strip()})
        _set(job_id, status=JobStatus.done, progress=100, message="Concluído", transcription_id=str(record["id"]))
    except Exception as exc:
        _set(job_id, status=JobStatus.error, message="Falha ao processar", error=str(exc))
    finally:
        for path in TEMP_DIR.glob(f"{job_id}*"):
            try:
                if path.is_file():
                    path.unlink()
            except OSError:
                pass


async def stream_jobs_sse() -> AsyncIterator[str]:
    previous = ""
    while True:
        payload = json.dumps([job.model_dump(mode="json") for job in JOBS.values()], ensure_ascii=False)
        if payload != previous:
            yield f"data: {payload}\n\n"
            previous = payload
        await asyncio.sleep(0.8)
