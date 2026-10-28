# Evaluation dataset

This folder defines how recordings are described for evaluation. **Real recordings and
their transcripts are personal data and are never committed**: put them in
`dataset/private/` (ignored by Git).

```
dataset/
  README.md                      this file
  manifest.template.jsonl        copy to private/manifest.jsonl and fill in
  fixtures/                      SYNTHETIC text fixtures for testing the software (committed)
  private/                       your real recordings + manifest (ignored by Git)
  synthetic/                     generated TTS clips (ignored; scripts/generate-tts-fixtures.ps1)
```

## Manifest format

One JSON object per line (`.jsonl`), or a CSV file with the same column names (use
`;` to separate multiple technical terms in CSV). Unknown fields are rejected so that
typos are caught.

| Field | Required | Description |
|---|---|---|
| `id` | yes | Unique recording id, e.g. `zh-001` |
| `audio_path` | for live runs | Path relative to the manifest file (WAV, WebM, Ogg, MP4/M4A, MP3, FLAC) |
| `dialect_region` | recommended | e.g. `Zürich`, `Bern`, `Basel`, `St. Gallen`, `Wallis`, `unknown` |
| `recording_conditions` | recommended | Device, room, noise, distance, e.g. `iPhone 15, quiet office, 30 cm` |
| `reference_swiss_german` | recommended | Verified **verbatim dialect** transcription (alias: `reference_transcription`) |
| `reference_standard_german` | optional | Verified **Standard German** rendering of the same content |
| `technical_terms` | optional | List of names/terms that must be recognised; used for term recall |
| `duration_seconds` | optional | Audio duration; measured from the audio in live runs |
| `speaker_id` | optional | Pseudonymous speaker id, e.g. `s1` (no real names) |
| `synthetic` | optional | `true` for generated or fixture data; reports then carry a warning |
| `notes` | optional | Free text |

Example line:

```json
{"id": "zh-001", "audio_path": "audio/zh-001.m4a", "dialect_region": "Zürich", "recording_conditions": "iPhone, quiet room", "reference_swiss_german": "Mir gönd am Samschtig uf Luzärn.", "reference_standard_german": "Wir gehen am Samstag nach Luzern.", "technical_terms": ["Luzern"], "speaker_id": "s1", "synthetic": false}
```

(The sentence above only illustrates the format; it is not evaluation data.)

## How references are used

- Transcripts requested as **Standard German** are scored against `reference_standard_german`.
- Transcripts requested as **Swiss German** are scored against `reference_swiss_german`.
- If the matching reference is missing, the item is reported as *unscored*, not as an
  error. A dialect transcript is never scored against Standard German text.
- Normalisation before scoring: lower case (`casefold`, also `ß` → `ss`), punctuation
  removed, apostrophes dropped, whitespace collapsed. Raw transcripts stay unchanged
  in `results.json`.

## Recording ~30 real samples

Start with the 8–10 recording pilot in [docs/REAL_SPEECH_PILOT.md](../docs/REAL_SPEECH_PILOT.md)
(German); it covers saving recordings from the app despite the default non-retention.

1. Record with the SwissVoice app (keep `SWISSVOICE_RETAIN_AUDIO=true` while collecting)
   or with the iPhone Voice Memos app, and copy the files to `dataset/private/audio/`.
2. Cover several speakers, dialect regions, quiet and noisy conditions, short commands
   and longer dictation (≤ 120 s), and sentences with names, numbers and technical terms.
3. Write the dialect reference exactly as spoken. Decide on spelling conventions once
   (e.g. "gsi" vs "gsii") and apply them consistently; Swiss German has no standard
   orthography, so inconsistent spelling inflates dialect WER.
4. Have a second person check the references if possible.
5. Run the evaluation (see the main README) and read `report.md` including its limitations.

## Synthetic fixtures

`fixtures/manifest.fixture.jsonl` and `fixtures/hypotheses.fixture.jsonl` are invented
text examples with no audio. They exist only to test the scoring code (the expected
WER values are asserted in `backend/tests/test_evaluation.py`). They are marked
`synthetic: true` and must never be reported as recognition results.
