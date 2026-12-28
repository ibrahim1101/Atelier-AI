"""Offline unit fixtures only. No active server, GPU jobs or downloads."""
from unittest.mock import patch
import pytest
from studio import compatibility as c, local_models, engine_manager, core, api
from fastapi.testclient import TestClient

def test_memory():
    small=c.hardware([{'total_mb':'6144'}])
    assert small['budget']==5
    w,h=c.fit(1216,832,small)
    assert w*h<=640**2 and w>h and not w%64 and not h%64
    assert c.hardware([])['budget'] is None
    assert c.fit(1216,832,{'edge':1024})==(1216,832)

def test_path_resolution():
    graph={'1':{'class_type':'VAELoader','inputs':{'vae_name':'a.safetensors'}}}
    def choices(*names):
        return {'VAELoader':{'input':{'required':{'vae_name':[list(names)]}}}}
    with pytest.raises(ValueError,match='ambiguous'):
        c.resolve_graph(graph,choices('one/a.safetensors','two/a.safetensors'))
    with pytest.raises(ValueError,match='missing'):
        c.resolve_graph(graph,choices('b.safetensors'))
    assert c.resolve_graph(graph,choices('one/a.safetensors'))
    assert graph['1']['inputs']['vae_name']=='one/a.safetensors'
    with pytest.raises(ValueError,match='node'):
        c.resolve_graph(graph,{})

def test_model_family():
    assert local_models.pick_best_checkpoint({'checkpoints':[{'name':'video','family':'LTX'}]}) is None
    assert local_models.pick_best_checkpoint({'checkpoints':[{'name':'unknown','family':'Unknown'},{'name':'own','family':'SDXL'}]})=='own'

def test_manager_allowlist():
    assert engine_manager.setup_payload('git','install_tool')['key']=='git'
    with pytest.raises(ValueError):
        engine_manager.setup_payload('other','install_tool')

def test_local_inventory(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    monkeypatch.setattr(core,'PORTABLE',True)
    core.init()
    with patch.object(core,'query_gpu',return_value=[]):
        r=TestClient(api.app).get('/api/compatibility')
        assert r.status_code==200 and r.json()['rows']==[]
        assert r.headers['X-Frame-Options']=='DENY'
    core.save_settings({'remote_mode':True,'remote_pin':'fixture','model_dir':str(tmp_path)})
    client=TestClient(api.app,client=('192.168.1.100',50000),headers={'host':'192.168.1.2','X-Studio-Pin':'fixture'})
    assert 'model_dir' not in client.get('/api/settings').json()
    assert client.get('/api/compatibility').status_code==403
    assert client.post('/api/manager/action',json={}).status_code==403
    assert client.post('/api/jobs',json={}).status_code==403
