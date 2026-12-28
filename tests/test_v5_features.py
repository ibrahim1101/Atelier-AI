"""Tests for v0.5: Wan I2V, FLUX, upscale, TRELLIS, Blender FBX, WS progress, Auto-Fix, Batch, Remote PIN, Mobile PWA."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import api, character_bridge, comfyui, core, ollama, ws_progress


class V5FeatureTests(unittest.TestCase):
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

    def test_wan_i2v_flux_and_upscale_workflows(self):
        i2v = character_bridge.build_wan_i2v_workflow(prompt='wind blowing', use_lightx2v_4step=True)
        self.assertTrue(comfyui.validate_workflow(i2v)['valid'])
        self.assertIn('image', comfyui.find_placeholders(i2v))
        self.assertEqual(i2v['9']['inputs']['steps'], 4)
        self.assertEqual(i2v['10']['inputs']['steps'], 4)

        flx = character_bridge.build_flux_workflow(prompt='studio car shot')
        self.assertTrue(comfyui.validate_workflow(flx)['valid'])
        self.assertEqual(flx['2']['inputs']['type'], 'flux')

        up = character_bridge.build_upscale_workflow('RealESRGAN_x4plus.pth')
        self.assertTrue(comfyui.validate_workflow(up)['valid'])
        self.assertIn('image', comfyui.find_placeholders(up))

    def test_ws_progress_store_and_endpoint(self):
        ws_progress.set_progress('pid-9', 12, 30, '13', 'running')
        p = ws_progress.get_progress('pid-9')
        self.assertEqual(p['value'], 12)
        self.assertEqual(p['max'], 30)
        self.assertEqual(p['pct'], 40.0)
        ws_progress.clear_progress('pid-9')
        self.assertIsNone(ws_progress.get_progress('pid-9'))

        j = core.runner.enqueue('kimodo', {'prompt': 'walk'})
        r = self.client.get(f'/api/jobs/{j["id"]}/progress')
        self.assertEqual(r.status_code, 200)
        self.assertIn('status', r.json())

    def test_batch_and_seed_lock_in_chat(self):
        mdir = self.root / 'Models'
        (mdir / 'checkpoints').mkdir(parents=True)
        (mdir / 'checkpoints' / 'RealVisXL_V5.0_fp16.safetensors').write_bytes(b'ok')
        core.save_settings({'model_dir': str(mdir)})
        chat = self.client.post('/api/chats', json={'title': 'Batch'}).json()
        with patch.object(comfyui, 'status', return_value={'online': True}), \
             patch.object(core.runner, 'kick', return_value=None):
            r = self.client.post(f'/api/chats/{chat["id"]}/send', json={
                'prompt': 'a black car driving in heavy rain',
                'seed': 777,
                'batch': 4,
            })
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertEqual(len(body['jobs']), 4)
            self.assertEqual(body['assistant_message']['meta']['seed'], 777)
            self.assertEqual(len(body['assistant_message']['meta']['job_ids']), 4)

    def test_3d_and_blender_honest_checks(self):
        img = self.root / 'bldg.png'
        img.write_bytes(b'png')
        a, _ = core.register(str(img), kind='concept')
        self.assertEqual(self.client.post(f'/api/assets/{a["id"]}/to-3d').status_code, 400)
        with patch.object(core, 'find_blender', return_value=None):
            self.assertEqual(self.client.post(f'/api/assets/{a["id"]}/export-fbx').status_code, 400)

    def test_mobile_pwa_and_wol_validation(self):
        self.assertEqual(self.client.get('/mobile').status_code, 200)
        self.assertEqual(self.client.get('/mobile/manifest.json').status_code, 200)
        self.assertEqual(self.client.get('/mobile/sw.js').status_code, 200)
        self.assertEqual(self.client.post('/api/wol/send', json={'mac': 'bad'}).status_code, 400)

    def test_remote_health_open_while_api_protected(self):
        api._clear_auth_failures('192.168.1.42')
        core.save_settings({'remote_mode': True, 'remote_pin': '123456'})
        img = self.root / 'preview.png'
        img.write_bytes(b'\x89PNG\r\n\x1a\n')
        asset, _ = core.register(str(img), kind='concept')
        remote_client = TestClient(api.app, client=('192.168.1.42', 50000))
        rh = remote_client.get('/api/health', headers={'host': '192.168.1.6:8765'})
        self.assertEqual(rh.status_code, 200)
        body = rh.json()
        self.assertTrue(body['remote_mode'])
        self.assertTrue(body['pin_required'])
        self.assertNotIn('data', body)
        self.assertEqual(remote_client.get('/api/jobs', headers={'host': '192.168.1.6:8765'}).status_code, 401)
        # Query-string PIN must NOT be accepted
        self.assertEqual(remote_client.get('/api/jobs?pin=123456', headers={'host': '192.168.1.6:8765'}).status_code, 401)
        self.assertEqual(remote_client.get(f'/api/assets/{asset["id"]}/file', headers={'host': '192.168.1.6:8765'}).status_code, 401)
        authed = remote_client.get('/api/jobs', headers={'host': '192.168.1.6:8765', 'X-Studio-Pin': '123456'})
        self.assertEqual(authed.status_code, 200)
        self.assertIn('studio_session', authed.cookies)
        self.assertNotEqual(authed.cookies['studio_session'], '123456')
        # Subsequent <img>/<video> requests work automatically via the HttpOnly HMAC cookie
        self.assertEqual(remote_client.get(f'/api/assets/{asset["id"]}/file', headers={'host': '192.168.1.6:8765'}).status_code, 200)
        # PIN is redacted from GET /api/settings
        st = remote_client.get('/api/settings', headers={'host': '192.168.1.6:8765'}).json()
        self.assertEqual(st['remote_pin'], '')
        self.assertTrue(st['remote_pin_set'])
        # Sensitive host modifications & arbitrary file imports are blocked remotely
        self.assertEqual(remote_client.patch('/api/settings', headers={'host': '192.168.1.6:8765'}, json={'comfyui_python': 'C:/evil.exe'}).status_code, 403)
        self.assertEqual(remote_client.post('/api/assets', headers={'host': '192.168.1.6:8765'}, json={'path': str(img)}).status_code, 403)
        self.assertEqual(remote_client.post('/api/comfyui/open', headers={'host': '192.168.1.6:8765'}).status_code, 403)
        # Cross-origin requests blocked even in Remote Mode
        self.assertEqual(remote_client.get('/api/jobs', headers={'host': '192.168.1.6:8765', 'Origin': 'https://evil.example'}).status_code, 403)
        # Brute-force rate limiting deduplicates instant bursts and triggers 429 after 8 distinct failures
        brute_client = TestClient(api.app, client=('192.168.1.99', 50001))
        api._clear_auth_failures('192.168.1.99')
        for i in range(8):
            api._AUTH_FAILURES['192.168.1.99'] = [api.time.monotonic() - (10 + k * 2) for k in range(i)]
            self.assertEqual(brute_client.get('/api/jobs', headers={'host': '192.168.1.6:8765', 'X-Studio-Pin': 'wrong'}).status_code, 401)
        self.assertEqual(brute_client.get('/api/jobs', headers={'host': '192.168.1.6:8765', 'X-Studio-Pin': 'wrong'}).status_code, 429)
        api._clear_auth_failures('192.168.1.99')
        mob = remote_client.get('/mobile', headers={'host': '192.168.1.6:8765'})
        self.assertEqual(mob.status_code, 200)
        self.assertIn('Tools &amp; Models', mob.text)
        self.assertIn('Characters', mob.text)

    def test_autofix_uses_ollama_vision_and_queues_regen(self):
        mdir = self.root / 'Models'
        (mdir / 'checkpoints').mkdir(parents=True)
        (mdir / 'checkpoints' / 'RealVisXL_V5.0_fp16.safetensors').write_bytes(b'ok')
        core.save_settings({'model_dir': str(mdir)})
        img = self.root / 'draft.png'
        img.write_bytes(b'pngdata')
        a, _ = core.register(str(img), kind='concept')
        chat = self.client.post('/api/chats', json={'title': 'Fix'}).json()
        with patch.object(ollama, 'list_models', return_value={'online': True, 'models': [{'name': 'qwen3-vl:8b'}]}), \
             patch.object(ollama, '_request', return_value={'message': {'content': 'Hands slightly soft. IMPROVED: crisp black car driving in heavy rain, cinematic night'}}), \
             patch.object(comfyui, 'status', return_value={'online': True}), \
             patch.object(core.runner, 'kick', return_value=None):
            r = self.client.post(f'/api/chats/{chat["id"]}/auto-fix', json={'asset_id': a['id'], 'user_prompt': 'car in rain'})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn('crisp black car', r.json()['improved_prompt'])


if __name__ == '__main__':
    unittest.main()
