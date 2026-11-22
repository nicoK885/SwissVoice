"""Offline tests for assisted review. All audio is synthetic sine-wave fixture data."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from conftest import FakeProvider, upload
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from swissvoice.db import Recording, Transcription, TranscriptionReview
from swissvoice.errors import ApiError
from swissvoice.main import create_app
from swissvoice.providers import ProviderRegistry


def review_url(transcription: dict) -> str:
    return f"/api/transcriptions/{transcription['id']}/review"


def test_acceptance_preserves_raw_and_is_not_a_reference(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider(text="Da muss man sich immer erzählen.")])
    original = upload(client, wav_bytes).json()["transcription"]
    result = client.patch(
        review_url(original),
        json={"action": "accept", "text": "Da muss man sich immer verstellen."},
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["text"] == original["text"]
    assert body["review"]["accepted_text"] == "Da muss man sich immer verstellen."
    assert body["review"]["state"] == "accepted"
    assert body["review"]["verified_against_audio"] is False
    assert body["evaluation"] is None
    recording = client.get("/api/history").json()["items"][0]
    assert recording["reference_standard_german"] is None
    assert recording["reference_swiss_german"] is None


def test_accept_raw_default_and_defer_reset(make_client, wav_bytes) -> None:
    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]
    accepted = client.patch(review_url(original), json={"action": "accept"}).json()
    assert accepted["review"]["accepted_text"] == original["text"]
    deferred = client.patch(review_url(original), json={"action": "defer"}).json()
    assert deferred["review"]["state"] == "deferred"
    reset = client.patch(review_url(original), json={"action": "reset"}).json()
    assert reset["review"]["state"] == "pending"
    assert reset["review"]["accepted_text"] is None
    assert reset["text"] == original["text"]


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "accept", "text": "   "},
        {"action": "accept", "text": "x" * 20001},
        {"action": "accept", "reference_style": "standard_german"},
        {"action": "accept", "unexpected": "field"},
        {"action": "defer", "verified_against_audio": True},
        {"action": "defer", "text": "must not be silently lost"},
        {"action": "reset", "reference_style": "standard_german"},
    ],
)
def test_invalid_reviews_do_not_mutate_history(make_client, wav_bytes, payload) -> None:
    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]
    assert client.patch(review_url(original), json=payload).status_code == 422
    item = client.get("/api/history").json()["items"][0]["transcriptions"][0]
    assert item["text"] == original["text"]
    assert item["review"] is None


def test_verified_reference_requires_retained_audio(make_client, wav_bytes) -> None:
    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]
    result = client.patch(
        review_url(original),
        json={"action": "accept", "text": "Guten Morgen Zürich", "verified_against_audio": True},
    )
    assert result.status_code == 409
    assert result.json()["error"]["code"] == "audio_not_retained"
    assert client.get("/api/history").json()["items"][0]["reference_standard_german"] is None


def test_verified_reference_and_subsequent_edit_revoke_verification(make_client, wav_bytes) -> None:
    client = make_client()
    original = upload(client, wav_bytes, retain_audio="true").json()["transcription"]
    verified = client.patch(
        review_url(original),
        json={"action": "accept", "text": "Guten Morgen Bern", "verified_against_audio": True},
    ).json()
    assert verified["review"]["verified_against_audio"] is True
    assert verified["review"]["reference_style"] == "standard_german"
    assert verified["evaluation"] is not None

    edited = client.patch(
        review_url(original), json={"action": "accept", "text": "Guten Morgen Basel"}
    ).json()
    assert edited["review"]["verified_against_audio"] is False
    assert edited["review"]["reference_style"] is None
    assert edited["evaluation"] is None
    assert client.get("/api/history").json()["items"][0]["reference_standard_german"] is None


def test_reset_verified_review_removes_its_reference(make_client, wav_bytes) -> None:
    client = make_client()
    original = upload(client, wav_bytes, retain_audio="true").json()["transcription"]
    client.patch(
        review_url(original),
        json={"action": "accept", "text": "verified fixture", "verified_against_audio": True},
    )
    result = client.patch(review_url(original), json={"action": "reset"}).json()
    assert result["review"]["state"] == "pending"
    assert result["review"]["verified_against_audio"] is False
    assert result["evaluation"] is None


def test_independently_changed_reference_is_preserved(make_client, wav_bytes) -> None:
    client = make_client()
    original = upload(client, wav_bytes, retain_audio="true").json()["transcription"]
    client.patch(
        review_url(original),
        json={"action": "accept", "text": "first reference", "verified_against_audio": True},
    )
    edited = client.patch(
        f"/api/transcriptions/{original['id']}", json={"reference_text": "independent reference"}
    ).json()
    assert edited["review"]["verified_against_audio"] is False
    client.patch(review_url(original), json={"action": "reset"})
    assert (
        client.get("/api/history").json()["items"][0]["reference_standard_german"]
        == "independent reference"
    )


def test_dialect_reference_does_not_relabel_raw_output(make_client, wav_bytes) -> None:
    client = make_client()
    original = upload(client, wav_bytes, retain_audio="true").json()["transcription"]
    result = client.patch(
        review_url(original),
        json={
            "action": "accept",
            "text": "Guete Morge",
            "verified_against_audio": True,
            "reference_style": "swiss_german",
        },
    ).json()
    assert result["observed_style"] == "unknown"
    assert result["evaluation"] is None
    item = client.get("/api/history").json()["items"][0]
    assert item["reference_swiss_german"] == "Guete Morge"
    assert item["reference_standard_german"] is None


def test_retention_override_is_per_request(make_client, wav_bytes) -> None:
    client = make_client(retain_audio=False)
    retained = upload(client, wav_bytes, retain_audio="true").json()["recording"]
    discarded = upload(client, wav_bytes).json()["recording"]
    assert retained["audio_retained"] is True
    assert client.get(f"/api/recordings/{retained['id']}/audio").status_code == 200
    assert discarded["audio_retained"] is False
    assert client.get(f"/api/recordings/{discarded['id']}/audio").status_code == 404
    assert client.get("/api/providers").json()["retain_audio"] is False

    retained_default = make_client(retain_audio=True)
    opted_out = upload(retained_default, wav_bytes, retain_audio="false").json()["recording"]
    assert opted_out["audio_retained"] is False


def test_comparison_retention_override(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider("a"), FakeProvider("b")], retain_audio=False)
    result = client.post(
        "/api/comparisons",
        files={"audio": ("synthetic.wav", wav_bytes, "audio/wav")},
        data={"providers": ["a", "b"], "retain_audio": "true"},
    )
    assert result.status_code == 201, result.text
    assert result.json()["recording"]["audio_retained"] is True


def test_suggestion_requires_consent_and_keeps_raw(monkeypatch, make_client, wav_bytes) -> None:
    corrected = "Da muss man sich immer verstellen."
    helper = AsyncMock(return_value=corrected)
    monkeypatch.setattr("swissvoice.api.suggest_correction", helper)
    client = make_client([FakeProvider(text="Da muss man sich immer erzählen.")])
    original = upload(client, wav_bytes).json()["transcription"]
    url = f"/api/transcriptions/{original['id']}/suggestion"
    for payload in ({}, {"consent": False}):
        assert client.post(url, json=payload).status_code == 422
    helper.assert_not_called()

    result = client.post(url, json={"consent": True})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["text"] == original["text"]
    assert body["review"]["suggested_text"] == corrected
    assert body["review"]["state"] == "pending"
    assert body["review"]["suggestion_status"] == "ready"
    assert body["review"]["accepted_text"] is None
    assert body["evaluation"] is None
    assert helper.call_args.args[0] == original["text"]
    assert len(helper.call_args.args) == 2

    # Retry reuses the result, avoiding an unnecessary subscription request.
    again = client.post(url, json={"consent": True}).json()
    assert again["review"]["suggested_text"] == corrected
    assert helper.await_count == 1


@pytest.mark.parametrize(
    "error",
    [
        ApiError(503, "assistant_unavailable", "Claude is not configured."),
        ApiError(504, "assistant_timeout", "Claude did not finish in time."),
        RuntimeError("PRIVATE_TRANSCRIPT_SECRET"),
    ],
)
def test_suggestion_failure_leaves_raw_and_review_usable(
    monkeypatch, make_client, wav_bytes, error
) -> None:
    helper = AsyncMock(side_effect=error)
    monkeypatch.setattr("swissvoice.api.suggest_correction", helper)
    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]
    result = client.post(f"/api/transcriptions/{original['id']}/suggestion", json={"consent": True})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["text"] == original["text"]
    assert body["review"]["suggestion_status"] == "failed"
    assert body["review"]["suggested_text"] is None
    assert "PRIVATE_TRANSCRIPT_SECRET" not in result.text
    accepted = client.patch(review_url(original), json={"action": "accept"}).json()
    assert accepted["review"]["state"] == "accepted"


@pytest.mark.parametrize("invalid", ["", " ", "x" * 20001])
def test_invalid_suggestions_are_not_saved(monkeypatch, make_client, wav_bytes, invalid) -> None:
    monkeypatch.setattr("swissvoice.api.suggest_correction", AsyncMock(return_value=invalid))
    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]
    body = client.post(
        f"/api/transcriptions/{original['id']}/suggestion", json={"consent": True}
    ).json()
    assert body["review"]["suggestion_status"] == "failed"
    assert body["review"]["suggested_text"] is None


def test_review_survives_real_application_restart(make_settings, wav_bytes) -> None:
    settings = make_settings()
    with TestClient(create_app(settings, ProviderRegistry([FakeProvider()]))) as client:
        original = upload(client, wav_bytes).json()["transcription"]
        client.patch(review_url(original), json={"action": "accept", "text": "Reviewed fixture"})
    with TestClient(create_app(settings, ProviderRegistry([FakeProvider()]))) as client:
        result = client.get("/api/history").json()["items"][0]["transcriptions"][0]
        assert result["text"] == original["text"]
        assert result["review"]["accepted_text"] == "Reviewed fixture"
        assert result["review"]["state"] == "accepted"


def test_deleting_recording_cascades_review_and_audio(make_client, wav_bytes) -> None:
    client = make_client()
    created = upload(client, wav_bytes, retain_audio="true").json()
    original = created["transcription"]
    client.patch(review_url(original), json={"action": "accept"})
    assert client.delete(f"/api/recordings/{created['recording']['id']}").status_code == 204
    with client.app.state.ctx.session_factory() as session:
        assert session.scalars(select(TranscriptionReview)).all() == []
    assert list(client.app.state.ctx.settings.audio_dir.iterdir()) == []


def test_new_routes_require_access_token(monkeypatch, make_client) -> None:
    helper = AsyncMock()
    monkeypatch.setattr("swissvoice.api.suggest_correction", helper)
    client = make_client(access_token="test-only-access")
    assert client.get("/api/assistant").status_code == 401
    assert (
        client.patch("/api/transcriptions/id/review", json={"action": "accept"}).status_code == 401
    )
    assert (
        client.post("/api/transcriptions/id/suggestion", json={"consent": True}).status_code == 401
    )
    helper.assert_not_called()


def test_assistant_status_does_not_start_a_model(monkeypatch, make_client) -> None:
    helper = AsyncMock()
    monkeypatch.setattr("swissvoice.api.suggest_correction", helper)
    monkeypatch.setattr(
        "swissvoice.api.assistant_status",
        lambda settings: {"available": False, "reason": "disabled"},
    )
    result = make_client().get("/api/assistant")
    assert result.status_code == 200
    assert result.json() == {"available": False, "reason": "disabled"}
    helper.assert_not_called()


def test_existing_v01_database_is_extended_without_changing_records(make_settings) -> None:
    settings = make_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    legacy = create_engine(settings.resolved_database_url)
    Recording.__table__.create(legacy)
    Transcription.__table__.create(legacy)
    with legacy.begin() as connection:
        connection.execute(
            Recording.__table__.insert().values(
                id="legacy-recording",
                source="upload",
                container="wav",
                content_type="audio/wav",
                size_bytes=12,
                duration_seconds=1.0,
                reference_standard_german="Existing reference",
            )
        )
        connection.execute(
            Transcription.__table__.insert().values(
                id="legacy-transcript",
                recording_id="legacy-recording",
                provider="fake",
                provider_label="Fixture",
                model="fixture",
                requested_style="standard_german",
                status="succeeded",
                text="Existing raw transcript",
            )
        )
    assert "transcription_reviews" not in inspect(legacy).get_table_names()
    legacy.dispose()

    with TestClient(create_app(settings, ProviderRegistry([FakeProvider()]))) as client:
        result = client.get("/api/history").json()["items"][0]
        assert result["id"] == "legacy-recording"
        assert result["reference_standard_german"] == "Existing reference"
        assert result["transcriptions"][0]["text"] == "Existing raw transcript"
        assert result["transcriptions"][0]["review"] is None
        reviewed = client.patch(
            "/api/transcriptions/legacy-transcript/review",
            json={"action": "accept", "text": "New draft"},
        )
        assert reviewed.status_code == 200
        with Session(client.app.state.ctx.session_factory.kw["bind"]) as session:
            assert len(session.scalars(select(TranscriptionReview)).all()) == 1


@pytest.mark.parametrize("later_state", ["accepted", "deferred"])
def test_suggestion_completion_preserves_later_review(
    monkeypatch, make_client, wav_bytes, later_state
) -> None:
    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]

    async def complete_after_review(text, settings):
        with client.app.state.ctx.session_factory() as session:
            current = session.get(TranscriptionReview, original["id"])
            assert current is not None
            current.state = later_state
            current.accepted_text = "User decision made during suggestion"
            session.commit()
        return "A later assistant suggestion"

    monkeypatch.setattr("swissvoice.api.suggest_correction", complete_after_review)
    result = client.post(f"/api/transcriptions/{original['id']}/suggestion", json={"consent": True})
    assert result.status_code == 200, result.text
    reviewed = result.json()["review"]
    assert reviewed["state"] == later_state
    assert reviewed["accepted_text"] == "User decision made during suggestion"
    assert reviewed["suggested_text"] == "A later assistant suggestion"
    assert result.json()["text"] == original["text"]


def test_suggestion_completion_does_not_recreate_deleted_recording(
    monkeypatch, make_client, wav_bytes
) -> None:
    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]

    async def complete_after_delete(text, settings):
        with client.app.state.ctx.session_factory() as session:
            current = session.get(Transcription, original["id"])
            assert current is not None
            session.delete(current.recording)
            session.commit()
        return "Suggestion for a now-deleted recording"

    monkeypatch.setattr("swissvoice.api.suggest_correction", complete_after_delete)
    result = client.post(f"/api/transcriptions/{original['id']}/suggestion", json={"consent": True})
    assert result.status_code == 404, result.text
    assert result.json()["error"]["code"] == "not_found"
    assert client.get("/api/history").json()["items"] == []
    with client.app.state.ctx.session_factory() as session:
        assert session.scalars(select(TranscriptionReview)).all() == []


def test_concurrent_first_reviews_are_serialized(monkeypatch, make_client, wav_bytes, caplog):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from swissvoice import api

    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]
    barrier = Barrier(2)
    get_locked = api._get_transcription_for_update

    def synchronized(session, transcription_id):
        barrier.wait(timeout=10)
        return get_locked(session, transcription_id)

    monkeypatch.setattr(api, "_get_transcription_for_update", synchronized)
    sentinel = "SYNTHETIC_PRIVATE_CONCURRENT_TEXT"

    def accept(index):
        return client.patch(
            review_url(original), json={"action": "accept", "text": f"{sentinel}-{index}"}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(accept, [1, 2]))
    assert [result.status_code for result in results] == [200, 200]
    assert all(result.json()["text"] == original["text"] for result in results)
    assert sentinel not in caplog.text
    with client.app.state.ctx.session_factory() as session:
        reviews = session.scalars(select(TranscriptionReview)).all()
        assert len(reviews) == 1
        assert reviews[0].accepted_text in {f"{sentinel}-1", f"{sentinel}-2"}


def test_stale_review_reload_revokes_newer_reference(make_client, wav_bytes):
    from swissvoice import api
    from swissvoice.schemas import ReviewUpdate

    client = make_client()
    original = upload(client, wav_bytes, retain_audio="true").json()["transcription"]
    client.patch(review_url(original), json={"action": "reset"})
    ctx = client.app.state.ctx
    with ctx.session_factory() as first, ctx.session_factory() as stale:
        before_a = first.get(Transcription, original["id"])
        before_b = stale.get(Transcription, original["id"])
        assert before_a is not None and before_b is not None
        old_review = before_b.review
        old_recording = before_b.recording
        assert old_review is not None and old_review.verified_against_audio is False
        assert old_recording.reference_standard_german is None

        api.review_transcription(
            original["id"],
            ReviewUpdate(action="accept", text="Verified fixture A", verified_against_audio=True),
            ctx,
            first,
        )
        edited = api.review_transcription(
            original["id"], ReviewUpdate(action="accept", text="Unverified fixture B"), ctx, stale
        )
        assert edited.review is not None
        assert edited.review.verified_against_audio is False
        assert edited.review.reference_style is None

    saved = client.get("/api/history").json()["items"][0]
    review = saved["transcriptions"][0]["review"]
    assert review["accepted_text"] == "Unverified fixture B"
    assert review["verified_against_audio"] is False
    assert saved["reference_standard_german"] is None
    assert saved["transcriptions"][0]["text"] == original["text"]


def test_sql_failure_logs_hide_transcript_parameters(monkeypatch, make_client, wav_bytes, caplog):
    from swissvoice import api

    client = make_client()
    original = upload(client, wav_bytes).json()["transcription"]
    client.patch(review_url(original), json={"action": "accept"})
    get_locked = api._get_transcription_for_update
    sentinel = "SYNTHETIC_PRIVATE_DATABASE_TEXT"

    def duplicate_row(session, transcription_id):
        transcription = get_locked(session, transcription_id)
        session.execute(
            TranscriptionReview.__table__.insert().values(
                transcription_id=transcription_id, accepted_text=sentinel
            )
        )
        return transcription

    monkeypatch.setattr(api, "_get_transcription_for_update", duplicate_row)
    # Reuse the already-started app, but capture the deliberate server error as HTTP.
    unchecked = TestClient(client.app, raise_server_exceptions=False)
    try:
        result = unchecked.patch(review_url(original), json={"action": "accept"})
    finally:
        unchecked.close()
    assert result.status_code == 500
    assert sentinel not in result.text
    assert sentinel not in caplog.text
    assert "SQL parameters hidden" in caplog.text


def test_suggestion_rejects_dialect_output_before_assistant(monkeypatch, make_client, wav_bytes):
    helper = AsyncMock(return_value="This must never be requested")
    monkeypatch.setattr("swissvoice.api.suggest_correction", helper)
    client = make_client()
    original = upload(client, wav_bytes, output_style="swiss_german").json()["transcription"]
    result = client.post(f"/api/transcriptions/{original['id']}/suggestion", json={"consent": True})
    assert result.status_code == 422, result.text
    assert result.json()["error"]["code"] == "assistant_output_style"
    helper.assert_not_called()
    saved = client.get("/api/history").json()["items"][0]["transcriptions"][0]
    assert saved["text"] == original["text"]
    assert saved["review"] is None
