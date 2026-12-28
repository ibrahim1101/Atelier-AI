from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import api, comfyui, core

MOCK_OBJECT_INFO = {
    'Trellis2LoadModel': {
        'input': {
            'required': {
                'modelname': [['microsoft/TRELLIS.2-4B', 'visualbruno/TRELLIS.2-4B-FP8'], {}],
                'backend': [['flash_attn', 'sdpa', 'xformers'], {}],
            }
        },
        'output': ['TRELLIS_PIPELINE'],
    },
    'Trellis2MeshWithVoxelGenerator': {
        'input': {
            'required': {
                'pipeline': ['TRELLIS_PIPELINE', {}],
                'image': ['IMAGE', {}],
                'seed': ['INT', {'default': 0, 'min': 0}],
            }
        },
        'output': ['MESH'],
    },
    'Trellis2ExportMesh': {
        'input': {
            'required': {
                'mesh': ['MESH', {}],
                'filename_prefix': ['STRING', {'default': 'trellis'}],
                'texture_size': ['INT', {'default': 1024, 'min': 256}],
            }
        },
        'output': ['STRING'],
    },
}


def test_detect_and_build_trellis2_workflow():
    with patch.object(comfyui, '_request_json', return_value=MOCK_OBJECT_INFO):
        info = comfyui.detect_trellis2_nodes(timeout=1.0)
    assert info['online'] is True
    assert info['installed'] is True
    assert info['loader'] == 'Trellis2LoadModel'
    assert info['generator'] == 'Trellis2MeshWithVoxelGenerator'
    assert info['exporter'] == 'Trellis2ExportMesh'

    wf = comfyui.build_trellis2_workflow(info['object_info'], seed=42, texture_size=1024)
    val = comfyui.validate_workflow(wf)
    assert val['valid'] is True
    assert 'image' in val['placeholders']
    assert wf['2']['inputs']['backend'] == 'sdpa'
    assert wf['3']['inputs']['pipeline'] == ['2', 0]
    assert wf['3']['inputs']['image'] == ['1', 0]
    assert wf['3']['inputs']['seed'] == 42
    assert wf['4']['inputs']['mesh'] == ['3', 0]
    assert wf['4']['inputs']['filename_prefix'] == 'Ibrahims_3D'


def test_to_3d_and_chat_routing_prefers_comfyui(tmp_path: Path):
    old_data = core.DATA
    core.DATA = tmp_path
    core.init()
    try:
        src = tmp_path / 'sample.png'
        src.write_bytes(b'\x89PNG\r\n\x1a\nfake')
        asset, _ = core.register(str(src), name='sample.png', kind='image')
        chat = core.create_chat('3D Test')
        client = TestClient(api.app)

        mocked_t2 = {
            'online': True,
            'installed': True,
            'loader': 'Trellis2LoadModel',
            'generator': 'Trellis2MeshWithVoxelGenerator',
            'exporter': 'Trellis2ExportMesh',
            'nodes': list(MOCK_OBJECT_INFO.keys()),
            'object_info': MOCK_OBJECT_INFO,
        }
        with patch.object(comfyui, 'detect_trellis2_nodes', return_value=mocked_t2), \
             patch.object(core.runner, 'kick', return_value=None):
            st = client.get('/api/3d/status')
            assert st.status_code == 200
            assert st.json()['ready'] is True
            assert st.json()['comfyui_trellis2']['installed'] is True

            r = client.post(f"/api/assets/{asset['id']}/to-3d")
            assert r.status_code == 200, r.text
            assert r.json()['engine'] == 'comfyui'

            cr = client.post(
                f"/api/chats/{chat['id']}/send",
                json={'prompt': 'make a 3d model from this photo', 'asset_id': asset['id']},
            )
            assert cr.status_code == 200, cr.text
            assert cr.json()['intent'] == '3d'
            assert cr.json()['job']['engine'] == 'comfyui'

        # Without TRELLIS 2 installed, chat returns honest setup instructions
        offline_t2 = {'online': False, 'installed': False, 'disk_found': False, 'nodes': []}
        with patch.object(comfyui, 'detect_trellis2_nodes', return_value=offline_t2):
            cr2 = client.post(
                f"/api/chats/{chat['id']}/send",
                json={'prompt': 'create a 3d mesh of a sword'},
            )
            assert cr2.status_code == 200
            assert 'setup_comfyui_trellis2.ps1' in cr2.json()['assistant_message']['content']
    finally:
        core.DATA = old_data
