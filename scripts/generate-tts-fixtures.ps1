<#
.SYNOPSIS
  Generates SYNTHETIC Standard German speech clips with Windows text-to-speech, plus a
  dataset manifest, for smoke-testing the live evaluation pipeline.

.DESCRIPTION
  The clips are machine-generated Standard German (not Swiss German, not real speakers).
  Every manifest entry is marked "synthetic": true, and evaluation reports on them carry
  a warning. Never present results on these clips as Swiss German recognition quality.

  Output goes to dataset/synthetic/ (ignored by Git).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/generate-tts-fixtures.ps1
#>
param(
  [string]$OutDir = (Join-Path $PSScriptRoot '..\dataset\synthetic')
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice = $synth.GetInstalledVoices() |
  Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'de-*' } |
  Select-Object -First 1
if (-not $voice) {
  throw 'No German (de-*) text-to-speech voice is installed. Add one under Settings > Time & language > Speech.'
}
$synth.SelectVoice($voice.VoiceInfo.Name)

$clips = @(
  @{ id = 'tts-001'; text = 'Morgen fahre ich mit dem Zug nach Zürich.'; terms = @('Zürich') },
  @{ id = 'tts-002'; text = 'Kannst du mir bitte das Salz geben?'; terms = @() },
  @{ id = 'tts-003'; text = 'Die Sitzung beginnt um neun Uhr im Sitzungszimmer B.'; terms = @('Sitzungszimmer B') }
)

New-Item -ItemType Directory -Force (Join-Path $OutDir 'audio') | Out-Null
$lines = foreach ($clip in $clips) {
  $wav = Join-Path $OutDir "audio\$($clip.id).wav"
  $synth.SetOutputToWaveFile($wav)
  $synth.Speak($clip.text)
  $synth.SetOutputToNull()
  [ordered]@{
    id                        = $clip.id
    audio_path                = "audio/$($clip.id).wav"
    dialect_region            = 'none (synthetic Standard German TTS)'
    recording_conditions      = "SYNTHETIC: Windows TTS voice '$($voice.VoiceInfo.Name)'"
    reference_swiss_german    = $null
    reference_standard_german = $clip.text
    technical_terms           = $clip.terms
    synthetic                 = $true
  } | ConvertTo-Json -Compress
}
$synth.Dispose()

$manifest = Join-Path $OutDir 'manifest.jsonl'
[System.IO.File]::WriteAllLines($manifest, [string[]]$lines, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Wrote $($clips.Count) synthetic clips and $manifest"
