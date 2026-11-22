"""REST API routes (mounted under /api)."""

from __future__ import annotations

import asyncio
import contextlib
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session, sessionmaker

from . import __version__
from .assistant import assistant_status, suggest_correction
from .audio import audio_workspace, receive_audio
from .config import Settings
from .db import Recording, Transcription, TranscriptionReview, new_id, utcnow
from .errors import ApiError
from .providers import OutputStyle, ProviderRegistry
from .schemas import (
    ComparisonOut,
    HealthOut,
    HistoryOut,
    ProvidersOut,
    RecordingOut,
    ReviewUpdate,
    SuggestionRequest,
    TranscriptionCreatedOut,
    TranscriptionOut,
    TranscriptionUpdate,
)
from .service import (
    build_request,
    count_recordings,
    delete_recording,
    persist_recording,
    provider_info,
    purge_expired,
    recording_out,
    resolve_provider,
    run_provider,
    transcription_out,
)


@dataclass
class AppContext:
    settings: Settings
    registry: ProviderRegistry
    session_factory: sessionmaker[Session]


def get_context(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def get_session(ctx: Annotated[AppContext, Depends(get_context)]) -> Iterator[Session]:
    session = ctx.session_factory()
    try:
        yield session
    finally:
        session.close()


def require_access(request: Request, ctx: Annotated[AppContext, Depends(get_context)]) -> None:
    """Optional shared-secret check. Enabled when SWISSVOICE_ACCESS_TOKEN is set."""
    expected = ctx.settings.access_token
    if expected is None:
        return
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        value.strip().encode(), expected.get_secret_value().encode()
    ):
        raise ApiError(401, "unauthorized", "A valid access token is required.")


Ctx = Annotated[AppContext, Depends(get_context)]
DbSession = Annotated[Session, Depends(get_session)]

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    code: {"description": description}
    for code, description in {
        400: "Bad request (empty upload, unknown provider)",
        401: "Missing or invalid access token",
        413: "Upload too large",
        415: "Unsupported audio format",
        422: "Invalid audio, recording too long, or invalid parameters",
        429: "Provider rate limit",
        502: "Provider failure",
        503: "Provider unavailable (missing credentials, dependency or model)",
        504: "Provider timeout",
    }.items()
}

public_router = APIRouter(prefix="/api", tags=["system"])
router = APIRouter(prefix="/api", dependencies=[Depends(require_access)])


@public_router.get("/health", response_model=HealthOut)
def health(ctx: Ctx) -> HealthOut:
    return HealthOut(version=__version__, auth_required=ctx.settings.access_token is not None)


@router.get("/providers", response_model=ProvidersOut, tags=["providers"])
def list_providers(ctx: Ctx) -> ProvidersOut:
    return ProvidersOut(
        providers=[provider_info(p) for p in ctx.registry.all()],
        default_language=ctx.settings.default_language,
        max_recording_seconds=ctx.settings.max_recording_seconds,
        max_upload_bytes=ctx.settings.max_upload_bytes,
        retain_audio=ctx.settings.retain_audio,
    )


@router.post(
    "/transcriptions",
    status_code=201,
    response_model=TranscriptionCreatedOut,
    responses=ERROR_RESPONSES,
    tags=["transcriptions"],
)
async def create_transcription(
    ctx: Ctx,
    session: DbSession,
    audio: Annotated[UploadFile, File(description="Recorded audio (WebM, Ogg, MP4, WAV, ...)")],
    provider: Annotated[str, Form()],
    output_style: Annotated[OutputStyle, Form()] = OutputStyle.STANDARD_GERMAN,
    language: Annotated[
        str | None, Form(description="ISO-639-1 hint, or 'auto' to auto-detect")
    ] = None,
    context_hint: Annotated[str | None, Form(description="Names or terms to expect")] = None,
    source: Annotated[Literal["microphone", "upload"], Form()] = "microphone",
    retain_audio: Annotated[bool | None, Form()] = None,
) -> TranscriptionCreatedOut:
    """Transcribe one recording with one provider. Nothing is stored if it fails."""
    settings = ctx.settings
    selected = resolve_provider(ctx.registry, provider)
    request = build_request(settings, output_style, language, context_hint)
    with audio_workspace(settings.tmp_dir) as workspace:
        prepared = await receive_audio(
            audio,
            workspace,
            max_bytes=settings.max_upload_bytes,
            max_seconds=settings.max_recording_seconds,
        )
        outcome = await run_provider(
            selected, prepared, request, workspace, settings.provider_timeout_seconds
        )
        if outcome.error is not None:
            raise ApiError(
                outcome.error.http_status,
                outcome.error.code,
                outcome.error.message,
                {"provider": selected.id, "retryable": outcome.error.retryable},
            )
        recording = persist_recording(
            session, settings, prepared, source, request, [outcome], retain_audio=retain_audio
        )
    out = recording_out(recording)
    return TranscriptionCreatedOut(recording=out, transcription=out.transcriptions[0])


