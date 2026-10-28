"""Provider abstraction for speech-to-text engines.

A provider receives validated, server-owned audio and returns raw text. Providers
never see client-supplied paths and never post-process the text: the raw output is
stored unchanged and normalisation only happens inside the evaluation code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from ..audio import PreparedAudio


class OutputStyle(StrEnum):
    """The transcript style the user asked for. Providers may not honour it."""

    STANDARD_GERMAN = "standard_german"
    SWISS_GERMAN = "swiss_german"


class ObservedStyle(StrEnum):
    """The style the transcript actually has, as labelled by the user."""

    UNKNOWN = "unknown"
    STANDARD_GERMAN = "standard_german"
    SWISS_GERMAN = "swiss_german"
    MIXED = "mixed"


ProviderKind = Literal["cloud", "local", "fixture"]


@dataclass(frozen=True)
class TranscriptionRequest:
    output_style: OutputStyle
    language: str | None
    context_hint: str | None = None


@dataclass(frozen=True)
class ProviderResult:
    text: str
    model: str
    detected_language: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderStatus:
    available: bool
    reason: str | None = None
    detail: str | None = None


class ProviderError(Exception):
    """A failure while transcribing. `message` is safe to show to users."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 502,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.retryable = retryable


class TranscriptionProvider(ABC):
    id: str
    label: str
    kind: ProviderKind
    #: Containers the engine accepts directly; others are converted to WAV first.
    supported_containers: frozenset[str]
    supports_context_hint: bool = False
    #: Name of the third party that receives the audio, if any.
    data_processor: str | None = None

    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @abstractmethod
    def status(self) -> ProviderStatus:
        """Cheap availability check. Must not load models or call remote APIs."""

    @abstractmethod
    def transcribe(self, audio: PreparedAudio, request: TranscriptionRequest) -> ProviderResult:
        """Blocking transcription call. Raise `ProviderError` on failure."""
