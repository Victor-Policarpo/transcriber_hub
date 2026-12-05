from threading import Event


class JobCancelled(Exception):
    """Raised when a background transcription has been cancelled."""


def raise_if_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelled("Transcrição cancelada")
