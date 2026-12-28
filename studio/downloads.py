"""Desktop-only exports. JavaScript can request a catalog ID, never a target filename."""
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from . import core


class DesktopDownloads:
    def __init__(self, window, url, shutdown=None, notify=None):
        self._notify = notify
        self._shutdown = shutdown
        self._window = window
        self._origin = urlsplit(url)[:2]

    def notify(self,text):
        if not self._notify or urlsplit(self._window().get_current_url())[:2] != self._origin:
            return False
        return self._notify(str(text)[:110])

    def shutdown_studio(self):
        if not self._shutdown or urlsplit(self._window().get_current_url())[:2] != self._origin:
            return False
        self._shutdown()
        return True

    def _dialog(self, folder, filename=None):
        import webview
        window = self._window()
        if urlsplit(window.get_current_url())[:2] != self._origin:
            raise ValueError('Open Studio to download an asset.')
        chosen = window.create_file_dialog(
            webview.FileDialog.SAVE if filename else webview.FileDialog.FOLDER,
            directory=str(folder), save_filename=filename or '')
        return chosen[0] if chosen and isinstance(chosen, (list, tuple)) else chosen

    def choose_folder(self):
        return self._dialog(core.settings().get('download_dir') or Path.home() / 'Downloads')

    def reveal_asset(self, aid):
        if urlsplit(self._window().get_current_url())[:2] != self._origin:
            raise ValueError('Open Studio to show the file.')
        asset = core.find_asset(aid)
        if not asset or not Path(asset['stored_path']).is_file():
            raise FileNotFoundError('The gallery file is missing or has moved.')
        subprocess.Popen(['explorer.exe', '/select,', str(Path(asset['stored_path']).absolute())])
        return True

    def save_asset(self, aid, ask=True):
        if urlsplit(self._window().get_current_url())[:2] != self._origin:
            raise ValueError('Open Studio to download an asset.')
        asset = core.find_asset(aid)
        if not asset or not Path(asset['stored_path']).is_file():
            raise FileNotFoundError('The source file is missing from the gallery.')
        src = Path(asset['stored_path'])
        stem = re.sub(r'[^\w .()-]', '_', Path(asset['name']).stem).strip(' .')[:140] or 'Studio'
        name = stem + src.suffix
        configured = core.settings().get('download_dir')
        folder = Path(configured) if configured else Path.home() / 'Downloads'
        if ask or not configured:
            chosen = self._dialog(folder if folder.is_dir() else Path.home(), name)
            if not chosen:
                return None
            dest = Path(chosen)
            if not dest.suffix:
                dest = dest.with_suffix(src.suffix)
            if dest.suffix.lower() != src.suffix.lower():
                raise ValueError('Keep the original file extension ' + src.suffix)
            if dest.exists():
                raise FileExistsError('Choose a different name to keep the existing file.')
        else:
            dest = folder / name
            index = 1
            while dest.exists():
                dest = folder / f'{stem} ({index}){src.suffix}'
                index += 1
        with src.open('rb') as source, dest.open('xb') as target:
            shutil.copyfileobj(source, target, 1024 * 1024)
        return str(dest)
