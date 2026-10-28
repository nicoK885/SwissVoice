from __future__ import annotations

import pytest

from swissvoice.evaluation.metrics import (
    ErrorCounts,
    align_counts,
    cer,
    char_errors,
    normalize_text,
    wer,
    word_errors,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Guten Tag!", "guten tag"),
        ("  Viele   Grüsse,\n Anna. ", "viele grüsse anna"),
        ("Straße", "strasse"),  # casefold maps ß -> ss (Swiss spelling)
        ("Wie gaht's?", "wie gahts"),
        ("Wie gaht’s?", "wie gahts"),
        ("E-Mail/Telefon", "e mail telefon"),
        ("«Hallo» – sagte er…", "hallo sagte er"),
        ("CHF 20.–", "chf 20"),
        ("", ""),
    ],
)
def test_normalize_text(raw: str, expected: str) -> None:
    assert normalize_text(raw) == expected


def test_identical_is_zero() -> None:
    assert wer("Guten Morgen, Zürich!", "guten morgen zürich") == 0.0
    assert cer("Guten Morgen", "guten morgen.") == 0.0


def test_single_substitution() -> None:
    counts = word_errors("a b c", "a x c")
    assert (counts.substitutions, counts.deletions, counts.insertions) == (1, 0, 0)
    assert counts.rate == pytest.approx(1 / 3)


def test_deletion_and_insertion() -> None:
    deletion = word_errors("a b c d", "a c d")
    assert (deletion.substitutions, deletion.deletions, deletion.insertions) == (0, 1, 0)
    assert deletion.rate == pytest.approx(1 / 4)

    insertion = word_errors("a b", "a x b")
    assert (insertion.substitutions, insertion.deletions, insertion.insertions) == (0, 0, 1)
    assert insertion.rate == pytest.approx(1 / 2)


def test_empty_hypothesis_is_all_deletions() -> None:
    counts = word_errors("eins zwei drei", "")
    assert counts.deletions == 3
    assert counts.rate == 1.0


def test_wer_can_exceed_one() -> None:
    assert wer("a", "x y z") == pytest.approx(3.0)


def test_empty_reference_is_undefined() -> None:
    assert wer("", "") is None
    assert wer("", "hallo") is None
    assert word_errors("", "hallo").insertions == 1


def test_known_german_example() -> None:
    # 1 substitution (Bus->Zug) + 1 deletion (dem) over 7 reference words.
    counts = word_errors("Ich fahre mit dem Zug nach Bern", "Ich fahre mit Bus nach Bern")
    assert counts.errors == 2
    assert counts.rate == pytest.approx(2 / 7)


def test_cer() -> None:
    assert cer("abc", "abd") == pytest.approx(1 / 3)
    counts = char_errors("ab cd", "abcd")
    assert counts.deletions == 1  # the space
    assert counts.reference_length == 5


def test_numbers_are_not_verbalised() -> None:
    assert wer("um neun Uhr", "um 9 Uhr") == pytest.approx(1 / 3)


def test_align_counts_minimal() -> None:
    assert align_counts(list("kitten"), list("sitting")).errors == 3
    assert align_counts([], []).errors == 0


def test_error_counts_addition() -> None:
    total = ErrorCounts(1, 0, 0, 3, 3) + ErrorCounts(0, 1, 1, 5, 5)
    assert total.errors == 3
    assert total.rate == pytest.approx(3 / 8)
