"""Request and response schemas for the REST API."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from .providers import ObservedStyle, OutputStyle


def _serialize_utc(value: datetime) -> str:
    # Stored timestamps are naive UTC; expose them as explicit UTC.
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


UtcDatetime = Annotated[datetime, PlainSerializer(_serialize_utc, return_type=str)]


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class HealthOut(ApiModel):
    status: Literal["ok"] = "ok"
    version: str
    auth_required: bool


class ProviderOut(ApiModel):
    id: str
    label: str
    kind: Literal["cloud", "local", "fixture"]
    model: str
    available: bool
    unavailable_reason: str | None = None
    unavailable_detail: str | None = None
    supports_context_hint: bool
    data_processor: str | None = Field(
        default=None, description="Third party that receives the audio, if any."
    )


class ProvidersOut(ApiModel):
    providers: list[ProviderOut]
    default_language: str
    max_recording_seconds: float
    max_upload_bytes: int
    retain_audio: bool


class ErrorInfo(ApiModel):
    code: str
    message: str


class EvaluationOut(ApiModel):
    reference_style: OutputStyle
    style_basis: Literal["observed", "requested"] = Field(
        description=(
            "'observed' when the user labelled the transcript style, 'requested' when the "
            "requested style was used because the actual style is unverified."
        )
    )
    wer: float | None
    cer: float | None
    word_errors: int
    reference_words: int


class ReviewOut(ApiModel):
    state: Literal["pending", "accepted", "deferred"]
    accepted_text: str | None
    suggested_text: str | None
    suggestion_status: Literal["not_requested", "ready", "failed"]
    suggestion_error: str | None
    verified_against_audio: bool
    reference_style: OutputStyle | None
    updated_at: UtcDatetime


class ReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "defer", "reset"]
    text: str | None = Field(default=None, max_length=20_000)
    verified_against_audio: bool = False
    reference_style: OutputStyle | None = None


class SuggestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Explicit permission to send this transcript (never its audio) to Claude.
    consent: Literal[True]


class TranscriptionOut(ApiModel):
    id: str
    recording_id: str
    comparison_id: str | None
    created_at: UtcDatetime
    provider: str
    provider_label: str
    model: str
    status: Literal["succeeded", "failed"]
    text: str | None
    requested_style: OutputStyle
    observed_style: ObservedStyle
    language: str | None
    detected_language: str | None
    context_hint: str | None
    processing_ms: int | None
    real_time_factor: float | None
    error: ErrorInfo | None = None
    evaluation: EvaluationOut | None = None
    review: ReviewOut | None = None


class RecordingOut(ApiModel):
    id: str
    created_at: UtcDatetime
    source: Literal["microphone", "upload"]
    content_type: str
    size_bytes: int
    duration_seconds: float
    audio_retained: bool
    reference_standard_german: str | None
    reference_swiss_german: str | None
    reference_updated_at: UtcDatetime | None
    transcriptions: list[TranscriptionOut]


class TranscriptionCreatedOut(ApiModel):
    recording: RecordingOut
    transcription: TranscriptionOut


class ComparisonOut(ApiModel):
    comparison_id: str
    outcome: Literal["complete", "partial"] = Field(
        description="'complete' if every provider succeeded, 'partial' if at least one failed."
    )
    recording: RecordingOut
    results: list[TranscriptionOut]


class HistoryOut(ApiModel):
    items: list[RecordingOut]
    total: int
    limit: int
    offset: int


class TranscriptionUpdate(BaseModel):
    """Correct a transcription: store a verified reference and/or label the output style."""

    model_config = ConfigDict(extra="forbid")

    reference_text: str | None = Field(
        default=None,
        max_length=20_000,
        description="Verified text of the recording. An empty string clears the reference.",
    )
    reference_style: OutputStyle | None = Field(
        default=None,
        description="Style of reference_text. Defaults to the transcription's requested style.",
    )
    observed_style: ObservedStyle | None = None
