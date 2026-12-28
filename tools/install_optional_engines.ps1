<#
.SYNOPSIS
  Safe isolated installer for optional Atelier AI standalone engines:
  - Kokoro-82M (fast offline TTS, ~0.5-1 GB)
  - faster-whisper (offline speech-to-text & subtitles, ~1-3 GB)
  - UniRig (automated GLB armature rigging, ~6-10 GB + CUDA)

  Installs into isolated virtual environments under E:\AI-Studio\Engines\.
  NEVER modifies ComfyUI's PyTorch or Atelier AI's .venv.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\install_optional_engines.ps1" -Kokoro -Whisper
  powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\install_optional_engines.ps1" -UniRig
  powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\install_optional_engines.ps1" -All
#>
param(
    [switch]$Kokoro,
    [switch]$Whisper,
    [switch]$UniRig,
    [switch]$All,
    [string]$EnginesRoot = "E:\AI-Studio\Engines"
)

$ErrorActionPreference = "Stop"

if (-not ($Kokoro -or $Whisper -or $UniRig -or $All)) {
    Write-Host "Specify at least one engine: -Kokoro, -Whisper, -UniRig, or -All" -ForegroundColor Yellow
    Write-Host "Example: powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Kokoro -Whisper"
    exit 0
}
if ($All) { $Kokoro = $true; $Whisper = $true; $UniRig = $true }

New-Item -ItemType Directory -Force -Path $EnginesRoot | Out-Null

function Get-BasePython {
    foreach ($cmd in @("py -3.11", "python")) {
        try {
            $exe = if ($cmd -eq "py -3.11") { "py" } else { "python" }
            $args = if ($cmd -eq "py -3.11") { @("-3.11", "--version") } else { @("--version") }
            $out = & $exe @args 2>&1
            if ($LASTEXITCODE -eq 0) { return $cmd }
        } catch {}
    }
    throw "Python 3.11+ not found in PATH."
}

function New-IsolatedVenv([string]$dir) {
    $venv = Join-Path $dir ".venv"
    $py = Join-Path $venv "Scripts\python.exe"
    if (-not (Test-Path $py)) {
        Write-Host "Creating isolated venv: $venv" -ForegroundColor Cyan
        $base = Get-BasePython
        if ($base -eq "py -3.11") { & py -3.11 -m venv $venv | Out-Host }
        else { & python -m venv $venv | Out-Host }
        if ($LASTEXITCODE -ne 0) { throw "Failed to create venv at $venv" }
    }
    & $py -m pip install --upgrade pip wheel setuptools | Out-Host
    return [string]$py
}

if ($Kokoro) {
    Write-Host "`n=== Installing Kokoro-82M (TTS) ===" -ForegroundColor Green
    $dir = Join-Path $EnginesRoot "Kokoro"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $py = New-IsolatedVenv $dir
    & $py -m pip install kokoro soundfile numpy
    if ($LASTEXITCODE -ne 0) { Write-Warning "Kokoro install returned non-zero exit code." }
    else {
        Write-Host "Kokoro ready!" -ForegroundColor Green
        Write-Host "  Studio setting kokoro_dir    : $dir"
        Write-Host "  Studio setting kokoro_python : $py"
    }
}

if ($Whisper) {
    Write-Host "`n=== Installing faster-whisper (STT / Subtitles) ===" -ForegroundColor Green
    $dir = Join-Path $EnginesRoot "Whisper"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $py = New-IsolatedVenv $dir
    & $py -m pip install faster-whisper
    if ($LASTEXITCODE -ne 0) { Write-Warning "faster-whisper install returned non-zero exit code." }
    else {
        Write-Host "faster-whisper ready!" -ForegroundColor Green
        Write-Host "  Studio setting whisper_dir    : $dir"
        Write-Host "  Studio setting whisper_python : $py"
    }
}

if ($UniRig) {
    Write-Host "`n=== Installing UniRig (Auto-Rigging GLB -> Armature) ===" -ForegroundColor Green
    $dir = Join-Path $EnginesRoot "UniRig"
    if (-not (Test-Path (Join-Path $dir ".git"))) {
        git clone https://github.com/VAST-AI-Research/UniRig.git $dir
        if ($LASTEXITCODE -ne 0) { throw "Failed to clone VAST-AI-Research/UniRig" }
    } else {
        Write-Host "UniRig repo already cloned at $dir" -ForegroundColor DarkGray
    }
    $py = New-IsolatedVenv $dir
    Write-Host "Installing PyTorch CUDA (Blackwell cu128/cu130) + UniRig requirements..." -ForegroundColor Cyan
    Write-Host "Note: RTX 5080 (sm_120) requires PyTorch built for CUDA 12.8+." -ForegroundColor Yellow
    & $py -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
    if (Test-Path (Join-Path $dir "requirements.txt")) {
        & $py -m pip install -r (Join-Path $dir "requirements.txt")
    }
    Write-Host "UniRig setup finished!" -ForegroundColor Green
    Write-Host "  Studio setting unirig_dir    : $dir"
    Write-Host "  Studio setting unirig_python : $py"
    Write-Host "  Note: Review UniRig's README for any optional spconv/flash-attn wheels & model checkpoint license."
}

Write-Host "`nAll requested optional engines processed. Restart Atelier AI -> Settings -> Engines to detect them." -ForegroundColor Cyan
