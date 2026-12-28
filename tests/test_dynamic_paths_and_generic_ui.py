"""Tests for dynamic paths/endpoints, auto-sorting, and generic model-agnostic presets/UI."""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from studio import api, core, local_models


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    core.init()
    return TestClient(api.app)


def test_default_presets_are_generic_and_model_agnostic(client):
    presets = client.get('/api/presets').json()
    names = [p['name'].lower() for p in presets]
    assert not any('bai chilian' in n for n in names)
    assert not any('minimax' in n for n in names)
    assert any('portrait' in n for n in names)
    assert any('video' in n for n in names)


def test_dynamic_paths_add_scan_and_delete(client, tmp_path):
    # Create a custom flat folder with a fake checkpoint & LoRA
    extra = tmp_path / 'my_extra_models'
    extra.mkdir()
    (extra / 'cool_lora_v1.safetensors').write_bytes(b'0' * 100)
    (extra / 'custom_base.safetensors').write_bytes(b'1' * 100)

    r = client.post('/api/paths', json={'path': str(extra), 'kind': 'auto'})
    assert r.status_code == 200, r.text
    entry = r.json()['entry']
    assert entry['kind'] == 'models'

    listed = client.get('/api/paths').json()['paths']
    assert len(listed) == 1 and listed[0]['exists'] is True

    # Auto-scan picks up files inside dynamically added folder
    scan = local_models.scan()
    lora_names = [m['name'] for m in scan['models'].get('loras', [])]
    assert 'cool_lora_v1.safetensors' in lora_names

    # Delete removes it cleanly
    d = client.delete(f"/api/paths/{entry['id']}")
    assert d.status_code == 200
    assert client.get('/api/paths').json()['paths'] == []


def test_dynamic_endpoints_add_and_delete(client):
    r = client.post('/api/endpoints', json={'url': 'http://192.168.1.50:11434', 'label': 'Home Server Ollama', 'kind': 'ollama'})
    assert r.status_code == 200, r.text
    eid = r.json()['entry']['id']

    eps = client.get('/api/endpoints').json()['endpoints']
    assert any(e['id'] == eid and e['label'] == 'Home Server Ollama' for e in eps)

    d = client.delete(f'/api/endpoints/{eid}')
    assert d.status_code == 200
    assert not any(e['id'] == eid for e in client.get('/api/endpoints').json()['endpoints'])
