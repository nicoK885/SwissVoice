"""Deterministic fake providers for automated tests and UI demos.

They do NOT recognise speech: they return a fixed text regardless of the audio.
They are only registered when SWISSVOICE_ENABLE_FIXTURE_PROVIDERS=true and are
labelled as test fixtures everywhere they appear.
"""

from __future__ import annotations

from ..audio import CONTAINERS, PreparedAudio
from .base import (
    OutputStyle,
    ProviderResult,
    ProviderStatus,
    TranscriptionProvider,
    TranscriptionRequest,
)

FIXTURE_TEXTS = {
    "fixture_a": {
        OutputStyle.STANDARD_GERMAN: "Fixture A: Morgen fahre ich mit dem Zug nach Zürich.",
        OutputStyle.SWISS_GERMAN: "Fixture A: Morn fahr ich mit em Zug uf Züri.",
    },
    "fixture_b": {
        OutputStyle.STANDARD_GERMAN: "Fixture B: Morgen fahre ich mit dem Bus nach Zürich.",
        OutputStyle.SWISS_GERMAN: "Fixture B: Morn fahr ich mit em Bus uf Züri.",
    },
}


class FixtureProvider(TranscriptionProvider):
    kind = "fixture"
    supported_containers = frozenset(CONTAINERS)
    supports_context_hint = False

    def __init__(self, provider_id: str) -> None:
        self.id = provider_id
        letter = provider_id.rsplit("_", 1)[-1].upper()
        self.label = f"Test fixture {letter} (not real recognition)"
        self._texts = FIXTURE_TEXTS[provider_id]

    @property
    def model_name(self) -> str:
        return f"{self.id}-deterministic"

    def status(self) -> ProviderStatus:
        return ProviderStatus(available=True)

    def transcribe(self, audio: PreparedAudio, request: TranscriptionRequest) -> ProviderResult:
        return ProviderResult(
            text=self._texts[request.output_style],
            model=self.model_name,
            metadata={"fixture": True},
        )
