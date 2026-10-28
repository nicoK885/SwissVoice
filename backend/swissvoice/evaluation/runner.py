"""Evaluation runner: transcribe a dataset (or load pre-computed outputs) and score it.

Each transcript is scored against the reference of the style that was requested:
Standard German output against `reference_standard_german`, dialect output against
`reference_swiss_german`. A legitimate dialect-to-Standard-German difference is
therefore never counted as a recognition error. Rows without a matching reference
are reported as unscored, not as failures.
"""

from __future__ import annotations

import asyncio
import platform
import statistics
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..audio import audio_workspace, prepare_local_file
from ..config import Settings
from ..errors import ApiError
from ..providers import OutputStyle, ProviderRegistry, TranscriptionRequest
from ..service import run_provider
from .manifest import HypothesisEntry, ManifestEntry
from .metrics import ErrorCounts, char_errors, normalize_text, word_errors


@dataclass
class EvalRow:
    recording_id: str
    provider: str
    model: str | None
    output_style: str
    status: str  # succeeded | failed
    raw_transcript: str | None
    error_code: str | None = None
    error_message: str | None = None
    reference_style: str | None = None
    reference_text: str | None = None
    normalized_reference: str | None = None
    normalized_hypothesis: str | None = None
    wer: float | None = None
    cer: float | None = None
    word_substitutions: int | None = None
    word_deletions: int | None = None
    word_insertions: int | None = None
    reference_words: int | None = None
    char_edits: int | None = None
    reference_chars: int | None = None
    terms_total: int = 0
    terms_found: int | None = None
    processing_seconds: float | None = None
    audio_duration_seconds: float | None = None
    real_time_factor: float | None = None
    dialect_region: str | None = None
    recording_conditions: str | None = None
    synthetic: bool = False

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ProviderSummary:
    provider: str
    output_style: str
    items: int = 0
    succeeded: int = 0
    failed: int = 0
    scored: int = 0
    corpus_wer: float | None = None
    corpus_cer: float | None = None
    mean_latency_seconds: float | None = None
    median_latency_seconds: float | None = None
    mean_real_time_factor: float | None = None
    term_recall: float | None = None
    models: list[str] = field(default_factory=list)


def describe_run(settings: Settings, provider_ids: list[str]) -> dict[str, object]:
    """Provider settings and machine details, so that runs can be compared later."""
    from .. import __version__

    providers: dict[str, dict[str, object]] = {}
    for pid in provider_ids:
        if pid == "whisper_local":
            providers[pid] = {
                "model": settings.whisper_model,
                "device": settings.whisper_device,
                "compute_type": settings.whisper_compute_type,
                "beam_size": settings.whisper_beam_size,
                "vad_filter": settings.whisper_vad_filter,
                "cpu_threads": settings.whisper_cpu_threads,
            }
        elif pid == "openai":
            providers[pid] = {
                "model": settings.openai_model,
                "temperature": 0,
                "response_format": "json",
                "max_retries": settings.openai_max_retries,
            }
        else:
            providers[pid] = {}
    return {
        "provider_settings": providers,
        "timeout_seconds": settings.provider_timeout_seconds,
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "python": sys.version.split()[0],
            "swissvoice": __version__,
        },
    }


def reference_for(entry: ManifestEntry, style: str) -> str | None:
    if style == OutputStyle.STANDARD_GERMAN.value:
        return entry.reference_standard_german
    if style == OutputStyle.SWISS_GERMAN.value:
        return entry.reference_swiss_german
    return None


