from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse

from app.core.config import TEMP_DIR
from app.repositories import transcription_repo
from app.schemas.transcription import (JobState, PresetType, ProviderType,
    TranscriptionDetail, TranscriptionSummary, YoutubeBatchRequest, ReprocessRequest)
from app.services import export_service, job_manager, llm_service

router = APIRouter(prefix="/api")


@router.post("/jobs/youtube", response_model=list[JobState], status_code=202)
def submit_youtube(request: YoutubeBatchRequest, background: BackgroundTasks) -> list[JobState]:
    return [job_manager.enqueue_youtube(background, url, request.preset, request.provider,
        request.force_whisper, request.language, request.keywords) for url in request.urls]


@router.post("/jobs/files", response_model=list[JobState], status_code=202)
async def submit_files(background: BackgroundTasks, files: list[UploadFile] = File(...),
                       preset: PresetType = PresetType.study, provider: ProviderType = ProviderType.auto,
                       keywords: str | None = None) -> list[JobState]:
    jobs: list[JobState] = []
    for upload in files:
        job_id = str(uuid4())
        uploaded_path = TEMP_DIR / f"{job_id}_upload{Path(upload.filename or 'media').suffix}"
        try:
            uploaded_path.write_bytes(await upload.read())
            job = job_manager.enqueue_file(
                background,
                uploaded_path,
                upload.filename or "Arquivo local",
                preset,
                provider,
                keywords,
                job_id=job_id,
            )
            jobs.append(job)
        except Exception:
            uploaded_path.unlink(missing_ok=True)
            raise
        finally:
            await upload.close()
    return jobs


@router.get("/jobs/stream")
async def jobs_stream() -> StreamingResponse:
    return StreamingResponse(job_manager.stream_jobs_sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/jobs/{job_id}/cancel", response_model=JobState)
def cancel_job(job_id: str) -> JobState:
    try:
        return job_manager.cancel_job(job_id)
    except job_manager.JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job não encontrado") from exc
    except job_manager.JobNotCancellableError as exc:
        raise HTTPException(status_code=409, detail="Job já está cancelando ou foi concluído") from exc


@router.get("/transcriptions", response_model=list[TranscriptionSummary])
def list_transcriptions(search: str | None = None, preset: str | None = Query(default="all")) -> list[dict[str, Any]]:
    return transcription_repo.list_all(search, preset)


@router.get("/transcriptions/{item_id}", response_model=TranscriptionDetail)
def get_transcription(item_id: str) -> dict[str, Any]:
    item = transcription_repo.get_by_id(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Transcrição não encontrada")
    return item


@router.post("/transcriptions/{item_id}/reprocess", response_model=TranscriptionDetail)
def reprocess_transcription(item_id: str, request: ReprocessRequest) -> dict[str, Any]:
    item = transcription_repo.get_by_id(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Transcrição não encontrada")
    processed, used_provider = llm_service.refine_transcript(item["raw_transcript"], request.preset, None, request.provider)
    updated = transcription_repo.update_processed(item_id, processed or "", {"provider": used_provider, "preset": request.preset.value})
    if updated is None:
        raise HTTPException(status_code=404, detail="Transcrição não encontrada")
    return updated


@router.delete("/transcriptions/{item_id}", status_code=204)
def delete_transcription(item_id: str) -> Response:
    if not transcription_repo.delete_by_id(item_id):
        raise HTTPException(status_code=404, detail="Transcrição não encontrada")
    return Response(status_code=204)


@router.get("/transcriptions/{item_id}/export/{fmt}")
def export_transcription(item_id: str, fmt: str) -> Response:
    item = transcription_repo.get_by_id(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Transcrição não encontrada")
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in item["title"]).strip("_") or "transcription"
    if fmt == "md":
        return Response(export_service.to_markdown(item), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{safe_name}.md"'})
    if fmt == "txt":
        return Response(export_service.to_txt(item), media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{safe_name}.txt"'})
    if fmt == "pdf":
        return Response(export_service.to_pdf(item), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'})
    raise HTTPException(status_code=400, detail="Formato inválido. Use md, txt ou pdf")
