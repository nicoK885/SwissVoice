from __future__ import annotations

from pathlib import Path

import pytest
from conftest import FakeProvider, encode_audio, make_wav, upload

from swissvoice.providers import ProviderError


def test_health_and_openapi(make_client) -> None:
    client = make_client()
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "version": "0.1.0", "auth_required": False}
    spec = client.get("/openapi.json").json()
    for path in (
        "/api/transcriptions",
        "/api/comparisons",
        "/api/history",
        "/api/transcriptions/{transcription_id}",
        "/api/providers",
    ):
        assert path in spec["paths"]
    assert client.get("/docs").status_code == 200


def test_providers_lists_status(make_client) -> None:
    client = make_client([FakeProvider("a"), FakeProvider("b", available=False)])
    body = client.get("/api/providers").json()
    by_id = {p["id"]: p for p in body["providers"]}
    assert by_id["a"]["available"] is True
    assert by_id["b"]["available"] is False
    assert by_id["b"]["unavailable_reason"] == "missing_credentials"
    assert body["max_recording_seconds"] == 120
    assert body["retain_audio"] is False


def test_valid_upload_is_transcribed_and_persisted(make_client, wav_bytes) -> None:
    provider = FakeProvider(text="Grüezi mitenand")
    client = make_client([provider])
    response = upload(client, wav_bytes, output_style="swiss_german", context_hint="SBB")
    assert response.status_code == 201, response.text
    body = response.json()
    t = body["transcription"]
    assert t["text"] == "Grüezi mitenand"
    assert t["status"] == "succeeded"
    assert t["provider"] == "fake"
    assert t["requested_style"] == "swiss_german"
    assert t["observed_style"] == "unknown"
    assert t["language"] == "de"
    assert t["processing_ms"] >= 0
    assert t["real_time_factor"] is not None
    assert t["created_at"].endswith("Z")
    assert body["recording"]["duration_seconds"] == pytest.approx(1.0, abs=0.01)
    assert body["recording"]["audio_retained"] is False

    _, request = provider.calls[0]
    assert request.context_hint == "SBB"
    assert request.output_style.value == "swiss_german"

    history = client.get("/api/history").json()
    assert history["total"] == 1
    assert history["items"][0]["transcriptions"][0]["id"] == t["id"]


@pytest.mark.parametrize(
    ("fmt", "content_type"),
    [("webm", "audio/webm;codecs=opus"), ("mp4", "audio/mp4"), ("ogg", "audio/ogg")],
)
def test_browser_formats_are_accepted(make_client, tmp_path: Path, fmt, content_type) -> None:
    provider = FakeProvider()
    client = make_client([provider])
    data = encode_audio(make_wav(1.0), fmt, tmp_path)
    response = upload(client, data, filename=f"rec.{fmt}", content_type=content_type)
    assert response.status_code == 201, response.text
    audio, _ = provider.calls[0]
    assert audio.container == fmt


def test_safari_empty_content_type_is_sniffed(make_client, tmp_path: Path) -> None:
    client = make_client()
    data = encode_audio(make_wav(1.0), "mp4", tmp_path)
    response = upload(client, data, filename="blob", content_type="application/octet-stream")
    assert response.status_code == 201


def test_provider_receives_converted_wav_when_needed(make_client, tmp_path: Path) -> None:
    provider = FakeProvider(containers=frozenset({"wav"}))
    client = make_client([provider])
    data = encode_audio(make_wav(1.0), "webm", tmp_path)
    assert upload(client, data, content_type="audio/webm").status_code == 201
    audio, _ = provider.calls[0]
    assert audio.container == "wav"
    assert audio.sample_rate == 16_000


def test_unsupported_declared_type(make_client) -> None:
    response = upload(make_client(), b"hello", filename="notes.txt", content_type="text/plain")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_unrecognised_content_is_rejected(make_client) -> None:
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    response = upload(make_client(), png, filename="x.webm", content_type="audio/webm")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_empty_upload(make_client) -> None:
    response = upload(make_client(), b"")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "empty_upload"


def test_oversized_upload(make_client) -> None:
    client = make_client(max_upload_bytes=10_000)
    response = upload(client, make_wav(1.0))  # ~32 kB
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "upload_too_large"
    assert error["details"]["max_bytes"] == 10_000


def test_recording_duration_limit(make_client) -> None:
    client = make_client(max_recording_seconds=1.5)
    response = upload(client, make_wav(2.0))
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "recording_too_long"
    assert error["details"]["max_seconds"] == 1.5


def test_corrupt_audio(make_client) -> None:
    response = upload(
        make_client(), b"\x1a\x45\xdf\xa3" + b"\x01junk" * 50, content_type="audio/webm"
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_audio"


def test_unknown_provider(make_client, wav_bytes) -> None:
    response = upload(make_client(), wav_bytes, provider="nope")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "unknown_provider"


def test_missing_credentials_reports_unavailable(make_client, wav_bytes) -> None:
    # The real OpenAI provider without OPENAI_API_KEY.
    from swissvoice.providers.openai_provider import OpenAIProvider

    client = make_client()
    settings = client.app.state.ctx.settings
    client.app.state.ctx.registry = type(client.app.state.ctx.registry)([OpenAIProvider(settings)])
    response = upload(client, wav_bytes, provider="openai")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "provider_unavailable"
    assert error["details"]["reason"] == "missing_credentials"
    assert client.get("/api/history").json()["total"] == 0


def test_provider_failure_returns_502_and_stores_nothing(make_client, wav_bytes) -> None:
    provider = FakeProvider(error=ProviderError("provider_error", "Engine exploded."))
    client = make_client([provider])
    response = upload(client, wav_bytes)
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "provider_error"
    assert error["message"] == "Engine exploded."
    assert error["details"]["provider"] == "fake"
    assert error["request_id"]
    assert client.get("/api/history").json()["total"] == 0


def test_provider_rate_limit_maps_to_429(make_client, wav_bytes) -> None:
    error = ProviderError("provider_rate_limited", "Slow down.", http_status=429, retryable=True)
    response = upload(make_client([FakeProvider(error=error)]), wav_bytes)
    assert response.status_code == 429
    assert response.json()["error"]["details"]["retryable"] is True


def test_provider_timeout(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider(delay=1.0)], provider_timeout_seconds=0.1)
    response = upload(client, wav_bytes)
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "provider_timeout"


