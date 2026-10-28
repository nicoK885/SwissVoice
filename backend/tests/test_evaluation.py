from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from conftest import FakeProvider, make_wav

from swissvoice.cli import main as cli_main
from swissvoice.config import REPO_ROOT
from swissvoice.evaluation.manifest import ManifestEntry, load_hypotheses, load_manifest
from swissvoice.evaluation.report import write_results
from swissvoice.evaluation.runner import (
    evaluate_hypotheses,
    evaluate_live,
    score_row,
    summarize,
)
from swissvoice.providers import OutputStyle, ProviderError, ProviderRegistry

FIXTURES = REPO_ROOT / "dataset" / "fixtures"


def load_fixture_rows():
    entries = load_manifest(FIXTURES / "manifest.fixture.jsonl")
    hypotheses = load_hypotheses(FIXTURES / "hypotheses.fixture.jsonl")
    return entries, evaluate_hypotheses(entries, hypotheses)


def test_fixture_manifest_is_marked_synthetic() -> None:
    entries = load_manifest(FIXTURES / "manifest.fixture.jsonl")
    assert len(entries) == 3
    assert all(e.synthetic for e in entries)


def test_fixture_evaluation_matches_hand_computed_values() -> None:
    _, rows = load_fixture_rows()
    summaries = {(s.provider, s.output_style): s for s in summarize(rows)}

    a_std = summaries[("example_a", "standard_german")]
    # 0/8 + 1/7 (geben->gehen) + 1/9 (neun->9) = 2/24
    assert (a_std.items, a_std.succeeded, a_std.scored) == (3, 3, 3)
    assert a_std.corpus_wer == pytest.approx(2 / 24)
    assert a_std.term_recall == 1.0
    assert a_std.mean_latency_seconds == pytest.approx(1.5)
    assert a_std.mean_real_time_factor == pytest.approx((0.5 + 0.5 + 0.5) / 3)

    a_dialect = summaries[("example_a", "swiss_german")]
    # Dialect output is scored against the dialect reference only: 1/8 + 0/6.
    # fixture-003 has no dialect reference and is unscored, not an error.
    assert (a_dialect.succeeded, a_dialect.scored) == (3, 2)
    assert a_dialect.corpus_wer == pytest.approx(1 / 14)

    b_std = summaries[("example_b", "standard_german")]
    # One failure; 1 deletion (bitte) over 7 + 0 over 9.
    assert (b_std.succeeded, b_std.failed, b_std.scored) == (2, 1, 2)
    assert b_std.corpus_wer == pytest.approx(1 / 16)


def test_dialect_output_never_scored_against_standard_reference() -> None:
    entry = ManifestEntry(
        id="x",
        reference_swiss_german=None,
        reference_standard_german="Morgen fahre ich nach Bern",
    )
    row = score_row(entry, "p", "m", "swiss_german", "Morn fahr i uf Bärn", 1.0, 2.0)
    assert row.status == "succeeded"
    assert row.wer is None
    assert row.reference_style is None


def test_raw_transcript_is_kept_unchanged() -> None:
    entry = ManifestEntry(id="x", reference_standard_german="Grüsse aus Zürich")
    raw = "  Grüße aus Zürich!! "
    row = score_row(entry, "p", "m", "standard_german", raw, None, None)
    assert row.raw_transcript == raw
    assert row.normalized_hypothesis == "grüsse aus zürich"
    assert row.wer == 0.0


def test_manifest_csv_and_aliases(tmp_path: Path) -> None:
    path = tmp_path / "m.csv"
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "audio_path", "reference_transcription", "technical_terms"])
        writer.writerow(["r1", "audio/r1.m4a", "Grüezi", "SBB; ETH Zürich"])
    [entry] = load_manifest(path)
    assert entry.reference_swiss_german == "Grüezi"
    assert entry.technical_terms == ["SBB", "ETH Zürich"]
    assert entry.resolve_audio(tmp_path) == (tmp_path / "audio" / "r1.m4a").resolve()


