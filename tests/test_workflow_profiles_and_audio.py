"""Tests for auto Workflow Profiles, H3 Singularity V2 auto-tuning, continuity fixes, and vocal/SFX routing."""
from __future__ import annotations

import json
import pytest

from studio import character_bridge, continuity, core, router, workflow_profiles


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    monkeypatch.setattr(workflow_profiles, 'PROFILES_DIR', tmp_path / 'workflow_profiles')
    core.init()
    workflow_profiles.init_table()
    return tmp_path


def test_parse_ui_workflow_json_extracts_tuning(isolated_db):
    ui_wf = {
        'nodes': [
            {'id': 1, 'type': 'UNETLoader', 'mode': 0, 'widgets_values_named': {'unet_name': 'Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors'}},
            {'id': 2, 'type': 'LoraLoaderModelOnly', 'mode': 0, 'widgets_values_named': {'lora_name': 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors', 'strength_model': 1.0}},
            {'id': 3, 'type': 'LoraLoaderModelOnly', 'mode': 0, 'widgets_values_named': {'lora_name': 'minimax-h3-facial-realism-closeup-cp2000.safetensors', 'strength_model': 0.9}},
            {'id': 4, 'type': 'KSamplerSelect', 'mode': 0, 'widgets_values_named': {'sampler_name': 'euler'}},
            {'id': 5, 'type': 'BasicScheduler', 'mode': 0, 'widgets_values_named': {'scheduler': 'beta', 'steps': 10, 'denoise': 1.0}},
            {'id': 6, 'type': 'MiniMaxH3ReferenceToVideo', 'mode': 0, 'widgets_values_named': {'width': 1344, 'height': 768, 'ref_image_size': 'max'}},
            # Bypassed node (mode=2) must be ignored
            {'id': 7, 'type': 'KSamplerSelect', 'mode': 2, 'widgets_values_named': {'sampler_name': 'dpm_2'}},
        ],
    }
    parsed = workflow_profiles.parse_workflow_json(ui_wf, name='AiSeek Singularity Test')
    assert parsed['format'] == 'ui'
    assert parsed['family'] == 'minimax_h3_ref2va'
    assert parsed['models'] == ['Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors']
    assert parsed['tuning']['sampler_name'] == 'euler'
    assert parsed['tuning']['scheduler'] == 'beta'
    assert parsed['tuning']['steps'] == 10
    assert parsed['tuning']['ref_image_size'] == 'max'
    assert len(parsed['tuning']['loras']) == 2


def test_multiple_profiles_per_model_auto_match(isolated_db):
    api_portrait = {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'Juggernaut-XL_v9.safetensors'}},
        '2': {'class_type': 'KSampler', 'inputs': {'steps': 28, 'cfg': 5.0, 'sampler_name': 'dpmpp_2m_sde', 'scheduler': 'karras', 'denoise': 1.0}},
    }
    api_fast = {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'Juggernaut-XL_v9.safetensors'}},
        '2': {'class_type': 'KSampler', 'inputs': {'steps': 6, 'cfg': 2.0, 'sampler_name': 'euler', 'scheduler': 'normal', 'denoise': 1.0}},
    }
    api_cinematic = {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'Juggernaut-XL_v9.safetensors'}},
        '2': {'class_type': 'KSampler', 'inputs': {'steps': 32, 'cfg': 5.5, 'sampler_name': 'dpmpp_2m', 'scheduler': 'karras', 'denoise': 1.0}},
    }
    p1 = workflow_profiles.import_profile('Juggernaut Portrait Realism', api_portrait)
    p2 = workflow_profiles.import_profile('Juggernaut Fast Draft', api_fast)
    p3 = workflow_profiles.import_profile('Juggernaut Cinematic Film', api_cinematic)
    assert len(workflow_profiles.list_profiles(model='Juggernaut-XL_v9.safetensors')) == 3

    best_portrait = workflow_profiles.match_profile('Juggernaut-XL_v9.safetensors', 'close-up portrait of a woman', quality='balanced')
    best_fast = workflow_profiles.match_profile('Juggernaut-XL_v9.safetensors', 'quick draft concept', quality='fast')
    best_cine = workflow_profiles.match_profile('Juggernaut-XL_v9.safetensors', 'dramatic cinematic movie still', quality='quality')
    assert best_portrait['id'] == p1['id']
    assert best_fast['id'] == p2['id']
    assert best_cine['id'] == p3['id']

    workflow_profiles.set_default(p3['id'])
    assert workflow_profiles.list_profiles(model='Juggernaut-XL_v9.safetensors')[0]['id'] == p3['id']
    assert workflow_profiles.delete_profile(p2['id']) is True


