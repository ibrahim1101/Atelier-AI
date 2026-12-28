"""Lifecycle checks only. No Studio startup, engine requests or real process stops."""
import io
import runpy
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest

from studio import api
from studio.downloads import DesktopDownloads


@pytest.mark.parametrize('embedded', [True, False])
def test_shutdown_hooks(monkeypatch, embedded):
    done = threading.Event()
    monkeypatch.setattr(api, '_shutdown_hook', done.set)
    monkeypatch.setattr(api, '_shutdown_result', None)
    monkeypatch.setattr(api, '_show_window_hook', Mock() if embedded else None)
    stop = Mock(return_value={'ok': True})
    monkeypatch.setattr(api.comfyui, 'stop_server', stop)
    monkeypatch.setattr(api.ollama, 'stop_server', Mock(side_effect=RuntimeError('offline')))
    result = api.studio_shutdown()
    assert result['stopping_server'] and result['closing_window'] == embedded
    assert not result['ollama']['ok']
    assert api.studio_shutdown() == result
    stop.assert_called_once_with(force_all=True)
    assert done.wait(2)


@pytest.mark.parametrize('response', [b'{"closing_window":false}', None])
def test_attached_tray_closes_even_if_server_unavailable(monkeypatch, response):
    launcher = runpy.run_path(str(Path(__file__).parents[1] / 'tools' / 'desktop_app.pyw'))
    callback = launcher['_trigger_full_shutdown_from_tray']
    closed = threading.Event()
    monkeypatch.setitem(callback.__globals__, '_request_app_close', lambda server: closed.set())
    def fake_open(*args, **kwargs):
        if response is None:
            raise TimeoutError()
        return io.BytesIO(response)
    monkeypatch.setattr('urllib.request.urlopen', fake_open)
    callback()
    assert closed.wait(2)


def test_only_local_studio_can_use_native_shutdown():
    window, shutdown = Mock(), Mock()
    origin = 'http://127.0.0.1:8765'
    bridge = DesktopDownloads(lambda: window, origin, shutdown=shutdown)
    window.get_current_url.return_value = 'https://example.org/'
    assert not bridge.shutdown_studio()
    shutdown.assert_not_called()
    window.get_current_url.return_value = origin + '/'
    assert bridge.shutdown_studio()
    shutdown.assert_called_once()

