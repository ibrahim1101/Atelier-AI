"""Use an isolated DB with scheduling disabled. No model or worker can run."""
import json
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from studio import api, core, comfyui, character_bridge as bridge, local_models
from studio.downloads import DesktopDownloads

@pytest.fixture
def host(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    monkeypatch.setattr(core,'PORTABLE',True)
    monkeypatch.setattr(core.runner,'kick',lambda:None)
    monkeypatch.setattr(comfyui,'status',lambda **kw:{'online':True})
    core.init()
    return TestClient(api.app),core.create_chat()['id']

def test_link_and_reopen(host):
    client,cid=host
    r=client.post('/api/jobs',headers={'X-Studio-Chat':cid},json={'engine':'comfyui','payload':{}})
    jid=r.json()['id']
    messages='/api/chats/'+cid+'/messages'
    rows=client.get(messages).json()
    assert len(rows)==1 and rows[0]['meta']['job_id']==jid
    path=core.DATA/'jobs'/jid
    path.mkdir(exist_ok=True)
    (path/'results.json').write_text('["prior-record"]')
    client.post('/api/chats/'+cid+'/jobs/'+jid)
    rows=client.get(messages).json()
    assert len(rows)==1 and rows[0]['meta']['results'][jid]==['prior-record']
    assert client.post('/api/chats/'+cid+'/jobs/missing').status_code==404
    client.post('/api/jobs',json={'engine':'comfyui','payload':{}})
    assert len(client.get(messages).json())==1

def test_reference_route(host,monkeypatch):
    client,cid=host
    name='Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors'
    models={'text_encoders':[{'name':'qwen3vl_32b_minimax_h3.safetensors'}],
            'vae':[{'name':'minimax_h3_video_vae.safetensors'},{'name':'minimax_h3_audio_vae.safetensors'}]}
    entry=local_models._classify_diffusion(name,models)
    assert entry['ready'] and entry['family']=='minimax_h3_ref2va'
    models['diffusion_models']=[dict(entry,name=name)]
    monkeypatch.setattr(local_models,'scan',lambda:{'models':models})
    r=client.post('/api/chats/'+cid+'/send',headers={'X-Studio-Chat':cid},json={
        'prompt':'identity 10 seconds 9:16','mode':'video','auto_director':False,
        'asset_id':'fixture','compare_id':'previous','seed':82})
    assert r.status_code==200,r.text
    data=r.json()
    payload=json.loads(data['job']['payload'])
    wf=payload['workflow']
    assert wf['7']['class_type']=='MiniMaxH3ReferenceToVideo'
    assert wf['7']['inputs']['ref_images.ref_image_0']==['6',0]
    assert wf['7']['inputs']['audio_vae']==['4',0]
    assert wf['7']['inputs']['length']==243 and wf['7']['inputs']['height']==960
    assert wf['11']['inputs']['steps']==20 and '5' not in wf
    assert payload['asset_id']=='fixture'
    rows=client.get('/api/chats/'+cid+'/messages').json()
    assert len(rows)==2 and rows[-1]['meta']['recipe']['seed']==82
    assert rows[-1]['meta']['source_id']=='previous'

def test_adapter_choices():
    assert bridge.identity_adapter({'ipadapter':[{'name':'nested/ip-adapter-plus-face_sdxl_vit-h-v2.safetensors'}]})
    info={'Trellis2ShapeStage':{},'VaeDecodeShapeTrellis':{},
          'UNETLoader':{'input':{'required':{'unet_name':[['nested/trellis_2_v3.safetensors']]}}}}
    wf=comfyui.build_trellis2_workflow(info)
    assert wf['2']['inputs']['unet_name'].startswith('nested/')
    models={'diffusion_models':[{'family':'wan_ti2v','name':'one'},{'family':'wan_ti2v','name':'two'}]}
    wf=bridge.wan_clip('wan_ti2v','fixture',1,5,False,{'models':models},preferred='two')
    assert wf['1']['inputs']['unet_name']=='two'

def test_native_alert_origin():
    window=Mock()
    url='http://127.0.0.1:8765'
    notify=Mock(return_value=True)
    bridge=DesktopDownloads(lambda:window,url,notify=notify)
    window.get_current_url.return_value=url
    assert bridge.notify('ready')
    window.get_current_url.return_value='https://example.org'
    assert not bridge.notify('ignore')
    notify.assert_called_once_with('ready')

@pytest.mark.parametrize('action',['to-3d','animate','upscale'])
def test_chat_buttons(host,monkeypatch,action):
    client,cid=host
    monkeypatch.setattr(core,'find_asset',lambda aid:{'id':aid,'stored_path':__file__})
    monkeypatch.setattr(comfyui,'detect_trellis2_nodes',lambda timeout:{'installed':True,'object_info':{}})
    monkeypatch.setattr(comfyui,'build_trellis2_workflow',lambda info:{'1':{'class_type':'Fixture','inputs':{}}})
    monkeypatch.setattr(local_models,'scan',lambda:{'models':{
        'diffusion_models':[{'name':'fixture','family':'minimax_h3_fl2va','ready':True}],
        'upscale_models':[{'name':'fixture'}]}})
    r=client.post('/api/assets/fixture/'+action,headers={'X-Studio-Chat':cid},json={})
    assert r.status_code==200,r.text
    rows=client.get('/api/chats/'+cid+'/messages').json()
    assert len(rows)==1
    meta=rows[0]['meta']
    assert meta['job_id']==r.json()['id'] and meta['source_id']=='fixture'
    assert core.job(meta['job_id'])['status']=='queued'
    assert core.job_origin.get() is None

def test_detail_no_turbo(host,monkeypatch):
    client,cid=host
    monkeypatch.setattr(local_models,'scan',lambda:{'models':{
        'diffusion_models':[{'name':'fixture','family':'minimax_h3_fl2va','ready':True}],
        'loras':[{'name':'minimax_h3_fl2v_turbo_8step.safetensors'}]}})
    for quality,steps in [('balanced',8),('quality',20)]:
        response=client.post('/api/chats/'+cid+'/send',json={'prompt':'fixture vertical 5s','mode':'video','quality':quality,'auto_director':False})
        assert response.status_code==200,response.text
        graph=json.loads(response.json()['job']['payload'])['workflow']
        assert graph['11']['inputs']['steps']==steps
        assert ('5' in graph)==(steps==8)
        assert graph['7']['inputs']['width']==544



@pytest.mark.parametrize('quality,use_loras,subject,steps,chain',[
    ('fast',True,'portrait',4,'17'), ('balanced',True,'car',10,'5'),
    ('quality',True,'woman',20,'17'), ('fast',False,'face',20,'1')])
def test_singularity(host,monkeypatch,quality,use_loras,subject,steps,chain):
    client,cid=host
    name='Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors'
    models={'text_encoders':[{'name':'qwen3vl_32b_minimax_h3.safetensors'}],
            'vae':[{'name':'minimax_h3_video_vae.safetensors'},{'name':'minimax_h3_audio_vae.safetensors'}],
            'loras':[{'name':'nested/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors'},
                     {'name':'minimax-h3-facial-realism-closeup-cp2000.safetensors'}]}
    models['diffusion_models']=[dict(local_models._classify_diffusion(n,models),name=n)
        for n in ('minimax_h3_ref2va.safetensors',name)]
    monkeypatch.setattr(local_models,'scan',lambda:{'models':models})
    r=client.post('/api/chats/'+cid+'/send',json={'prompt':'silent Singularity 5 seconds '+subject,
        'mode':'video','auto_director':False,'asset_id':'fixture','quality':quality,'use_loras':use_loras})
    wf=json.loads(r.json()['job']['payload'])['workflow']
    assert wf['1']['inputs']['unet_name']==name
    assert wf['11']['inputs']['steps']==steps and wf['11']['inputs']['scheduler']=='beta'
    assert wf['10']['inputs']['sampler_name']=='euler'
    assert wf['11']['inputs']['model']==wf['9']['inputs']['model']==[chain,0]
    if chain=='17':
        assert wf['17']['inputs']['model']==['5' if steps==4 else '1',0]
    assert '14' not in wf and 'audio' not in wf['15']['inputs']
    assert wf['7']['inputs']['width']==(640 if quality=='fast' else 960)

