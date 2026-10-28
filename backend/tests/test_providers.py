"""Provider adapter tests. External APIs and models are always mocked."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import openai
import pytest
from conftest import make_wav

from swissvoice.audio import PreparedAudio
from swissvoice.providers import (
    OutputStyle,
    ProviderError,
    TranscriptionRequest,
    build_registry,
)
from swissvoice.providers.fixture import FixtureProvider
from swissvoice.providers.openai_provider import OpenAIProvider
from swissvoice.providers.whisper_local import LocalWhisperProvider, locate_model

STANDARD = TranscriptionRequest(OutputStyle.STANDARD_GERMAN, "de")
DIALECT = TranscriptionRequest(OutputStyle.SWISS_GERMAN, "de", context_hint="SBB; Zürich HB")


@pytest.fixture
def audio(tmp_path: Path) -> PreparedAudio:
    path = tmp_path / "upload.webm"
    path.write_bytes(b"fake-webm-bytes")
    return PreparedAudio(path, "webm", 15, 1.0, 48_000, 1, "opus")


class FakeTranscriptions:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.result


def fake_client(transcriptions: FakeTranscriptions) -> Any:
    return SimpleNamespace(audio=SimpleNamespace(transcriptions=transcriptions))


def openai_provider(make_settings, transcriptions: FakeTranscriptions, **overrides):
    settings = make_settings(openai_api_key="sk-test-not-real-0000", **overrides)
    return OpenAIProvider(settings, client_factory=lambda _s: fake_client(transcriptions))


# --- OpenAI -----------------------------------------------------------------


def test_openai_unavailable_without_key(make_settings, audio) -> None:
    provider = OpenAIProvider(make_settings())
    status = provider.status()
    assert not status.available
    assert status.reason == "missing_credentials"
    with pytest.raises(ProviderError) as exc:
        provider.transcribe(audio, STANDARD)
    assert exc.value.http_status == 503


def test_openai_request_parameters(make_settings, audio) -> None:
    usage = SimpleNamespace(type="tokens", total_tokens=42)
    calls = FakeTranscriptions(SimpleNamespace(text="  Guten Tag.  ", usage=usage))
    provider = openai_provider(make_settings, calls)
    assert provider.status().available

    result = provider.transcribe(audio, STANDARD)
    assert result.text == "Guten Tag."
    assert result.model == "gpt-4o-transcribe"
    assert result.metadata == {"usage_type": "tokens", "usage_total_tokens": 42}

    kwargs = calls.kwargs
    assert kwargs["model"] == "gpt-4o-transcribe"
    assert kwargs["response_format"] == "json"
    assert kwargs["language"] == "de"
    assert kwargs["temperature"] == 0
    filename, content, content_type = kwargs["file"]
    assert filename == "recording.webm"
    assert content == b"fake-webm-bytes"
    assert content_type == "audio/webm"
    assert "Hochdeutsch" in kwargs["prompt"]


def test_openai_dialect_prompt_and_context_hint(make_settings, audio) -> None:
    calls = FakeTranscriptions(SimpleNamespace(text="Grüezi", usage=None))
    provider = openai_provider(make_settings, calls, openai_model="gpt-4o-mini-transcribe")
    provider.transcribe(audio, DIALECT)
    assert calls.kwargs["model"] == "gpt-4o-mini-transcribe"
    assert "Schwiizerdütsch" in calls.kwargs["prompt"]
    assert "SBB; Zürich HB" in calls.kwargs["prompt"]


def test_openai_omits_language_for_auto_detect(make_settings, audio) -> None:
    calls = FakeTranscriptions(SimpleNamespace(text="x", usage=None))
    openai_provider(make_settings, calls).transcribe(
        audio, TranscriptionRequest(OutputStyle.STANDARD_GERMAN, None)
    )
    assert "language" not in calls.kwargs


_REQUEST = httpx2.Request("POST", "https://api.openai.com/v1/audio/transcriptions")


def _status_error(cls: type[openai.APIStatusError], status: int) -> openai.APIStatusError:
    return cls("upstream", response=httpx2.Response(status, request=_REQUEST), body=None)


@pytest.mark.parametrize(
    ("error", "code", "http_status", "retryable"),
    [
        (_status_error(openai.RateLimitError, 429), "provider_rate_limited", 429, True),
        (_status_error(openai.AuthenticationError, 401), "provider_auth_failed", 502, False),
        (
            _status_error(openai.PermissionDeniedError, 403),
            "provider_permission_denied",
            502,
            False,
        ),
        (_status_error(openai.BadRequestError, 400), "provider_rejected_request", 502, False),
        (_status_error(openai.InternalServerError, 500), "provider_error", 502, True),
        (openai.APITimeoutError(request=_REQUEST), "provider_timeout", 504, True),
        (openai.APIConnectionError(request=_REQUEST), "provider_unreachable", 502, True),
    ],
)
def test_openai_error_mapping(make_settings, audio, error, code, http_status, retryable) -> None:
    provider = openai_provider(make_settings, FakeTranscriptions(error=error))
    with pytest.raises(ProviderError) as exc:
        provider.transcribe(audio, STANDARD)
    assert exc.value.code == code
    assert exc.value.http_status == http_status
    assert exc.value.retryable is retryable
    assert "sk-test" not in exc.value.message


def test_openai_unexpected_response(make_settings, audio) -> None:
    provider = openai_provider(make_settings, FakeTranscriptions(SimpleNamespace(foo=1)))
    with pytest.raises(ProviderError) as exc:
        provider.transcribe(audio, STANDARD)
    assert exc.value.code == "provider_error"


def test_openai_default_client_uses_settings(make_settings) -> None:
    from swissvoice.providers.openai_provider import _default_client

    settings = make_settings(
        openai_api_key="sk-test-not-real-0000", provider_timeout_seconds=12, openai_max_retries=1
    )
    client = _default_client(settings)
    assert client.max_retries == 1
    assert client.timeout == 12


# --- Local Whisper ------------------------------------------------------------


class FakeWhisperModel:
    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def transcribe(self, audio: Any, **kwargs: Any):
        self.kwargs = {"audio": audio, **kwargs}
        segments = (SimpleNamespace(text=t) for t in [" Guten", " Morgen. "])
        return segments, SimpleNamespace(language="de", language_probability=0.97)


def test_whisper_disabled(make_settings) -> None:
    status = LocalWhisperProvider(make_settings(whisper_enabled=False)).status()
    assert (status.available, status.reason) == (False, "disabled")


def test_whisper_missing_dependency(make_settings, monkeypatch) -> None:
    import swissvoice.providers.whisper_local as module

    monkeypatch.setattr(module, "dependency_installed", lambda: False)
    status = LocalWhisperProvider(make_settings()).status()
    assert (status.available, status.reason) == (False, "missing_dependency")
    assert "uv sync --extra local" in status.detail


def test_whisper_model_not_installed(make_settings, audio) -> None:
    provider = LocalWhisperProvider(make_settings(), model_locator=lambda _s: None)
    status = provider.status()
    assert (status.available, status.reason) == (False, "model_not_installed")
    assert "download-model small" in status.detail
    with pytest.raises(ProviderError) as exc:
        provider.transcribe(audio, STANDARD)
    assert exc.value.http_status == 503


def test_whisper_loads_lazily_once(make_settings, audio) -> None:
    created: list[str] = []
    model = FakeWhisperModel()

    def factory(path: str, _settings) -> FakeWhisperModel:
        created.append(path)
        return model

    provider = LocalWhisperProvider(
        make_settings(whisper_beam_size=3),
        model_locator=lambda _s: "/models/small",
        model_factory=factory,
        audio_loader=lambda path: f"samples:{path.name}",
    )
    assert provider.status().available
    assert created == []  # status checks never load the model

    result = provider.transcribe(audio, DIALECT)
    provider.transcribe(audio, STANDARD)
    assert created == ["/models/small"]
    assert result.text == "Guten Morgen."
    assert result.detected_language == "de"
    assert model.kwargs["audio"] == "samples:upload.webm"
    assert model.kwargs["beam_size"] == 3
    assert model.kwargs["language"] == "de"
    assert model.kwargs["task"] == "transcribe"
    assert "Hochdeutsch" in model.kwargs["initial_prompt"]


def test_whisper_dialect_prompt(make_settings, audio) -> None:
    model = FakeWhisperModel()
    provider = LocalWhisperProvider(
        make_settings(),
        model_locator=lambda _s: "/m",
        model_factory=lambda _p, _s: model,
        audio_loader=lambda _p: [0.0],
    )
    provider.transcribe(audio, DIALECT)
    assert "Schwiizerdütsch" in model.kwargs["initial_prompt"]
    assert "SBB" in model.kwargs["initial_prompt"]


def test_whisper_load_failure(make_settings, audio) -> None:
    def broken(_path, _settings):
        raise RuntimeError("bad weights")

    provider = LocalWhisperProvider(
        make_settings(), model_locator=lambda _s: "/m", model_factory=broken
    )
    with pytest.raises(ProviderError) as exc:
        provider.transcribe(audio, STANDARD)
    assert exc.value.code == "provider_model_load_failed"


def test_whisper_inference_failure(make_settings, audio) -> None:
    class Exploding:
        def transcribe(self, *_a, **_k):
            raise RuntimeError("boom")

    provider = LocalWhisperProvider(
        make_settings(),
        model_locator=lambda _s: "/m",
        model_factory=lambda _p, _s: Exploding(),
        audio_loader=lambda _p: [0.0],
    )
    with pytest.raises(ProviderError) as exc:
        provider.transcribe(audio, STANDARD)
    assert exc.value.code == "provider_error"


def test_load_audio_array_decodes_to_16k_float32(tmp_path: Path) -> None:
    np = pytest.importorskip("numpy")
    from conftest import encode_audio

    from swissvoice.providers.whisper_local import load_audio_array

    path = tmp_path / "clip.webm"
    path.write_bytes(encode_audio(make_wav(1.0, rate=22_050), "webm", tmp_path))
    samples = load_audio_array(path)
    assert samples.dtype == np.float32
    assert len(samples) == pytest.approx(16_000, rel=0.05)
    assert 0.1 < float(np.abs(samples).max()) <= 1.0


def test_locate_model_never_downloads_implicitly(make_settings, monkeypatch) -> None:
    import faster_whisper.utils

    seen: dict[str, Any] = {}

    def fake_download(name, local_files_only=False, cache_dir=None, **_kw):
        seen.update(name=name, local_files_only=local_files_only, cache_dir=cache_dir)
        raise FileNotFoundError("not cached")

    monkeypatch.setattr(faster_whisper.utils, "download_model", fake_download)
    settings = make_settings(whisper_model="small")
    assert locate_model(settings) is None
    assert seen["local_files_only"] is True
    assert seen["cache_dir"] == str(settings.whisper_download_root)


def test_locate_model_accepts_local_directory(make_settings, tmp_path: Path) -> None:
    model_dir = tmp_path / "my-swiss-model"
    model_dir.mkdir()
    assert locate_model(make_settings(whisper_model=str(model_dir))) is None
    (model_dir / "model.bin").write_bytes(b"")
    assert locate_model(make_settings(whisper_model=str(model_dir))) == str(model_dir)


# --- Registry & fixtures --------------------------------------------------------


def test_registry_excludes_fixtures_by_default(make_settings) -> None:
    ids = [p.id for p in build_registry(make_settings()).all()]
    assert ids == ["openai", "whisper_local"]


def test_fixture_providers_are_labelled(make_settings, audio) -> None:
    providers = build_registry(make_settings(enable_fixture_providers=True)).all()
    fixtures = [p for p in providers if isinstance(p, FixtureProvider)]
    assert [p.id for p in fixtures] == ["fixture_a", "fixture_b"]
    assert all("not real recognition" in p.label for p in fixtures)
    assert all(p.kind == "fixture" for p in fixtures)
    result = fixtures[0].transcribe(audio, DIALECT)
    assert result.metadata == {"fixture": True}


@pytest.mark.parametrize(
    ("container", "codec"), [("wav", "pcm_s16le"), ("webm", "opus"), ("mp4", "aac")]
)
def test_real_whisper_smoke_if_model_present(
    make_settings, tmp_path: Path, container: str, codec: str
) -> None:
    """Real faster-whisper model on the containers browsers send (Chrome: WebM, Safari: MP4).

    Regression test for faster-whisper 1.2.1's own decoder, which fails with PyAV 19.
    Runs only when SWISSVOICE_TEST_WHISPER_MODEL_PATH points at a downloaded
    CTranslate2 model directory; it never downloads anything.
    """
    import os

    from conftest import encode_audio

    model = os.environ.get("SWISSVOICE_TEST_WHISPER_MODEL_PATH")
    if not model:
        pytest.skip("set SWISSVOICE_TEST_WHISPER_MODEL_PATH to run the real-model smoke test")
    wav = make_wav(1.0)
    data = wav if container == "wav" else encode_audio(wav, container, tmp_path)
    path = tmp_path / f"tone.{container}"
    path.write_bytes(data)
    provider = LocalWhisperProvider(make_settings(whisper_model=model))
    audio = PreparedAudio(path, container, len(data), 1.0, 16_000, 1, codec)
    result = provider.transcribe(audio, STANDARD)
    assert isinstance(result.text, str)
    assert result.model == f"faster-whisper/{model}"