def test_unexpected_provider_exception_is_contained(make_client, wav_bytes) -> None:
    class Broken(FakeProvider):
        def transcribe(self, audio, request):
            raise RuntimeError("secret internal detail sk-shouldnotleak123456")

    response = upload(make_client([Broken()]), wav_bytes)
    assert response.status_code == 502
    assert "secret" not in response.text
    assert "sk-" not in response.text


@pytest.mark.parametrize("language", ["deu", "d1", "german"])
def test_invalid_language(make_client, wav_bytes, language) -> None:
    response = upload(make_client(), wav_bytes, language=language)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_language"


def test_auto_language_and_default(make_client, wav_bytes) -> None:
    provider = FakeProvider()
    client = make_client([provider])
    assert upload(client, wav_bytes, language="auto").status_code == 201
    assert upload(client, wav_bytes, language="").status_code == 201
    assert upload(client, wav_bytes, language="FR").status_code == 201
    assert [call[1].language for call in provider.calls] == [None, "de", "fr"]


def test_context_hint_length_limit(make_client, wav_bytes) -> None:
    response = upload(make_client(max_context_hint_chars=5), wav_bytes, context_hint="x" * 6)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "context_hint_too_long"


def test_validation_errors_are_structured(make_client, wav_bytes) -> None:
    client = make_client()
    response = client.post(
        "/api/transcriptions", files={"audio": ("a.wav", wav_bytes, "audio/wav")}
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert any("provider" in f["location"] for f in error["details"]["fields"])

    response = upload(client, wav_bytes, output_style="klingon")
    assert response.status_code == 422


def test_temp_files_are_removed(make_client, wav_bytes) -> None:
    client = make_client()
    upload(client, wav_bytes)
    upload(client, b"")
    tmp_dir = client.app.state.ctx.settings.tmp_dir
    assert list(tmp_dir.iterdir()) == []


def test_audio_not_retained_by_default(make_client, wav_bytes) -> None:
    client = make_client()
    body = upload(client, wav_bytes).json()
    audio_dir = client.app.state.ctx.settings.audio_dir
    assert not audio_dir.exists() or list(audio_dir.iterdir()) == []
    response = client.get(f"/api/recordings/{body['recording']['id']}/audio")
    assert response.status_code == 404


def test_audio_retention_when_enabled(make_client, tmp_path: Path) -> None:
    client = make_client(retain_audio=True)
    data = encode_audio(make_wav(1.0), "webm", tmp_path)
    body = upload(client, data, content_type="audio/webm").json()
    recording_id = body["recording"]["id"]
    assert body["recording"]["audio_retained"] is True

    audio = client.get(f"/api/recordings/{recording_id}/audio")
    assert audio.status_code == 200
    assert audio.content == data
    assert audio.headers["content-type"].startswith("audio/webm")

    audio_dir = client.app.state.ctx.settings.audio_dir
    assert [p.name for p in audio_dir.iterdir()] == [f"{recording_id}.webm"]
    assert client.delete(f"/api/recordings/{recording_id}").status_code == 204
    assert list(audio_dir.iterdir()) == []


def test_unknown_api_route_returns_json_404(make_client) -> None:
    response = make_client().get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_security_headers(make_client) -> None:
    response = make_client().get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]


def test_huge_body_is_rejected_before_parsing(make_client) -> None:
    provider = FakeProvider()
    client = make_client([provider], max_upload_bytes=10_000)
    big = b"\x00" * (10_000 + 70_000)  # beyond the limit plus form overhead
    response = upload(client, big)
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "upload_too_large"
    # Answered by the outer middleware before the request reached the app.
    assert error["request_id"] is None
    assert provider.calls == []


def test_chunked_body_without_content_length_is_limited(make_client) -> None:
    provider = FakeProvider()
    client = make_client([provider], max_upload_bytes=10_000)

    def chunks():
        boundary = b"--sv-boundary\r\n"
        yield boundary + b'Content-Disposition: form-data; name="provider"\r\n\r\nfake\r\n'
        yield boundary + (
            b'Content-Disposition: form-data; name="audio"; filename="a.wav"\r\n'
            b"Content-Type: audio/wav\r\n\r\n"
        )
        for _ in range(20):
            yield b"\x00" * 8192
        yield b"\r\n--sv-boundary--\r\n"

    response = client.post(
        "/api/transcriptions",
        content=chunks(),
        headers={"Content-Type": "multipart/form-data; boundary=sv-boundary"},
    )
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "upload_too_large"
    assert error["request_id"] is None  # stopped by the middleware's byte count
    assert provider.calls == []
