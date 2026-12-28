<#
.SYNOPSIS
    Safe Windows installer for visualbruno/ComfyUI-Trellis2 inside ComfyUI_windows_portable.
    Designed for NVIDIA RTX 5080 (Blackwell sm_120) with PyTorch cu128:
      - Never downgrades PyTorch or installs xformers/flash-attn.
      - Installs matching prebuilt Windows wheels bundled in ComfyUI-Trellis2 (if present).
      - Forces BACKEND='sdpa' and ATTN='sdpa' for Blackwell compatibility.
      - Optional -DownloadModels fetches TRELLIS.2-4B and DINOv3 image encoder.
#>
param(
    [string]$ComfyDir = "",
    [switch]$DownloadModels
)

$ErrorActionPreference = "Stop"

# 1. Locate ComfyUI portable folder
if (-not $ComfyDir) {
    foreach ($cand in @(
        "C:\AI-Studio\ComfyUI_windows_portable",
        "E:\AI-Studio\ComfyUI_windows_portable",
        "D:\AI-Studio\ComfyUI_windows_portable"
    )) {
        if (Test-Path (Join-Path $cand "ComfyUI\main.py")) {
            $ComfyDir = $cand
            break
        }
    }
}
if (-not $ComfyDir -or -not (Test-Path (Join-Path $ComfyDir "ComfyUI\main.py"))) {
    Write-Host "Could not locate ComfyUI_windows_portable. Re-run with:" -ForegroundColor Red
    Write-Host '  powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\setup_comfyui_trellis2.ps1" -ComfyDir "C:\path\to\ComfyUI_windows_portable"' -ForegroundColor Yellow
    exit 1
}

$Py = Join-Path $ComfyDir "python_embeded\python.exe"
if (-not (Test-Path $Py)) {
    Write-Host "Embedded Python not found at: $Py" -ForegroundColor Red
    exit 1
}

$CustomNodes = Join-Path $ComfyDir "ComfyUI\custom_nodes"
$NodeDir = Join-Path $CustomNodes "ComfyUI-Trellis2"
New-Item -ItemType Directory -Path $CustomNodes -Force | Out-Null

# 2. Inspect Python, PyTorch & GPU compute capability
Write-Host "`n=== Inspecting ComfyUI Python & GPU ===" -ForegroundColor Cyan
$envInfo = & $Py -c "import sys, torch; p=torch.cuda.get_device_properties(0) if torch.cuda.is_available() else None; name=p.name if p else 'CPU'; print(str(sys.version_info.major)+str(sys.version_info.minor)+'|'+str(torch.__version__)+'|'+str(p.major if p else 0)+str(p.minor if p else 0)+'|'+name)"
$parts = $envInfo.Trim().Split("|")
$PyTag = "cp" + $parts[0]
$TorchVer = $parts[1]
$SmTag = "sm_" + $parts[2]
$GpuName = $parts[3]
Write-Host "ComfyUI : $ComfyDir"
Write-Host "Python  : $PyTag ($Py)"
Write-Host "PyTorch : $TorchVer"
Write-Host "GPU     : $GpuName ($SmTag)"

# 3. Clone or update visualbruno/ComfyUI-Trellis2
Write-Host "`n=== Cloning / Updating visualbruno/ComfyUI-Trellis2 ===" -ForegroundColor Cyan
if (-not (Test-Path $NodeDir)) {
    git clone https://github.com/visualbruno/ComfyUI-Trellis2.git $NodeDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Push-Location $NodeDir
    git pull --ff-only
    Pop-Location
}

# 4. Install matching prebuilt Windows wheels bundled in the repo (never touch torch!)
Write-Host "`n=== Checking bundled Windows wheels for $PyTag / Torch $TorchVer ===" -ForegroundColor Cyan
$WheelsRoot = Join-Path $NodeDir "wheels\Windows"
$InstalledWheels = @()
if (Test-Path $WheelsRoot) {
    $TorchMajorMinor = ($TorchVer -replace '^(\d+)\.(\d+).*','$1$2') + "0"
    $WheelDirs = Get-ChildItem -Path $WheelsRoot -Directory | Sort-Object Name -Descending
    # Pick the newest Torch subfolder that ACTUALLY contains wheels for this Python tag ($PyTag)
    $PickedDir = $WheelDirs | Where-Object {
        ($_.Name -match $TorchMajorMinor) -and (Get-ChildItem -Path $_.FullName -Filter "*$PyTag*.whl" -File -Recurse)
    } | Select-Object -First 1
    if (-not $PickedDir) {
        $PickedDir = $WheelDirs | Where-Object {
            Get-ChildItem -Path $_.FullName -Filter "*$PyTag*.whl" -File -Recurse
        } | Select-Object -First 1
    }
    if ($PickedDir) {
        Write-Host "Using wheels folder: $($PickedDir.FullName)" -ForegroundColor Green
        $Whls = Get-ChildItem -Path $PickedDir.FullName -Filter "*$PyTag*.whl" -File -Recurse
        foreach ($w in $Whls) {
            Write-Host "Installing wheel: $($w.Name)" -ForegroundColor Green
            & $Py -m pip install --no-deps --force-reinstall $w.FullName
            if ($LASTEXITCODE -eq 0) {
                $InstalledWheels += $w.Name
            } else {
                Write-Host "WARNING: Failed installing $($w.Name)" -ForegroundColor Yellow
            }
        }
    } else {
        Write-Host "No bundled $PyTag wheels found anywhere under $WheelsRoot." -ForegroundColor Yellow
        Get-ChildItem -Path $WheelsRoot -Filter "*.whl" -Recurse | ForEach-Object { Write-Host "  - $($_.FullName)" }
    }
} else {
    Write-Host "No bundled wheels/Windows folder in repo — check visualbruno/ComfyUI-Trellis2 releases or PixWizardry/ComfyUI_Z-Trellis2-WHLs for $PyTag cu128 wheels." -ForegroundColor Yellow
}

