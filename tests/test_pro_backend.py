from fastapi.testclient import TestClient

from studio import db_backup, watchdog
from studio.api import app


def test_watchdog_oom_detection_and_fallback():
    assert watchdog.is_oom_error('torch.OutOfMemoryError: CUDA out of memory')
    assert not watchdog.is_oom_error('Connection refused')
    fb = watchdog.suggest_oom_fallback({'params': {'width': 1024, 'height': 1024, 'steps': 24}})
    assert fb['params']['width'] <= 768 and fb['params']['steps'] == 18
    assert fb['params']['oom_fallback'] is True


def test_backups_and_maintenance_api():
    c = TestClient(app)
    assert c.get('/studio_pro.js').status_code == 200
    bk = c.post('/api/backups')
    assert bk.status_code == 200 and bk.json()['ok']
    lst = c.get('/api/backups')
    assert lst.status_code == 200 and len(lst.json()['backups']) >= 1
    aud = c.get('/api/maintenance/audit')
    assert aud.status_code == 200 and 'missing_count' in aud.json() and 'duplicate_groups' in aud.json()
    wd = c.post('/api/watchdog/check', json={})
    assert wd.status_code == 200 and 'comfyui_online' in wd.json()
    # Clean up test backup file created above
    p = db_backup.BACKUP_DIR / bk.json()['name']
    if p.is_file():
        p.unlink()
