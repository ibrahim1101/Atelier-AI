# Atelier AI

Atelier AI is a local-first creative workstation for organizing assets and running supported image, video, audio, motion, and 3D workflows. It provides a shared gallery, a persistent job queue, local model management, and a director workspace for planning and assembling shots. Optional engines require separate setup and have different hardware requirements.

## First public version

Version **1.0.0** is in release preparation. Windows packaging uses `Atelier AI.spec`. Android builds require their own validation. See the [Director guide](docs/DIRECTOR_GUIDE.md) and [engine manager guide](docs/ENGINE_MANAGER.md).

## Develop on Windows

Run these commands from the repository root with Python 3.11 installed.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[tests]"
.venv\Scripts\python.exe -m studio
```

Open `http://127.0.0.1:8765`. Set `SLUMDAWG_DATA` explicitly when using a separate data directory. This legacy environment variable is still supported for existing installations.
