<#
.SYNOPSIS
  Builds the frontend (when needed) and starts SwissVoice on http://127.0.0.1:8000.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/start.ps1
  powershell -ExecutionPolicy Bypass -File scripts/start.ps1 -Rebuild
#>
param([switch]$Rebuild)

$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..')

Push-Location (Join-Path $root 'frontend')
try {
  if (-not (Test-Path 'node_modules')) { npm ci; if ($LASTEXITCODE) { throw 'npm ci failed' } }
  if ($Rebuild -or -not (Test-Path 'dist/index.html')) {
    npm run build
    if ($LASTEXITCODE) { throw 'Frontend build failed' }
  }
} finally { Pop-Location }

Push-Location (Join-Path $root 'backend')
try {
  # A plain `uv sync` removes optional extras, so keep the local Whisper extra selected.
  uv sync --extra local
  if ($LASTEXITCODE) { throw 'uv sync failed' }
  uv run swissvoice providers
  uv run swissvoice serve
} finally { Pop-Location }
