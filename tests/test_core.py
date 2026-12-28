import hashlib, importlib, io, json, os, tempfile
from pathlib import Path
import pytest

@pytest.fixture
def appenv(tmp_path,monkeypatch):
    monkeypatch.setenv('SLUMDAWG_DATA',str(tmp_path/'data'))
    import studio.core as core
    import studio.api as api
    monkeypatch.setattr(core,'DATA',(tmp_path/'data'))
    core.init()
    return core,api

def test_assets_dedupe_and_metadata(appenv,tmp_path):
    core,_=appenv
    source=tmp_path/'test.png';source.write_bytes(b'fake image bytes')
    a,dupe=core.register(str(source),name='Test',kind='concept')
    assert not dupe
    b,dupe=core.register(str(source))
    assert dupe and b['id']==a['id']
    assert len(core.asset_list())==1
    assert core.amend_asset(a['id'],{'commercial_status':'approved','tags':['parkour']})['commercial_status']=='approved'
    assert core.asset_list('parkour')[0]['id']==a['id']

def test_paths_reject_bad_extension(appenv,tmp_path):
    core,_=appenv
    f=tmp_path/'run.exe';f.write_bytes(b'test')
    with pytest.raises(ValueError):core.register(str(f))

def test_job_invalid_and_failure(appenv):
    core,_=appenv
    with pytest.raises(ValueError):core.runner.enqueue('not-an-engine',{})
    with pytest.raises(ValueError):core.runner.enqueue('kimodo',{})
    j=core.runner.enqueue('kimodo',{'prompt':'walk forward'})
    import time
    for _ in range(100):
        result=core.job(j['id'])
        if result['status']=='failed':break
        time.sleep(.02)
    assert result['status']=='failed'
    assert 'Configure kimodo_dir' in result['error']

def test_api_upload_and_unreal_approval(appenv,tmp_path):
    from fastapi.testclient import TestClient
    core,api=appenv
    client=TestClient(api.app)
    assert client.get('/api/health').status_code==200
    result=client.post('/api/upload',files={'file':('test.png',b'PNG fake','image/png')})
    assert result.status_code==200
    aid=result.json()['asset']['id']
    assert client.get('/api/assets').json()[0]['id']==aid
    assert client.post('/api/unreal/stage',json={'asset_ids':[aid]}).status_code==409
    assert client.patch('/api/assets/'+aid,json={'commercial_status':'approved'}).status_code==200
    result=client.post('/api/unreal/stage',json={'asset_ids':[aid]})
    assert result.status_code==200
    output=Path(result.json()['staging_directory'])
    assert (output/'manifest.json').is_file()
    assert (output/'unreal_import.py').is_file()

def test_settings_unknown_rejected(appenv):
    core,_=appenv
    with pytest.raises(ValueError):core.save_settings({'arbitrary':'no'})

def test_music_edit(appenv,tmp_path):
    import wave, shutil
    if not shutil.which('ffmpeg'):pytest.skip('FFmpeg unavailable')
    core,api=appenv
    from studio.music import edit
    p=tmp_path/'tone.wav'
    with wave.open(str(p),'wb') as w:
        w.setparams((1,2,8000,0,'NONE','not compressed'));w.writeframes(b'\x01\x00'*16000)
    a,_=core.register(str(p),kind='music')
    b=edit(a['id'],start=.2,duration=1,gain=-3,fade_in=.1,fade_out=.1)
    assert b['id']!=a['id'] and b['commercial_status']=='unknown'
    with wave.open(b['stored_path']) as w:assert w.getnframes()==8000
    with pytest.raises(ValueError):edit(a['id'],duration=10)
