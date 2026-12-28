# Creates an "Atelier AI" shortcut on your Windows Desktop pointing to the native WebView2 .exe.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExeDir = Join-Path $Root "dist\Atelier AI\Atelier AI.exe"
$ExeOne = Join-Path $Root "dist\Atelier AI.exe"
$Icon = Join-Path $Root 'web\slumdawg.ico'

$Desktop = [Environment]::GetFolderPath('Desktop')
$ShortcutPath = Join-Path $Desktop "Atelier AI.lnk"
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)

if (Test-Path $ExeDir) {
    $Shortcut.TargetPath = $ExeDir
    $Shortcut.Arguments = ''
} elseif (Test-Path $ExeOne) {
    $Shortcut.TargetPath = $ExeOne
    $Shortcut.Arguments = ''
} else {
    $PythonW = Join-Path $Root '.venv\Scripts\pythonw.exe'
    $Launcher = Join-Path $Root 'tools\desktop_app.pyw'
    if (-not (Test-Path $PythonW)) {
        throw "Missing executable and $PythonW"
    }
    $Shortcut.TargetPath = $PythonW
    $Shortcut.Arguments = "`"$Launcher`""
}
$Shortcut.WorkingDirectory = $Root
if (Test-Path $Icon) {
    $Shortcut.IconLocation = "$Icon,0"
}
$Shortcut.Description = "Atelier AI - Local AI Production Workspace"
$Shortcut.Save()

Write-Host "Desktop shortcut created: $ShortcutPath"
