<#
.SYNOPSIS
    Optional standalone builder for pure-Rust procedural 3D tools (wrong-nebula suite).
    Builds independent GPL-3.0 / standalone CLI binaries into data\engines\bin\ (0 GB VRAM).
    Requires Rust (cargo 1.99+ already installed on this PC).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\build_rust_3d.ps1" -Engines sculta,hullyeah,bonedry
#>
param(
    [string[]]$Engines = @("sculta", "hullyeah", "bonedry")
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BuildRoot = Join-Path $RepoRoot "data\engines\rust_src"
$BinDir = Join-Path $RepoRoot "data\engines\bin"
New-Item -ItemType Directory -Path $BuildRoot, $BinDir -Force | Out-Null

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    Write-Host "Rust cargo not found on PATH." -ForegroundColor Red
    exit 1
}

$Engines = $Engines | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ }
foreach ($eng in $Engines) {
    $src = Join-Path $BuildRoot $eng
    $url = "https://github.com/wrong-nebula/$eng.git"
    Write-Host "`n=== Building standalone $eng ===" -ForegroundColor Cyan
    if (-not (Test-Path $src)) {
        git clone --depth 1 $url $src
    }
    Push-Location $src
    if (Test-Path "LICENSE") {
        Write-Host "License header: $((Get-Content LICENSE -TotalCount 2) -join ' ')" -ForegroundColor Gray
    }
    cargo build --release
    Pop-Location
    $exes = Get-ChildItem -Path (Join-Path $src "target\release") -Filter "*.exe" -File
    if ($exes) {
        foreach ($exe in $exes) {
            Copy-Item $exe.FullName (Join-Path $BinDir $exe.Name) -Force
            Write-Host "Installed: $BinDir\$($exe.Name)" -ForegroundColor Green
        }
    } else {
        Write-Host "WARNING: No .exe produced for $eng" -ForegroundColor Yellow
    }
}
Write-Host "`nDone! Restart Atelier AI or check GET /api/3d/procedural/status." -ForegroundColor Green
