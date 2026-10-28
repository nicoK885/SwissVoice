from __future__ import annotations

from conftest import FakeProvider

from swissvoice.providers import ProviderError


def compare(client, data, providers, **form):
    return client.post(
        "/api/comparisons",
        files={"audio": ("rec.wav", data, "audio/wav")},
        data={"providers": providers, **form},
    )


def test_complete_comparison_uses_same_recording(make_client, wav_bytes) -> None:
    a = FakeProvider("a", text="Morgen fahre ich nach Bern")
    b = FakeProvider("b", text="Morgen fahre ich nach Basel")
    client = make_client([a, b])
    response = compare(client, wav_bytes, ["a", "b"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["outcome"] == "complete"
    results = {r["provider"]: r for r in body["results"]}
    assert results["a"]["text"] == "Morgen fahre ich nach Bern"
    assert results["b"]["text"] == "Morgen fahre ich nach Basel"
    assert {r["recording_id"] for r in body["results"]} == {body["recording"]["id"]}
    assert {r["comparison_id"] for r in body["results"]} == {body["comparison_id"]}
    # Both providers received byte-identical audio.
    assert a.calls[0][0].path.name == b.calls[0][0].path.name
    assert a.calls[0][0].size_bytes == b.calls[0][0].size_bytes

    history = client.get("/api/history").json()
    assert history["total"] == 1
    assert len(history["items"][0]["transcriptions"]) == 2


def test_partial_comparison(make_client, wav_bytes) -> None:
    ok = FakeProvider("ok", text="Hallo")
    bad = FakeProvider("bad", error=ProviderError("provider_auth_failed", "Key rejected."))
    client = make_client([ok, bad])
    response = compare(client, wav_bytes, ["ok", "bad"])
    assert response.status_code == 201
    body = response.json()
    assert body["outcome"] == "partial"
    results = {r["provider"]: r for r in body["results"]}
    assert results["ok"]["status"] == "succeeded"
    assert results["bad"]["status"] == "failed"
    assert results["bad"]["text"] is None
    assert results["bad"]["error"] == {"code": "provider_auth_failed", "message": "Key rejected."}


def test_all_providers_failed(make_client, wav_bytes) -> None:
    client = make_client(
        [
            FakeProvider("a", error=ProviderError("provider_error", "A down.")),
            FakeProvider("b", delay=1.0),
        ],
        provider_timeout_seconds=0.1,
    )
    response = compare(client, wav_bytes, ["a", "b"])
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "all_providers_failed"
    assert error["details"]["outcome"] == "failed"
    codes = {r["provider"]: r["error"]["code"] for r in error["details"]["results"]}
    assert codes == {"a": "provider_error", "b": "provider_timeout"}
    assert client.get("/api/history").json()["total"] == 0


def test_comparison_requires_two_distinct_providers(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider("a"), FakeProvider("b")])
    for providers in (["a"], ["a", "a"]):
        response = compare(client, wav_bytes, providers)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_comparison"


def test_comparison_with_unavailable_provider(make_client, wav_bytes) -> None:
    client = make_client([FakeProvider("a"), FakeProvider("b", available=False)])
    response = compare(client, wav_bytes, ["a", "b"])
    assert response.status_code == 503
    assert response.json()["error"]["details"]["provider"] == "b"


def test_comparison_runs_providers_concurrently(make_client, wav_bytes) -> None:
    import time

    client = make_client([FakeProvider("a", delay=0.5), FakeProvider("b", delay=0.5)])
    started = time.perf_counter()
    assert compare(client, wav_bytes, ["a", "b"]).status_code == 201
    assert time.perf_counter() - started < 0.95