def score_row(
    entry: ManifestEntry,
    provider: str,
    model: str | None,
    style: str,
    text: str | None,
    processing_seconds: float | None,
    audio_seconds: float | None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> EvalRow:
    row = EvalRow(
        recording_id=entry.id,
        provider=provider,
        model=model,
        output_style=style,
        status="succeeded" if error_code is None and text is not None else "failed",
        raw_transcript=text,
        error_code=error_code,
        error_message=error_message,
        processing_seconds=round(processing_seconds, 3) if processing_seconds is not None else None,
        audio_duration_seconds=audio_seconds,
        dialect_region=entry.dialect_region,
        recording_conditions=entry.recording_conditions,
        synthetic=entry.synthetic,
        terms_total=len(entry.technical_terms),
    )
    if row.status == "failed" and row.error_code is None:
        row.error_code = "no_output"
    if processing_seconds is not None and audio_seconds:
        row.real_time_factor = round(processing_seconds / audio_seconds, 3)
    if row.status != "succeeded" or text is None:
        return row

    row.normalized_hypothesis = normalize_text(text)
    if entry.technical_terms:
        padded = f" {row.normalized_hypothesis} "
        row.terms_found = sum(
            1 for term in entry.technical_terms if f" {normalize_text(term)} " in padded
        )
    reference = reference_for(entry, style)
    if reference:
        words = word_errors(reference, text)
        chars = char_errors(reference, text)
        row.reference_style = style
        row.reference_text = reference
        row.normalized_reference = normalize_text(reference)
        row.wer = words.rate
        row.cer = chars.rate
        row.word_substitutions = words.substitutions
        row.word_deletions = words.deletions
        row.word_insertions = words.insertions
        row.reference_words = words.reference_length
        row.char_edits = chars.errors
        row.reference_chars = chars.reference_length
    return row


def evaluate_hypotheses(
    entries: list[ManifestEntry], hypotheses: list[HypothesisEntry]
) -> list[EvalRow]:
    by_id = {entry.id: entry for entry in entries}
    rows: list[EvalRow] = []
    for hyp in hypotheses:
        entry = by_id.get(hyp.id)
        if entry is None:
            raise ValueError(f"Hypothesis refers to unknown recording id: {hyp.id}")
        rows.append(
            score_row(
                entry,
                hyp.provider,
                hyp.model,
                hyp.output_style,
                hyp.text if hyp.error is None else None,
                hyp.processing_seconds,
                entry.duration_seconds,
                error_code="provider_error" if hyp.error else None,
                error_message=hyp.error,
            )
        )
    return rows


def evaluate_live(
    entries: list[ManifestEntry],
    manifest_dir: Path,
    registry: ProviderRegistry,
    provider_ids: list[str],
    styles: list[OutputStyle],
    settings: Settings,
    language: str | None,
    use_term_hints: bool = False,
    progress: bool = True,
) -> list[EvalRow]:
    """Transcribe every manifest entry with every provider and style.

    With `use_term_hints`, the manifest's technical terms are passed to providers as
    context hints. This measures the "with vocabulary" scenario and must be reported
    as such, because it gives the provider part of the expected answer.
    """
    rows: list[EvalRow] = []
    providers = []
    for pid in provider_ids:
        provider = registry.get(pid)
        if provider is None:
            raise ValueError(f"Unknown provider: {pid}")
        providers.append(provider)

    for index, entry in enumerate(entries, start=1):
        audio_path = entry.resolve_audio(manifest_dir)
        with audio_workspace(settings.tmp_dir) as workspace:
            prepared = None
            prep_error: tuple[str, str] | None = None
            if audio_path is None or not audio_path.is_file():
                prep_error = ("audio_missing", f"Audio file not found: {entry.audio_path}")
            else:
                try:
                    prepared = prepare_local_file(
                        audio_path, workspace, settings.max_recording_seconds
                    )
                except ApiError as exc:
                    prep_error = (exc.code, exc.message)

            for provider in providers:
                status = provider.status()
                for style in styles:
                    if prepared is None:
                        assert prep_error is not None
                        rows.append(
                            score_row(
                                entry,
                                provider.id,
                                provider.model_name,
                                style.value,
                                None,
                                None,
                                entry.duration_seconds,
                                *prep_error,
                            )
                        )
                        continue
                    if not status.available:
                        rows.append(
                            score_row(
                                entry,
                                provider.id,
                                provider.model_name,
                                style.value,
                                None,
                                None,
                                prepared.duration_seconds,
                                "provider_unavailable",
                                status.detail,
                            )
                        )
                        continue
                    hint = None
                    if use_term_hints and provider.supports_context_hint and entry.technical_terms:
                        hint = "; ".join(entry.technical_terms)
                    request = TranscriptionRequest(
                        output_style=style, language=language, context_hint=hint
                    )
                    outcome = asyncio.run(
                        run_provider(
                            provider,
                            prepared,
                            request,
                            workspace,
                            settings.provider_timeout_seconds,
                        )
                    )
                    rows.append(
                        score_row(
                            entry,
                            provider.id,
                            outcome.result.model if outcome.result else provider.model_name,
                            style.value,
                            outcome.result.text if outcome.result else None,
                            outcome.processing_ms / 1000,
                            prepared.duration_seconds,
                            outcome.error.code if outcome.error else None,
                            outcome.error.message if outcome.error else None,
                        )
                    )
                    if progress:
                        last = rows[-1]
                        print(
                            f"[{index}/{len(entries)}] {entry.id} {provider.id} {style.value}: "
                            f"{last.status}"
                            + (f" WER={last.wer:.3f}" if last.wer is not None else ""),
                            flush=True,
                        )
    return rows


def summarize(rows: list[EvalRow]) -> list[ProviderSummary]:
    groups: dict[tuple[str, str], list[EvalRow]] = defaultdict(list)
    for row in rows:
        groups[(row.provider, row.output_style)].append(row)

    summaries: list[ProviderSummary] = []
    for (provider, style), group in sorted(groups.items()):
        ok = [r for r in group if r.status == "succeeded"]
        scored = [r for r in ok if r.reference_words is not None]
        word_totals = ErrorCounts()
        for r in scored:
            word_totals += ErrorCounts(
                r.word_substitutions or 0,
                r.word_deletions or 0,
                r.word_insertions or 0,
                r.reference_words or 0,
            )
        char_edits = sum(r.char_edits or 0 for r in scored)
        char_reference = sum(r.reference_chars or 0 for r in scored)
        latencies = [r.processing_seconds for r in ok if r.processing_seconds is not None]
        rtfs = [r.real_time_factor for r in ok if r.real_time_factor is not None]
        term_rows = [r for r in ok if r.terms_total and r.terms_found is not None]
        terms_total = sum(r.terms_total for r in term_rows)
        summaries.append(
            ProviderSummary(
                provider=provider,
                output_style=style,
                items=len(group),
                succeeded=len(ok),
                failed=len(group) - len(ok),
                scored=len(scored),
                corpus_wer=word_totals.rate if scored else None,
                corpus_cer=char_edits / char_reference if char_reference else None,
                mean_latency_seconds=statistics.fmean(latencies) if latencies else None,
                median_latency_seconds=statistics.median(latencies) if latencies else None,
                mean_real_time_factor=statistics.fmean(rtfs) if rtfs else None,
                term_recall=(
                    sum(r.terms_found or 0 for r in term_rows) / terms_total
                    if terms_total
                    else None
                ),
                models=sorted({r.model for r in group if r.model}),
            )
        )
    return summaries
