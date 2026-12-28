<#
.SYNOPSIS
  Opt-in installer for Phase 2 optional nodes & models for Atelier AI.
  Nothing is downloaded or installed unless you explicitly pass its switch!

.EXAMPLES
  powershell -ExecutionPolicy Bypass -File tools\install_phase2_optional.ps1 -InstallPiD -InstallVHS -InstallRIFE
  powershell -ExecutionPolicy Bypass -File tools\install_phase2_optional.ps1 -InstallOstrisVAE
#>
param(
    [string]$ComfyDir = "C:\AI-Studio\ComfyUI_windows_portable",
    [string]$ModelsDir = "E:\AI-Studio\Models",
    [switch]$InstallPiD,
    [switch]$InstallVHS,
    [switch]$InstallRIFE,
    [switch]$DownloadOstrisVAE
)

$ErrorActionPreference = "Stop"
$CustomNodes = Join-Path $ComfyDir "ComfyUI\custom_nodes"
$Python = Join-Path $ComfyDir "python_embeded\python.exe"

if (-not ($InstallPiD -or $InstallVHS -or $InstallRIFE -or $DownloadOstrisVAE)) {
    Write-Host "Phase 2 Optional Installer (no flags passed — dry summary only):" -ForegroundColor Cyan
    Write-Host "  -InstallPiD          Clone Merserk/ComfyUI-PiD (NVIDIA PiD 2K/4K decoder)"
    Write-Host "  -InstallVHS          Clone Kosinkadink/ComfyUI-VideoHelperSuite (video load/combine/batch)"
    Write-Host "  -InstallRIFE         Clone Fannovel16/ComfyUI-Frame-Interpolation (RIFE 2x FPS)"
    Write-Host "  -DownloadOstrisVAE   Download ostris/ostris_h3_image_vae (~675 MB fp16 safetensors)"
    Write-Host ""
    Write-Host "Larger models (review license & disk space before downloading manually):" -ForegroundColor Yellow
    Write-Host "  * MiniMax H3 Image (quantized): https://huggingface.co/Comfy-Org/MiniMax-H3"
    Write-Host "    (Note: commercial EU/UK territories require free license authorization)"
    Write-Host "  * ZONOS3-Mini (43-lang TTS + voice clone, Apache 2.0): https://huggingface.co/Zyphra/ZONOS3-Mini"
    exit 0
}

function Clone-Node([string]$Name, [string]$RepoUrl) {
    $dest = Join-Path $CustomNodes $Name
    if (Test-Path $dest) {
        Write-Host "[$Name] Already installed at $dest" -ForegroundColor Green
        return
    }
    Write-Host "[$Name] Cloning $RepoUrl ..." -ForegroundColor Cyan
    git clone --depth 1 $RepoUrl $dest
    $req = Join-Path $dest "requirements.txt"
    if ((Test-Path $req) -and (Test-Path $Python)) {
        Write-Host "[$Name] Checking pure-Python requirements (skipping torch/cuda overrides)..." -ForegroundColor Cyan
        $safe = Get-Content $req | Where-Object { $_ -notmatch '^(torch|torchvision|torchaudio|xformers|flash)' }
        if ($safe) {
            $tmp = [System.IO.Path]::GetTempFileName()
            $safe | Set-Content $tmp
            & $Python -m pip install -r $tmp --no-deps
            Remove-Item $tmp -Force
        }
    }
}

if ($InstallPiD)  { Clone-Node "ComfyUI-PiD" "https://github.com/Merserk/ComfyUI-PiD.git" }
if ($InstallVHS)  { Clone-Node "ComfyUI-VideoHelperSuite" "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git" }
if ($InstallRIFE) { Clone-Node "ComfyUI-Frame-Interpolation" "https://github.com/Fannovel16/ComfyUI-Frame-Interpolation.git" }

if ($DownloadOstrisVAE) {
    $vaeDir = Join-Path $ModelsDir "vae"
    New-Item -ItemType Directory -Force -Path $vaeDir | Out-Null
    $out = Join-Path $vaeDir "ostris_h3_image_vae_fp16.safetensors"
    if (Test-Path $out) {
        Write-Host "[Ostris H3 Image VAE] Already exists at $out" -ForegroundColor Green
    } else {
        Write-Host "[Ostris H3 Image VAE] Downloading to $out ..." -ForegroundColor Cyan
        Invoke-WebRequest -Uri "https://huggingface.co/ostris/ostris_h3_image_vae/resolve/main/ostris_h3_image_vae_fp16.safetensors" -OutFile $out
    }
}

Write-Host "Done! Restart ComfyUI from Studio to load any newly installed nodes." -ForegroundColor Green
