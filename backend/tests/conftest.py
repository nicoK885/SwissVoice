"""Shared test fixtures.

All audio is generated on the fly (sine tones). No real speech, no network calls and
no model downloads happen in the test suite.
"""

from __future__ import annotations

import io
import math
import os
import struct
import threading
import time
import wave
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import av
import pytest
from fastapi.testclient import TestClient

from swissvoice.audio import CONTAINERS, PreparedAudio
from swissvoice.config import Settings
from swissvoice.main import create_app
from swissvoice.providers import (
    ProviderError,
    ProviderRegistry,
    ProviderResult,
    ProviderStatus,
    TranscriptionProvider,
    TranscriptionRequest,
)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's real credentials and settings out of the tests."""
    for key in list(os.environ):
        if key.startswith("SWISSVOICE_TEST_"):
            continue  # opt-in switches for optional smoke tests
        if key.startswith("SWISSVOICE_") or key == "OPENAI_API_KEY":
            monkeypatch.delenv(key, raising=False)


def make_wav(seconds: float = 1.0, rate: int = 16_000, freq: float = 440.0) -> bytes:
    frames = int(seconds * rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(
            b"".join(
                struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
                for i in range(frames)
            )
        )
    return buf.getvalue()


def encode_audio(wav_bytes: bytes, fmt: str, tmp_path: Path) -> bytes:
    """Encode WAV bytes to webm/opus, mp4/aac or ogg/opus with PyAV."""
    codec, rate = {"webm": ("libopus", 48_000), "ogg": ("libopus", 48_000), "mp4": ("aac", 44_100)}[
        fmt
    ]
    src = tmp_path / "src.wav"
    dst = tmp_path / f"out.{fmt}"
    src.write_bytes(wav_bytes)
    with av.open(str(src)) as inp, av.open(str(dst), "w", format=fmt) as out:
        stream = out.add_stream(codec, rate=rate, layout="mono")
        resampler = av.AudioResampler(
            format=stream.codec_context.format.name, layout="mono", rate=rate
        )
        for frame in inp.decode(audio=0):
            for resampled in resampler.resample(frame):
                for packet in stream.encode(resampled):
                    out.mux(packet)
        for resampled in resampler.resample(None):
            for packet in stream.encode(resampled):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    return dst.read_bytes()


class FakeProvider(TranscriptionProvider):
    """Configurable in-memory provider for API tests."""

    def __init__(
        self,
        provider_id: str = "fake",
        *,
        text: str = "Guten Morgen Zürich",
        error: ProviderError | None = None,
        delay: float = 0.0,
        available: bool = True,
        containers: frozenset[str] = frozenset(CONTAINERS),
        kind: str = "local",
    ) -> None:
        self.id = provider_id
        self.label = f"Fake {provider_id}"
        self.kind = kind  # type: ignore[assignment]
        self.supported_containers = containers
        self._text = text
        self._error = error
        self._delay = delay
        self._available = available
        self.calls: list[tuple[PreparedAudio, TranscriptionRequest]] = []
        self.lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return f"{self.id}-model"

    def status(self) -> ProviderStatus:
        if self._available:
            return ProviderStatus(True)
        return ProviderStatus(False, "missing_credentials", f"{self.id} is not configured.")

    def transcribe(self, audio: PreparedAudio, request: TranscriptionRequest) -> ProviderResult:
        with self.lock:
            self.calls.append((audio, request))
        if self._delay:
            time.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return ProviderResult(text=self._text, model=self.model_name)


@pytest.fixture
def wav_bytes() -> bytes:
    return make_wav(1.0)


@pytest.fixture
def make_settings(tmp_path: Path) -> Callable[..., Settings]:
    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "data_dir": tmp_path / "data",
            "serve_frontend": False,
            "whisper_download_root": tmp_path / "models",
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)  # type: ignore[call-arg]

    return factory


@pytest.fixture
def make_client(
    make_settings: Callable[..., Settings],
) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def factory(
        providers: list[TranscriptionProvider] | None = None, **overrides: Any
    ) -> TestClient:
        settings = make_settings(**overrides)
        registry = ProviderRegistry(providers if providers is not None else [FakeProvider()])
        client = TestClient(create_app(settings, registry))
        client.__enter__()
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.__exit__(None, None, None)


def upload(
    client: TestClient,
    data: bytes,
    *,
    provider: str = "fake",
    filename: str = "recording.wav",
    content_type: str = "audio/wav",
    **form: Any,
) -> Any:
    return client.post(
        "/api/transcriptions",
        files={"audio": (filename, data, content_type)},
        data={"provider": provider, **form},
    )
