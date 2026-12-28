from fastapi.testclient import TestClient

from studio import app_bridge
from studio.api import app


def test_secret_scrubbing():
    raw = 'key=sk-1234567890abcdefghijklmnop token: hf_abcdefghijklmnopqrstuvwxyz123456 remote_pin="9999"'
    cleaned = app_bridge._scrub(raw)
    assert 'sk-123456' not in cleaned
    assert 'hf_abc' not in cleaned
    assert '9999' not in cleaned


def test_discover_and_handoff_no_launch():
    c = TestClient(app)
    r = c.get('/api/apps')
    assert r.status_code == 200
    ids = {a['id'] for a in r.json()['apps']}
    assert {'antigravity', 'vscode', 'blender', 'explorer'}.issubset(ids)

    h = c.post('/api/apps/handoff', json={
        'app_id': 'antigravity',
        'title': 'Debug Sample',
        'summary': 'Fix error sk-1234567890abcdefghijklmnop',
        'files': {'index.html': '<h1>Test</h1>'},
        'open_now': False,
    })
    assert h.status_code == 200
    data = h.json()
    assert data['ok'] and 'TASK.md' in data['files'] and 'index.html' in data['files']
    import shutil
    shutil.rmtree(data['folder'], ignore_errors=True)