@router.post(
    "/comparisons",
    status_code=201,
    response_model=ComparisonOut,
    responses=ERROR_RESPONSES,
    tags=["transcriptions"],
)
async def create_comparison(
    ctx: Ctx,
    session: DbSession,
    audio: Annotated[UploadFile, File()],
    providers: Annotated[list[str], Form(description="Two to four distinct provider ids")],
    output_style: Annotated[OutputStyle, Form()] = OutputStyle.STANDARD_GERMAN,
    language: Annotated[str | None, Form()] = None,
    context_hint: Annotated[str | None, Form()] = None,
    source: Annotated[Literal["microphone", "upload"], Form()] = "microphone",
    retain_audio: Annotated[bool | None, Form()] = None,
) -> ComparisonOut:
    """Transcribe the same recording with several providers concurrently.

    Returns 201 with `outcome="complete"` or `outcome="partial"` (failed providers are
    included with their error). If every provider fails, responds with 502
    `all_providers_failed` and the per-provider errors in `details.results`.
    """
    settings = ctx.settings
    provider_ids = list(dict.fromkeys(p.strip() for p in providers if p.strip()))
    if not 2 <= len(provider_ids) <= 4:
        raise ApiError(
            422, "invalid_comparison", "Select two to four different providers to compare."
        )
    selected = [resolve_provider(ctx.registry, pid) for pid in provider_ids]
    request = build_request(settings, output_style, language, context_hint)
    comparison_id = new_id()

    with audio_workspace(settings.tmp_dir) as workspace:
        prepared = await receive_audio(
            audio,
            workspace,
            max_bytes=settings.max_upload_bytes,
            max_seconds=settings.max_recording_seconds,
        )
        # Convert once up front so concurrent providers share the converted file.
        for provider in selected:
            # A conversion failure is reported per provider by run_provider.
            with contextlib.suppress(ApiError):
                workspace.as_container(prepared, provider.supported_containers)
        outcomes = await asyncio.gather(
            *(
                run_provider(p, prepared, request, workspace, settings.provider_timeout_seconds)
                for p in selected
            )
        )
        if not any(o.succeeded for o in outcomes):
            raise ApiError(
                502,
                "all_providers_failed",
                "None of the selected providers could transcribe the recording.",
                {
                    "comparison_id": comparison_id,
                    "outcome": "failed",
                    "results": [
                        {
                            "provider": o.provider.id,
                            "provider_label": o.provider.label,
                            "processing_ms": o.processing_ms,
                            "error": {
                                "code": o.error.code if o.error else "provider_error",
                                "message": o.error.message if o.error else "Failed.",
                            },
                        }
                        for o in outcomes
                    ],
                },
            )
        recording = persist_recording(
            session,
            settings,
            prepared,
            source,
            request,
            list(outcomes),
            comparison_id,
            retain_audio=retain_audio,
        )

    out = recording_out(recording)
    return ComparisonOut(
        comparison_id=comparison_id,
        outcome="complete" if all(o.succeeded for o in outcomes) else "partial",
        recording=out,
        results=out.transcriptions,
    )


