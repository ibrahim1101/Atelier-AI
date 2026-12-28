@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo No .venv found. Follow README.md first.
 pause
 exit /b 1
)
if not defined SLUMDAWG_DATA (
 if exist "%~dp0data\studio.sqlite3" (
  set "SLUMDAWG_DATA=%~dp0data"
 )
)
if defined SLUMDAWG_DATA (
 echo Using SLUMDAWG_DATA=%SLUMDAWG_DATA%
) else (
 echo Using default data directory: %USERPROFILE%\SlumdawgStudio
)
echo Starting Atelier AI on http://127.0.0.1:8765 ...
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 40;$i++){try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8765/api/health' -TimeoutSec 1;if($r.StatusCode -eq 200){Start-Process 'http://127.0.0.1:8765';break}}catch{Start-Sleep -Milliseconds 300}}"
".venv\Scripts\python.exe" -m studio
pause
