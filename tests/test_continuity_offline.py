"""No servers, renderers or real media. Exercise only data plumbing."""
from unittest.mock import Mock
import pytest
from studio import continuity as h, reference_review as review, range_edit, character_bridge


@pytest.mark.parametrize("mode",["motion","bridge","preview"])
def test_plan(mode):
    for t in range(1,121):
        seen=set()
        parts=h.plan(t,mode)
        for i,length,parents in parts:
            assert set(parents)<=seen and i not in seen
            assert length%17==5
            seen.add(i)
        n=sum(length-len(deps)*39 for _,length,deps in parts)
        assert t*24<=n and n-t*24<max(17,len(parts)*17)


def test_graph():
    g=character_bridge.build_minimax_h3_workflow(prompt='test',use_first_frame=True)
    bridge=h.take(g,'test',1,226,['a','b'],False)
    assert 'first_frame' not in bridge['7']['inputs']
    assert bridge['23']['inputs']['pin_specs']==['21',0]
    assert bridge['24']['inputs']['pin_specs']==['23',0]
    assert bridge['30']['inputs']['pins']==['24',2]
    assert g['7']['inputs']['first_frame']==['6',0]
    preview=h.take(g,'test',0,974,[],True)
    assert '5' not in preview and preview['11']['inputs']['steps']==8
    for wf in (preview,bridge,h.refine(g,['test.mp4'],'test',1280)):
        for node in wf.values():
            for conn in node['inputs'].values():
                if isinstance(conn,list):
                    assert conn[0] in wf


@pytest.mark.parametrize("passed",[False,True])
def test_gate(tmp_path,monkeypatch,passed):
    monkeypatch.setattr(review,'vision_model',lambda:'mock')
    monkeypatch.setattr(review,'encode',lambda p:'mock')
    monkeypatch.setattr(review.core,'find_asset',lambda _:dict(stored_path='unused'))
    monkeypatch.setattr(review.comfyui,'free_memory',lambda:None)
    calls=[]
    def fake(p,dest,*args):
        calls.append(p['workflow']['13']['inputs']['seed'])
        (dest/'workflow.json').write_text('{}')
        stub=dest/'dummy.png'
        stub.write_text('unit test placeholder')
        return [stub]
    monkeypatch.setattr(review.comfyui,'execute_job',fake)
    monkeypatch.setattr(review,'verdict',Mock(side_effect=[
        dict(preserved=False,request_met=True),dict(preserved=True,request_met=passed)]))
    p=dict(review=dict(details='test',attempts=2,prompt='test'),asset_id='test',params={},
           workflow={'13':h.node('KSampler',seed=1),'8':h.node('adapter',weight=.75),'2':h.node('prompt',text='')})
    if passed:
        review.render(p,tmp_path,lambda:False,lambda msg:None)
    else:
        with pytest.raises(RuntimeError):
            review.render(p,tmp_path,lambda:False,lambda msg:None)
    assert (tmp_path/'generated').exists()==passed
    assert calls==[1,2]


def test_range(tmp_path,monkeypatch):
    path=tmp_path/'source.mp4'
    path.touch()
    monkeypatch.setattr(range_edit.core,'find_asset',lambda _:dict(stored_path=str(path)))
    p=dict(asset_id='a',start=2,end=4,effect='blur',box=[0,.1,.3,.4])
    assert 'overlay' in ' '.join(range_edit.command(p,tmp_path))
    with pytest.raises(ValueError):
        range_edit.command(dict(p,end=1),tmp_path)
