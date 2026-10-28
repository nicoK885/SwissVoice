"""Export evaluation results to CSV, JSON and a Markdown summary.

Every number in the report is computed from the rows of the run. Nothing is
estimated or filled in; missing values are shown as "n/a".
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .metrics import normalize_text
from .runner import EvalRow, ProviderSummary

NORMALISATION_RULES = (
    "Unicode NFKC + casefold (ß → ss), apostrophes removed, other punctuation and "
    "symbols replaced by spaces, whitespace collapsed. Numbers are not verbalised."
)


def _fmt(value: float | None, digits: int = 3, percent: bool = False) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f} %" if percent else f"{value:.{digits}f}"


def write_results(
    rows: list[EvalRow],
    summaries: list[ProviderSummary],
    out_dir: Path,
    metadata: dict[str, Any],
) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "csv": out_dir / "results.csv",
        "json": out_dir / "results.json",
        "summary_csv": out_dir / "summary.csv",
        "report": out_dir / "report.md",
    }

    with paths["csv"].open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=[f.name for f in fields(EvalRow)])
        writer.writeheader()
        for row in rows:
            writer.writerow(row.as_dict())

    with paths["summary_csv"].open("w", encoding="utf-8", newline="") as fh:
        names = [f.name for f in fields(ProviderSummary)]
        writer = csv.DictWriter(fh, fieldnames=names)
        writer.writeheader()
        for summary in summaries:
            data = asdict(summary)
            data["models"] = ";".join(summary.models)
            writer.writerow(data)

    payload = {
        "metadata": metadata,
        "normalisation": NORMALISATION_RULES,
        "summary": [asdict(s) for s in summaries],
        "results": [row.as_dict() for row in rows],
    }
    paths["json"].write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    paths["report"].write_text(render_markdown(rows, summaries, metadata), encoding="utf-8")
    return paths


def _settings_lines(metadata: dict[str, Any]) -> list[str]:
    provider_settings = metadata.get("provider_settings")
    if not isinstance(provider_settings, dict):
        return []
    lines = ["## Run settings", ""]
    if metadata.get("language"):
        lines.append(f"- Language hint: {metadata['language']}")
    if metadata.get("styles"):
        lines.append(f"- Requested styles: {', '.join(metadata['styles'])}")
    if metadata.get("timeout_seconds"):
        lines.append(f"- Provider timeout: {metadata['timeout_seconds']} s")
    for provider, values in provider_settings.items():
        detail = ", ".join(f"{k}={v}" for k, v in values.items()) or "defaults"
        lines.append(f"- {provider}: {detail}")
    machine = metadata.get("machine")
    if isinstance(machine, dict):
        lines.append("- Machine: " + ", ".join(f"{k} {v}" for k, v in machine.items()))
    lines.append("")
    return lines


def render_markdown(
    rows: list[EvalRow], summaries: list[ProviderSummary], metadata: dict[str, Any]
) -> str:
    recordings = sorted({r.recording_id for r in rows})
    synthetic = sorted({r.recording_id for r in rows if r.synthetic})
    lines = [
        "# SwissVoice evaluation report",
        "",
        f"- Generated: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Mode: {metadata.get('mode', 'n/a')}",
        f"- Manifest: `{metadata.get('manifest', 'n/a')}`",
        f"- Recordings: {len(recordings)}",
        f"- Providers: {', '.join(sorted({r.provider for r in rows})) or 'none'}",
        f"- Term hints passed to providers: {'yes' if metadata.get('use_term_hints') else 'no'}",
        "",
    ]
    lines += _settings_lines(metadata)
    if synthetic:
        lines += [
            "> **Warning: synthetic data.** "
            f"{len(synthetic)} of {len(recordings)} recordings are marked `synthetic` "
            "(fixtures or generated audio). Results on them test the software only and "
            "say nothing about Swiss German recognition quality.",
            "",
        ]

    lines += [
        "## Summary",
        "",
        "| Provider | Requested style | Items | OK | Failed | Scored | WER | CER "
        "| Mean latency (s) | Median latency (s) | Mean RTF | Term recall |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in summaries:
        lines.append(
            f"| {s.provider} | {s.output_style} | {s.items} | {s.succeeded} | {s.failed} "
            f"| {s.scored} | {_fmt(s.corpus_wer, percent=True)} | "
            f"{_fmt(s.corpus_cer, percent=True)} | {_fmt(s.mean_latency_seconds, 2)} | "
            f"{_fmt(s.median_latency_seconds, 2)} | {_fmt(s.mean_real_time_factor, 2)} | "
            f"{_fmt(s.term_recall, percent=True)} |"
        )

    lines += [
        "",
        "WER/CER are corpus-level (edits summed over all scored items, divided by the "
        "total reference length). RTF = processing time / audio duration (below 1 is "
        "faster than real time). 'Scored' counts successful items that had a reference "
        "in the requested style; others are not counted as errors.",
        "",
        f"Normalisation: {NORMALISATION_RULES}",
        "",
    ]

    failures = [r for r in rows if r.status != "succeeded"]
    if failures:
        lines += [
            "## Failures",
            "",
            "| Recording | Provider | Style | Error |",
            "|---|---|---|---|",
        ]
        for r in failures:
            message = (r.error_message or "").replace("|", "/")
            lines.append(
                f"| {r.recording_id} | {r.provider} | {r.output_style} | "
                f"{r.error_code}: {message} |"
            )
        lines.append("")

    unscored = [r for r in rows if r.status == "succeeded" and r.reference_words is None]
    if unscored:
        lines += [
            "## Unscored items",
            "",
            f"{len(unscored)} successful transcripts had no reference in the requested "
            "style and were not scored.",
            "",
        ]

    lines += [
        "## Per-recording results",
        "",
        "| Recording | Provider | Style | WER | CER | Raw transcript |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        text = (r.raw_transcript or "").replace("|", "/").replace("\n", " ")
        if len(text) > 120:
            text = text[:117] + "..."
        lines.append(
            f"| {r.recording_id} | {r.provider} | {r.output_style} | "
            f"{_fmt(r.wer, percent=True)} | {_fmt(r.cer, percent=True)} | {text} |"
        )

    lines += [
        "",
        "## Limitations",
        "",
        f"- Small sample ({len(recordings)} recordings); no confidence intervals or "
        "significance tests are computed. Differences of a few points are not meaningful.",
        "- Swiss German has no standard orthography. Dialect WER largely measures "
        "spelling agreement with the reference author, not only recognition errors.",
        "- Standard German output is scored against a single Standard German reference; "
        "valid paraphrases or word-order changes count as errors.",
        "- Numbers, abbreviations and compounds are not normalised "
        "(`2` vs `zwei`, `E-Mail` vs `Email`).",
        "- The style used for scoring is the *requested* style; if a provider ignored "
        "the request (e.g. produced dialect when Standard German was requested), its WER "
        "is inflated. Inspect raw transcripts before drawing conclusions.",
        "- Latency includes network time for cloud providers and depends on hardware for "
        "local providers.",
        "",
        f"Example of normalisation: `{normalize_text('Grüezi! Wie geht’s, Strasse/Straße?')}`",
        "",
    ]
    return "\n".join(lines)