@router.get("/history", response_model=HistoryOut, tags=["history"])
def history(
    ctx: Ctx,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HistoryOut:
    purge_expired(session, ctx.settings)
    recordings = session.scalars(
        select(Recording).order_by(Recording.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return HistoryOut(
        items=[recording_out(r) for r in recordings],
        total=count_recordings(session),
        limit=limit,
        offset=offset,
    )


def _get_recording(session: Session, recording_id: str) -> Recording:
    recording = session.get(Recording, recording_id)
    if recording is None:
        raise ApiError(404, "not_found", "Recording not found.")
    return recording


def _get_transcription(session: Session, transcription_id: str) -> Transcription:
    transcription = session.get(Transcription, transcription_id)
    if transcription is None:
        raise ApiError(404, "not_found", "Transcription not found.")
    return transcription


def _get_transcription_for_update(session: Session, transcription_id: str) -> Transcription:
    """Serialize a review/reference mutation and reload every value used to decide it.

    SQLite has no row-level FOR UPDATE. Acquire its writer reservation before any
    read so concurrent first reviews cannot both insert, and stale verified flags
    cannot survive a later edit. Each caller commits before external/slow work.
    """
    # Requests own their session. Discard an earlier read snapshot and expire any
    # already-loaded review/recording; no uncommitted user changes exist here.
    session.rollback()
    # A previous commit uses expire_on_commit=False; rollback can then be a no-op.
    session.expire_all()
    if session.get_bind().dialect.name == "sqlite":
        session.execute(sql_text("BEGIN IMMEDIATE"))
    else:
        # References are shared by all transcripts of a recording: lock that row.
        recording_id = session.scalar(
            select(Transcription.recording_id).where(Transcription.id == transcription_id)
        )
        if recording_id is None:
            raise ApiError(404, "not_found", "Transcription not found.")
        session.execute(select(Recording.id).where(Recording.id == recording_id).with_for_update())
    return _get_transcription(session, transcription_id)


@router.get("/recordings/{recording_id}", response_model=RecordingOut, tags=["history"])
def get_recording(recording_id: str, session: DbSession) -> RecordingOut:
    return recording_out(_get_recording(session, recording_id))


@router.get(
    "/recordings/{recording_id}/audio",
    response_class=FileResponse,
    tags=["history"],
    responses={404: {"description": "Recording or retained audio not found"}},
)
def get_recording_audio(recording_id: str, ctx: Ctx, session: DbSession) -> FileResponse:
    """Download audio retained by server default or explicit per-recording opt-in."""
    recording = _get_recording(session, recording_id)
    if not recording.audio_filename:
        raise ApiError(404, "not_found", "No audio is stored for this recording.")
    path = ctx.settings.audio_dir / Path(recording.audio_filename).name
    if not path.is_file():
        raise ApiError(404, "not_found", "No audio is stored for this recording.")
    return FileResponse(path, media_type=recording.content_type)


@router.delete("/recordings/{recording_id}", status_code=204, tags=["history"])
def remove_recording(recording_id: str, ctx: Ctx, session: DbSession) -> Response:
    """Delete a recording, all of its transcriptions, references and stored audio."""
    delete_recording(session, ctx.settings, _get_recording(session, recording_id))
    return Response(status_code=204)


@router.patch(
    "/transcriptions/{transcription_id}",
    response_model=TranscriptionOut,
    tags=["transcriptions"],
)
def update_transcription(
    transcription_id: str, update: TranscriptionUpdate, session: DbSession
) -> TranscriptionOut:
    """Save a corrected reference text for the recording and/or label the output style.

    The provider's raw text is never modified. References are stored per style on
    the recording, so a correction applies to every transcription of that audio.
    """
    transcription = _get_transcription_for_update(session, transcription_id)
    recording = transcription.recording
    if update.reference_text is not None:
        style = update.reference_style or OutputStyle(transcription.requested_style)
        value = update.reference_text.strip() or None
        _set_reference(recording, style, value)
    elif update.reference_style is not None:
        raise ApiError(422, "validation_error", "reference_style requires reference_text.")
    if update.observed_style is not None:
        transcription.observed_style = update.observed_style.value
    session.commit()
    return transcription_out(transcription, recording)


@router.delete("/transcriptions/{transcription_id}", status_code=204, tags=["transcriptions"])
def remove_transcription(transcription_id: str, ctx: Ctx, session: DbSession) -> Response:
    """Delete one transcription. Deleting the last one also deletes its recording."""
    transcription = _get_transcription(session, transcription_id)
    recording = transcription.recording
    if len(recording.transcriptions) <= 1:
        delete_recording(session, ctx.settings, recording)
    else:
        session.delete(transcription)
        session.commit()
    return Response(status_code=204)


def _review_for(transcription: Transcription) -> TranscriptionReview:
    if transcription.status != "succeeded" or transcription.text is None:
        raise ApiError(409, "transcription_failed", "Only successful transcripts can be reviewed.")
    if transcription.review is None:
        transcription.review = TranscriptionReview()
    return transcription.review


def _reference_value(recording: Recording, style: str | None) -> str | None:
    if style == OutputStyle.STANDARD_GERMAN.value:
        return recording.reference_standard_german
    if style == OutputStyle.SWISS_GERMAN.value:
        return recording.reference_swiss_german
    return None


def _set_reference(recording: Recording, style: OutputStyle, text: str | None) -> None:
    if style is OutputStyle.STANDARD_GERMAN:
        recording.reference_standard_german = text
    else:
        recording.reference_swiss_german = text
    recording.reference_updated_at = utcnow()
    # Reviews must not claim verification of a different reference revision.
    for transcription in recording.transcriptions:
        review = transcription.review
        if review and review.reference_style == style.value and review.accepted_text != text:
            review.verified_against_audio = False
            review.reference_style = None


def _revoke_review_reference(recording: Recording, review: TranscriptionReview) -> None:
    if not review.verified_against_audio or not review.reference_style:
        return
    # Do not erase a reference independently changed after this review.
    if _reference_value(recording, review.reference_style) != review.accepted_text:
        return
    # Another explicit review can still independently support the same reference.
    if any(
        other.review is not None
        and other.review is not review
        and other.review.verified_against_audio
        and other.review.reference_style == review.reference_style
        and other.review.accepted_text == review.accepted_text
        for other in recording.transcriptions
    ):
        return
    _set_reference(recording, OutputStyle(review.reference_style), None)


@router.get("/assistant", tags=["review"])
def get_assistant_status(ctx: Ctx) -> dict[str, Any]:
    """Report text-assistant availability; never sends a transcript or starts a model."""
    return assistant_status(ctx.settings)


@router.patch(
    "/transcriptions/{transcription_id}/review",
    response_model=TranscriptionOut,
    tags=["review"],
)
def review_transcription(
    transcription_id: str, update: ReviewUpdate, ctx: Ctx, session: DbSession
) -> TranscriptionOut:
    """Accept a usable draft, defer it, or explicitly verify it against retained audio.

    Accepting a draft never silently creates an evaluation reference.
    """
    transcription = _get_transcription_for_update(session, transcription_id)
    recording = transcription.recording
    review = _review_for(transcription)

    if update.action != "accept" and (
        update.text is not None
        or update.verified_against_audio
        or update.reference_style is not None
    ):
        raise ApiError(422, "validation_error", "Text and verification require action 'accept'.")
    if update.reference_style is not None and not update.verified_against_audio:
        raise ApiError(422, "validation_error", "A reference style requires audio verification.")

    if update.action == "accept":
        text = (update.text if update.text is not None else transcription.text or "").strip()
        if not text:
            raise ApiError(422, "empty_review", "A confirmed transcript must not be empty.")
        if update.verified_against_audio and (
            not recording.audio_filename
            or not (ctx.settings.audio_dir / Path(recording.audio_filename).name).is_file()
        ):
            raise ApiError(
                409,
                "audio_not_retained",
                "Audio must be retained and replayed before a verified reference can be saved.",
            )
        _revoke_review_reference(recording, review)
        review.state = "accepted"
        review.accepted_text = text
        review.verified_against_audio = update.verified_against_audio
        review.reference_style = None
        if update.verified_against_audio:
            style = update.reference_style or OutputStyle(transcription.requested_style)
            _set_reference(recording, style, text)
            review.reference_style = style.value
    else:
        _revoke_review_reference(recording, review)
        review.state = "deferred" if update.action == "defer" else "pending"
        review.verified_against_audio = False
        review.reference_style = None
        if update.action == "reset":
            review.accepted_text = None
    review.updated_at = utcnow()
    session.commit()
    return transcription_out(transcription, recording)


@router.post(
    "/transcriptions/{transcription_id}/suggestion",
    response_model=TranscriptionOut,
    tags=["review"],
)
async def suggest_transcription(
    transcription_id: str, request: SuggestionRequest, ctx: Ctx, session: DbSession
) -> TranscriptionOut:
    """Suggest a text correction with explicit consent; never uploads the audio.

    A failure is stored on the review and returns the still-usable raw transcript.
    Repeated requests reuse an existing successful suggestion.
    """
    transcription = _get_transcription_for_update(session, transcription_id)
    if transcription.requested_style != OutputStyle.STANDARD_GERMAN.value:
        raise ApiError(
            422,
            "assistant_output_style",
            "KI-Vorschläge sind derzeit nur für hochdeutsche Transkripte verfügbar.",
        )
    review = _review_for(transcription)
    if review.suggestion_status == "ready":
        return transcription_out(transcription, transcription.recording)
    original_text = transcription.text or ""
    if not original_text.strip():
        raise ApiError(
            422, "empty_transcript", "There is no transcript to suggest corrections for."
        )
    # Do not hold a SQLite read transaction while the external assistant works.
    session.commit()
    suggested: str | None = None
    error: str | None = None
    try:
        suggested = await suggest_correction(original_text, ctx.settings)
        if not suggested.strip() or len(suggested) > 20_000:
            raise ApiError(502, "invalid_suggestion", "Claude returned no usable text suggestion.")
    except ApiError as exc:
        error = exc.message
    except Exception:
        # Unexpected failures must not leak upstream text, keys or transcript content.
        error = "The text assistant is unavailable. The original transcript is still available."
    transcription = _get_transcription_for_update(session, transcription_id)
    review = _review_for(transcription)
    if review.suggestion_status != "ready":
        review.suggested_text = suggested if error is None else None
        review.suggestion_status = "ready" if error is None else "failed"
        review.suggestion_error = error
        review.updated_at = utcnow()
    session.commit()
    return transcription_out(transcription, transcription.recording)


@router.api_route(
    "/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
def api_not_found(path: str) -> None:
    raise ApiError(404, "not_found", "Unknown API endpoint.")
