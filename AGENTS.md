# Notes for coding agents

SwissVoice is a Swiss German speech-recognition prototype: FastAPI backend (`backend/`,
managed with **uv**, Python 3.12) and a React + TypeScript + Vite frontend (`frontend/`, npm).

## Commands

- All checks: `powershell -ExecutionPolicy Bypass -File scripts/verify.ps1`
- Backend: `cd backend; uv run ruff format .; uv run ruff check .; uv run mypy swissvoice; uv run pytest`
- Frontend: `cd frontend; npm run typecheck; npm run lint; npm test; npm run build; npm run test:e2e`

## Rules

- Never call paid APIs or download models in tests. Mock OpenAI at the client boundary
  and Whisper at the model factory. Real-model checks are opt-in (`SWISSVOICE_TEST_*`).
- Provider output is stored raw and never modified; normalisation happens only in
  `swissvoice/evaluation/metrics.py`.
- Keep requested and observed output style separate. Never claim a dialect transcript
  was translated to Standard German.
- Do not fabricate evaluation data or results. Generated data must be marked `synthetic`.
- API keys stay server-side. `npm run build` scans `dist/` for secrets.
- Errors use `ApiError` → `{"error": {code, message, details, request_id}}`.
- Do not commit audio, databases, model weights, `.env` or `dataset/private/`.
