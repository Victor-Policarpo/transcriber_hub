from collections.abc import Callable, Mapping
import logging
import os
from pathlib import Path
from threading import Event, Lock
from time import perf_counter
from typing import Any

import av

_av_open = av.open


def _av_open_compatible(*args: Any, **kwargs: Any) -> Any:
    try:
        return _av_open(*args, **kwargs)
    except TypeError as exc:
        if "metadata_errors" not in kwargs or "metadata_errors" not in str(exc):
            raise
        compatible_kwargs = dict(kwargs)
        metadata_errors = compatible_kwargs.pop("metadata_errors")
        raw_options = compatible_kwargs.get("options")
        options: dict[str, Any] = dict(raw_options) if isinstance(raw_options, Mapping) else {}
        options.setdefault("metadata_errors", metadata_errors)
        compatible_kwargs["options"] = options
        return _av_open(*args, **compatible_kwargs)


if av.open is not _av_open_compatible:
    av.open = _av_open_compatible  # type: ignore[assignment]

from faster_whisper import WhisperModel  # noqa: E402

from app.core.config import WHISPER_MODEL  # noqa: E402
from app.services.cancellation import JobCancelled, raise_if_cancelled  # noqa: E402

_model: WhisperModel | None = None
_model_lock = Lock()
logger = logging.getLogger(__name__)


def _available_cpu_threads() -> int:
    process_cpu_count = getattr(os, "process_cpu_count", os.cpu_count)
    return process_cpu_count() or os.cpu_count() or 1


def _get_model() -> WhisperModel:
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                device = "cpu"
                _model = WhisperModel(
                    WHISPER_MODEL,
                    device=device,
                    compute_type="int8" if device == "cpu" else "default",
                    cpu_threads=_available_cpu_threads(),
                )
    return _model


def transcribe_audio(
    audio_path: Path,
    language: str | None = None,
    context_keywords: str | None = None,
    on_progress: Callable[[int], None] | None = None,
    cancel_event: Event | None = None,
    job_id: str | None = None,
) -> tuple[str, str]:
    started = perf_counter()
    outcome = "completed"
    try:
        raise_if_cancelled(cancel_event)
        model = _get_model()
        # Model loading can take a while on a cold start. Recheck before starting
        # inference so a cancellation requested during initialization never burns CPU.
        raise_if_cancelled(cancel_event)
        segments, info = model.transcribe(
            str(audio_path),
            language=language,
            initial_prompt=context_keywords or None,
            beam_size=2,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
        )

        texts: list[str] = []
        duration = float(info.duration or 0)
        last_pct = -1

        for segment in segments:
            raise_if_cancelled(cancel_event)
            cleaned = segment.text.strip()
            if cleaned:
                texts.append(cleaned)

            pct = min(100, int(segment.end / duration * 100)) if duration > 0 else 100
            if on_progress and pct != last_pct:
                on_progress(pct)
                last_pct = pct

        raise_if_cancelled(cancel_event)
        if on_progress and last_pct < 100:
            on_progress(100)
        return " ".join(texts), str(info.language)
    except JobCancelled:
        outcome = "cancelled"
        raise
    except Exception:
        outcome = "error"
        raise
    finally:
        logger.info(
            "job=%s stage=faster_whisper elapsed_seconds=%.2f status=%s",
            job_id or "unknown",
            perf_counter() - started,
            outcome,
        )
