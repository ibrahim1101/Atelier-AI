"""Native Windows desktop app launcher for Atelier AI (no console, no browser chrome).

Preferred mode: embedded native Windows WebView2 window via pywebview (titled "Atelier AI").
Fallback mode (if pywebview is not installed): Edge/Chrome --app mode without premature server kill.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


def _detect_root() -> Path:
    if getattr(sys, 'frozen', False):
        if (Path(sys._MEIPASS) / 'portable.flag').is_file():
            return Path(sys._MEIPASS)
        exe_dir = Path(sys.executable).resolve().parent
        for candidate in (exe_dir, exe_dir.parent, exe_dir.parent.parent):
            if (candidate / 'studio' / 'api.py').is_file():
                return candidate
        return exe_dir
    return Path(__file__).resolve().parents[1]


ROOT = _detect_root()
PORT = int(os.environ.get('SLUMDAWG_PORT', '8765'))
URL = f'http://127.0.0.1:{PORT}'
HEALTH_URL = f'{URL}/api/health'


def resolve_data_dir() -> Path:
    env_val = os.environ.get('SLUMDAWG_DATA')
    if env_val:
        return Path(env_val).expanduser().resolve()
    if (ROOT / 'portable.flag').is_file():
        return Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'IbrahimStudio' / 'data'
    local_db = ROOT / 'data' / 'studio.sqlite3'
    if local_db.is_file():
        return (ROOT / 'data').resolve()
    return (Path.home() / 'SlumdawgStudio').resolve()


def server_healthy(timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=timeout) as resp:
            return resp.status == 200
    except (OSError, urllib.error.URLError, TimeoutError):
        return False


def show_error(message: str) -> None:
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, "Atelier AI", 0x10)
            return
        except Exception:
            pass
    print(message, file=sys.stderr)


def stop_process_tree(proc: subprocess.Popen) -> None:
    try:
        import psutil
        parent = psutil.Process(proc.pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except psutil.Error:
                pass
        parent.terminate()
        _, alive = psutil.wait_procs([parent, *children], timeout=4)
        for p in alive:
            try:
                p.kill()
            except psutil.Error:
                pass
    except Exception:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass


def _start_backend_subprocess(data_dir: Path, log_path: Path):
    py_exe = ROOT / '.venv' / 'Scripts' / 'python.exe'
    if not py_exe.is_file():
        py_exe = Path(sys.executable)
    env = os.environ.copy()
    env['SLUMDAWG_DATA'] = str(data_dir)
    env['SLUMDAWG_PORT'] = str(PORT)
    env['PYTHONUNBUFFERED'] = '1'
    log_file = log_path.open('a', encoding='utf8')
    log_file.write(f'\n--- Desktop launch {time.strftime("%Y-%m-%d %H:%M:%S")} (DATA={data_dir}) ---\n')
    log_file.flush()
    creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    proc = subprocess.Popen(
        [str(py_exe), '-m', 'studio'],
        cwd=str(ROOT),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )
    ready = False
    for _ in range(80):
        if proc.poll() is not None:
            break
        if server_healthy(0.5):
            ready = True
            break
        time.sleep(0.25)
    return proc, log_file, ready


def _start_backend_inprocess(data_dir: Path, log_path: Path):
    """Run FastAPI/uvicorn directly inside the same native app process (zero extra python process)."""
    os.environ['SLUMDAWG_DATA'] = str(data_dir)
    os.environ['SLUMDAWG_PORT'] = str(PORT)
    # In --windowed PyInstaller EXEs, stdout/stderr are None; redirect to log file so uvicorn never crashes.
    if sys.stdout is None or sys.stderr is None:
        log_fh = log_path.open('a', encoding='utf8', buffering=1)
        if sys.stdout is None:
            sys.stdout = log_fh
        if sys.stderr is None:
            sys.stderr = log_fh
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import uvicorn
    from studio import api as studio_api, core

    core.DATA = data_dir
    core.init()
    cfg = core.settings()
    bind_host = '0.0.0.0' if (cfg.get('remote_mode') and cfg.get('remote_pin')) else '127.0.0.1'
    config = uvicorn.Config(studio_api.app, host=bind_host, port=PORT, log_level='warning', log_config=None)
    server = uvicorn.Server(config)
    studio_api.set_shutdown_hook(lambda: _request_app_close(server))
    studio_api.set_show_window_hook(_show_active_window)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(80):
        if server_healthy(0.5):
            return server, True
        time.sleep(0.2)
    return server, False


_active_window = None
_allow_exit = False
_tray_icon = None
_instance_mutex = None


def _acquire_single_instance_mutex() -> bool:
    """Prevent duplicate background EXE instances on Windows."""
    global _instance_mutex
    if os.name != 'nt':
        return True
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        k32.CreateMutexW.restype = ctypes.c_void_p
        handle = k32.CreateMutexW(None, False, 'Local\\IbrahimsStudioSingleInstance')
        already_exists = k32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
        if handle:
            _instance_mutex = handle
        return not already_exists
    except Exception:
        return True


def _show_active_window() -> None:
    try:
        if _active_window is not None:
            _active_window.show()
            _active_window.restore()
    except Exception:
        pass


def _request_app_close(server) -> None:
    global _allow_exit
    _allow_exit = True
    if _tray_icon is not None:
        try:
            _tray_icon.stop()
        except Exception:
            pass
    if server is not None:
        server.should_exit = True
    try:
        if _active_window is not None:
            _active_window.destroy()
    except Exception:
        pass


def _trigger_full_shutdown_from_tray() -> None:
    def _do() -> None:
        try:
            req = urllib.request.Request(f'{URL}/api/studio/shutdown', data=b'{}', method='POST')
            with urllib.request.urlopen(req, timeout=16) as resp:
                import json
                result = json.load(resp)
            if result.get('closing_window'):
                return  # The embedded server owns this window.
        except Exception as exc:
            print(f'Studio shutdown request failed: {exc}', file=sys.stderr)
        # Standalone servers cannot destroy an attached WebView in another process.
        _request_app_close(None)
    threading.Thread(target=_do, daemon=True).start()


def _try_restore_existing_window() -> bool:
    try:
        req = urllib.request.Request(f'{URL}/api/window/show', data=b'{}', method='POST')
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            if resp.status == 200:
                import json
                return bool(json.loads(resp.read().decode('utf-8')).get('shown'))
    except Exception:
        pass
    return False


def _run_native_webview() -> bool:
    """Open a genuine native Windows WebView2 window with minimize-to-tray on close."""
    global _active_window, _tray_icon
    try:
        import webview  # type: ignore
    except ImportError:
        return False

    icon_path = ROOT / 'web' / 'slumdawg.ico'
    if not icon_path.is_file() and getattr(sys, '_MEIPASS', None):
        icon_path = Path(sys._MEIPASS) / 'web' / 'slumdawg.ico'
    kwargs = {
        'width': 1480,
        'height': 940,
        'min_size': (960, 640),
        'background_color': '#0c0d10',
        'text_select': True,
    }
    from studio.downloads import DesktopDownloads
    bridge = DesktopDownloads(lambda: _active_window, URL, shutdown=_trigger_full_shutdown_from_tray, notify=lambda text: bool(_tray_icon and _tray_icon.notify(text)))
    _active_window = webview.create_window("Atelier AI", URL, js_api=bridge, **kwargs)

    # Clicking the window X hides into the Windows system tray instead of killing engines.
    # Use "Shutdown Studio" (in app or tray menu) to truly stop Ollama, ComfyUI, and exit.
    def _on_closing():
        if _allow_exit:
            return True
        try:
            _active_window.hide()
        except Exception:
            return True
        return False

    try:
        _active_window.events.closing += _on_closing
    except Exception:
        pass

    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from tools.win_tray import WindowsTrayIcon
        _tray_icon = WindowsTrayIcon(
            icon_path=icon_path if icon_path.is_file() else None,
            tooltip="Atelier AI",
            on_open=_show_active_window,
            on_shutdown=_trigger_full_shutdown_from_tray,
        )
        _tray_icon.start()
    except Exception as exc:
        try:
            with (resolve_data_dir() / 'studio_server.log').open('a', encoding='utf8') as lf:
                lf.write(f'[tray error] {exc}\n')
        except Exception:
            pass
        _tray_icon = None

    start_kwargs = {'gui': 'edgechromium'} if os.name == 'nt' else {}
    start_kwargs.update(private_mode=False, storage_path=str(resolve_data_dir() / 'webview'))
    if icon_path.is_file():
        start_kwargs['icon'] = str(icon_path)
    try:
        webview.start(**start_kwargs)
    except TypeError:
        start_kwargs.pop('icon', None)
        webview.start(**start_kwargs)
    finally:
        if _tray_icon is not None:
            _tray_icon.stop()
    return True


def _find_app_browser() -> Path | None:
    pf = os.environ.get('ProgramFiles', r'C:\Program Files')
    pf86 = os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
    local = os.environ.get('LOCALAPPDATA', '')
    candidates = [
        Path(pf86) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
        Path(pf) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
        Path(pf) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        Path(pf86) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        Path(local) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe' if local else None,
    ]
    for c in candidates:
        if c and c.is_file():
            return c
    for name in ('msedge', 'chrome', 'chromium'):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def main() -> int:
    if getattr(sys,'frozen',False) and len(sys.argv)==4 and sys.argv[1]=='--studio-worker':
        import json
        from studio import engine_worker
        file=Path(sys.argv[3]).resolve()
        if file.name!='request.json' or file.parent.parent != (resolve_data_dir()/'jobs').resolve():
            raise ValueError('Invalid setup request path')
        with (file.parent/'setup-worker.log').open('a',encoding='utf8') as stream:
            sys.stdout=sys.stderr=stream
            try:
                payload=json.loads(file.read_text(encoding='utf8'))
                {'engine_setup':engine_worker.setup,'model_download':engine_worker.download}[sys.argv[2]](payload)
            except Exception as exc:
                print(str(exc),flush=True)
                return 1
        return 0
    data_dir = resolve_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / 'studio_server.log'

    server_proc: subprocess.Popen | None = None
    inproc_server = None
    log_file = None

    try:
        if not _acquire_single_instance_mutex():
            _try_restore_existing_window()
            return 0
        if server_healthy():
            # If Atelier AI is already minimized in the system tray, restore it instantly!
            if _try_restore_existing_window():
                return 0
        else:
            # Prefer in-process uvicorn when running with studio packages bundled
            try:
                import uvicorn  # noqa: F401
                inproc_server, ready = _start_backend_inprocess(data_dir, log_path)
            except ImportError:
                if getattr(sys, "frozen", False):
                    raise
                server_proc, log_file, ready = _start_backend_subprocess(data_dir, log_path)
            if not ready:
                show_error(f"Atelier AI server failed to start.\nCheck log:\n{log_path}")
                return 1

        # 1. Preferred: True native Windows desktop window (WebView2, zero browser chrome)
        if _run_native_webview():
            return 0

        # 2. Fallback: isolated browser app window; DO NOT kill server if browser handed off immediately
        browser = _find_app_browser()
        if browser:
            profile_dir = data_dir / 'desktop_profile'
            profile_dir.mkdir(parents=True, exist_ok=True)
            t0 = time.monotonic()
            app_proc = subprocess.Popen([
                str(browser),
                f'--app={URL}',
                f'--user-data-dir={profile_dir}',
                '--window-size=1480,940',
                '--no-first-run',
                '--no-default-browser-check',
                '--disable-extensions',
                '--new-window',
            ])
            if server_proc is not None:
                while app_proc.poll() is None and server_proc.poll() is None:
                    time.sleep(0.5)
                # If Edge handed off to an existing process and exited in <4s, leave server alive!
                if time.monotonic() - t0 < 4.0:
                    server_proc = None
        else:
            import webbrowser
            webbrowser.open(URL)
            if server_proc is not None:
                server_proc.wait()
        return 0
    finally:
        if inproc_server is not None:
            inproc_server.should_exit = True
        if server_proc is not None and server_proc.poll() is None:
            stop_process_tree(server_proc)
        if log_file is not None:
            log_file.close()


if __name__ == '__main__':
    raise SystemExit(main())
