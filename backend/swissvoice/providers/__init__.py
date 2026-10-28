"""Speech-to-text providers and the registry that builds them from settings."""

from __future__ import annotations

from collections.abc import Iterable

from ..config import Settings
from .base import (
    ObservedStyle,
    OutputStyle,
    ProviderError,
    ProviderResult,
    ProviderStatus,
    TranscriptionProvider,
    TranscriptionRequest,
)
from .fixture import FIXTURE_TEXTS, FixtureProvider
from .openai_provider import OpenAIProvider
from .whisper_local import LocalWhisperProvider

__all__ = [
    "ObservedStyle",
    "OutputStyle",
    "ProviderError",
    "ProviderRegistry",
    "ProviderResult",
    "ProviderStatus",
    "TranscriptionProvider",
    "TranscriptionRequest",
    "build_registry",
]


class ProviderRegistry:
    def __init__(self, providers: Iterable[TranscriptionProvider]) -> None:
        self._providers: dict[str, TranscriptionProvider] = {}
        for provider in providers:
            if provider.id in self._providers:
                raise ValueError(f"Duplicate provider id: {provider.id}")
            self._providers[provider.id] = provider

    def get(self, provider_id: str) -> TranscriptionProvider | None:
        return self._providers.get(provider_id)

    def all(self) -> list[TranscriptionProvider]:
        return list(self._providers.values())


def build_registry(settings: Settings) -> ProviderRegistry:
    providers: list[TranscriptionProvider] = [
        OpenAIProvider(settings),
        LocalWhisperProvider(settings),
    ]
    if settings.enable_fixture_providers:
        providers.extend(FixtureProvider(provider_id) for provider_id in FIXTURE_TEXTS)
    return ProviderRegistry(providers)
