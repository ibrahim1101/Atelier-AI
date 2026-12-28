<#
.SYNOPSIS
    Resumable PowerShell downloader for optional Atelier AI AI Director models
    and ComfyUI-Trellis2 completion. Run this in your OWN PowerShell window so chat
    never pauses during large downloads.

.EXAMPLES
    # Download ALL 4 optional model packs + finish ComfyUI-Trellis2 cp313 wheels:
    powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\download_optional_models.ps1" -AllModels

    # Pick only specific packs:
    powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\download_optional_models.ps1" -WanCamera -Ltx

    # Also install standalone Faster Whisper / Demucs venvs:
    powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\download_optional_models.ps1" -Whisper -Demucs

    # Finish DINOv3 using official gated HF repo (after hf login):
    powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\download_optional_models.ps1" -Trellis3D -DinoOfficial

    # Or finish DINOv3 using third-party ungated mirror (your explicit choice):
    powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\download_optional_models.ps1" -Trellis3D -DinoMirror
#>
param(
    [string]$ModelsDir = "E:\AI-Studio\Models",
    [string]$ComfyDir = "C:\AI-Studio\ComfyUI_windows_portable",
    [switch]$AllModels,
    [switch]$Flux,
    [switch]$QwenEdit,
    [switch]$Ltx,
    [switch]$WanCamera,
    [switch]$Trellis3D,
    [switch]$DinoOfficial,
    [switch]$DinoMirror,
    [switch]$Whisper,
    [switch]$Demucs
)

$ErrorActionPreference = "Stop"

if ($AllModels) {
    $Flux = $true
    $QwenEdit = $true
    $Ltx = $true
    $WanCamera = $true
    $Trellis3D = $true
}

if (-not ($Flux -or $QwenEdit -or $Ltx -or $WanCamera -or $Trellis3D -or $DinoOfficial -or $DinoMirror -or $Whisper -or $Demucs)) {
    Write-Host "`nNothing selected! Re-run with one or more switches:" -ForegroundColor Yellow
    Write-Host "  -AllModels    : FLUX.2 Klein + Qwen Image Edit + LTX-2 + Wan 2.2 Camera + Trellis2 cp313 wheels"
    Write-Host "  -Flux         : FLUX.2 Klein 4B (~10-18 GB) [Check BFL license before commercial use]"
    Write-Host "  -QwenEdit     : Qwen Image Edit FP8 (~20 GB) [Apache-2.0]"
    Write-Host "  -Ltx          : LTX-2 19B Dev FP8 (~20 GB) [LTX Community License]"
    Write-Host "  -WanCamera    : Wan 2.2 Fun Camera 14B FP8 high+low (~28 GB) [Apache-2.0]"
    Write-Host "  -Trellis3D    : Install 8 cp313 CUDA wheels into ComfyUI-Trellis2"
    Write-Host "  -DinoOfficial : Download facebook/dinov3-vitl16-pretrain-lvd1689m (requires HF access + login)"
    Write-Host "  -DinoMirror   : Download DINOv3 from third-party ungated mirror (kryveil/...)"
    Write-Host "  -Whisper      : Install Faster-Whisper venv in data\engines\whisper"
    Write-Host "  -Demucs       : Install Demucs venv in data\engines\demucs"
    exit 0
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    $Py = Join-Path $ComfyDir "python_embeded\python.exe"
}
if (-not (Test-Path $Py)) {
    Write-Host "Python not found in .venv or ComfyUI python_embeded." -ForegroundColor Red
    exit 1
}

# Check free disk space on Models drive
$DriveLetter = (Split-Path -Qualifier $ModelsDir).TrimEnd(":")
$Drive = Get-PSDrive -Name $DriveLetter -ErrorAction SilentlyContinue
if ($Drive) {
    $FreeGB = [math]::Round($Drive.Free / 1GB, 1)
    Write-Host "Drive ${DriveLetter}: free space = ${FreeGB} GB" -ForegroundColor Cyan
}

# Ensure huggingface_hub is available
& $Py -c "import huggingface_hub" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing huggingface_hub..." -ForegroundColor Cyan
    & $Py -m pip install -q huggingface_hub
}

function Download-HFPattern {
    param(
        [string]$RepoId,
        [string]$FilenameContains,
        [string]$DestDir,
        [string]$Label
    )
    Write-Host "`n=== $Label ===" -ForegroundColor Cyan
    Write-Host "Repo : $RepoId"
    Write-Host "Match: $FilenameContains"
    Write-Host "Dest : $DestDir"
    New-Item -ItemType Directory -Path $DestDir -Force | Out-Null

    $pyCode = @"
import os, shutil, sys
from pathlib import Path
from huggingface_hub import HfApi, hf_hub_download

repo = sys.argv[1]
needle = sys.argv[2].lower()
dest = Path(sys.argv[3])
dest.mkdir(parents=True, exist_ok=True)

api = HfApi()
files = api.list_repo_files(repo)
matches = [f for f in files if needle in f.lower() and f.lower().endswith('.safetensors')]
if not matches:
    print(f'ERROR: No matching .safetensors found for {needle!r} in {repo}', file=sys.stderr)
    print('Available .safetensors:', [f for f in files if f.lower().endswith('.safetensors')][:20], file=sys.stderr)
    sys.exit(2)

for f in matches:
    target = dest / Path(f).name
    if target.is_file() and target.stat().st_size > 1024 * 1024:
        print(f'Already downloaded (skipping): {target.name} ({target.stat().st_size / 1e9:.2f} GB)')
        continue
    print(f'Downloading {f} ...')
    cached = hf_hub_download(repo_id=repo, filename=f, local_dir=str(dest / '_hf_tmp'))
    shutil.move(cached, str(target))
    print(f'Saved: {target} ({target.stat().st_size / 1e9:.2f} GB)')

tmp = dest / '_hf_tmp'
if tmp.exists():
    shutil.rmtree(tmp, ignore_errors=True)
"@
    $tmpPy = Join-Path $env:TEMP "studio_hf_dl.py"
    Set-Content -Path $tmpPy -Value $pyCode -Encoding UTF8
    & $Py $tmpPy $RepoId $FilenameContains $DestDir
    $rc = $LASTEXITCODE
    Remove-Item $tmpPy -ErrorAction SilentlyContinue
    if ($rc -ne 0) {
        Write-Host "WARNING: Failed downloading $Label (re-run safely to resume)." -ForegroundColor Yellow
    }
}

