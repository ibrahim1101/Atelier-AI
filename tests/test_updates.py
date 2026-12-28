"""Tests for the non-destructive Atelier AI Updates Center."""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from studio import api, core, updates


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    core.init()
    return TestClient(api.app)


def test_updates_interval_persistence_and_validation(client):
    assert client.get('/api/updates').json()['interval'] == 'daily'
    r = client.post('/api/updates/interval', json={'interval': 'weekly'})
    assert r.status_code == 200 and r.json()['interval'] == 'weekly'
    assert client.get('/api/updates').json()['interval'] == 'weekly'

    bad = client.post('/api/updates/interval', json={'interval': 'hourly'})
    assert bad.status_code == 400


def test_maybe_check_due_respects_off_and_interval(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    core.init()
    updates.set_interval('off')
    assert updates.maybe_check_due() is None

    monkeypatch.setattr(updates, 'run_check', lambda include_models=True: {'checked_at': 1, 'updates_count': 0, 'items': []})
    updates.set_interval('daily')
    res = updates.maybe_check_due()
    assert res is not None and res['checked_at'] == 1