def test_manifest_with_utf8_bom(tmp_path: Path) -> None:
    # Windows PowerShell 5.1 `Set-Content -Encoding utf8` writes a BOM.
    path = tmp_path / "bom.jsonl"
    line = '{"id": "pilot-01", "reference_standard_german": "Grüezi Zürich"}\n'
    path.write_bytes(b"\xef\xbb\xbf" + line.encode("utf-8"))
    [entry] = load_manifest(path)
    assert entry.id == "pilot-01"
    assert entry.reference_standard_german == "Grüezi Zürich"


def test_manifest_rejects_duplicates_and_unknown_fields(tmp_path: Path) -> None:
    dup = tmp_path / "dup.jsonl"
    dup.write_text('{"id": "a"}\n{"id": "a"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"dup.jsonl:2: duplicate recording id 'a'"):
        load_manifest(dup)
    unknown = tmp_path / "unknown.jsonl"
    unknown.write_text('{"id": "a", "colour": "red"}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_manifest(unknown)


def test_write_results(tmp_path: Path) -> None:
    _, rows = load_fixture_rows()
    paths = write_results(rows, summarize(rows), tmp_path / "out", {"mode": "test"})
    payload = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert len(payload["results"]) == 9
    assert payload["results"][1]["raw_transcript"] == "Kannst du mir bitte das Salz gehen?"
    with paths["csv"].open(encoding="utf-8") as fh:
        assert len(list(csv.DictReader(fh))) == 9
    report = paths["report"].read_text(encoding="utf-8")
    assert "Warning: synthetic data" in report
    assert "8.3 %" in report  # example_a standard_german corpus WER
    assert "simulated timeout" in report
    assert "## Limitations" in report


def test_evaluate_live_with_fake_providers(make_settings, tmp_path: Path) -> None:
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    (audio_dir / "r1.wav").write_bytes(make_wav(1.0))
    entries = [
        ManifestEntry(
            id="r1",
            audio_path="audio/r1.wav",
            reference_standard_german="Guten Morgen Zürich",
            technical_terms=["Zürich"],
        ),
        ManifestEntry(id="r2", audio_path="audio/missing.wav"),
    ]
    good = FakeProvider("good", text="Guten Morgen Zürich")
    bad = FakeProvider("bad", error=ProviderError("provider_error", "nope"))
    rows = evaluate_live(
        entries,
        tmp_path,
        ProviderRegistry([good, bad]),
        ["good", "bad"],
        [OutputStyle.STANDARD_GERMAN],
        make_settings(),
        "de",
        progress=False,
    )
    by_key = {(r.recording_id, r.provider): r for r in rows}
    assert by_key[("r1", "good")].wer == 0.0
    assert by_key[("r1", "good")].audio_duration_seconds == pytest.approx(1.0, abs=0.01)
    assert by_key[("r1", "good")].real_time_factor is not None
    assert by_key[("r1", "bad")].error_code == "provider_error"
    assert by_key[("r2", "good")].error_code == "audio_missing"
    # Term hints are opt-in: the provider did not receive the manifest terms.
    assert good.calls[0][1].context_hint is None


def test_cli_evaluate_offline(tmp_path: Path, capsys) -> None:
    out = tmp_path / "eval"
    code = cli_main(
        [
            "evaluate",
            "--manifest",
            str(FIXTURES / "manifest.fixture.jsonl"),
            "--hypotheses",
            str(FIXTURES / "hypotheses.fixture.jsonl"),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    assert (out / "report.md").is_file()
    assert (out / "results.csv").is_file()
    assert "example_a/standard_german: 3/3 ok, WER 8.3%" in capsys.readouterr().out


def test_cli_refuses_cloud_without_confirmation(tmp_path: Path, capsys) -> None:
    code = cli_main(
        [
            "evaluate",
            "--manifest",
            str(FIXTURES / "manifest.fixture.jsonl"),
            "--providers",
            "openai",
            "--out",
            str(tmp_path),
        ]
    )
    assert code == 2
    assert "--allow-cloud" in capsys.readouterr().err


def test_cli_purge_requires_confirmation(monkeypatch, tmp_path: Path, capsys) -> None:
    from swissvoice import config

    monkeypatch.setenv("SWISSVOICE_DATA_DIR", str(tmp_path / "data"))
    config.get_settings.cache_clear()
    try:
        assert cli_main(["purge"]) == 2
        assert cli_main(["purge", "--yes"]) == 0
        assert "Deleted 0 recordings" in capsys.readouterr().out
    finally:
        config.get_settings.cache_clear()


def test_manifest_template_is_valid() -> None:
    # The template only contains comment lines, so it loads as an empty manifest.
    assert load_manifest(REPO_ROOT / "dataset" / "manifest.template.jsonl") == []


def test_cli_live_run_records_settings_and_never_downloads(monkeypatch, tmp_path: Path) -> None:
    from swissvoice import config

    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    (audio_dir / "pilot-01.wav").write_bytes(make_wav(1.0))
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(
        json.dumps(
            {
                "id": "pilot-01",
                "audio_path": "audio/pilot-01.wav",
                "reference_standard_german": "Morgen fahre ich mit dem Zug nach Zürich.",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SWISSVOICE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SWISSVOICE_ENABLE_FIXTURE_PROVIDERS", "true")
    monkeypatch.setenv("SWISSVOICE_WHISPER_MODEL", "small")
    monkeypatch.setenv("SWISSVOICE_WHISPER_DOWNLOAD_ROOT", str(tmp_path / "empty-models"))
    config.get_settings.cache_clear()
    out = tmp_path / "out"
    try:
        code = cli_main(
            [
                "evaluate",
                "--manifest",
                str(manifest),
                "--providers",
                "whisper_local,fixture_a",
                "--out",
                str(out),
            ]
        )
    finally:
        config.get_settings.cache_clear()
    assert code == 0
    payload = json.loads((out / "results.json").read_text(encoding="utf-8"))
    meta = payload["metadata"]
    assert meta["provider_settings"]["whisper_local"]["model"] == "small"
    assert meta["provider_settings"]["whisper_local"]["compute_type"] == "int8"
    assert meta["machine"]["swissvoice"] == "0.1.0"
    assert meta["language"] == "de"
    rows = {r["provider"]: r for r in payload["results"]}
    # The small model is not in the (empty) model directory: reported, not downloaded.
    assert rows["whisper_local"]["error_code"] == "provider_unavailable"
    assert not (tmp_path / "empty-models").exists() or not any(
        (tmp_path / "empty-models").iterdir()
    )
    assert rows["fixture_a"]["status"] == "succeeded"
    assert rows["fixture_a"]["audio_duration_seconds"] == pytest.approx(1.0, abs=0.01)
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "## Run settings" in report
    assert "whisper_local: model=small" in report


def test_manifest_errors_point_to_the_line(tmp_path: Path) -> None:
    path = tmp_path / "m.jsonl"
    lines = [
        "// comment line",
        '{"id": "pilot-01"}',
        "",
        '{"id": "pilot-02", "refrence_standard_german": "typo in the field name"}',
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"m.jsonl:4: refrence_standard_german: Extra inputs"):
        load_manifest(path)
    path.write_text('["not", "an", "object"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"m.jsonl:1: each line must be a JSON object"):
        load_manifest(path)


def test_cli_reports_manifest_problems_without_traceback(tmp_path: Path, capsys) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"id": "pilot-01", "audio_path": "a.webm",}\n', encoding="utf-8")
    assert cli_main(["evaluate", "--manifest", str(bad), "--providers", "whisper_local"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: bad.jsonl:1: invalid JSON")
    assert "Traceback" not in err

    missing = tmp_path / "missing.jsonl"
    assert cli_main(["evaluate", "--manifest", str(missing), "--providers", "whisper_local"]) == 2
    assert "error: file not found" in capsys.readouterr().err
