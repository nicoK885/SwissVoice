<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/lockup-dark.svg">
    <img src="assets/brand/lockup-light.svg" alt="SwissVoice" height="72">
  </picture>
</p>

Record a short Swiss German voice note, review the transcript and compare recognition engines against your own reference text. SwissVoice runs on a Windows PC and can be used from an iPhone over a private HTTPS connection.

[Quick start](#quick-start) · [iPhone setup](docs/IPHONE_ACCESS.md) · [Evaluation](#evaluation) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

![SwissVoice recording interface in a clean test session](docs/preview.png)

## Choose what leaves your PC

| Mode | What is processed | Setup |
| --- | --- | --- |
| Local Whisper | Audio stays on your server after the browser uploads it. Inference runs on CPU. | Download a model once. No API key required. |
| OpenAI transcription | Selected audio and prompt context go to OpenAI. API charges apply. | Configure the server key and confirm cloud use. |
| Optional Claude correction | Sends transcript text for editing through the Claude Code CLI. | Enable in server settings and opt in from the interface. |

Audio retention is off by default. Transcript history persists until you delete it or set a retention period. See [data deletion](#privacy-and-data-deletion).

**Prototype · v0.1** — The built-in examples exercise the software. They do not measure recognition quality on real Swiss German speech. A requested output style is a preference, not a guarantee.

## Try the evaluator without a microphone

With [uv](https://docs.astral.sh/uv/) installed, run this from a fresh checkout. The first run installs Python dependencies. It needs no model, recording or API key.

```powershell
cd backend
uv run --locked swissvoice evaluate --manifest ../dataset/fixtures/manifest.fixture.jsonl --hypotheses ../dataset/fixtures/hypotheses.fixture.jsonl --out ../eval-results/demo
Get-Content ../eval-results/demo/report.md
cd ..
```

The report compares prewritten synthetic transcripts against references. Use [the pilot guide](docs/REAL_SPEECH_PILOT.md) to evaluate your own recordings separately.

## Features

- **Simple mode:** record, stop, get a local transcript automatically, then choose **Passt**, **Ändern** or **Später**
- Optional Claude Code text correction through the user's existing subscription; explicit text-sharing opt-in, visible changes, and no API fallback
- Accepted drafts are saved separately from the unchanged raw transcript and from verified evaluation references
- Browser recording (big mic button, timer, 120 s limit, playback) or file upload
- Manual provider selection, playback before submission and comparison remain under **Erweitert**
- Providers behind one API:
  - **OpenAI** `gpt-4o-transcribe` (cloud, needs an API key)
  - **Local Whisper** via faster-whisper (CPU, offline, needs a downloaded model)
- Requested output style (Standard German / Swiss German dialect), stored separately
  from the style the output actually has
- Side-by-side comparison of two providers on the **same** recording
- Copy, correct and save a verified reference; WER/CER shown per provider
- Persistent history (SQLite) with per-recording deletion
- Evaluation CLI: WER, CER, latency, real-time factor, term recall → CSV, JSON, Markdown
- Installable as a Home Screen web app (PWA) on iPhone
- No audio is stored after transcription unless you enable retention

## Architecture

```
 Browser (Windows / iPhone Safari)          Windows PC (127.0.0.1 only)
 ┌──────────────────────────────┐   HTTPS   ┌────────────────────────────────────┐
 │ React + TypeScript PWA       │ ───────▶  │ FastAPI (uvicorn)                   │
 │ MediaRecorder (WebM or MP4)  │  /api/*   │  ├─ upload validation (PyAV)        │
 │ no API keys in the client    │           │  ├─ provider registry               │
 └──────────────────────────────┘           │  │   ├─ OpenAI adapter ──▶ OpenAI   │
        ▲ Tailscale Serve (tailnet-only     │  │   └─ faster-whisper (local CPU)  │
          HTTPS) for iPhone access          │  ├─ SQLite history + references     │
                                            │  └─ serves the built frontend       │
                                            └────────────────────────────────────┘
```

- `backend/`: Python 3.12+, FastAPI, Pydantic, SQLAlchemy/SQLite, PyAV, pytest
- `frontend/`: React 19, TypeScript, Vite, plain CSS, Vitest, Playwright
- `dataset/`: manifest format, synthetic fixtures (real recordings stay out of Git)
- `docs/`: iPhone access, iPhone test checklist, implementation report

In production mode, FastAPI serves the built frontend, so the browser talks to a
single origin. The backend binds to `127.0.0.1` by default and refuses to bind to
another address without an access token.

## Requirements (Windows)

| Tool | Version | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | 0.5+ | Installs and manages Python 3.12 for the project |
| Node.js | 22 LTS or newer | Tested with 24.19 |
| Git | any | |
| Google Chrome or Microsoft Edge | current | Only for the Playwright end-to-end tests |

**FFmpeg is not required.** Audio is decoded with PyAV, which bundles the FFmpeg libraries.

## Quick start

For a local-only setup, leave the API key blank and Claude disabled. Run the following from a parent directory. If you already cloned this project, start inside the repository at the Copy-Item step and keep any existing .env file.

```powershell
git clone https://github.com/nicoK885/SwissVoice.git swissvoice
cd swissvoice
if (!(Test-Path .env)) { Copy-Item .env.example .env }

cd backend
uv sync --extra local              # Python deps incl. faster-whisper
uv run swissvoice download-model small   # required for local transcription (~0.5 GB)
cd ..\frontend
npm ci
npm run build                      # builds dist/ and scans it for leaked secrets
cd ..\backend
uv run swissvoice serve            # http://127.0.0.1:8000
```

Or in one step after `.env` exists: `powershell -ExecutionPolicy Bypass -File scripts/start.ps1`.

Open <http://127.0.0.1:8000>. Check which providers are ready with
`uv run swissvoice providers`. Interactive API documentation: <http://127.0.0.1:8000/docs>.

## Configuration

All settings come from environment variables or the `.env` file in the repository
root; see [.env.example](.env.example) for the full list. The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | empty | Enables the OpenAI provider. Server-side only. |
| `SWISSVOICE_OPENAI_MODEL` | `gpt-4o-transcribe` | Any transcription model your key can use |
| `SWISSVOICE_CLAUDE_ENABLED` | `false` | Enable optional text-only Claude Code subscription corrections; the browser still requires opt-in |
| `SWISSVOICE_CLAUDE_COMMAND` | `claude` | Native Claude Code executable on the PC |
| `SWISSVOICE_CLAUDE_TIMEOUT_SECONDS` | `60` | Maximum wait for a correction |
| `SWISSVOICE_WHISPER_MODEL` | `small` | Size name, HF repo id of a CTranslate2 model, or local directory |
| `SWISSVOICE_WHISPER_COMPUTE_TYPE` | `int8` | CTranslate2 compute type for CPU |
| `SWISSVOICE_DEFAULT_LANGUAGE` | `de` | ISO-639-1 hint (`auto` = detect) |
| `SWISSVOICE_MAX_RECORDING_SECONDS` | `120` | Enforced in the browser **and** on the server |
| `SWISSVOICE_MAX_UPLOAD_BYTES` | 25 MB | Upload limit |
| `SWISSVOICE_RETAIN_AUDIO` | `false` | Keep audio files after transcription |
| `SWISSVOICE_HISTORY_RETENTION_DAYS` | `0` | Auto-delete history older than N days (0 = never) |
| `SWISSVOICE_ACCESS_TOKEN` | empty | Optional bearer token required on `/api/*` |
| `SWISSVOICE_HOST` / `SWISSVOICE_PORT` | `127.0.0.1` / `8000` | Bind address |

## Providers

### OpenAI (cloud)

Set `OPENAI_API_KEY` in `.env` and restart. The adapter was written against the
installed `openai` SDK (3.x): it sends the file with an extension-bearing file name,
`language=de`, `temperature=0`, `response_format=json` (the only format
`gpt-4o-transcribe` supports) and a style **prompt**:

- Standard German: asks for Swiss Standard German with punctuation and `ss` instead of `ß`
- Swiss German: a short dialect example that nudges toward verbatim dialect spelling

The prompt is a hint, not a guarantee. The app stores the requested style and lets
you label the actual output style; it never claims that a translation took place.
Optional context hints (names, technical terms) are appended to the prompt.

Every transcription with this provider sends the recording to OpenAI and is billed to
your API account. The UI requires explicit consent before the first cloud upload.
Errors such as invalid keys, rate limits (HTTP 429) and timeouts are reported with
clear messages; the SDK retries transient errors (`SWISSVOICE_OPENAI_MAX_RETRIES`).

### Local Whisper (faster-whisper, offline)

```powershell
cd backend
uv sync --extra local                      # installs faster-whisper + CTranslate2
uv run swissvoice download-model small     # downloads into ./models (ignored by Git)
uv run swissvoice providers                # whisper_local should be "available"
```

- Models are **never** downloaded at startup or on first use; only `download-model` fetches them.
  Until then the provider reports `model_not_installed` with the command to run.
- The model is loaded lazily on the first transcription and kept in memory; calls are serialised.
- Download sizes (Hugging Face repository totals, read from the Hub metadata on
  2026-10-28): `tiny` 78 MB, `base` 148 MB, `small` 486 MB, `medium` 1.5 GB,
  `large-v3-turbo` 1.6 GB, `large-v3` 3.1 GB. Only `tiny` was downloaded and run here.
  Memory use and speed depend on your CPU; measure them on your machine. Larger models
  are slower on CPU but are where Swiss German quality is most likely to improve.
  `small` is the default as a CPU-friendly starting point.
- Always keep `--extra local` when re-running `uv sync`: a plain `uv sync` removes
  faster-whisper again (`uv run` does not).
- Measured on this development PC: `tiny` transcribed an 8.6 s synthetic Standard
  German clip in 0.4–0.9 s. This is not a quality or Swiss German measurement.
- Swiss-German fine-tuned Whisper models published on Hugging Face can be used once
  converted to CTranslate2 (needs `transformers` and `torch`, installed separately):
  `ct2-transformers-converter --model <hf-model-id> --output_dir models/<name> --quantization int8`,
  then set `SWISSVOICE_WHISPER_MODEL=models/<name>` (absolute path recommended).

### Adding a provider

Implement `TranscriptionProvider` (`backend/swissvoice/providers/base.py`): `status()`
(cheap, no model loading), `transcribe()` (blocking, raise `ProviderError`) and the
containers it accepts. Register it in `build_registry()`. The frontend picks it up
from `GET /api/providers` without changes.

## Development mode

Two terminals, with hot reload for the frontend:

```powershell
# Terminal 1
cd backend; uv run swissvoice serve
# Terminal 2
cd frontend; npm run dev          # http://127.0.0.1:5173, proxies /api to :8000
```

To try the UI without any provider, set `SWISSVOICE_ENABLE_FIXTURE_PROVIDERS=true`:
two clearly labelled "Test fixture" providers return fixed sentences. They do not
recognise speech and are never enabled by default.

## Using the app

The default **Einfach** view is designed for everyday use on a phone:

1. Tap **Aufnehmen**, speak normally, then **Stopp**. The recording is sent to the PC and transcribed locally automatically.
2. Optionally enable the Claude text correction preference once. Only the transcript text is sent to Claude; the audio remains on the PC. Proposed changes are shown for review.
3. Choose **Passt** to save the text, **Ändern** to make a correction, or **Später** to return to it from history. Copy the result when needed.

Audio retention and Claude text sharing are separate, initially disabled preferences. The app remembers these preferences in this browser; it does not store transcript or audio content in localStorage. The PC must be on and reachable for transcription and history.

**Passt** saves an accepted draft, not an evaluation reference. The original provider text is never overwritten. A reference requires the separate **Mit Aufnahme geprüft** option and a retained recording. Detailed behavior: [docs/SIMPLE_REVIEW.md](docs/SIMPLE_REVIEW.md).

**Erweitert** keeps the original manual workflow: choose providers and output style, listen before submission, compare providers and edit verified references. Cloud audio transcription still requires separate explicit consent. The history contains saved, pending and deferred work; deleting an item removes its transcripts and review data.

## iPhone access

Microphone access in Safari requires HTTPS. Recommended: **Tailscale Serve**, which
gives the PC an HTTPS address inside your tailnet while SwissVoice keeps listening on
`127.0.0.1`. Who can reach it is decided by your tailnet's access-control policy (the
default policy lets every device in the tailnet reach every other one), not by device
ownership. Step-by-step instructions, what to verify and alternatives:
[docs/IPHONE_ACCESS.md](docs/IPHONE_ACCESS.md). Manual test checklist (still pending):
[docs/IPHONE_CHECKLIST.md](docs/IPHONE_CHECKLIST.md).

## API

OpenAPI docs: `/docs` (Swagger UI) and `/openapi.json`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness, version, whether a token is required (public) |
| GET | `/api/providers` | Providers with availability, reason and limits |
| GET | `/api/assistant` | Availability of optional Claude Code subscription text corrections |
| POST | `/api/transcriptions` | Multipart: `audio`, `provider`, `output_style`, `language`, `context_hint`, `source`, optional `retain_audio` → 201 |
| POST | `/api/comparisons` | Same, with `providers` repeated 2–4×. 201 `outcome: complete\|partial`; 502 `all_providers_failed` |
| GET | `/api/history?limit=&offset=` | Recordings with transcriptions, newest first |
| GET | `/api/recordings/{id}` | One recording |
| GET | `/api/recordings/{id}/audio` | Retained audio (only with retention enabled) |
| PATCH | `/api/transcriptions/{id}` | `reference_text`, `reference_style`, `observed_style` |
| PATCH | `/api/transcriptions/{id}/review` | Accept, defer or reset a draft; explicit audio verification is separate |
| POST | `/api/transcriptions/{id}/suggestion` | With `consent: true`, suggest a Standard-German correction; retains the raw text |
| DELETE | `/api/transcriptions/{id}` | Delete one transcription (the last one deletes the recording) |
| DELETE | `/api/recordings/{id}` | Delete a recording, its transcriptions, references and audio |

Errors always have the shape
`{"error": {"code": "...", "message": "...", "details": {...}, "request_id": "..."}}`.
Common codes: `empty_upload` (400), `unknown_provider` (400), `unauthorized` (401),
`upload_too_large` (413), `unsupported_media_type` (415), `invalid_audio` /
`recording_too_long` / `validation_error` (422), `provider_rate_limited` (429),
`provider_error` / `all_providers_failed` (502), `provider_unavailable` (503),
`provider_timeout` (504). A failed single transcription stores nothing.

The server never accepts file paths from clients; uploads are written to a
per-request temporary directory and removed afterwards.

## Evaluation

The dataset format and how to add your ~30 recordings are described in
[dataset/README.md](dataset/README.md). For a first small test with your own voice,
follow the German step-by-step guide [docs/REAL_SPEECH_PILOT.md](docs/REAL_SPEECH_PILOT.md)
(8–10 recordings, local Whisper `small`, manual review table). Run from `backend/`:

```powershell
# Local Whisper on your dataset (no cost)
uv run swissvoice evaluate --manifest ../dataset/private/manifest.jsonl --providers whisper_local

# Both providers, both styles (OpenAI is billed; --allow-cloud confirms that)
uv run swissvoice evaluate --manifest ../dataset/private/manifest.jsonl `
  --providers whisper_local,openai --styles standard_german,swiss_german --allow-cloud

# Score pre-computed transcripts without calling any provider
uv run swissvoice evaluate --manifest ../dataset/fixtures/manifest.fixture.jsonl `
  --hypotheses ../dataset/fixtures/hypotheses.fixture.jsonl
```

Outputs (in `eval-results/<timestamp>/` unless `--out` is given): `results.csv`,
`results.json` (raw transcripts unchanged plus normalised forms), `summary.csv` and
`report.md` with a limitations section. Standard German output is scored only against
the Standard German reference and dialect output only against the dialect reference,
so a legitimate dialect-to-Standard-German difference is never counted as an error.
`--use-term-hints` passes the manifest's technical terms to providers; reports
state whether this was enabled.

To smoke-test the pipeline without real recordings, generate **synthetic** Standard
German clips with Windows TTS: `powershell -ExecutionPolicy Bypass -File scripts/generate-tts-fixtures.ps1`
(writes `dataset/synthetic/`, entries marked `synthetic`, reports carry a warning).

## Testing

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1          # everything
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1 -SkipE2E
```

Individually:

```powershell
cd backend
uv run ruff format --check . ; uv run ruff check . ; uv run mypy swissvoice ; uv run pytest
cd ..\frontend
npm run typecheck ; npm run lint ; npm test ; npm run build ; npm run test:e2e
```

- The tests never call paid APIs or download models; OpenAI is mocked at the client
  boundary using the SDK's real exception types, and Whisper is mocked at the model.
- An opt-in real-model test runs when `SWISSVOICE_TEST_WHISPER_MODEL_PATH` points to a
  downloaded CTranslate2 model directory.
- End-to-end tests start the real backend with fixture providers on port 18765 and use
  your installed Chrome with a fake microphone (`PW_CHANNEL=msedge` for Edge, or
  `PW_CHANNEL=chromium` after `npx playwright install chromium`). The "mobile" project
  only emulates an iPhone-sized viewport in Chromium; it is **not** Safari.

## Privacy and data deletion

- Audio is processed in a temporary directory and deleted after the request, unless
  `SWISSVOICE_RETAIN_AUDIO=true` (then stored in `data/audio/`).
- History (transcripts, references, metadata) lives in `data/swissvoice.db`.
- Optional Claude Code correction sends transcript text after separate opt-in.
- With OpenAI selected, audio is sent to OpenAI under your API account's terms.
- Logs contain request metadata, provider names, durations and error codes; never
  audio, transcript text, API keys or tokens. No telemetry is sent anywhere.

**Delete one recording:** History → Delete → Delete permanently (or
`DELETE /api/recordings/{id}`). This removes its transcriptions, references and audio.

**Delete everything:**

```powershell
cd backend
uv run swissvoice purge --yes        # all recordings, transcripts, references, stored audio
```

To remove all traces, stop the server and also delete the `data/` folder (database,
temporary files) and, if you want, `models/` and `eval-results/`.

**Automatic expiry:** set `SWISSVOICE_HISTORY_RETENTION_DAYS=N`.

## Security notes

- API keys stay on the server; `npm run build` fails if a key-like string or a
  configured secret appears in `frontend/dist` (`scripts/check-bundle.mjs`).
- The backend listens on `127.0.0.1`; non-loopback binding requires `SWISSVOICE_ACCESS_TOKEN`.
- CORS allows only the configured dev origins. Uploads are validated by size, magic
  bytes, decodability and decoded duration. Responses carry `nosniff`, a strict CSP for
  the app, `no-store` for API responses, and a microphone-only `Permissions-Policy`.
- Never use `tailscale funnel` or router port forwarding for SwissVoice: that would put
  an unauthenticated transcription endpoint on the public internet.

## Project structure

```
backend/swissvoice/
  api.py            REST routes            audio.py     upload validation, PyAV decoding
  config.py         settings (.env)        db.py        SQLAlchemy models
  service.py        orchestration          schemas.py   API schemas
  providers/        base, openai_provider, whisper_local, fixture
  evaluation/       metrics (WER/CER), manifest, runner, report
  cli.py            serve | providers | download-model | evaluate | purge
backend/tests/      pytest suite
frontend/src/       App, components/, recorder/ (state machine, MediaRecorder hook), api.ts
frontend/e2e/       Playwright tests
dataset/            README, template, synthetic fixtures
docs/               REAL_SPEECH_PILOT.md, IPHONE_ACCESS.md, IPHONE_CHECKLIST.md, V0.1_REPORT.md
scripts/            start.ps1, verify.ps1, generate-tts-fixtures.ps1, generate_icons.py
```

## Known limitations

- **No Swiss German quality data yet.** All verification so far used tones and synthetic
  Standard German TTS. Real performance is unknown until your recordings are evaluated.
- The actual output style (dialect vs Standard German) is not detected automatically; you
  label it. Without a label, scoring uses the requested style and the UI says so.
- Swiss German has no standard spelling, so dialect WER partly measures spelling agreement.
- No streaming or live transcription; recordings are processed after you stop.
- A provider call that times out keeps running in its worker thread until it finishes
  (its result is discarded).
- Local Whisper on CPU is slow for large models; only one local transcription runs at a time.
- SQLite schema is created automatically; there are no migrations yet.
- The service worker never evicts old build assets from its cache; bump `CACHE` in
  `frontend/public/sw.js` occasionally (or clear site data) to reclaim space.
- The optional access token is a single shared secret, not user accounts.
- iPhone behaviour (Safari recording, Home Screen app) has not been tested on a device.

## Recommended for V0.2

1. Record and evaluate the ~30 real Swiss German recordings; choose the default provider from data.
2. Evaluate Swiss-German fine-tuned Whisper models (converted to CTranslate2) and `large-v3-turbo`.
3. Try OpenAI's newer `gpt-transcribe` model (supports `keywords`) next to `gpt-4o-transcribe`.
4. Export history entries with corrected references directly into a dataset manifest.
5. Optional automatic output-style detection (dialect vs Standard German) as a hint.
6. Alembic migrations; per-user authentication if more than one person uses the server.
7. Streaming transcription for long dictations; background job queue for slow local models.
8. Verify and polish the iPhone Home Screen app on a physical device.

## License

SwissVoice is licensed under the [MIT License](LICENSE). Third-party dependencies and separately downloaded speech models retain their own licenses.
