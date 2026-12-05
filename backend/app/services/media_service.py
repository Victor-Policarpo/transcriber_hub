from dataclasses import dataclass
import logging
from pathlib import Path
import re
import subprocess
from threading import Event
from time import perf_counter, sleep
from typing import Any

from youtube_transcript_api import YouTubeTranscriptApi
import yt_dlp

from app.core.config import TEMP_DIR
from app.schemas.transcription import SourceType
from app.services.cancellation import JobCancelled, raise_if_cancelled

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MediaIngestResult:
    title: str
    source_type: SourceType
    source_url: str | None
    audio_path: Path | None
    native_transcript: str | None
    duration_seconds: int | None
    language: str | None


def _video_id(url: str) -> str:
    match = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/|/v/)([\w-]{11})", url)
    if not match:
        raise ValueError("URL do YouTube inválida.")
    return match.group(1)


def _build_language_candidates(preferred_lang: str | None) -> list[str]:
    if not preferred_lang:
        return ["pt", "pt-BR", "en", "es"]

    lang = preferred_lang.strip()
    candidates = [lang]
    if lang.lower() == "pt":
        candidates.append("pt-BR")
    elif lang.lower() == "pt-br":
        candidates.append("pt")
    return candidates


def _transcript_text(video_id: str, preferred_lang: str | None) -> tuple[str, str] | None:
    languages = _build_language_candidates(preferred_lang)
    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=languages)
        snippets = getattr(fetched, "snippets", fetched)
        text = " ".join(
            str(item.text).strip() for item in snippets if getattr(item, "text", None)
        ).strip()
        if not text:
            return None
        detected_lang = str(getattr(fetched, "language_code", languages[0]))
        return text, detected_lang
    except Exception:
        return None


def _run_cancellable(
    command: list[str],
    cancel_event: Event | None,
    *,
    job_id: str,
    stage: str,
) -> subprocess.CompletedProcess[str]:
    raise_if_cancelled(cancel_event)
    started = perf_counter()
    status = "completed"
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        while process.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.communicate()
                raise JobCancelled("Transcrição cancelada durante extração de mídia")
            sleep(0.1)

        stdout, stderr = process.communicate()
        raise_if_cancelled(cancel_event)
        result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        if process.returncode:
            raise subprocess.CalledProcessError(
                process.returncode,
                command,
                output=stdout,
                stderr=stderr,
            )
        return result
    except JobCancelled:
        status = "cancelled"
        raise
    except Exception:
        status = "error"
        raise
    finally:
        logger.info(
            "job=%s stage=%s elapsed_seconds=%.2f status=%s",
            job_id,
            stage,
            perf_counter() - started,
            status,
        )


def _extract_wav(source: Path, wav_path: Path, job_id: str, cancel_event: Event | None) -> None:
    try:
        _run_cancellable(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(source),
                "-vn",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(wav_path),
            ],
            cancel_event,
            job_id=job_id,
            stage="ffmpeg_extraction",
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()[-1:]
        msg = detail[0] if detail else "erro desconhecido no ffmpeg"
        raise RuntimeError(f"Falha ao converter mídia com ffmpeg: {msg}") from exc


def ingest_youtube(
    url: str,
    job_id: str,
    force_whisper: bool = False,
    preferred_lang: str | None = None,
    cancel_event: Event | None = None,
) -> MediaIngestResult:
    raise_if_cancelled(cancel_event)
    video_id = _video_id(url)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    info_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
    }

    with yt_dlp.YoutubeDL(info_opts) as ydl:  # type: ignore[arg-type]
        info: dict[str, Any] = ydl.extract_info(url, download=False) or {} # type: ignore[arg-type]
    raise_if_cancelled(cancel_event)

    title = str(info.get("title") or video_id)
    raw_duration = info.get("duration")
    duration = int(raw_duration) if isinstance(raw_duration, (int, float)) else None

    if not force_whisper:
        transcript = _transcript_text(video_id, preferred_lang)
        raise_if_cancelled(cancel_event)
        if transcript:
            text, language = transcript
            return MediaIngestResult(
                title=title,
                source_type=SourceType.youtube,
                source_url=url,
                audio_path=None,
                native_transcript=text,
                duration_seconds=duration,
                language=language,
            )

    wav_path = TEMP_DIR / f"{job_id}.wav"
    source_template = str(TEMP_DIR / f"{job_id}.%(ext)s")

    def check_download_cancel(_progress: dict[str, Any]) -> None:
        raise_if_cancelled(cancel_event)

    download_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": "bestaudio/best",
        "outtmpl": source_template,
        "progress_hooks": [check_download_cancel],
    }

    with yt_dlp.YoutubeDL(download_opts) as ydl:  # type: ignore[arg-type]
        ydl.download([url])
    raise_if_cancelled(cancel_event)

    downloaded_media = [path for path in TEMP_DIR.glob(f"{job_id}.*") if path != wav_path]
    if not downloaded_media:
        raise FileNotFoundError(f"Falha ao baixar mídia do YouTube para o job {job_id}.")
    _extract_wav(downloaded_media[0], wav_path, job_id, cancel_event)

    return MediaIngestResult(
        title=title,
        source_type=SourceType.youtube,
        source_url=url,
        audio_path=wav_path,
        native_transcript=None,
        duration_seconds=duration,
        language=preferred_lang,
    )


def ingest_local_file(
    uploaded_path: Path,
    original_filename: str,
    job_id: str,
    cancel_event: Event | None = None,
) -> MediaIngestResult:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    wav_path = TEMP_DIR / f"{job_id}_clean.wav"
    _extract_wav(uploaded_path, wav_path, job_id, cancel_event)

    try:
        probe = _run_cancellable(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(wav_path),
            ],
            cancel_event,
            job_id=job_id,
            stage="ffprobe",
        )
        raw_duration = probe.stdout.strip()
        duration = int(float(raw_duration)) if raw_duration else None
    except (subprocess.CalledProcessError, ValueError):
        duration = None

    return MediaIngestResult(
        title=Path(original_filename).stem or "Arquivo local",
        source_type=SourceType.local_file,
        source_url=None,
        audio_path=wav_path,
        native_transcript=None,
        duration_seconds=duration,
        language=None,
    )