if ($Flux) {
    Download-HFPattern -RepoId "Comfy-Org/Flux-2-Klein-4B" -FilenameContains "flux-2-klein-4b.safetensors" -DestDir (Join-Path $ModelsDir "diffusion_models") -Label "FLUX.2 Klein 4B (diffusion model)"
    Download-HFPattern -RepoId "Comfy-Org/Flux-2-Klein-9B" -FilenameContains "flux2-vae.safetensors" -DestDir (Join-Path $ModelsDir "vae") -Label "FLUX.2 VAE"
    Download-HFPattern -RepoId "Comfy-Org/Flux-2-Klein-9B" -FilenameContains "qwen_3_8b_fp8mixed.safetensors" -DestDir (Join-Path $ModelsDir "text_encoders") -Label "FLUX.2 Qwen3 8B FP8 Text Encoder"
}

if ($QwenEdit) {
    Download-HFPattern -RepoId "Comfy-Org/Qwen-Image-Edit" -FilenameContains "qwen_image_edit_fp8_e4m3fn.safetensors" -DestDir (Join-Path $ModelsDir "diffusion_models") -Label "Qwen Image Edit FP8 (~20 GB, Apache-2.0)"
}

if ($Ltx) {
    Download-HFPattern -RepoId "Lightricks/LTX-2" -FilenameContains "ltx-2-19b-dev-fp8.safetensors" -DestDir (Join-Path $ModelsDir "checkpoints") -Label "LTX-2 19B Dev FP8 Checkpoint (LTX Community License)"
}

if ($WanCamera) {
    Download-HFPattern -RepoId "Comfy-Org/Wan-2.2" -FilenameContains "wan2.2_fun_camera_high_noise_14B_fp8_scaled.safetensors" -DestDir (Join-Path $ModelsDir "diffusion_models") -Label "Wan 2.2 Fun Camera High-Noise 14B FP8 (Apache-2.0)"
    Download-HFPattern -RepoId "Comfy-Org/Wan-2.2" -FilenameContains "wan2.2_fun_camera_low_noise_14B_fp8_scaled.safetensors" -DestDir (Join-Path $ModelsDir "diffusion_models") -Label "Wan 2.2 Fun Camera Low-Noise 14B FP8 (Apache-2.0)"
}

if ($Trellis3D) {
    Write-Host "`n=== Finishing ComfyUI-Trellis2 cp313 CUDA Wheels ===" -ForegroundColor Cyan
    & powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "setup_comfyui_trellis2.ps1") -ComfyDir $ComfyDir
}

$DinoDest = Join-Path $ComfyDir "ComfyUI\models\facebook\dinov3-vitl16-pretrain-lvd1689m"
if ($DinoOfficial) {
    Write-Host "`n=== Downloading Official DINOv3 (Gated Repo) ===" -ForegroundColor Cyan
    New-Item -ItemType Directory -Path $DinoDest -Force | Out-Null
    & $Py -c "from huggingface_hub import snapshot_download; snapshot_download('facebook/dinov3-vitl16-pretrain-lvd1689m', local_dir=r'$DinoDest'); print('DINOv3 ready!')"
} elseif ($DinoMirror) {
    Write-Host "`n=== Downloading DINOv3 from Third-Party Mirror (kryveil/...) ===" -ForegroundColor Yellow
    New-Item -ItemType Directory -Path $DinoDest -Force | Out-Null
    & $Py -c "from huggingface_hub import snapshot_download; snapshot_download('kryveil/dinov3-vitl16-pretrain-lvd1689m', local_dir=r'$DinoDest'); print('DINOv3 mirror ready!')"
}

if ($Whisper) {
    Write-Host "`n=== Installing Faster-Whisper Standalone Venv ===" -ForegroundColor Cyan
    $WDir = Join-Path $RepoRoot "data\engines\whisper"
    $WVenv = Join-Path $WDir ".venv"
    New-Item -ItemType Directory -Path $WDir -Force | Out-Null
    if (-not (Test-Path (Join-Path $WVenv "Scripts\python.exe"))) {
        & python -m venv $WVenv
    }
    & (Join-Path $WVenv "Scripts\python.exe") -m pip install --upgrade pip faster-whisper
}

if ($Demucs) {
    Write-Host "`n=== Installing Demucs Standalone Venv ===" -ForegroundColor Cyan
    $DDir = Join-Path $RepoRoot "data\engines\demucs"
    $DVenv = Join-Path $DDir ".venv"
    New-Item -ItemType Directory -Path $DDir -Force | Out-Null
    if (-not (Test-Path (Join-Path $DVenv "Scripts\python.exe"))) {
        & python -m venv $DVenv
    }
    & (Join-Path $DVenv "Scripts\python.exe") -m pip install --upgrade pip demucs
}

Write-Host "`nAll selected steps finished! Restart ComfyUI and reopen Atelier AI to auto-detect the new models." -ForegroundColor Green
