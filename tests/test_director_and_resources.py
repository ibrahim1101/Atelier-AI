from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import adapters, api, core, director, resource_manager


def _tmp_env(tmp_path: Path):
    old = core.DATA
    core.DATA = tmp_path
    core.init()
    return old


def test_adapters_profiles_and_fallbacks():
    assert adapters.normalize_profile('fast') == 'draft'
    assert adapters.normalize_profile('standard') == 'production'
    assert adapters.normalize_profile('quality') == 'max'
    assert adapters.get_profile('draft')['image_w'] < adapters.get_profile('production')['image_w'] < adapters.get_profile('max')['image_w']

    audit = adapters.audit_engines(check_live=False)
    ids = {a['id'] for a in audit}
    assert {'ollama', 'krea2', 'sdxl', 'z_image', 'minimax_h3', 'wan_i2v', 'wan_ti2v', 'ltx', 'kimodo', 'ace_music', 'chatterbox', 'kokoro', 'whisper', 'ffmpeg'}.issubset(ids)

    # Mock ready Wan fallback to verify deterministic OOM fallback chain
    fake_scan = {
        'models': {
            'diffusion_models': [
                {'name': 'minimax_h3.safetensors', 'family': 'minimax_h3_fl2va', 'ready': True},
                {'name': 'wan_i2v.safetensors', 'family': 'wan_i2v', 'ready': True},
                {'name': 'wan_ti2v.safetensors', 'family': 'wan_ti2v', 'ready': True},
            ],
            'checkpoints': [{'name': 'jugg.safetensors'}],
            'audio.cpp': [],
        }
    }
    fb = adapters.resolve_fallback('minimax_h3', scan=fake_scan)
    assert fb is not None and fb['id'] == 'wan_i2v'
    fb2 = adapters.resolve_fallback('wan_i2v', scan=fake_scan)
    assert fb2 is not None and fb2['id'] == 'wan_ti2v'


def test_resource_manager_leases_and_oom_detection():
    resource_manager.acquire_lease('test_engine_x', 'comfyui')
    resource_manager.acquire_lease('test_engine_x', 'comfyui')
    assert resource_manager.is_model_busy('test_engine_x') is True
    resource_manager.release_lease('test_engine_x')
    assert resource_manager.is_model_busy('test_engine_x') is True
    resource_manager.release_lease('test_engine_x')
    assert resource_manager.is_model_busy('test_engine_x') is False

    assert resource_manager.is_oom_error('RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB') is True
    assert resource_manager.is_oom_error('torch.cuda.OutOfMemoryError') is True
    assert resource_manager.is_oom_error('File not found') is False

    # Lease guard must block unloading Ollama while busy
    resource_manager.acquire_lease('ollama', 'ollama')
    logs: list[str] = []
    try:
        with patch('studio.ollama.unload') as mock_unload, \
             patch('studio.core.query_gpu', return_value=[]):
            resource_manager.prepare_for_engine('comfyui', logs.append)
            mock_unload.assert_not_called()
        assert any('active lease' in l.lower() for l in logs)
    finally:
        resource_manager.release_lease('ollama')


def test_queue_pause_resume_and_restart_recovery(tmp_path: Path):
    old = _tmp_env(tmp_path)
    try:
        with patch.object(core.runner, 'kick', return_value=None):
            j = core.runner.enqueue('comfyui', {'workflow': None})
        assert j['status'] == 'queued'
        paused = core.runner.pause(j['id'])
        assert paused['status'] == 'paused'
        with patch.object(core.runner, 'kick', return_value=None):
            resumed = core.runner.resume(j['id'])
        assert resumed['status'] == 'queued'

        # Simulate crash during execution -> core.init() recovers to 'interrupted'
        core.runner.update(j['id'], status='running')
        core.init()
        recovered = core.job(j['id'])
        assert recovered['status'] == 'interrupted'

        # Global queue pause/resume
        assert core.runner.pause_queue() is True
        assert core.runner.is_paused() is True
        assert core.runner.resume_queue() is True
        assert core.runner.is_paused() is False
    finally:
        core.DATA = old


