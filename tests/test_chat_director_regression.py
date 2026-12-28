from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from studio import api, core, director, router


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    core.init()
    return core.create_chat('Regression')['id']


def test_director_unfiltered(chat):
    prod = director.create_production('15 second video of kittens', chat_id=chat, use_ollama=False)
    result = TestClient(api.app).get('/api/productions')
    assert result.status_code == 200
    assert result.json()[0]['shots'] == prod['shots']


@pytest.mark.parametrize('mode', ['auto', 'video'])
def test_video_followup(chat, mode):
    with patch.object(core.runner, 'enqueue', return_value={'id': 'queued'}) as queue, \
         patch('studio.comfyui.status', return_value={'online': True}), \
         patch('studio.local_models.scan', return_value={'models': {'diffusion_models': [
             {'family': 'minimax_h3_fl2va', 'name': 'h3', 'ready': True}]}}):
        router.handle_chat_turn(chat, 'yes generate the video now', mode=mode)
        queue.assert_not_called()
        core.add_message(chat, 'user', 'two cats playing in a garden for 2 seconds', {})
        core.add_message(chat, 'assistant', 'Do you want to generate it?', {})
        result = TestClient(api.app).post(f'/api/chats/{chat}/send', json={
            'prompt': 'yes generate the video now', 'mode': mode, 'seed': 16})
        assert result.json()['intent'] == 'video'
        graph = queue.call_args.args[1]['workflow']
        assert 'two cats' in graph['7']['inputs']['prompt']
        assert graph['7']['inputs']['length'] == 56
        assert graph['8']['inputs']['noise_seed'] == 16


def test_downloads(chat, tmp_path):
    from studio.downloads import DesktopDownloads
    from unittest.mock import Mock

    src = tmp_path / 'cats.mp4'
    src.write_bytes(b'video')
    asset, _ = core.register(str(src))
    window = Mock()
    url = 'http://127.0.0.1:8765'
    window.get_current_url.return_value = url
    bridge = DesktopDownloads(lambda: window, url)
    core.save_settings({'download_dir': str(tmp_path)})
    saved = bridge.save_asset(asset['id'], False)
    assert saved == str(tmp_path / 'cats (1).mp4')
    assert (tmp_path / 'cats (1).mp4').read_bytes() == b'video'
    window.create_file_dialog.return_value = None
    assert bridge.save_asset(asset['id']) is None
    chosen = tmp_path / 'other.mp4'
    window.create_file_dialog.return_value = (str(chosen),)
    assert bridge.save_asset(asset['id']) == str(chosen)
    assert chosen.read_bytes() == src.read_bytes()
    window.get_current_url.return_value = 'https://example.org'
    with pytest.raises(ValueError):
        bridge.save_asset(asset['id'], False)


def test_direct_video_no_plan(chat, tmp_path):
    import subprocess
    from studio import comfyui

    with patch.object(core.runner, 'enqueue', return_value={'id': 'test'}) as q, \
         patch('studio.comfyui.status', return_value={'online': True}), \
         patch('studio.local_models.scan', return_value={'models': {'diffusion_models': [
             {'family': 'minimax_h3_fl2va', 'name': 'h3', 'ready': True}]}}):
        response = TestClient(api.app).post(f'/api/chats/{chat}/send', json={
            'prompt': 'Create a 12 second cinematic video of waves', 'mode': 'video', 'auto_director': False})
        assert response.json()['intent'] == 'video'
        assert director.list_productions() == []
        payload = q.call_args.args[1]
    raw = tmp_path / 'test.mp4'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=128x72:rate=24',
                    '-f','lavfi','-i','sine=frequency=440','-t','6.5',str(raw)],check=True)
    with patch.object(comfyui, 'execute_job', return_value=[raw]) as run, \
         patch.object(comfyui, '_upload_image', return_value='tail.png') as upload:
        result = comfyui._continuous_video(payload, tmp_path, lambda:False, lambda msg:None)[0]
        assert run.call_count == 2 and upload.call_count == 1
        assert run.call_args.args[0]['workflow']['7']['inputs']['first_frame'] == ['continuation', 0]
        assert run.call_args.args[0]['params']['image'] == 'tail.png'
        assert upload.call_args.args[0].name.endswith('.png')
    duration = subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration',
        '-of','default=nw=1:nk=1',str(result)])
    assert abs(float(duration)-12) < .1


def test_anime_reference(chat, tmp_path):
    src = tmp_path / 'portrait.png'
    src.write_bytes(b'picture')
    asset, _ = core.register(str(src))
    with patch.object(core.runner, 'enqueue',return_value={'id':'test'}) as q, \
         patch('studio.comfyui.status', return_value={'online': True}), \
         patch('studio.local_models.scan', return_value={'models': {'diffusion_models': [
             {'family':'qwen_image_edit','ready':True,'name':'qwen_image_edit.safetensors'}]}}):
        router.handle_chat_turn(chat, 'can you convert this to an anime girl?', asset_id=asset['id'])
        payload = q.call_args.args[1]
        assert payload['asset_id'] == asset['id']
        assert payload['workflow']['4']['class_type'] == 'TextEncodeQwenImageEdit'
        assert payload['workflow']['6']['class_type'] == 'VAEEncode'
