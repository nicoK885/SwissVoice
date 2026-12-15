from __future__ import annotations

import json
import logging

from conftest import FakeProvider, upload

from swissvoice.logging_setup import JsonFormatter, redact


def test_access_token_protects_api(make_client, wav_bytes) -> None:
    client = make_client(access_token="s3cret-token")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/health").json()["auth_required"] is True

    response = client.get("/api/providers")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert upload(client, wav_bytes).status_code == 401
    assert client.get("/api/history", headers={"Authorization": "Bearer wrong"}).status_code == 401

    ok = {"Authorization": "Bearer s3cret-token"}
    assert client.get("/api/providers", headers=ok).status_code == 200
    assert client.get("/api/history", headers=ok).status_code == 200


def test_blank_access_token_disables_auth(make_client) -> None:
    client = make_client(access_token="   ")
    assert client.get("/api/providers").status_code == 200


def test_cors_restricted_to_configured_origins(make_client) -> None:
    client = make_client(cors_origins="http://localhost:5173")
    allowed = client.options(
        "/api/providers",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    denied = client.get("/api/providers", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in denied.headers


def test_bind_safety(make_settings) -> None:
    assert make_settings().check_bind_safety() is None
    assert make_settings(host="localhost").check_bind_safety() is None
    assert "Refusing" in make_settings(host="0.0.0.0").check_bind_safety()
    assert make_settings(host="0.0.0.0", access_token="x").check_bind_safety() is None
    assert make_settings(host="192.168.1.5", allow_insecure_bind=True).check_bind_safety() is None


def test_secrets_are_not_exposed_in_settings_repr(make_settings) -> None:
    settings = make_settings(openai_api_key="sk-test-" + "0123456789abcdef", access_token="tok-123")
    assert "sk-test" not in repr(settings)
    assert "tok-123" not in repr(settings)


def test_redaction() -> None:
    assert "sk-abc" not in redact("key=sk-abcdefghijklmnop end")
    assert redact("Authorization: Bearer abc.def-ghi") == "Authorization: Bearer [REDACTED]"


def test_json_formatter_redacts_and_includes_extras() -> None:
    record = logging.makeLogRecord(
        {"name": "t", "levelname": "INFO", "msg": "used sk-live-1234567890abcd", "provider": "x"}
    )
    payload = json.loads(JsonFormatter().format(record))
    assert payload["provider"] == "x"
    assert "sk-live" not in payload["event"]


def test_logs_exclude_transcripts_references_hints_and_keys(make_client, wav_bytes, caplog) -> None:
    secret_text = "Geheimes Transkript Alpha"
    secret_reference = "Vertrauliche Referenz Beta"
    secret_hint = "Projekt Gamma"
    api_key = "sk-test-loggingcheck-0000000000"
    caplog.set_level(logging.DEBUG)
    client = make_client(
        [FakeProvider("a", text=secret_text), FakeProvider("b", text=secret_text)],
        openai_api_key=api_key,
        access_token="tok-logging-check",
    )
    headers = {"Authorization": "Bearer tok-logging-check"}
    t = client.post(
        "/api/transcriptions",
        files={"audio": ("r.wav", wav_bytes, "audio/wav")},
        data={"provider": "a", "context_hint": secret_hint},
        headers=headers,
    ).json()["transcription"]
    client.patch(
        f"/api/transcriptions/{t['id']}", json={"reference_text": secret_reference}, headers=headers
    )
    client.post(
        "/api/comparisons",
        files={"audio": ("r.wav", wav_bytes, "audio/wav")},
        data={"providers": ["a", "b"]},
        headers=headers,
    )
    client.get("/api/history", headers=headers)

    assert caplog.records, "expected request logs to be captured"
    logged = "\n".join(f"{r.getMessage()} {vars(r)}" for r in caplog.records)
    for value in (secret_text, secret_reference, secret_hint, api_key, "tok-logging-check"):
        assert value not in logged
    # Raw audio bytes never appear either (WAV header marker).
    assert "RIFF" not in logged