def test_director_intent_and_followup_parser():
    assert director.is_director_request('Create a 60-second cinematic trailer for Slumdawg.') is True
    assert director.is_director_request('Generate a fight sequence between these two characters.') is True
    assert director.is_director_request('Turn this storyboard into a complete animated video.') is True
    assert director.is_director_request('create an image of a red apple') is False

    assert director.detect_followup_command('Regenerate shot three with better lighting.')['action'] == 'regenerate_shot'
    assert director.detect_followup_command('Regenerate shot three with better lighting.')['shot_index'] == 3
    assert director.detect_followup_command('Keep the character identical but change the costume to dark leather.')['action'] == 'change_costume'
    assert director.detect_followup_command('Make the camera movement slower.')['action'] == 'update_camera'
    assert director.detect_followup_command('Replace the background music with tense orchestral drums.')['action'] == 'replace_music'
    assert director.detect_followup_command('Extend this scene by 5 seconds.')['add_sec'] == 5.0


def test_director_api_and_real_ffmpeg_assembly(tmp_path: Path):
    old = _tmp_env(tmp_path)
    ff = shutil.which('ffmpeg')
    try:
        client = TestClient(api.app)
        # Resource & adapters endpoints
        rs = client.get('/api/resource/status')
        assert rs.status_code == 200
        assert 'ram_total_gb' in rs.json() and 'disk' in rs.json()

        ad = client.get('/api/adapters?live=false')
        assert ad.status_code == 200
        assert len(ad.json()['profiles']) == 3

        # Chat creates structured production using deterministic planner (mock Ollama offline)
        chat = core.create_chat('Slumdawg Trailer')
        with patch('studio.ollama.list_models', return_value={'online': False, 'models': []}):
            r = client.post(
                f"/api/chats/{chat['id']}/send",
                json={'prompt': 'Create a 15-second cinematic trailer for Slumdawg in a rainy neon street', 'mode': 'auto', 'quality': 'fast'},
            )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body['intent'] == 'director'
        prod = body['production']
        assert prod['project_mode'] == 'slumdawg'
        assert prod['profile'] == 'draft'
        assert len(prod['shots']) >= 3
        assert all(s['ue_asset_class'] == 'reference_video' for s in prod['shots'])

        # Natural-language follow-up edits directly in chat
        r2 = client.post(
            f"/api/chats/{chat['id']}/send",
            json={'prompt': 'Regenerate shot two with dramatic neon backlighting'},
        )
        assert r2.status_code == 200
        assert r2.json()['intent'] == 'director_edit'
        s2 = r2.json()['production']['shots'][1]
        assert 'dramatic neon backlighting' in s2['lighting']

        # Real FFmpeg end-to-end assembly (no mocked assembly!)
        if ff:
            no_win = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            p_shots = prod['shots']
            for idx, s in enumerate(p_shots):
                color = ['0x142030', '0x301820', '0x183024'][idx % 3]
                img = tmp_path / f'kf_{idx}.png'
                subprocess.run(
                    [ff, '-y', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', f'color=c={color}:s=320x180:d=1', '-frames:v', '1', str(img)],
                    check=True, creationflags=no_win,
                )
                asset, _ = core.register(str(img), name=img.name, kind='image')
                with core.connect() as c:
                    c.execute('UPDATE production_shots SET keyframe_asset_id=?, dialogue=?, duration_sec=2.0, status=? WHERE id=?',
                              (asset['id'], f'Line {idx + 1}' if idx == 0 else '', 'completed', s['id']))
            wav = tmp_path / 'score.wav'
            subprocess.run(
                [ff, '-y', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=220:duration=6', str(wav)],
                check=True, creationflags=no_win,
            )
            mus_a, _ = core.register(str(wav), name='score.wav', kind='audio')
            with core.connect() as c:
                c.execute('UPDATE productions SET music_asset_id=? WHERE id=?', (mus_a['id'], prod['id']))

            assembled = client.post(f"/api/productions/{prod['id']}/assemble")
            assert assembled.status_code == 200, assembled.text
            ap = assembled.json()
            assert ap['status'] == 'completed'
            assert ap['final_asset_id']
            assert ap['subtitle_asset_id']
            final_a = core.find_asset(ap['final_asset_id'])
            assert final_a and Path(final_a['stored_path']).stat().st_size > 1000

        dl = client.delete(f"/api/productions/{prod['id']}")
        assert dl.status_code == 200
    finally:
        core.DATA = old
