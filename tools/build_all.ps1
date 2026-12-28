# Hardened self-test & build script for Atelier AI (desktop + Android APK)
# Usage:
#   powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\build_all.ps1"
#   powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\build_all.ps1" -SkipExe
#   powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\build_all.ps1" -SkipApk

param(
    [switch]$SkipTests,
    [switch]$SkipExe,
    [switch]$SkipApk
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $RepoRoot

$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$PyInst = Join-Path $RepoRoot ".venv\Scripts\pyinstaller.exe"

Write-Host "=== 1. Python syntax checks ===" -ForegroundColor Cyan
& $Py -m py_compile studio\api.py studio\core.py studio\router.py studio\character_bridge.py studio\discovery.py studio\comfyui.py studio\local_models.py studio\trainer.py studio\orchestrator.py studio\adapters.py studio\resource_manager.py studio\director.py studio\plugins.py studio\capabilities.py studio\projects.py studio\memory.py studio\model_registry.py studio\skills.py studio\documents.py studio\procedural_3d.py studio\showcase.py studio\mcp_registry.py studio\security_scan.py tools\win_tray.py tools\desktop_app.pyw tools\headless_server.pyw tools\pi5_wol_relay.py
if ($LASTEXITCODE -ne 0) { throw "Python syntax check failed" }

if (Get-Command node -ErrorAction SilentlyContinue) {
    Write-Host "=== 2. JavaScript syntax check ===" -ForegroundColor Cyan
    node --check web\app.js
    if ($LASTEXITCODE -ne 0) { throw "JS syntax check failed" }
}

if (-not $SkipTests) {
    Write-Host "=== 3. Pytest suite ===" -ForegroundColor Cyan
    & $Py -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Pytest failed" }
}

if (-not $SkipExe) {
    Write-Host "=== 4. Desktop EXE (PyInstaller) ===" -ForegroundColor Cyan
    $running = Get-Process -Name "Atelier AI" -ErrorAction SilentlyContinue
    if ($running) {
        Write-Warning "Atelier AI.exe is currently running — syncing web assets only. Close it to rebuild the EXE."
        Copy-Item "web\index.html","web\app.js","web\style.css","web\mobile.html" "dist\Atelier AI\_internal\web\" -Force
    } else {
        & $PyInst --noconfirm "Atelier AI.spec"
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }
    }
}

if (-not $SkipApk) {
    Write-Host "=== 5. Android Debug APK ===" -ForegroundColor Cyan
    $GradleCandidates = @(
        (Get-ChildItem "$env:USERPROFILE\.gradle\wrapper\dists" -Recurse -Filter "gradle.bat" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName),
        (Get-Command gradle -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
    ) | Where-Object { $_ }
    $Gradle = $GradleCandidates | Select-Object -First 1
    if (-not $Gradle) {
        Write-Warning "Gradle not found — skipping APK build."
    } else {
        & $Gradle -p "mobile\android" assembleDebug --no-daemon
        if ($LASTEXITCODE -ne 0) { throw "Gradle APK build failed" }
        $Apk = Join-Path $RepoRoot "mobile\android\app\build\outputs\apk\debug\app-debug.apk"
        if (Test-Path $Apk) {
            $mb = [math]::Round((Get-Item $Apk).Length / 1MB, 2)
            Write-Host "Built APK: $Apk ($mb MB)" -ForegroundColor Green
        }
    }
}

Write-Host "All requested steps completed successfully!" -ForegroundColor Green
