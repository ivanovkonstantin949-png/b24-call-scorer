import asyncio
import logging
import os
import tempfile

from config import (
    LOCAL_WHISPER_BEAM,
    LOCAL_WHISPER_COMPUTE,
    LOCAL_WHISPER_DEVICE,
    LOCAL_WHISPER_MODEL,
    LOCAL_WHISPER_VAD,
)

logger = logging.getLogger(__name__)

# Сериализуем транскрибацию: на 2-ядерном VPS параллельные whisper-джобы
# (наложение запросов от вебхука/batch) исчерпывают RAM/CPU и вешают весь бокс.
_MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT_TRANSCRIBE", "1"))
_CPU_THREADS = int(os.environ.get("LOCAL_WHISPER_CPU_THREADS", "2"))
_sem = asyncio.Semaphore(_MAX_CONCURRENT)

# Локальная транскрибация через faster-whisper (CPU, int8, без API — как в Jarvis).
# OpenRouter не поддерживает /audio/transcriptions, поэтому платный API не используем.
_model = None


def _get_model():
    """Лениво загружает и кэширует WhisperModel (синглтон на процесс)."""
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        logger.info(
            "Загрузка faster-whisper '%s' (%s/%s)…",
            LOCAL_WHISPER_MODEL,
            LOCAL_WHISPER_DEVICE,
            LOCAL_WHISPER_COMPUTE,
        )
        _model = WhisperModel(
            LOCAL_WHISPER_MODEL,
            device=LOCAL_WHISPER_DEVICE,
            compute_type=LOCAL_WHISPER_COMPUTE,
            cpu_threads=_CPU_THREADS,
        )
    return _model


def _transcribe_sync(audio_bytes: bytes, suffix: str) -> str:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
        tf.write(audio_bytes)
        path = tf.name
    try:
        segments, _info = _get_model().transcribe(
            path,
            language="ru",
            beam_size=LOCAL_WHISPER_BEAM,
            vad_filter=LOCAL_WHISPER_VAD,
        )
        return " ".join(s.text.strip() for s in segments).strip()
    finally:
        os.unlink(path)


async def transcribe_bytes(audio_bytes: bytes, filename: str = "audio.mp3") -> str:
    """Транскрибирует аудио байты локально через faster-whisper.

    Блокирующий вызов модели выносим в отдельный поток, чтобы не вешать event loop.
    """
    suffix = os.path.splitext(filename)[1] or ".mp3"
    async with _sem:  # не более _MAX_CONCURRENT транскрибаций одновременно
        try:
            return await asyncio.to_thread(_transcribe_sync, audio_bytes, suffix)
        except Exception as e:  # noqa: BLE001 — единый обработчик
            raise RuntimeError(f"Whisper (local) error: {e}") from e
