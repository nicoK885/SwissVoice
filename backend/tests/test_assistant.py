"""The optional Claude bridge is always mocked: no subscription/API usage in tests."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from swissvoice import assistant
from swissvoice.errors import ApiError


@pytest.fixture(autouse=True)
def clear_cache() -> None:
    assistant._AUTH_CACHE.clear()


def result(text: str) -> bytes:
    return json.dumps(
        {"type": "result", "is_error": False, "structured_output": {"text": text}}
    ).encode()


def test_cli_has_no_tools_sessions_or_bare_mode() -> None:
    args = assistant.correction_args()
    assert "--safe-mode" in args
    assert "--restricted" in args
    assert "--bare" not in args
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in args
    assert "--no-session-persistence" in args
    assert "--disable-slash-commands" in args
    assert "--dangerously-skip-permissions" not in args


def test_child_env_removes_paid_provider_and_override_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_SIMPLE",
    ):
        monkeypatch.setenv(key, "private-value")
    env = assistant.child_environment()
    assert not any(key.upper().startswith(("ANTHROPIC_", "CLAUDE_CODE_")) for key in env)
    assert env["DISABLE_TELEMETRY"] == "1"


def test_disabled_status_does_not_start_cli(
    make_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(assistant, "_run_cli", lambda *a, **k: pytest.fail("Unexpected CLI call"))
    assert assistant.assistant_status(make_settings())["available"] is False


def test_missing_executable_is_clear(make_settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(assistant.shutil, "which", lambda _: None)
    status = assistant.assistant_status(make_settings(claude_enabled=True))
    assert not status["available"]
    assert "nicht gefunden" in status["reason"]


@pytest.mark.parametrize("method,ready", [("claude.ai", True), ("api_key", False), (None, False)])
def test_auth_requires_native_subscription_login(
    method: str | None, ready: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        assistant,
        "_run_cli",
        lambda *a, **k: json.dumps(
            {"loggedIn": True, "authMethod": method, "apiProvider": "firstParty"}
        ).encode(),
    )
    assert assistant._subscription_ready("claude.exe") is ready


def test_auth_status_failure_is_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(assistant, "_run_cli", lambda *a, **k: b"not-json")
    assert not assistant._subscription_ready("claude.exe")


def test_correction_success_and_transcript_stdin(
    make_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(assistant, "_executable", lambda _: "claude.exe")
    monkeypatch.setattr(assistant, "_subscription_ready", lambda _: True)

    def run(command: str, args: list[str], **kwargs: Any) -> bytes:
        seen.update(command=command, args=args, **kwargs)
        return result("Ich muss mich immer verstellen.")

    monkeypatch.setattr(assistant, "_run_cli", run)
    raw = "Ich muss mich immer erzählen. $(touch marker) & private-input"
    output = asyncio.run(assistant.suggest_correction(raw, make_settings(claude_enabled=True)))
    assert output == "Ich muss mich immer verstellen."
    assert json.loads(seen["text"])["transcript"] == raw
    assert raw not in " ".join(seen["args"])
    assert "private-input" not in " ".join(seen["args"])


def test_run_uses_argument_array_neutral_directory_and_no_shell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.update(args=args, **kwargs)
        assert Path(kwargs["cwd"]).is_dir()
        return subprocess.CompletedProcess(args, 0, result("Text"), b"")

    monkeypatch.setattr(subprocess, "run", run)
    assistant._run_cli("claude.exe", assistant.correction_args(), text="private-input", timeout=3)
    assert isinstance(seen["args"], list)
    assert seen["input"] == b"private-input"
    assert not seen.get("shell", False)
    assert not Path(seen["cwd"]).exists()


@pytest.mark.parametrize(
    "raw",
    [
        b"garbage private-secret",
        b"{}",
        b"null",
        b'[{"type":"result","structured_output":{"text":""}}]',
        b'{"type":"result","structured_output":{"text":23}}',
    ],
)
def test_invalid_cli_output_is_safe(raw: bytes) -> None:
    with pytest.raises(ApiError) as exc:
        assistant._parse_correction(raw)
    assert exc.value.code == "assistant_invalid_output"
    assert "private-secret" not in str(exc.value)


def test_result_array_supported() -> None:
    assert (
        assistant._parse_correction(
            b'[{"type":"system"},{"type":"result","structured_output":{"text":"Hallo"}}]'
        )
        == "Hallo"
    )


def test_plain_json_result_supported() -> None:
    raw = json.dumps({"type": "result", "result": json.dumps({"text": "Hallo"})}).encode()
    assert assistant._parse_correction(raw) == "Hallo"


def test_usage_limit_preserves_private_message() -> None:
    raw = json.dumps(
        {"type": "result", "is_error": True, "result": "Usage limit reached private-secret"}
    ).encode()
    with pytest.raises(ApiError) as exc:
        assistant._parse_correction(raw)
    assert exc.value.code == "assistant_limit"
    assert "private-secret" not in str(exc.value)


def test_timeout_is_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("private-command", 1, output=b"private-transcript")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ApiError) as exc:
        assistant._run_cli("claude.exe", [], text="private-transcript", timeout=1)
    assert exc.value.code == "assistant_timeout"
    assert "private" not in str(exc.value)


def test_busy_does_not_start_second_call(
    make_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(assistant, "_executable", lambda _: "claude.exe")
    monkeypatch.setattr(assistant, "_subscription_ready", lambda _: True)
    monkeypatch.setattr(
        assistant, "_run_cli", lambda *a, **k: pytest.fail("Unexpected concurrent call")
    )
    assistant._CALL_LOCK.acquire()
    try:
        with pytest.raises(ApiError) as exc:
            assistant._suggest_sync("Hallo", make_settings(claude_enabled=True))
        assert exc.value.code == "assistant_busy"
    finally:
        assistant._CALL_LOCK.release()


def test_empty_input_no_cli(make_settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(assistant, "_run_cli", lambda *a, **k: pytest.fail("Unexpected CLI call"))
    with pytest.raises(ApiError) as exc:
        assistant._suggest_sync("  ", make_settings(claude_enabled=True))
    assert exc.value.code == "assistant_input"


@pytest.mark.parametrize(
    "wrapped",
    [
        {"corrected_transcript": "Hallo Z?rich.", "changes": [], "notes": "Internal note"},
        {
            "text": json.dumps(
                {"corrected_transcript": "Hallo Z?rich.", "changes": [], "notes": "Internal note"}
            )
        },
        {"text": "```json\n" + json.dumps({"corrected_transcript": "Hallo Z?rich."}) + "\n```"},
    ],
)
def test_correction_unwraps_metadata(wrapped: dict[str, Any]) -> None:
    raw = json.dumps({"type": "result", "structured_output": wrapped}).encode()
    assert assistant._parse_correction(raw) == "Hallo Z?rich."


@pytest.mark.parametrize("text", ['{"notes": "only metadata"}', "{broken", "[1, 2]"])
def test_correction_rejects_unknown_nested_json(text: str) -> None:
    with pytest.raises(ApiError) as exc:
        assistant._parse_correction(result(text))
    assert exc.value.code == "assistant_invalid_output"
