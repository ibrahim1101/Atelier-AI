"""Pure routing and setup checks. No Studio server or engines."""
from pathlib import Path
import runpy
import pytest
from studio import character_bridge as bridge, core, local_models, comfyui

def test_setup_paths(monkeypatch,tmp_path):
    monkeypatch.setattr(core,'DATA',tmp_path/'data')
    monkeypatch.setattr(core,'PORTABLE',True)
    settings={}
    monkeypatch.setattr(core,'settings',lambda:settings)
    assert local_models.default_model_dir()==core.DATA/'models'
    assert local_models.default_comfyui_dir() is None
    models=tmp_path/'custom'/'ComfyUI'/'models'
    models.mkdir(parents=True)
    settings['comfyui_dir']=str(tmp_path/'custom')
    assert local_models.default_model_dir()==models
    settings['model_dir']=str(tmp_path/'shared')
    assert local_models.default_model_dir()==tmp_path/'shared'

def test_preferences(monkeypatch,tmp_path):
    monkeypatch.setattr(core,'DATA',tmp_path)
    core.init()
    prefs={'default_checkpoint':'sub/own.safetensors','default_chat_model':'local:3b','setup_complete':'yes'}
    core.save_settings(prefs)
    assert core.settings().items()>=prefs.items()
    core.save_settings({'default_checkpoint':''})
    assert 'default_checkpoint' not in core.settings()
    with pytest.raises(ValueError):
        core.save_settings({'comfyui_url':'https://example.com'})

def test_distribution_storage(monkeypatch,tmp_path):
    launcher=runpy.run_path(str(Path('tools/desktop_app.pyw')))
    resolve=launcher['resolve_data_dir']
    monkeypatch.setitem(resolve.__globals__,'ROOT',tmp_path)
    monkeypatch.delenv('SLUMDAWG_DATA',raising=False)
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    (tmp_path/'portable.flag').touch()
    assert resolve()==tmp_path/'IbrahimStudio'/'data'

def test_conditioning_chain(monkeypatch):
    models={'ipadapter':[{'name':'ip-adapter-plus_sdxl_vit-h.safetensors'}],
            'clip_vision':[{'name':'nested/CLIP-ViT-H.safetensors'}]}
    monkeypatch.setattr(local_models,'scan',lambda:{'models':models})
    with pytest.raises(ValueError):
        bridge.wardrobe_models({})
    graph=bridge.build_sdxl_workflow(prompt='fixture',checkpoint='custom',use_ipadapter=True)
    bridge.apply_wardrobe(graph,{'garment':'a','fabric':'b'},*bridge.wardrobe_models(models))
    assert graph['13']['inputs']['model']==['705',0]
    assert graph['705']['inputs']['model']==['703',0]
    assert graph['703']['inputs']['model']==['8',0]
    assert graph['6']['inputs']['clip_name'].startswith('nested/')
    assert set(comfyui.find_placeholders(graph))=={'image','fabric','garment'}
    assert graph['1']['inputs']['ckpt_name']=='custom'