# 5. Install pure-Python requirements safely WITHOUT downgrading torch or installing xformers/flash-attn
$ReqFile = Join-Path $NodeDir "requirements.txt"
if (Test-Path $ReqFile) {
    Write-Host "`n=== Installing pure-Python requirements (skipping torch/xformers/flash-attn) ===" -ForegroundColor Cyan
    $SkipRe = '^\s*(torch|torchvision|torchaudio|xformers|flash[-_]?attn|cumesh|nvdiffrast|nvdiffrec|flex[-_]?gemm|o[-_]?voxel)\b'
    $SafeReqs = Get-Content $ReqFile | Where-Object { $_ -and ($_ -notmatch '^\s*#') -and ($_ -notmatch $SkipRe) }
    $TempReq = Join-Path $env:TEMP "trellis2_safe_reqs.txt"
    $SafeReqs | Set-Content -Path $TempReq -Encoding UTF8
    & $Py -m pip install -r $TempReq
    Remove-Item $TempReq -ErrorAction SilentlyContinue
}

# 6. Force SDPA attention backend for RTX 5080 (Blackwell sm_120)
Write-Host "`n=== Patching TRELLIS 2 attention backend to SDPA (Blackwell-safe) ===" -ForegroundColor Cyan
foreach ($cfgRel in @(
    "trellis2\modules\attention\config.py",
    "trellis2\modules\sparse\config.py"
)) {
    $cfgPath = Join-Path $NodeDir $cfgRel
    if (Test-Path $cfgPath) {
        $txt = Get-Content $cfgPath -Raw
        $patched = $txt -replace "BACKEND\s*=\s*['""](flash_attn|xformers|flash_attn_3)['""]", "BACKEND = 'sdpa'" `
                        -replace "ATTN\s*=\s*['""](flash_attn|xformers|flash_attn_3)['""]", "ATTN = 'sdpa'"
        if ($patched -ne $txt) {
            Set-Content -Path $cfgPath -Value $patched -Encoding UTF8 -NoNewline
            Write-Host "Patched SDPA in: $cfgRel" -ForegroundColor Green
        } else {
            Write-Host "Already safe: $cfgRel" -ForegroundColor Gray
        }
    }
}

# 7. Show model placement (and optionally download)
$ModelsRoot = Join-Path $ComfyDir "ComfyUI\models"
$T2Dir = Join-Path $ModelsRoot "microsoft\TRELLIS.2-4B"
$DinoDir = Join-Path $ModelsRoot "facebook\dinov3-vitl16-pretrain-lvd1689m"
Write-Host "`n=== Model Directories ===" -ForegroundColor Cyan
Write-Host "1) microsoft/TRELLIS.2-4B"
Write-Host "   -> $T2Dir"
Write-Host "2) facebook/dinov3-vitl16-pretrain-lvd1689m"
Write-Host "   -> $DinoDir"

if ($DownloadModels) {
    Write-Host "`n=== Downloading TRELLIS.2-4B + DINOv3 via huggingface_hub ===" -ForegroundColor Cyan
    New-Item -ItemType Directory -Path $T2Dir, $DinoDir -Force | Out-Null
    & $Py -m pip install -q huggingface_hub
    if (-not (Test-Path (Join-Path $T2Dir "pipeline.json"))) {
        & $Py -c "from huggingface_hub import snapshot_download; snapshot_download('microsoft/TRELLIS.2-4B', local_dir=r'$T2Dir'); print('TRELLIS.2-4B ready')"
    } else {
        Write-Host "TRELLIS.2-4B already present — skipping download." -ForegroundColor Green
    }
    if (-not (Test-Path (Join-Path $DinoDir "config.json"))) {
        & $Py -c "from huggingface_hub import snapshot_download; snapshot_download('facebook/dinov3-vitl16-pretrain-lvd1689m', local_dir=r'$DinoDir'); print('DINOv3 ready')"
        if ($LASTEXITCODE -ne 0) {
            Write-Host "`nDINOv3 is gated on Hugging Face. Request access at:" -ForegroundColor Yellow
            Write-Host "  https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m" -ForegroundColor Yellow
            Write-Host "Then log in and re-run this script with -DownloadModels." -ForegroundColor Yellow
        }
    } else {
        Write-Host "DINOv3 already present — skipping download." -ForegroundColor Green
    }
} else {
    Write-Host "`nTip: Re-run with -DownloadModels to auto-download both models into ComfyUI\models\." -ForegroundColor Yellow
}

# 8. Final warning check for Blackwell sm_120 wheels
if ($SmTag -eq "sm_120") {
    Write-Host "`n[RTX 5080 / sm_120 note]" -ForegroundColor Yellow
    Write-Host "If ComfyUI logs 'no kernel image is available' from cumesh/flex_gemm on first run,"
    Write-Host "swap just that wheel with a community sm_120 build matching $PyTag / Torch $TorchVer."
}

Write-Host "`nDone! Restart ComfyUI and Atelier AI — your '3D' button and chat 'make a 3D model' will auto-connect to ComfyUI-Trellis2." -ForegroundColor Green
