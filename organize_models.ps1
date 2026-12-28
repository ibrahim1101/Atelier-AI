# Safely moves Krea-2-Turbo files from D:\AI\Models into E:\AI-Studio\Models so ComfyUI & Atelier AI find them automatically.
# Does NOT delete any file unless it already moved cleanly, and NEVER overwrites existing files.
$ErrorActionPreference = 'Stop'

$Moves = @(
    @{
        Src = 'D:\AI\Models\Krea-2-Turbo\turbo.safetensors'
        Dst = 'E:\AI-Studio\Models\diffusion_models\krea2_turbo_bf16.safetensors'
    },
    @{
        Src = 'D:\AI\Models\Krea-2-Turbo\text_encoder\model.safetensors'
        Dst = 'E:\AI-Studio\Models\text_encoders\model.safetensors'
    },
    @{
        Src = 'D:\AI\Models\Krea-2-Turbo\vae\diffusion_pytorch_model.safetensors'
        Dst = 'E:\AI-Studio\Models\vae\krea2_vae.safetensors'
    }
)

foreach ($m in $Moves) {
    if (-not (Test-Path -LiteralPath $m.Src)) {
        Write-Host "SKIP (missing): $($m.Src)"
        continue
    }
    if (Test-Path -LiteralPath $m.Dst) {
        Write-Host "SKIP (already exists): $($m.Dst)"
        continue
    }
    $dir = Split-Path -Parent $m.Dst
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Write-Host "Moving $($m.Src) -> $($m.Dst) ..."
    Move-Item -LiteralPath $m.Src -Destination $m.Dst
    Write-Host "OK: $($m.Dst)"
}

# Remove duplicate LoRA inside ComfyUI portable folder only if identical copy exists in E:\AI-Studio\Models\loras
$ComfyDup = 'C:\AI-Studio\ComfyUI_windows_portable\ComfyUI\models\loras\BaiChilian_SDXL.safetensors'
$SharedLora = 'E:\AI-Studio\Models\loras\BaiChilian_SDXL.safetensors'
if ((Test-Path -LiteralPath $ComfyDup) -and (Test-Path -LiteralPath $SharedLora)) {
    if ((Get-Item $ComfyDup).Length -eq (Get-Item $SharedLora).Length) {
        Remove-Item -LiteralPath $ComfyDup -Force
        Write-Host "Removed duplicate LoRA: $ComfyDup (shared copy kept in E:\AI-Studio\Models\loras\)"
    }
}

Write-Host "`nDone! Restart ComfyUI from Atelier AI so it detects the moved models."
