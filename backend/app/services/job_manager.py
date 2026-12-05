import asyncio
import json
import logging
from pathlib import Path
from threading import Event, RLock
from time import perf_counter
from typing import Any
from uuid import uuid4

from fastapi import BackgroundTasks

from app.core.config import TEMP_DIR
from app.repositories import transcription_repo
from app.schemas.transcription import JobState, JobStatus, PresetType, ProviderType
from app.services import media_service, stt_service, llm_service
from app.services.cancellation import JobCancelled, raise_if_cancelled

logger = logging.getLogger(__name__)
JOBS: dict[str, JobState] = {}
_CANCEL_EVENTS: dict[str, Event] = {}
_JOBS_LOCK = RLock()
_TERMINAL_STATUSES = {JobStatus.done, JobStatus.error, JobStatus.cancelled}


def _register(job: JobState) -> Event:
    cancel_event = Event()
    with _JOBS_LOCK:
        transcription_repo.upsert_job(job)
        JOBS[job.job_id] = job
        _CANCEL_EVENTS[job.job_id] = cancel_event
    return cancel_event


def _set(job_id: str, *, persist: bool = False, **changes: Any) -> JobState:
    with _JOBS_LOCK:
        current = JOBS[job_id]
        updated = current.model_copy(update=changes)
        if persist:
            transcription_repo.upsert_job(updated)
        JOBS[job_id] = updated
        return updated


class JobNotFoundError(Exception):
    pass


class JobNotCancellableError(Exception):
    pass


def cancel_job(job_id: str) -> JobState:
    with _JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is None:
            raise JobNotFoundError(job_id)
        if job.status in _TERMINAL_STATUSES or job.status == JobStatus.cancelling:
            raise JobNotCancellableError(job.status.value)
        cancel_event = _CANCEL_EVENTS.get(job_id)
        if cancel_event is None:
            raise JobNotCancellableError(job.status.value)

        updated = job.model_copy(update={"status": JobStatus.cancelling, "message": "Cancelando transcrição"})
        transcription_repo.upsert_job(updated)
        cancel_event.set()
        JOBS[job_id] = updated
        return updated


def enqueue_youtube(
    background: BackgroundTasks,
    url: str,
    preset: PresetType,
    provider: ProviderType,
    force_whisper: bool = False,
    language: str | None = None,
    keywords: str | None = None,
) -> JobState:
    job_id = str(uuid4())
    job = JobState(job_id=job_id, title=url, status=JobStatus.queued, progress=0, message="Na fila")
    cancel_event = _register(job)
    background.add_task(_process_youtube, job_id, url, preset, provider, force_whisper, language, keywords, cancel_event)
    return job


def enqueue_file(
    background: BackgroundTasks,
    uploaded_path: Path,
    original_filename: str,
    preset: PresetType,
    provider: ProviderType,
    keywords: str | None = None,
    job_id: str | None = None,
) -> JobState:
    job_id = job_id or str(uuid4())
    job = JobState(job_id=job_id, title=original_filename, status=JobStatus.queued, progress=0, message="Na fila")
    cancel_event = _register(job)
    background.add_task(_process_file, job_id, uploaded_path, original_filename, preset, provider, keywords, cancel_event)
    return job


def _process_youtube(
    job_id: str,
    url: str,
    preset: PresetType,
    provider: ProviderType,
    force_whisper: bool,
    language: str | None,
    keywords: str | None,
    cancel_event: Event,
) -> None:
    _process(
        job_id,
        preset,
        provider,
        keywords,
        lambda: media_service.ingest_youtube(url, job_id, force_whisper, language, cancel_event),
        cancel_event,
    )


def _process_file(
    job_id: str,
    uploaded_path: Path,
    original_filename: str,
    preset: PresetType,
    provider: ProviderType,
    keywords: str | None,
    cancel_event: Event,
) -> None:
    _process(
        job_id,
        preset,
        provider,
        keywords,
        lambda: media_service.ingest_local_file(uploaded_path, original_filename, job_id, cancel_event),
        cancel_event,
    )


