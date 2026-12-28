@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
 echo No .venv found. Follow README.md first.
 pause
 exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "tools\desktop_app.pyw"
