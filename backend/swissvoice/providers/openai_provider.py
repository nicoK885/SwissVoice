"""OpenAI speech-to-text adapter.

Verified against the installed `openai` SDK (v3.x): `client.audio.transcriptions.create`
accepts `model`, `file`, `language` (ISO-639-1), `prompt`, `temperature` and
`response_format`; `gpt-4o-transcribe` only supports `response_format="json"` and
returns a `Transcription` object with `.text` and optional `.usage`.

Swiss German has no ISO-639-1 code, so the language hint is `de`. Whether the output
is Standard German or dialect depends on the model; the prompt only expresses a
preference and the requested style is stored separately from the actual output.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import openai

from ..audio import PreparedAudio
from ..config import Settings
from .base import (
    OutputStyle,
    ProviderError,
    ProviderResult,
    ProviderStatus,
    TranscriptionProvider,
    TranscriptionRequest,
)

ClientFactory = Callable[[Settings], Any]


def _default_client(settings: Settings) -> openai.OpenAI:
    assert settings.openai_api_key is not None
    return openai.OpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        base_url=settings.openai_base_url or None,
        timeout=settings.provider_timeout_seconds,
        max_retries=settings.openai_max_retries,
    )


class OpenAIProvider(TranscriptionProvider):
    id = "openai"
    kind = "cloud"
    # Formats documented for the transcription endpoint (m4a/mpeg/mpga are aliases).
    supported_containers = frozenset({"flac", "mp3", "mp4", "ogg", "wav", "webm"})
    supports_context_hint = True
    data_processor = "OpenAI"

    def __init__(self, settings: Settings, client_factory: ClientFactory | None = None) -> None:
        self._settings = settings
        self._client_factory = client_factory or _default_client
        self._client: Any = None
        self._lock = threading.Lock()
        self.label = f"OpenAI {settings.openai_model}"

    @property
    def model_name(self) -> str:
        return self._settings.openai_model

    def status(self) -> ProviderStatus:
        if self._settings.openai_api_key is None:
            return ProviderStatus(
                available=False,
                reason="missing_credentials",
                detail="OPENAI_API_KEY is not configured on the server.",
            )
        return ProviderStatus(available=True)

    def build_prompt(self, request: TranscriptionRequest) -> str:
        if request.output_style is OutputStyle.SWISS_GERMAN:
            prompt = self._settings.openai_prompt_swiss_german
        else:
            prompt = self._settings.openai_prompt_standard_german
        if request.context_hint:
            prompt = f"{prompt} Mögliche Begriffe: {request.context_hint}"
        return prompt

    def _get_client(self) -> Any:
        with self._lock:
            if self._client is None:
                self._client = self._client_factory(self._settings)
            return self._client

    def transcribe(self, audio: PreparedAudio, request: TranscriptionRequest) -> ProviderResult:
        if self._settings.openai_api_key is None:
            raise ProviderError(
                "provider_unavailable",
                "OpenAI is not configured: OPENAI_API_KEY is missing on the server.",
                http_status=503,
            )
        params: dict[str, Any] = {
            "model": self.model_name,
            "file": (audio.filename, audio.path.read_bytes(), audio.content_type),
            "response_format": "json",
            "prompt": self.build_prompt(request),
            "temperature": 0,
        }
        if request.language:
            params["language"] = request.language

        try:
            result = self._get_client().audio.transcriptions.create(**params)
        except openai.AuthenticationError as exc:
            raise ProviderError(
                "provider_auth_failed", "OpenAI rejected the configured API key."
            ) from exc
        except openai.PermissionDeniedError as exc:
            raise ProviderError(
                "provider_permission_denied",
                "The OpenAI API key has no access to this transcription model.",
            ) from exc
        except openai.RateLimitError as exc:
            raise ProviderError(
                "provider_rate_limited",
                "OpenAI rate limit or quota exceeded. Please try again later.",
                http_status=429,
                retryable=True,
            ) from exc
        except openai.APITimeoutError as exc:
            raise ProviderError(
                "provider_timeout",
                "OpenAI did not respond in time.",
                http_status=504,
                retryable=True,
            ) from exc
        except openai.APIConnectionError as exc:
            raise ProviderError(
                "provider_unreachable", "Could not connect to OpenAI.", retryable=True
            ) from exc
        except (openai.BadRequestError, openai.UnprocessableEntityError) as exc:
            raise ProviderError(
                "provider_rejected_request",
                "OpenAI rejected the request. The audio may be too short or unsupported.",
            ) from exc
        except openai.APIStatusError as exc:
            raise ProviderError(
                "provider_error",
                f"OpenAI returned an error (HTTP {exc.status_code}).",
                retryable=exc.status_code >= 500,
            ) from exc
        except openai.OpenAIError as exc:
            raise ProviderError("provider_error", "The OpenAI request failed.") from exc

        text = result if isinstance(result, str) else getattr(result, "text", None)
        if not isinstance(text, str):
            raise ProviderError("provider_error", "OpenAI returned an unexpected response.")

        metadata: dict[str, Any] = {}
        usage = getattr(result, "usage", None)
        if usage is not None:
            usage_type = getattr(usage, "type", None)
            metadata["usage_type"] = usage_type
            if usage_type == "duration":
                metadata["usage_seconds"] = getattr(usage, "seconds", None)
            elif usage_type == "tokens":
                metadata["usage_total_tokens"] = getattr(usage, "total_tokens", None)
        languages = getattr(result, "languages", None) or []
        detected = getattr(languages[0], "code", None) if languages else None

        return ProviderResult(
            text=text.strip(),
            model=self.model_name,
            detected_language=detected,
            metadata=metadata,
        )
