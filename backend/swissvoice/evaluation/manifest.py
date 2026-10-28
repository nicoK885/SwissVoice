"""Dataset manifest format.

A manifest is a JSONL file (one JSON object per line) or a CSV file with a header
row. Audio paths are resolved relative to the manifest file. See dataset/README.md.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str = Field(min_length=1, max_length=128)
    audio_path: str | None = None
    dialect_region: str | None = None
    recording_conditions: str | None = None
    # Verbatim Swiss German transcription (the "reference transcription").
    reference_swiss_german: str | None = Field(
        default=None,
        validation_alias=AliasChoices("reference_swiss_german", "reference_transcription"),
    )
    reference_standard_german: str | None = None
    technical_terms: list[str] = Field(default_factory=list)
    duration_seconds: float | None = Field(default=None, ge=0)
    speaker_id: str | None = None
    # True for generated/fixture data that must never be reported as real results.
    synthetic: bool = False
    notes: str | None = None

    @field_validator("technical_terms", mode="before")
    @classmethod
    def _split_terms(cls, value: object) -> object:
        if isinstance(value, str):
            return [term.strip() for term in value.split(";") if term.strip()]
        return value

    @field_validator(
        "reference_swiss_german", "reference_standard_german", "audio_path", mode="before"
    )
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    def resolve_audio(self, manifest_dir: Path) -> Path | None:
        if not self.audio_path:
            return None
        path = Path(self.audio_path)
        return path if path.is_absolute() else (manifest_dir / path).resolve()


class HypothesisEntry(BaseModel):
    """A pre-computed provider output, for evaluating without calling providers."""

    model_config = ConfigDict(extra="forbid")

    id: str
    provider: str
    output_style: str = "standard_german"
    model: str | None = None
    text: str | None = None
    processing_seconds: float | None = Field(default=None, ge=0)
    error: str | None = None


def _read_rows(path: Path) -> list[dict[str, object]]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            return [dict(row) for row in csv.DictReader(fh)]
    rows: list[dict[str, object]] = []
    with path.open(encoding="utf-8") as fh:
        for number, line in enumerate(fh, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("//"):
                continue
            try:
                rows.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name}:{number}: invalid JSON ({exc.msg})") from exc
    return rows


def load_manifest(path: Path) -> list[ManifestEntry]:
    entries = [ManifestEntry.model_validate(row) for row in _read_rows(path)]
    seen: set[str] = set()
    for entry in entries:
        if entry.id in seen:
            raise ValueError(f"Duplicate recording id in manifest: {entry.id}")
        seen.add(entry.id)
    return entries


def load_hypotheses(path: Path) -> list[HypothesisEntry]:
    return [HypothesisEntry.model_validate(row) for row in _read_rows(path)]
