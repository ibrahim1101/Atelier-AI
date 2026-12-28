# Run PowerShell as Administrator to install headless auto-start at PC boot (no login/unlock needed).
# Usage:
#   powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\setup_headless_autostart.ps1"
# To remove later:
#   Unregister-ScheduledTask -TaskName "IbrahimsStudioHeadless" -Confirm:$false

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$PythonW = Join-Path $RepoRoot ".venv\Scripts\pythonw.exe"
$Script = Join-Path $RepoRoot "tools\headless_server.pyw"
$TaskName = "IbrahimsStudioHeadless"

if (-not (Test-Path $PythonW)) {
    throw "pythonw.exe not found at $PythonW"
}
if (-not (Test-Path $Script)) {
    throw "headless_server.pyw not found at $Script"
}

$Action = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$Script`"" -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)

# Run as current user with S4U (starts at boot without storing password or waiting for desktop unlock)
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Force | Out-Null

# Also ensure Windows Firewall rules exist for TCP 8765 (Studio) and UDP 8766 (LAN Discovery)
if (-not (Get-NetFirewallRule -DisplayName "Atelier AI (TCP 8765)" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "Atelier AI (TCP 8765)" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -Profile Private,Domain | Out-Null
}
if (-not (Get-NetFirewallRule -DisplayName "Atelier AI Discovery (UDP 8766)" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "Atelier AI Discovery (UDP 8766)" -Direction Inbound -Action Allow -Protocol UDP -LocalPort 8766 -Profile Private | Out-Null
}

Write-Host "Installed scheduled task '$TaskName'!" -ForegroundColor Green
Write-Host "After Wake-on-LAN, Atelier AI + Ollama + ComfyUI will start automatically at boot (no Windows unlock required)."
Write-Host "To test immediately: Start-ScheduledTask -TaskName '$TaskName'"
