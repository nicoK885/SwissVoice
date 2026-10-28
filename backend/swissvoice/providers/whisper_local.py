"""Local Whisper provider based on faster-whisper (CTranslate2).

The model is never downloaded implicitly: it is resolved from the local cache only
(`swissvoice download-model` fetches it explicitly) and loaded lazily on the first
transcription. Inference is CPU-bound, so calls are serialised.

Audio is decoded by SwissVoice (PyAV, 16 kHz mono float32) and passed to
faster-whisper as an array. faster-whisper 1.2.1's own file decoder calls
`av.open(..., metadata_errors=...)`, which current PyAV releases no longer accept.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..audio import CONTAINERS, PreparedAudio, decode_pcm16_mono
from ..config import Settings
from .base import (
    OutputStyle,
    ProviderError,
    ProviderResult,
    ProviderStatus,
    TranscriptionProvider,
    TranscriptionRequest,
)

logger = logging.getLogger("swissvoice.providers.whisper")

# huggingface_hub is only used to locate cached weights; keep it quiet and offline.
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

ModelLocator = Callable[[Settings], str | None]
ModelFactory = Callable[[str, Settings], Any]
AudioLoader = Callable[[Path], Any]

WHISPER_SAMPLE_RATE = 16_000


def load_audio_array(path: Path) -> Any:
    """Decode audio to the float32 mono 16 kHz array faster-whisper expects."""
    import numpy as np

    pcm = decode_pcm16_mono(path, WHISPER_SAMPLE_RATE)
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def dependency_installed() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def locate_model(settings: Settings, *, allow_download: bool = False) -> str | None:
    """Return a local path to the CTranslate2 model, or None if it is not installed.

    `whisper_model` may be a faster-whisper size name (e.g. `small`), a Hugging Face
    repository id of a CTranslate2 model, or a path to a local model directory.
    """
    name = settings.whisper_model
    candidate = Path(name)
    if candidate.is_dir():
        return str(candidate) if (candidate / "model.bin").exists() else None
    if not dependency_installed():
        return None
    from faster_whisper.utils import download_model

    try:
        return str(
            download_model(
                name,
                local_files_only=not allow_download,
                cache_dir=str(settings.whisper_download_root),
            )
        )
    except Exception as exc:
        if allow_download:
            raise
        logger.debug("whisper_model_not_cached", extra={"error_type": type(exc).__name__})
        return None


def _default_model_factory(path: str, settings: Settings) -> Any:
    from faster_whisper import WhisperModel

    return WhisperModel(
        path,
        device=settings.whisper_device,
        compute_type=settings.whisper_compute_type,
        cpu_threads=settings.whisper_cpu_threads,
        local_files_only=True,
    )


class LocalWhisperProvider(TranscriptionProvider):
    id = "whisper_local"
    kind = "local"
    # PyAV (bundled with faster-whisper) decodes every container we accept.
    supported_containers = frozenset(CONTAINERS)
    supports_context_hint = True

    def __init__(
        self,
        settings: Settings,
        *,
        model_locator: ModelLocator | None = None,
        model_factory: ModelFactory | None = None,
        audio_loader: AudioLoader | None = None,
    ) -> None:
        self._settings = settings
        self._locate = model_locator or locate_model
        self._factory = model_factory or _default_model_factory
        self._load_audio = audio_loader or load_audio_array
        self._model: Any = None
        self._model_path: str | None = None
        self._load_lock = threading.Lock()
        self._run_lock = threading.Lock()
        self.label = f"Local Whisper ({settings.whisper_model})"

    @property
    def model_name(self) -> str:
        return f"faster-whisper/{self._settings.whisper_model}"

    def status(self) -> ProviderStatus:
        if not self._settings.whisper_enabled:
            return ProviderStatus(False, "disabled", "Local Whisper is disabled in the settings.")
        if self._model is not None:
            return ProviderStatus(available=True)
        if not Path(self._settings.whisper_model).is_dir() and not dependency_installed():
            return ProviderStatus(
                False,
                "missing_dependency",
                "faster-whisper is not installed. Run: uv sync --extra local",
            )
        if self._model_path is None:
            self._model_path = self._locate(self._settings)
        if self._model_path is None:
            return ProviderStatus(
                False,
                "model_not_installed",
                f"Whisper model '{self._settings.whisper_model}' is not downloaded. "
                f"Run: uv run swissvoice download-model {self._settings.whisper_model}",
            )
        return ProviderStatus(available=True)

    def _ensure_model(self) -> Any:
        with self._load_lock:
            if self._model is not None:
                return self._model
            status = self.status()
            if not status.available or self._model_path is None:
                raise ProviderError(
                    "provider_unavailable",
                    status.detail or "Local Whisper is unavailable.",
                    http_status=503,
                )
            started = time.perf_counter()
            try:
                self._model = self._factory(self._model_path, self._settings)
            except Exception as exc:
                logger.exception("whisper_model_load_failed")
                raise ProviderError(
                    "provider_model_load_failed",
                    "The local Whisper model could not be loaded. Check the server log.",
                    http_status=503,
                ) from exc
            logger.info(
                "whisper_model_loaded",
                extra={
                    "model": self._settings.whisper_model,
                    "load_ms": round((time.perf_counter() - started) * 1000),
                },
            )
            return self._model

    def build_prompt(self, request: TranscriptionRequest) -> str:
        if request.output_style is OutputStyle.SWISS_GERMAN:
            prompt = self._settings.whisper_prompt_swiss_german
        else:
            prompt = self._settings.whisper_prompt_standard_german
        if request.context_hint:
            prompt = f"{prompt} Mögliche Begriffe: {request.context_hint}"
        return prompt

    def transcribe(self, audio: PreparedAudio, request: TranscriptionRequest) -> ProviderResult:
        model = self._ensure_model()
        samples = self._load_audio(audio.path)
        with self._run_lock:
            try:
                segments, info = model.transcribe(
                    samples,
                    language=request.language or None,
                    task="transcribe",
                    beam_size=self._settings.whisper_beam_size,
                    vad_filter=self._settings.whisper_vad_filter,
                    initial_prompt=self.build_prompt(request),
                    condition_on_previous_text=False,
                )
                # `segments` is a lazy generator: decoding happens while iterating.
                text = " ".join(segment.text.strip() for segment in segments).strip()
            except ProviderError:
                raise
            except Exception as exc:
                logger.exception("whisper_transcription_failed")
                raise ProviderError(
                    "provider_error", "Local Whisper failed to transcribe the audio."
                ) from exc
        return ProviderResult(
            text=text,
            model=self.model_name,
            detected_language=getattr(info, "language", None),
            metadata={
                "language_probability": getattr(info, "language_probability", None),
                "device": self._settings.whisper_device,
                "compute_type": self._settings.whisper_compute_type,
            },
        )
