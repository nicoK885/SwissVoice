"""Word and character error rates.

Normalisation (applied to both reference and hypothesis, never to stored raw text):

1. Unicode NFKC, then `str.casefold()` (lower-cases and maps ß -> ss, so Swiss
   spelling and German spelling compare equal).
2. Apostrophes are removed without splitting the word (gaht's -> gahts).
3. Every other punctuation or symbol character becomes a space.
4. Whitespace is collapsed.

Numbers are not verbalised: "2" and "zwei" count as different words.

WER = (S + D + I) / N over words; CER is the same over characters of the normalised
text (single spaces included). Corpus-level rates sum the counts over all utterances
before dividing, rather than averaging per-utterance rates.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

_APOSTROPHES = re.compile(r"['’‘`´]")
_WHITESPACE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = _APOSTROPHES.sub("", text)
    text = "".join(" " if unicodedata.category(ch)[0] in {"P", "S"} else ch for ch in text)
    return _WHITESPACE.sub(" ", text).strip()


@dataclass(frozen=True)
class ErrorCounts:
    substitutions: int = 0
    deletions: int = 0
    insertions: int = 0
    reference_length: int = 0
    hypothesis_length: int = 0

    @property
    def errors(self) -> int:
        return self.substitutions + self.deletions + self.insertions

    @property
    def rate(self) -> float | None:
        """Error rate, or None when the reference is empty (undefined)."""
        if self.reference_length == 0:
            return None
        return self.errors / self.reference_length

    def __add__(self, other: ErrorCounts) -> ErrorCounts:
        return ErrorCounts(
            self.substitutions + other.substitutions,
            self.deletions + other.deletions,
            self.insertions + other.insertions,
            self.reference_length + other.reference_length,
            self.hypothesis_length + other.hypothesis_length,
        )


def align_counts(reference: Sequence[str], hypothesis: Sequence[str]) -> ErrorCounts:
    """Levenshtein alignment returning substitution/deletion/insertion counts."""
    # Each cell holds (cost, substitutions, deletions, insertions).
    previous = [(j, 0, 0, j) for j in range(len(hypothesis) + 1)]
    for i, ref_token in enumerate(reference, start=1):
        current = [(i, 0, i, 0)]
        for j, hyp_token in enumerate(hypothesis, start=1):
            diag = previous[j - 1]
            if ref_token == hyp_token:
                best = diag
            else:
                best = (diag[0] + 1, diag[1] + 1, diag[2], diag[3])
            up = previous[j]  # deletion of ref_token
            if up[0] + 1 < best[0]:
                best = (up[0] + 1, up[1], up[2] + 1, up[3])
            left = current[j - 1]  # insertion of hyp_token
            if left[0] + 1 < best[0]:
                best = (left[0] + 1, left[1], left[2], left[3] + 1)
            current.append(best)
        previous = current
    _, subs, dels, ins = previous[-1]
    return ErrorCounts(subs, dels, ins, len(reference), len(hypothesis))


def word_errors(reference: str, hypothesis: str) -> ErrorCounts:
    return align_counts(normalize_text(reference).split(), normalize_text(hypothesis).split())


def char_errors(reference: str, hypothesis: str) -> ErrorCounts:
    return align_counts(list(normalize_text(reference)), list(normalize_text(hypothesis)))


def wer(reference: str, hypothesis: str) -> float | None:
    return word_errors(reference, hypothesis).rate


def cer(reference: str, hypothesis: str) -> float | None:
    return char_errors(reference, hypothesis).rate
