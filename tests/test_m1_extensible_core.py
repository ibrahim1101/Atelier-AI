from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio import api, capabilities, core, memory, plugins, projects, resource_manager


def _tmp(tmp_path: Path):
    old = core.DATA
    core.DATA = tmp_path
    core.init()
    return old


def test_plugin_manifest_validation_isolation_and_rollback(tmp_path: Path):
    old = _tmp(tmp_path)
    try:
        # Bad API version rejected
        bad = plugins.validate_manifest({
            'id': 'bad_plug', 'name': 'Bad', 'version': '1.0.0', 'api_version': '2.0',
            'capabilities': ['text_reasoning'], 'runtime': 'python',
        })
        assert bad['valid'] is False

        # Broken plugin folder MUST NOT crash discovery
        pdir = tmp_path / 'plugins'
        (pdir / 'broken_json').mkdir(parents=True)
        (pdir / 'broken_json' / 'manifest.json').write_text('{not valid json', encoding='utf8')
        (pdir / 'good_one').mkdir(parents=True)
        (pdir / 'good_one' / 'manifest.json').write_text(json.dumps({
            'id': 'good_one', 'name': 'Good Plugin', 'version': '1.0.0', 'api_version': '1.0',
            'capabilities': ['document_extraction'], 'runtime': 'python', 'permissions': ['shell'],
        }), encoding='utf8')

        found = {p['id']: p for p in plugins.discover_and_sync(pdir)}
        assert found['broken_json']['status'] == 'error'
        assert found['good_one']['status'] == 'discovered'

        # High-risk permission blocked without explicit approval
        with pytest.raises(PermissionError):
            plugins.set_enabled('good_one', True)
        enabled = plugins.set_enabled('good_one', True, approved_permissions=['shell'])
        assert enabled['enabled'] is True
        assert plugins.check_permission('good_one', 'shell') is True
        assert plugins.check_permission('good_one', 'network') is False

        # Update to v2.0.0 then rollback cleanly to v1.0.0
        plugins.register_manifest({
            'id': 'good_one', 'name': 'Good Plugin v2', 'version': '2.0.0', 'api_version': '1.0',
            'capabilities': ['document_extraction'], 'runtime': 'python', 'permissions': ['none'],
        })
        assert plugins.get_plugin('good_one')['version'] == '2.0.0'
        rolled = plugins.rollback_plugin('good_one')
        assert rolled['version'] == '1.0.0'
        assert rolled['has_rollback'] is True
    finally:
        core.DATA = old


def test_example_plugin_and_capability_router(tmp_path: Path):
    old = _tmp(tmp_path)
    try:
        plugins.discover_and_sync()
        echo = plugins.get_plugin('example_echo')
        assert echo is not None
        hc = plugins.health_check('example_echo')
        assert hc['ok'] is True
        plugins.set_enabled('example_echo', True)

        caps = capabilities.list_capabilities(check_live=False)
        assert any(p['provider_id'] == 'plugin:example_echo' for p in caps['text_reasoning'])

        # Schema validation rejects invented parameters
        with pytest.raises(ValueError):
            capabilities.validate_params('image_generation', {'bogus_flag': 123}, {'steps': {'type': 'int', 'min': 1, 'max': 50}})
        ok_p = capabilities.validate_params('image_generation', {'steps': 20}, {'steps': {'type': 'int', 'min': 1, 'max': 50}})
        assert ok_p['steps'] == 20

        # Recording outcomes persists measured telemetry
        capabilities.record_outcome('sdxl', 'image_generation', ok=True, elapsed_s=8.5, peak_vram_mb=12300, peak_ram_gb=19.2)
        picked = capabilities.route('image_generation', profile='production', preferred_provider='sdxl', free_vram_gb=12.0, free_ram_gb=14.0)
        assert picked is not None and picked['provider_id'] == 'sdxl'
    finally:
        core.DATA = old


def test_projects_memory_and_resource_fit(tmp_path: Path):
    old = _tmp(tmp_path)
    try:
        projs = projects.list_projects()
        ids = {p['id'] for p in projs}
        assert 'general' in ids and 'slumdawg' in ids

        yt = projects.create_project('YouTube Tech Channel', kind='content', description='Explainer videos', settings={'profile': 'draft'})
        assert yt['kind'] == 'content'
        assert projects.update_project(yt['id'], {'description': 'Updated desc'})['description'] == 'Updated desc'
        assert projects.link_asset(yt['id'], 'asset_123', role='thumbnail')['assets'][0]['asset_id'] == 'asset_123'
        assert projects.delete_project(yt['id']) is True
        with pytest.raises(ValueError):
            projects.delete_project('general')

        # Scoped memory FTS5 + secret refusal + replaceable provider registry
        m1 = memory.add('Prefer dramatic neon rain lighting for night alleys.', scope='style', scope_id='slumdawg', tags=['lighting', 'rain'], importance=0.9)
        assert 'mem_' in m1['id']
        hits = memory.search('neon rain lighting', scope='style', scope_id='slumdawg')
        assert hits and hits[0]['id'] == m1['id']

        with pytest.raises(ValueError):
            memory.add('my token is hf_AbCdEfGhIjKlMnOpQrSt', scope='personal')

        exp = memory.export_all(scope='style')
        assert len(exp['items']) == 1
        assert 'sqlite-fts5' in memory.list_providers()
        assert memory.delete(m1['id']) is True

        # Resource RAM fit guard
        fit = resource_manager.check_fit(vram_gb=4.0, ram_gb=999.0)
        assert fit['ram_ok'] is False and fit['fits'] is False
    finally:
        core.DATA = old


def test_m1_api_endpoints(tmp_path: Path):
    old = _tmp(tmp_path)
    try:
        client = TestClient(api.app)
        assert client.get('/api/plugins').status_code == 200
        assert client.post('/api/plugins/sync').status_code == 200
        assert client.get('/api/capabilities').status_code == 200
        assert client.post('/api/capabilities/route', json={'capability': 'image_generation', 'profile': 'draft'}).status_code == 200
        assert client.get('/api/projects').status_code == 200
        assert client.get('/api/memory/providers').json()['active'] == 'sqlite-fts5'
        assert client.get('/api/resource/fit?vram_gb=4&ram_gb=2').status_code == 200
    finally:
        core.DATA = old
