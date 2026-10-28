<#
.SYNOPSIS
  Runs every automated check: formatting, linting, type checking, backend tests,
  frontend unit tests, production build (with client-bundle secret scan) and
  Playwright end-to-end tests. No paid API calls are made.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
  powershell -ExecutionPolicy Bypass -File scripts/verify.ps1 -SkipE2E
#>
param([switch]$SkipE2E)

$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..')
$results = [System.Collections.Generic.List[object]]::new()

function Step([string]$Name, [string]$Dir, [scriptblock]$Command) {
  Write-Host "`n=== $Name ===" -ForegroundColor Cyan
  Push-Location (Join-Path $root $Dir)
  try {
    & $Command
    $ok = ($LASTEXITCODE -eq 0)
  } catch {
    Write-Host $_ -ForegroundColor Red
    $ok = $false
  } finally { Pop-Location }
  $results.Add([pscustomobject]@{ Check = $Name; Result = $(if ($ok) { 'PASS' } else { 'FAIL' }) })
}

Step 'Python format (ruff format --check)' 'backend' { uv run ruff format --check . }
Step 'Python lint (ruff check)'            'backend' { uv run ruff check . }
Step 'Python types (mypy --strict)'        'backend' { uv run mypy swissvoice }
Step 'Backend tests (pytest)'              'backend' { uv run pytest -q }
Step 'Evaluation fixtures (offline run)'   'backend' {
  uv run swissvoice evaluate --manifest ../dataset/fixtures/manifest.fixture.jsonl `
    --hypotheses ../dataset/fixtures/hypotheses.fixture.jsonl --out ../eval-results/fixture-check
}
Step 'Frontend types (tsc)'                'frontend' { npm run typecheck }
Step 'Frontend lint (eslint)'              'frontend' { npm run lint }
Step 'Frontend unit tests (vitest)'        'frontend' { npm test }
Step 'Frontend build + bundle secret scan' 'frontend' { npm run build }
if (-not $SkipE2E) {
  Step 'End-to-end tests (playwright)'     'frontend' { npx playwright test }
}

Write-Host "`n=== Summary ===" -ForegroundColor Cyan
$results | Format-Table -AutoSize | Out-String | Write-Host
if ($results.Result -contains 'FAIL') { exit 1 }
