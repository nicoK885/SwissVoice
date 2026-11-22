"""Transcription orchestration, persistence helpers and response mapping."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .audio import AudioWorkspace, PreparedAudio
from .config import Settings
from .db import Recording, Transcription, new_id, utcnow
from .errors import ApiError
from .evaluation.metrics import char_errors, word_errors
from .providers import (
    ObservedStyle,
    OutputStyle,
    ProviderError,
    ProviderRegistry,
    ProviderResult,
    TranscriptionProvider,
    TranscriptionRequest,
)
from .schemas import (
    ErrorInfo,
    EvaluationOut,
    ProviderOut,
    RecordingOut,
    ReviewOut,
    TranscriptionOut,
)

logger = logging.getLogger("swissvoice.service")


@dataclass(frozen=True)
class ProviderOutcome:
    provider: TranscriptionProvider
    processing_ms: int
    result: ProviderResult | None = None
    error: ProviderError | None = None

    @property
    def succeeded(self) -> bool:
        return self.result is not None


def provider_info(provider: TranscriptionProvider) -> ProviderOut:
    status = provider.status()
    return ProviderOut(
        id=provider.id,
        label=provider.label,
        kind=provider.kind,
        model=provider.model_name,
        available=status.available,
        unavailable_reason=status.reason,
        unavailable_detail=status.detail,
        supports_context_hint=provider.supports_context_hint,
        data_processor=provider.data_processor,
    )


def resolve_provider(registry: ProviderRegistry, provider_id: str) -> TranscriptionProvider:
    provider = registry.get(provider_id)
    if provider is None:
        raise ApiError(
            400,
            "unknown_provider",
            f"Unknown transcription provider '{provider_id}'.",
            {"provider": provider_id},
        )
    status = provider.status()
    if not status.available:
        raise ApiError(
            503,
            "provider_unavailable",
            status.detail or f"{provider.label} is currently unavailable.",
            {"provider": provider.id, "reason": status.reason},
        )
    return provider


def build_request(
    settings: Settings,
    output_style: OutputStyle,
    language: str | None,
    context_hint: str | None,
) -> TranscriptionRequest:
    lang = (language or settings.default_language).strip().lower()
    if lang == "auto":
        lang = ""
    if lang and not (len(lang) == 2 and lang.isascii() and lang.isalpha()):
        raise ApiError(
            422,
            "invalid_language",
            "Language must be a two-letter ISO-639-1 code such as 'de', or 'auto'.",
        )
    hint = (context_hint or "").strip() or None
    if hint and len(hint) > settings.max_context_hint_chars:
        raise ApiError(
            422,
            "context_hint_too_long",
            f"The context hint must be at most {settings.max_context_hint_chars} characters.",
        )
    return TranscriptionRequest(output_style=output_style, language=lang or None, context_hint=hint)


async def run_provider(
    provider: TranscriptionProvider,
    audio: PreparedAudio,
    request: TranscriptionRequest,
    workspace: AudioWorkspace,
    timeout_seconds: float,
) -> ProviderOutcome:
    """Run one provider with a timeout. Never raises; failures become outcomes.

    A timed-out provider thread cannot be killed and may keep running in the
    background until it finishes; its result is discarded.
    """
    try:
        provider_audio = workspace.as_container(audio, provider.supported_containers)
    except ApiError as exc:
        return ProviderOutcome(provider, 0, error=ProviderError(exc.code, exc.message))

    # Latency covers the provider call only, not format conversion.
    started = time.perf_counter()

    def elapsed_ms() -> int:
        return round((time.perf_counter() - started) * 1000)

    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(provider.transcribe, provider_audio, request),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        error = ProviderError(
            "provider_timeout",
            f"{provider.label} did not finish within {timeout_seconds:.0f} seconds.",
            http_status=504,
            retryable=True,
        )
    except ProviderError as exc:
        error = exc
    except Exception:
        logger.exception("provider_unexpected_error", extra={"provider": provider.id})
        error = ProviderError("provider_error", f"{provider.label} failed unexpectedly.")
    else:
        ms = elapsed_ms()
        logger.info(
            "provider_succeeded",
            extra={
                "provider": provider.id,
                "processing_ms": ms,
                "audio_seconds": audio.duration_seconds,
            },
        )
        return ProviderOutcome(provider, ms, result=result)

    ms = elapsed_ms()
    logger.warning(
        "provider_failed",
        extra={"provider": provider.id, "error_code": error.code, "processing_ms": ms},
    )
    return ProviderOutcome(provider, ms, error=error)


def persist_recording(
    session: Session,
    settings: Settings,
    audio: PreparedAudio,
    source: str,
    request: TranscriptionRequest,
    outcomes: list[ProviderOutcome],
    comparison_id: str | None = None,
    *,
    retain_audio: bool | None = None,
) -> Recording:
    recording = Recording(
        id=new_id(),
        source=source,
        container=audio.container,
        content_type=audio.content_type,
        size_bytes=audio.size_bytes,
        duration_seconds=audio.duration_seconds,
    )
    for outcome in outcomes:
        result = outcome.result
        recording.transcriptions.append(
            Transcription(
                id=new_id(),
                comparison_id=comparison_id,
                provider=outcome.provider.id,
                provider_label=outcome.provider.label,
                model=result.model if result else outcome.provider.model_name,
                requested_style=request.output_style.value,
                observed_style=ObservedStyle.UNKNOWN.value,
                language=request.language,
                context_hint=request.context_hint,
                status="succeeded" if result else "failed",
                text=result.text if result else None,
                error_code=outcome.error.code if outcome.error else None,
                error_message=outcome.error.message if outcome.error else None,
                processing_ms=outcome.processing_ms,
                detected_language=result.detected_language if result else None,
                metadata_json=json.dumps(result.metadata) if result and result.metadata else None,
            )
        )

    retained: Path | None = None
    if settings.retain_audio if retain_audio is None else retain_audio:
        settings.audio_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{recording.id}.{audio.extension}"
        retained = settings.audio_dir / filename
        audio.path.replace(retained)
        recording.audio_filename = filename

    session.add(recording)
    try:
        session.commit()
    except Exception:
        session.rollback()
        if retained is not None:
            retained.unlink(missing_ok=True)
        raise
    return recording


def evaluate(transcription: Transcription, recording: Recording) -> EvaluationOut | None:
    """Score a transcript against the reference of the matching style, if one exists."""
    if transcription.status != "succeeded" or transcription.text is None:
        return None
    observed = ObservedStyle(transcription.observed_style)
    if observed is ObservedStyle.MIXED:
        return None
    if observed is ObservedStyle.UNKNOWN:
        style, basis = OutputStyle(transcription.requested_style), "requested"
    else:
        style, basis = OutputStyle(observed.value), "observed"
    reference = (
        recording.reference_standard_german
        if style is OutputStyle.STANDARD_GERMAN
        else recording.reference_swiss_german
    )
    if not reference or not reference.strip():
        return None
    words = word_errors(reference, transcription.text)
    chars = char_errors(reference, transcription.text)
    return EvaluationOut(
        reference_style=style,
        style_basis=basis,
        wer=words.rate,
        cer=chars.rate,
        word_errors=words.errors,
        reference_words=words.reference_length,
    )


def transcription_out(transcription: Transcription, recording: Recording) -> TranscriptionOut:
    rtf = None
    if transcription.processing_ms is not None and recording.duration_seconds > 0:
        rtf = round(transcription.processing_ms / 1000 / recording.duration_seconds, 3)
    error = None
    if transcription.status == "failed":
        error = ErrorInfo(
            code=transcription.error_code or "provider_error",
            message=transcription.error_message or "Transcription failed.",
        )
    return TranscriptionOut(
        id=transcription.id,
        recording_id=recording.id,
        comparison_id=transcription.comparison_id,
        created_at=transcription.created_at,
        provider=transcription.provider,
        provider_label=transcription.provider_label,
        model=transcription.model,
        status=transcription.status,
        text=transcription.text,
        requested_style=OutputStyle(transcription.requested_style),
        observed_style=ObservedStyle(transcription.observed_style),
        language=transcription.language,
        detected_language=transcription.detected_language,
        context_hint=transcription.context_hint,
        processing_ms=transcription.processing_ms,
        real_time_factor=rtf,
        error=error,
        evaluation=evaluate(transcription, recording),
        review=ReviewOut.model_validate(transcription.review) if transcription.review else None,
    )


def recording_out(recording: Recording) -> RecordingOut:
    return RecordingOut(
        id=recording.id,
        created_at=recording.created_at,
        source=recording.source,
        content_type=recording.content_type,
        size_bytes=recording.size_bytes,
        duration_seconds=recording.duration_seconds,
        audio_retained=recording.audio_filename is not None,
        reference_standard_german=recording.reference_standard_german,
        reference_swiss_german=recording.reference_swiss_german,
        reference_updated_at=recording.reference_updated_at,
        transcriptions=[transcription_out(t, recording) for t in recording.transcriptions],
    )


def delete_recording(session: Session, settings: Settings, recording: Recording) -> None:
    filename = recording.audio_filename
    session.delete(recording)
    session.commit()
    if filename:
        with contextlib.suppress(OSError):
            (settings.audio_dir / Path(filename).name).unlink(missing_ok=True)


def purge_expired(session: Session, settings: Settings) -> int:
    """Delete recordings older than the configured retention period."""
    if settings.history_retention_days <= 0:
        return 0
    cutoff = utcnow() - timedelta(days=settings.history_retention_days)
    expired = session.scalars(select(Recording).where(Recording.created_at < cutoff)).all()
    for recording in expired:
        delete_recording(session, settings, recording)
    if expired:
        logger.info("history_purged", extra={"count": len(expired)})
    return len(expired)


def purge_all(session: Session, settings: Settings) -> int:
    recordings = session.scalars(select(Recording)).all()
    for recording in recordings:
        delete_recording(session, settings, recording)
    # Remove orphaned audio files as well (e.g. from an interrupted run).
    if settings.audio_dir.exists():
        for path in settings.audio_dir.iterdir():
            if path.is_file():
                with contextlib.suppress(OSError):
                    path.unlink()
    return len(recordings)


def count_recordings(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(Recording)) or 0)
