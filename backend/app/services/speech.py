"""Speech-to-text for the mic buttons: a local Whisper model, no browser speech service needed.

The browser records audio (MediaRecorder, webm/opus or mp4); faster-whisper decodes it with
its bundled ffmpeg (PyAV) and transcribes on the CPU. The model loads on first use.
"""

import asyncio
import io
import logging
from functools import lru_cache

from app.core.config import get_settings

log = logging.getLogger(__name__)


@lru_cache
def _model():
    from faster_whisper import WhisperModel

    settings = get_settings()
    log.info("loading whisper model %s", settings.stt_model)
    return WhisperModel(settings.stt_model, device="cpu", compute_type="int8")


def warm_up() -> None:
    try:
        _model()
    except Exception:  # transcription then fails per request with a clear error
        log.exception("whisper model could not be loaded")


def _transcribe(data: bytes, language: str | None, hint: str = "") -> str:
    segments, _ = _model().transcribe(
        io.BytesIO(data), language=language, beam_size=1, vad_filter=True, initial_prompt=hint or None
    )
    return " ".join(s.text.strip() for s in segments).strip()


async def transcribe(data: bytes, language: str | None = None, hint: str = "") -> str:
    """hint: course vocabulary (concept titles) so names like "Dijkstra" are spelled right."""
    return await asyncio.to_thread(_transcribe, data, language, hint)
