# Contributing to SwissVoice

Start with the [setup guide](README.md) and use a focused branch. Keep interface copy in Swiss Standard German. Describe the problem, include the smallest reproducible example and list the checks you ran. For interface changes, include a screenshot with synthetic content.

## Verify from the repository root

```powershell
uv sync --locked --project backend --extra local
cd frontend
npm ci
npx playwright install chromium
cd ..
$env:PW_CHANNEL = "chromium"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/verify.ps1
```

Use the synthetic fixtures and fake microphone. Tests must work without personal recordings, model downloads or paid services. Store provider output verbatim. Keep reviewer edits and verified references separate. Mark generated examples as synthetic. Never commit audio, real transcripts, databases or model weights.

Before submitting, inspect `git diff --cached` and the commit email. Keep secrets and local settings outside Git. See [private reporting](SECURITY.md) for sensitive issues.
