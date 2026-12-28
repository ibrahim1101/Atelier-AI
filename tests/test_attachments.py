from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from studio import api, core


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    core.init()
    return TestClient(api.app)


def upload(client, name, data):
    res = client.post('/api/upload?chat=true', files={'file': (name, data)})
    assert res.status_code == 200
    return res.json()['asset']['id']


def test_chat_documents(client):
    ids = [upload(client, 'notes.txt', b'first fact'), upload(client, 'list.csv', b'second fact')]
    cid = core.create_chat('Docs')['id']
    with patch('studio.ollama.list_models', return_value={'online':True,'models':[]}), \
         patch('studio.ollama.chat', return_value={'response':'both'}) as ask:
        response = client.post(f'/api/chats/{cid}/send', json={'prompt':'compare these', 'attachment_ids':ids})
        assert response.json()['assistant_message']['content'] == 'both'
        assert all(text in ask.call_args.args[0] for text in ['first fact','second fact','compare these'])
    saved = client.get(f'/api/chats/{cid}/messages').json()[0]
    assert [a['id'] for a in saved['meta']['attachments']] == ids
    assert saved['content'] == 'compare these'


def test_unknown_attachment(client):
    content = b'opaque bytes'
    aid = upload(client, 'demo.thing', content)
    cid = core.create_chat('Files')['id']
    reply = client.post(f'/api/chats/{cid}/send', json={'prompt':'describe', 'attachment_ids':[aid]})
    assert reply.json()['assistant_message']['meta']['status'] == 'stored'
    download = client.get(f'/api/assets/{aid}/file')
    assert 'attachment' in download.headers['content-disposition']
    assert download.content == content
    assert client.post('/api/upload', files={'file':('unknown.thing',content)}).status_code == 400


@pytest.mark.parametrize("prompt,route", [
    ("the girl riding a horse", "face"),
    ("her walking in a garden", "face"),
    ("a car driving downtown", "general"),
    ("turn this into anime", "style"),
    ("replace her shirt", "edit"),
    ("inpaint the masked area", "mask"),
])
def test_image_plans(client, prompt, route):
    ids = [upload(client, 'photo.jpg', b'original')]
    if route == 'mask':
        ids.append(upload(client, 'mask.png', b'mask'))
    cid = core.create_chat('Images')['id']
    models = {'diffusion_models': [dict(name='qwen_image_edit.safetensors', family='qwen_image_edit', ready=True, kind='image')],
              'ipadapter': [{'name':'ip-adapter-plus-face_sdxl_vit-h.safetensors'}]}
    with (patch('studio.local_models.scan', return_value={'models':models}),
          patch('studio.local_models.pick_best_checkpoint', return_value='example.safetensors'),
          patch('studio.comfyui.status', return_value={'online':True}),
          patch.object(core.runner,'enqueue',return_value={'id':'test'}) as enqueue):
        result = client.post(f'/api/chats/{cid}/send', json={'prompt':prompt,'attachment_ids':ids,'auto_director':False}).json()
        assert enqueue.called, result
        payload = enqueue.call_args.args[1]
        wf = payload['workflow']
        assert payload['asset_id'] == ids[0]
        options = result['assistant_message']['meta']['options']
        if route in ('face','general'):
            assert ('plus-face' in wf['7']['inputs']['ipadapter_file']) == (route == 'face')
            assert options['asset_id'] == ids[0]
        else:
            assert options['attachment_ids'] == ids
            assert ('14' in wf) == (route == 'style')
            if route == 'mask':
                assert payload['mask_asset_id'] == ids[1]
                assert wf['9']['inputs']['images'] == ['28',0]
                assert wf['7']['inputs']['latent_image'] == ['24',0]
