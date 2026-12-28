"""Tests for v0.3 fixes: DB connection closing, Ollama, ComfyUI, VRAM guards, lifecycle & validation."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import api, comfyui, core, engine_manager as em, ollama


class ImprovementsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old_data = core.DATA
        core.DATA = self.root / 'data'
        core.init()
        self.client = TestClient(api.app)

    def tearDown(self):
        if core.runner.thread:
            core.runner.thread.join(timeout=10)
        core.DATA = self.old_data
        self.temp.cleanup()

    def _wait_job(self, jid: str):
        for _ in range(200):
            j = core.job(jid)
            if j['status'] in {'completed', 'failed', 'cancelled'}:
                return j
            time.sleep(0.05)
        self.fail('Job did not finish in time')

    def test_settings_validation_and_blank_delete(self):
        self.assertEqual(
            self.client.patch('/api/settings', json={'ollama_url': 'http://evil.example:11434'}).status_code,
            400,
        )
        self.assertEqual(
            self.client.patch('/api/settings', json={'comfyui_url': 'http://evil.example:8188'}).status_code,
            400,
        )
        self.assertEqual(
            self.client.patch('/api/settings', json={'vram_budget_gb': 0}).status_code,
            400,
        )
        r = self.client.patch('/api/settings', json={
            'ollama_url': 'http://localhost:11434/',
            'comfyui_url': 'http://127.0.0.1:8189/',
            'auto_unload_ollama': False,
            'auto_free_comfyui': True,
            'vram_budget_gb': 12,
        })
        self.assertEqual(r.status_code, 200, r.text)
        cfg = r.json()
        self.assertEqual(cfg['ollama_url'], 'http://localhost:11434')
        self.assertEqual(cfg['comfyui_url'], 'http://127.0.0.1:8189')
        self.assertFalse(cfg['auto_unload_ollama'])
        self.assertTrue(cfg['auto_free_comfyui'])
        self.assertEqual(cfg['vram_budget_gb'], 12.0)

        # Clearing a setting removes it
        r2 = self.client.patch('/api/settings', json={'ollama_url': ''})
        self.assertEqual(r2.status_code, 200)
        self.assertNotIn('ollama_url', r2.json())

    def test_ollama_uses_configured_url_and_maps_404(self):
        core.save_settings({'ollama_url': 'http://localhost:11435'})
        self.assertEqual(ollama.base_url(), 'http://localhost:11435')
        seen = []

        def fake_req(path, method='GET', payload=None, timeout=10, url=None):
            seen.append((path, method, payload))
            if path == '/api/tags':
                return {'models': [{'name': 'llama3:8b', 'size': 4 * 1024**3}]}
            if path == '/api/ps':
                return {'models': [{'name': 'llama3:8b', 'size': 4 * 1024**3, 'size_vram': 4 * 1024**3}]}
            if path == '/api/generate':
                return {}
            raise AssertionError(path)

        with patch.object(ollama, '_request', side_effect=fake_req):
            r = self.client.get('/api/ollama/models')
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body['online'])
            self.assertEqual(body['url'], 'http://localhost:11435')
            self.assertEqual(body['running'][0]['name'], 'llama3:8b')

            u = self.client.post('/api/ollama/unload', json={})
            self.assertEqual(u.status_code, 200)
            self.assertEqual(u.json()['unloaded'], ['llama3:8b'])

        err = urllib.error.HTTPError('http://localhost:11435/api/chat', 404, 'Not Found', {}, None)
        with patch.object(ollama, '_request', side_effect=err):
            r = self.client.post('/api/assistant', json={'prompt': 'hi', 'model': 'missing:model'})
            self.assertEqual(r.status_code, 404)
            self.assertIn('not installed', r.json()['detail'])

    def test_comfyui_validation_and_substitution(self):
        wf = comfyui.starter_t2i_workflow()
        info = comfyui.validate_workflow(wf)
        self.assertTrue(info['valid'])
        self.assertIn('prompt', info['placeholders'])
        self.assertIn('seed', info['placeholders'])
        self.assertIn('checkpoint', info['placeholders'])

        filled = comfyui.substitute_workflow(wf, {
            'prompt': 'neon street',
            'negative_prompt': 'blur',
            'seed': 42,
            'width': 768,
            'height': 1024,
            'steps': 20,
            'cfg': 6.5,
            'checkpoint': 'sdxl.safetensors',
        })
        self.assertEqual(filled['3']['inputs']['seed'], 42)
        self.assertIsInstance(filled['3']['inputs']['seed'], int)
        self.assertEqual(filled['5']['inputs']['width'], 768)
        self.assertEqual(filled['6']['inputs']['text'], 'neon street')
        self.assertEqual(comfyui.find_placeholders(filled), [])

        with self.assertRaises(ValueError):
            comfyui.validate_workflow({'bad': {'foo': 'bar'}})

    def test_comfyui_job_execution_registers_asset(self):
        def fake_json(path, method='GET', payload=None, timeout=10, url=None):
            if path == '/object_info':
                return {node['class_type']: {} for node in comfyui.starter_t2i_workflow().values()}
            if path == '/prompt':
                return {'prompt_id': 'pid-123'}
            if path == '/history/pid-123':
                return {
                    'pid-123': {
                        'status': {'status_str': 'success', 'completed': True},
                        'outputs': {'9': {'images': [{'filename': 'out_001.png', 'subfolder': '', 'type': 'output'}]}},
                    }
                }
            raise AssertionError(path)

        with patch.object(comfyui, '_request_json', side_effect=fake_json), \
             patch.object(comfyui, '_download_bytes', return_value=b'\x89PNG\r\n\x1a\nfake'), \
             patch.object(ollama, 'list_running', return_value=[]):
            r = self.client.post('/api/jobs', json={
                'engine': 'comfyui',
                'payload': {
                    'workflow': comfyui.starter_t2i_workflow(),
                    'params': {
                        'prompt': 'combat arena',
                        'checkpoint': 'test.safetensors',
                        'seed': 123,
                        'width': 512,
                        'height': 512,
                        'steps': 10,
                        'cfg': 5.0,
                    },
                },
            })
            self.assertEqual(r.status_code, 200, r.text)
            done = self._wait_job(r.json()['id'])
            self.assertEqual(done['status'], 'completed', done.get('error'))
            res = self.client.get(f'/api/jobs/{done["id"]}/results').json()
            self.assertEqual(len(res), 1)
            asset = core.find_asset(res[0])
            self.assertEqual(asset['source'], 'comfyui')
            self.assertEqual(asset['kind'], 'concept')
            self.assertTrue(Path(asset['stored_path']).is_file())

    def test_vram_preflight_auto_unloads_ollama(self):
        unloaded = []
        with patch.object(ollama, 'list_running', return_value=[{'name': 'qwen3:8b', 'size_vram_bytes': 6000000000}]), \
             patch.object(ollama, 'unload', side_effect=lambda: (unloaded.append(True) or {'unloaded': ['qwen3:8b'], 'errors': []})):
            core.runner._preflight_vram('kimodo', lambda msg: None)
        self.assertTrue(unloaded)

    def test_asset_delete_and_type_validation_and_m4a(self):
        p = self.root / 'clip.m4a'
        p.write_bytes(b'fake m4a data')
        a, dup = core.register(str(p), kind='music')
        self.assertFalse(dup)
        self.assertEqual(self.client.patch(f'/api/assets/{a["id"]}', json={'tags': 'not-a-list'}).status_code, 400)
        self.assertEqual(self.client.patch(f'/api/assets/{a["id"]}', json={'metadata': 'not-a-dict'}).status_code, 400)
        stored = Path(a['stored_path'])
        self.assertTrue(stored.is_file())
        self.assertEqual(self.client.delete(f'/api/assets/{a["id"]}').status_code, 200)
        self.assertFalse(stored.is_file())
        self.assertIsNone(core.find_asset(a['id']))

    def test_job_retry_and_delete(self):
        j = core.runner.enqueue('kimodo', {'prompt': 'step back'})
        done = self._wait_job(j['id'])
        self.assertEqual(done['status'], 'failed')
        r = self.client.post(f'/api/jobs/{j["id"]}/retry')
        self.assertEqual(r.status_code, 200)
        done2 = self._wait_job(r.json()['id'])
        self.assertEqual(done2['status'], 'failed')
        self.assertEqual(self.client.delete(f'/api/jobs/{j["id"]}').status_code, 200)
        self.assertIsNone(core.job(j['id']))

    def test_catalog_ace_exe_and_comfyui(self):
        exe = self.root / 'acemusic.exe'
        exe.touch()
        core.save_settings({'ace_exe': str(exe)})
        cat = {e['id']: e for e in core.catalog()}
        self.assertTrue(cat['ace']['configured'])
        self.assertTrue(cat['comfyui']['configured'])
        self.assertEqual(cat['comfyui']['status'], 'working-adapter')

    def test_model_snapshot_validates_manual_folder(self):
        empty = self.root / 'whisper_empty'
        empty.mkdir()
        core.save_settings({'whisper_model': str(empty)})
        with self.assertRaises(ValueError) as ctx:
            em.model_snapshot('whisper')
        self.assertIn('missing required file', str(ctx.exception))

    def test_demucs_unsets_offline_when_acknowledged(self):
        base = self.root / 'demucs'
        base.mkdir()
        py = base / 'python.exe'
        py.touch()
        wav = self.root / 'song.wav'
        with wave.open(str(wav), 'wb') as f:
            f.setparams((1, 2, 8000, 0, 'NONE', ''))
            f.writeframes(b'\0\0' * 800)
        a, _ = core.register(str(wav), kind='music')
        core.save_settings({'demucs_dir': str(base), 'demucs_python': str(py)})
        _, _, env = core.runner.command({
            'id': 'demucs-test',
            'engine': 'demucs',
            'payload': json.dumps({'asset_id': a['id'], 'acknowledge_dependencies': True}),
        })
        self.assertNotIn('HF_HUB_OFFLINE', env)

    def test_conda_scripts_cli_fallback(self):
        env_root = self.root / 'conda_env'
        scripts = env_root / 'Scripts'
        scripts.mkdir(parents=True)
        py = env_root / 'python.exe'
        py.touch()
        cli = scripts / ('kimodo_gen.exe' if os.name == 'nt' else 'kimodo_gen')
        cli.touch()
        self.assertEqual(core._find_cli(py, 'kimodo_gen'), cli)

    def test_inventory_handles_double_dash_repo(self):
        cache = self.root / 'hub'
        snap = cache / 'models--org--my--model' / 'snapshots' / ('c' * 40)
        snap.mkdir(parents=True)
        (snap / 'config.json').write_text('{}', encoding='utf8')
        core.save_settings({'hub_cache_dir': str(cache)})
        inv = em.inventory()
        self.assertEqual(inv['cached_snapshots'][0]['repo'], 'org/my--model')

    def test_favicon_and_music_edit_job(self):
        self.assertEqual(self.client.get('/favicon.ico').status_code, 200)
        if not shutil.which('ffmpeg'):
            self.skipTest('ffmpeg unavailable')
        wav = self.root / 'tone.wav'
        with wave.open(str(wav), 'wb') as f:
            f.setparams((1, 2, 8000, 0, 'NONE', ''))
            f.writeframes(b'\x01\x00' * 16000)
        a, _ = core.register(str(wav), kind='music')
        r = self.client.post('/api/jobs', json={'engine': 'music_edit', 'payload': {'asset_id': a['id'], 'start': 0.2, 'duration': 0.5}})
        self.assertEqual(r.status_code, 200)
        done = self._wait_job(r.json()['id'])
        self.assertEqual(done['status'], 'completed', done.get('error'))
        res = self.client.get(f'/api/jobs/{done["id"]}/results').json()
        self.assertEqual(len(res), 1)


if __name__ == '__main__':
    unittest.main()