def _process(
    job_id: str,
    preset: PresetType,
    provider: ProviderType,
    keywords: str | None,
    ingest: Any,
    cancel_event: Event,
) -> None:
    started = perf_counter()
    outcome = "error"
    try:
        raise_if_cancelled(cancel_event)
        _set(job_id, status=JobStatus.ingesting, progress=5, message="Obtendo mídia", persist=True)
        ingest_started = perf_counter()
        media = ingest()
        logger.info("job=%s stage=media_ingest elapsed_seconds=%.2f status=completed", job_id, perf_counter() - ingest_started)
        raise_if_cancelled(cancel_event)

        text = media.native_transcript
        language = media.language
        if text is None and media.audio_path:
            _set(job_id, title=media.title, status=JobStatus.transcribing, progress=10, message="Transcrevendo áudio", persist=True)

            def progress(pct: int) -> None:
                _set(job_id, progress=max(10, min(90, 10 + int(pct * 0.8))), message="Transcrevendo áudio")

            text, language = stt_service.transcribe_audio(
                media.audio_path,
                language,
                keywords,
                progress,
                cancel_event,
                job_id,
            )
        raise_if_cancelled(cancel_event)
        if text is None:
            raise RuntimeError("Nenhuma transcrição foi produzida")

        _set(job_id, title=media.title, status=JobStatus.refining, progress=92, message="Refinando transcrição", persist=True)
        refine_started = perf_counter()
        try:
            if text.strip():
                processed, used_provider = llm_service.refine_transcript(text, preset, keywords, provider)
            else:
                processed, used_provider = None, "none"
        finally:
            logger.info("job=%s stage=llm_refinement elapsed_seconds=%.2f", job_id, perf_counter() - refine_started)
        raise_if_cancelled(cancel_event)

        with _JOBS_LOCK:
            raise_if_cancelled(cancel_event)
            record = transcription_repo.create(
                title=media.title,
                source_type=media.source_type.value,
                source_url=media.source_url,
                duration_seconds=media.duration_seconds,
                language=language,
                preset=preset.value,
                raw_transcript=text,
                processed_markdown=processed,
                metadata={
                    "provider": used_provider,
                    "keywords": keywords,
                    "force_whisper": media.source_type.value == "youtube" and media.native_transcript is None,
                    "transcription_empty": not text.strip(),
                },
            )
            _set(
                job_id,
                status=JobStatus.done,
                progress=100,
                message="Concluído",
                transcription_id=str(record["id"]),
                persist=True,
            )
        outcome = "completed"
    except JobCancelled:
        _set(job_id, status=JobStatus.cancelled, message="Transcrição interrompida", persist=True)
        outcome = "cancelled"
    except Exception as exc:
        if cancel_event.is_set():
            _set(job_id, status=JobStatus.cancelled, message="Transcrição interrompida", persist=True)
            outcome = "cancelled"
        else:
            logger.exception("job=%s stage=processing status=error", job_id)
            _set(job_id, status=JobStatus.error, message="Falha ao processar", error=str(exc), persist=True)
    finally:
        for path in TEMP_DIR.glob(f"{job_id}*"):
            try:
                if path.is_file():
                    path.unlink()
            except OSError:
                logger.warning("job=%s temporary_file_cleanup_failed path=%s", job_id, path)
        with _JOBS_LOCK:
            _CANCEL_EVENTS.pop(job_id, None)
        logger.info("job=%s stage=job_total elapsed_seconds=%.2f status=%s", job_id, perf_counter() - started, outcome)


async def stream_jobs_sse() -> Any:
    previous = ""
    while True:
        with _JOBS_LOCK:
            snapshot = list(JOBS.values())
        payload = json.dumps([job.model_dump(mode="json") for job in snapshot], ensure_ascii=False)
        if payload != previous:
            yield f"data: {payload}\n\n"
            previous = payload
        await asyncio.sleep(0.8)