def test_builtin_aiseek_profile_applies_to_h3_reference_graph(isolated_db):
    prof = workflow_profiles.match_profile('Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors', 'talking portrait vlog', intent='video')
    assert prof is not None
    assert prof['id'] == 'builtin-aiseek-h3-singularity-v2'
    models = {
        'text_encoders': [{'name': 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'}],
        'vae': [
            {'name': 'minimax_h3_video_vae_int8_convrot.safetensors'},
            {'name': 'minimax_h3_audio_vae_fp32.safetensors'},
        ],
        'loras': [
            {'name': 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors', 'ready': True},
            {'name': 'minimax-h3-facial-realism-closeup-cp2000.safetensors', 'ready': True},
        ],
    }
    wf = character_bridge.h3_reference_graph(
        'talking woman vlog',
        {'name': 'Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors'},
        models, seconds=5, seed=123, quality='balanced', use_loras=True, workflow_profile=prof,
    )
    assert wf['7']['inputs']['ref_image_size'] == 'max'
    assert wf['10']['inputs']['sampler_name'] == 'euler'
    assert wf['11']['inputs']['scheduler'] == 'beta'
    assert wf['11']['inputs']['steps'] == 10
    assert any(n['class_type'] == 'LoraLoaderModelOnly' for n in wf.values())


def test_continuity_bridge_enforces_shared_anchor_seed_and_minimal_prompt():
    steps = continuity.plan(20, 'bridge')
    bridges = [s for s in steps if len(s[2]) == 2]
    assert bridges, 'Expected bridge clips'

    anchors = [s for s in steps if len(s[2]) == 0]
    assert len({length for _, length, _ in anchors}) == 1  # Identical anchor durations

    base = character_bridge.build_minimax_h3_workflow(prompt='test', seed=777)
    g0 = continuity.take(base, 'StudioH3/t', 0, anchors[0][1], [], low=False)
    g2 = continuity.take(base, 'StudioH3/t', 2, anchors[1][1], [], low=False)
    assert g0['8']['inputs']['noise_seed'] == g2['8']['inputs']['noise_seed'] == 777

    # Bridge prompt should be minimal (no giant scene directions that force hard cuts)
    gb = continuity.take(base, 'StudioH3/t', 1, 294, ['a.mp4', 'b.mp4'], low=False)
    assert 'no cuts' in gb['7']['inputs']['prompt'].lower()

    # Configurable refine_amount clamped safely
    r = continuity.refine(base, ['a.mp4'], 'StudioH3/t', 1280, refine_amount=0.2)
    assert r['28']['inputs']['denoise'] == 0.2
    assert r['26']['inputs']['window_seconds'] == 5.0
    assert r['26']['inputs']['overlap_seconds'] == 1.3


def test_detect_intent_routes_sfx_and_inline_lyrics():
    assert router.detect_intent('create thunderstorm SFX')[0] == 'music'
    assert router.detect_intent('footsteps on wet asphalt')[0] == 'music'
    assert router.detect_intent('upbeat pop song [Verse] walking through neon streets [Chorus] we shine bright')[0] == 'music'
    assert router.detect_intent('write only the lyrics for a sad song')[0] == 'chat'
