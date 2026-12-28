"""Headless background server launcher for Atelier AI.

Runs FastAPI/uvicorn + UDP LAN discovery with no window and no desktop login UI.
Used by Windows Task Scheduler so your phone can reach your RTX 5080 PC right after
Wake-on-LAN — even before Windows is unlocked.

If you later open the desktop Atelier AI.exe, it automatically detects this
running server and attaches its native window without starting a duplicate backend.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PORT = int(os.environ.get('SLUMDAWG_PORT', '8765'))


def _resolve_data_dir() -> Path:
    env_val = os.environ.get('SLUMDAWG_DATA')
    if env_val:
        return Path(env_val).expanduser().resolve()
    local_db = ROOT / 'data' / 'studio.sqlite3'
    if local_db.is_file():
        return (ROOT / 'data').resolve()
    return (Path.home() / 'SlumdawgStudio').resolve()


def main() -> int:
    data_dir = _resolve_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / 'studio_headless.log'
    log_fh = log_path.open('a', encoding='utf-8', buffering=1)
    if sys.stdout is None:
        sys.stdout = log_fh
    if sys.stderr is None:
        sys.stderr = log_fh
    log_fh.write(f'\n--- Headless boot {time.strftime("%Y-%m-%d %H:%M:%S")} ---\n')

    os.environ['SLUMDAWG_DATA'] = str(data_dir)
    os.environ['SLUMDAWG_PORT'] = str(PORT)

    import uvicorn
    from studio import api as studio_api, comfyui, core, ollama

    core.DATA = data_dir
    core.init()
    cfg = core.settings()
    bind_host = '0.0.0.0' if (cfg.get('remote_mode') and cfg.get('remote_pin')) else '127.0.0.1'

    # Optionally warm up Ollama & ComfyUI asynchronously so first mobile prompt is instant
    if os.environ.get('SLUMDAWG_AUTO_START_ENGINES', '1') == '1':
        def _warm_engines() -> None:
            time.sleep(3)
            try:
                if not ollama.list_models(timeout=1.5).get('online'):
                    ollama.start_server()
            except Exception as exc:
                log_fh.write(f'Ollama autostart skipped: {exc}\n')
            try:
                if not comfyui.status(timeout=1.5).get('online'):
                    comfyui.start_server()
            except Exception as exc:
                log_fh.write(f'ComfyUI autostart skipped: {exc}\n')
        threading.Thread(target=_warm_engines, daemon=True).start()

    log_fh.write(f'Binding http://{bind_host}:{PORT}\n')
    config = uvicorn.Config(studio_api.app, host=bind_host, port=PORT, log_level='warning',
                            log_config=None, timeout_graceful_shutdown=5)
    server = uvicorn.Server(config)
    studio_api.set_shutdown_hook(lambda: setattr(server, 'should_exit', True))
    server.run()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
