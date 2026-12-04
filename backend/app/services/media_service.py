from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
from typing import Any

from youtube_transcript_api import YouTubeTranscriptApi
import yt_dlp

from app.core.config import TEMP_DIR
from app.schemas.transcription import SourceType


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


def ingest_youtube(
    url: str,
    job_id: str,
    force_whisper: bool = False,
    preferred_lang: str | None = None,
) -> MediaIngestResult:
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

    title = str(info.get("title") or video_id)
    raw_duration = info.get("duration")
    duration = int(raw_duration) if isinstance(raw_duration, (int, float)) else None

    if not force_whisper:
        transcript = _transcript_text(video_id, preferred_lang)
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
    download_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": "bestaudio/best",
        "outtmpl": str(TEMP_DIR / f"{job_id}.%(ext)s"),
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
                "preferredquality": "0",
            }
        ],
        "postprocessor_args": ["-ar", "16000", "-ac", "1"],
    }

    with yt_dlp.YoutubeDL(download_opts) as ydl:  # type: ignore[arg-type]
        ydl.download([url])

    if not wav_path.exists():
        raise FileNotFoundError(f"Falha ao extrair áudio WAV do YouTube para o job {job_id}.")

    return MediaIngestResult(
        title=title,
        source_type=SourceType.youtube,
        source_url=url,
        audio_path=wav_path,
        native_transcript=None,
        duration_seconds=duration,
        language=preferred_lang,
    )


def ingest_local_file(uploaded_path: Path, original_filename: str, job_id: str) -> MediaIngestResult:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    wav_path = TEMP_DIR / f"{job_id}_clean.wav"

    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(uploaded_path),
                "-vn",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(wav_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()[-1:]
        msg = detail[0] if detail else "erro desconhecido no ffmpeg"
        raise RuntimeError(f"Falha ao converter mídia local com ffmpeg: {msg}") from exc

    try:
        probe = subprocess.run(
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
            check=True,
            capture_output=True,
            text=True,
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