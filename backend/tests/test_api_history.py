from __future__ import annotations

from datetime import timedelta

import pytest
from conftest import FakeProvider, upload
from fastapi.testclient import TestClient

from swissvoice.db import Recording, utcnow
from swissvoice.main import create_app
from swissvoice.providers import ProviderRegistry


def test_reference_correction_and_wer(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider(text="Morgen fahre ich nach Bern.")])
    t = upload(client, wav_bytes).json()["transcription"]
    assert t["evaluation"] is None

    response = client.patch(
        f"/api/transcriptions/{t['id']}",
        json={"reference_text": "Morgen fahre ich nach Basel."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    # Raw provider output is never modified by a correction.
    assert body["text"] == "Morgen fahre ich nach Bern."
    assert body["evaluation"]["reference_style"] == "standard_german"
    assert body["evaluation"]["style_basis"] == "requested"
    assert body["evaluation"]["wer"] == pytest.approx(1 / 5)
    assert body["evaluation"]["word_errors"] == 1

    item = client.get("/api/history").json()["items"][0]
    assert item["reference_standard_german"] == "Morgen fahre ich nach Basel."
    assert item["reference_swiss_german"] is None
    assert item["reference_updated_at"].endswith("Z")


def test_dialect_transcript_is_not_scored_against_standard_reference(
    make_client, wav_bytes
) -> None:
    client = make_client([FakeProvider(text="Morn fahr i uf Bärn")])
    t = upload(client, wav_bytes).json()["transcription"]
    client.patch(
        f"/api/transcriptions/{t['id']}",
        json={"reference_text": "Morgen fahre ich nach Bern", "reference_style": "standard_german"},
    )
    # User labels the actual output as dialect: no dialect reference -> no score.
    body = client.patch(
        f"/api/transcriptions/{t['id']}", json={"observed_style": "swiss_german"}
    ).json()
    assert body["observed_style"] == "swiss_german"
    assert body["evaluation"] is None

    body = client.patch(
        f"/api/transcriptions/{t['id']}",
        json={"reference_text": "Morn fahr i uf Bärn", "reference_style": "swiss_german"},
    ).json()
    assert body["evaluation"]["reference_style"] == "swiss_german"
    assert body["evaluation"]["style_basis"] == "observed"
    assert body["evaluation"]["wer"] == 0

    body = client.patch(f"/api/transcriptions/{t['id']}", json={"observed_style": "mixed"}).json()
    assert body["evaluation"] is None


def test_reference_applies_to_all_transcriptions_of_a_comparison(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider("a", text="eins zwei drei"), FakeProvider("b", text="eins")])
    body = client.post(
        "/api/comparisons",
        files={"audio": ("r.wav", wav_bytes, "audio/wav")},
        data={"providers": ["a", "b"]},
    ).json()
    first = body["results"][0]["id"]
    client.patch(f"/api/transcriptions/{first}", json={"reference_text": "eins zwei drei"})
    item = client.get("/api/history").json()["items"][0]
    wers = {t["provider"]: t["evaluation"]["wer"] for t in item["transcriptions"]}
    assert wers == {"a": 0.0, "b": pytest.approx(2 / 3)}


def test_clearing_a_reference(make_client, wav_bytes) -> None:
    client = make_client()
    t = upload(client, wav_bytes).json()["transcription"]
    client.patch(f"/api/transcriptions/{t['id']}", json={"reference_text": "abc"})
    body = client.patch(f"/api/transcriptions/{t['id']}", json={"reference_text": "  "}).json()
    assert body["evaluation"] is None
    assert client.get("/api/history").json()["items"][0]["reference_standard_german"] is None


def test_patch_validation(make_client, wav_bytes) -> None:
    client = make_client()
    t = upload(client, wav_bytes).json()["transcription"]
    url = f"/api/transcriptions/{t['id']}"
    assert client.patch(url, json={"reference_style": "swiss_german"}).status_code == 422
    assert client.patch(url, json={"observed_style": "elvish"}).status_code == 422
    assert client.patch(url, json={"text": "overwrite raw"}).status_code == 422
    assert client.patch("/api/transcriptions/missing", json={}).status_code == 404


def test_delete_transcription_and_recording(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider("a"), FakeProvider("b")])
    body = client.post(
        "/api/comparisons",
        files={"audio": ("r.wav", wav_bytes, "audio/wav")},
        data={"providers": ["a", "b"]},
    ).json()
    t1, t2 = (r["id"] for r in body["results"])
    recording_id = body["recording"]["id"]

    assert client.delete(f"/api/transcriptions/{t1}").status_code == 204
    item = client.get(f"/api/recordings/{recording_id}").json()
    assert [t["id"] for t in item["transcriptions"]] == [t2]

    # Deleting the last transcription removes the recording and its references.
    assert client.delete(f"/api/transcriptions/{t2}").status_code == 204
    assert client.get(f"/api/recordings/{recording_id}").status_code == 404
    assert client.get("/api/history").json()["total"] == 0
    assert client.delete(f"/api/transcriptions/{t2}").status_code == 404
    assert client.delete(f"/api/recordings/{recording_id}").status_code == 404


def test_history_order_and_pagination(make_client, wav_bytes) -> None:
    client = make_client()
    ids = [upload(client, wav_bytes).json()["recording"]["id"] for _ in range(3)]
    page = client.get("/api/history", params={"limit": 2}).json()
    assert page["total"] == 3
    assert [i["id"] for i in page["items"]] == ids[::-1][:2]
    page2 = client.get("/api/history", params={"limit": 2, "offset": 2}).json()
    assert [i["id"] for i in page2["items"]] == [ids[0]]
    assert client.get("/api/history", params={"limit": 0}).status_code == 422


def test_history_and_corrections_persist_across_restart(make_settings, wav_bytes) -> None:
    settings = make_settings()
    with TestClient(create_app(settings, ProviderRegistry([FakeProvider()]))) as client:
        t = upload(client, wav_bytes).json()["transcription"]
        client.patch(f"/api/transcriptions/{t['id']}", json={"reference_text": "Guten Morgen"})

    # A completely new application instance on the same data directory.
    with TestClient(create_app(make_settings(), ProviderRegistry([FakeProvider()]))) as client:
        history = client.get("/api/history").json()
        assert history["total"] == 1
        item = history["items"][0]
        assert item["reference_standard_german"] == "Guten Morgen"
        assert item["transcriptions"][0]["id"] == t["id"]
        assert item["transcriptions"][0]["text"] == "Guten Morgen Zürich"


def test_retention_purges_old_history(make_client, wav_bytes) -> None:
    client = make_client(history_retention_days=7)
    old_id = upload(client, wav_bytes).json()["recording"]["id"]
    new_id = upload(client, wav_bytes).json()["recording"]["id"]
    session_factory = client.app.state.ctx.session_factory
    with session_factory() as session:
        recording = session.get(Recording, old_id)
        recording.created_at = utcnow() - timedelta(days=8)
        session.commit()
    items = client.get("/api/history").json()["items"]
    assert [i["id"] for i in items] == [new_id]
