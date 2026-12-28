"""Regression tests for image generation overhaul, music routing, anti-echo, H3, and LU-inspired features."""
from __future__ import annotations

from unittest.mock import patch

from studio import character_bridge, civitai, compatibility, core, ollama, router


def test_music_descriptive_flute_prompt_routes_to_music():
    prompt = (
        'a flute only music for the introduction of the main protagonist belonging to indian slums '
        'a day time ambience music and parkouring thrrough houses!! on;y one flute instrument musical nothing else'
    )
    intent, _ = router.detect_intent(prompt, mode='auto')
    assert intent == 'music'


def test_music_question_stays_chat():
    intent, _ = router.detect_intent('how do I write flute music for my game?', mode='auto')
    assert intent == 'chat'


def test_ollama_split_thinking():
    clean, thinking = ollama.split_thinking('<think>Step 1: reason carefully</think>\nFinal answer here.')
    assert clean == 'Final answer here.'
    assert 'Step 1: reason carefully' in thinking


def test_intelligent_prompt_no_sentence_weight_and_style_aware():
    pos_anime, neg_anime, _, size_anime = character_bridge.build_intelligent_prompt(
        'anime warrior girl full body head to toe in a bamboo forest',
        None,
        use_ollama_director=False,
    )
    assert ':1.22)' not in pos_anime
    assert ':1.30)' not in pos_anime
    assert 'game concept art' not in pos_anime
    assert 'clean lineart' in pos_anime
    assert size_anime == (832, 1216)

    pos_photo, _, _, size_wide = character_bridge.build_intelligent_prompt(
        'candid street photo in Mumbai rain 16:9',
        None,
        use_ollama_director=False,
    )
    assert 'natural skin texture' in pos_photo
    assert size_wide == (1344, 768)


def test_costume_lora_clip_not_zeroed_and_no_hardcoded_bai_armor():
    prof = {
        'id': 'hero_x',
        'name': 'Hero X',
        'payload': {
            'identity': 'young woman, short black hair',
            'costume': 'navy jacket, denim jeans',
            'loras': [
                {'filename': 'hero_costume.safetensors', 'role': 'costume', 'strength_model': 0.8, 'strength_clip': 0.7},
            ],
        },
    }
    _, neg_override, _, _ = character_bridge.build_intelligent_prompt(
        'Hero X wearing a red summer dress on the beach',
        prof,
        use_ollama_director=False,
    )
    assert 'red armor' not in neg_override
    assert 'navy jacket' in neg_override

    _, _, loras_keep, _ = character_bridge.build_intelligent_prompt(
        'Hero X standing under streetlights',
        prof,
        use_ollama_director=False,
    )
    assert loras_keep[0]['enabled'] is True
    assert loras_keep[0]['strength_clip'] > 0


def test_sdxl_workflow_supports_hires_and_face_detailer():
    fake_scan = {
        'models': {
            'checkpoints': [{'name': 'Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors', 'family': 'SDXL'}],
            'loras': [{'name': 'test_lora.safetensors'}],
            'upscale_models': [],
            'ultralytics': [{'name': 'bbox/face_yolov8m.pt'}],
        }
    }
    with patch('studio.local_models.scan', return_value=fake_scan):
        wf = character_bridge.build_sdxl_workflow(
            prompt='full body portrait woman',
            hires_fix=True,
            face_detailer=True,
            sampler_name='dpmpp_2m_sde',
            scheduler='karras',
        )
    types = {n['class_type'] for n in wf.values()}
    assert 'LatentUpscaleBy' in types
    assert 'FaceDetailer' in types
    assert 'UltralyticsDetectorProvider' in types


def test_minimax_h3_aspect_and_silent_and_face_lora():
    wf = character_bridge.build_minimax_h3_workflow(
        prompt='close-up portrait of a woman in rain, silent',
        width=544,
        height=960,
        facial_realism_lora_name='minimax-h3-facial-realism-closeup-cp2000.safetensors',
        use_turbo_8step=True,
        seed=7,
    )
    assert wf['7']['inputs']['width'] == 544
    assert wf['7']['inputs']['height'] == 960
    assert '17' in wf
    assert '14' not in wf  # silent drops audio decoder
    assert 'audio' not in wf['15']['inputs']


def test_vram_tier_badges():
    assert compatibility.vram_tier(4 * 1024**3, 16303)['tier'] == 'fast'
    assert compatibility.vram_tier(11 * 1024**3, 16303)['tier'] == 'fit'
    assert compatibility.vram_tier(20 * 1024**3, 16303)['tier'] == 'offload'
    assert compatibility.vram_tier(35 * 1024**3, 16303)['tier'] == 'heavy'


def test_civitai_safe_filename_and_host_guard():
    assert civitai._safe_filename('../../evil name!.safetensors') == 'evil_name.safetensors'
    try:
        civitai.start_download('https://evil.example.com/model.safetensors', 'm.safetensors', 'loras')
        assert False, 'should reject non-civitai URL'
    except ValueError:
        pass


def test_chat_history_filters_status_echoes():
    c = core.create_chat('echo test')
    core.add_message(c['id'], 'user', 'compose flute music')
    core.add_message(c['id'], 'assistant', 'Composing audio with **ACE Music V1 Flash**…', {'intent': 'music', 'job_id': 'j1'})
    captured = {}

    def fake_chat(prompt, model, history=None, **kw):
        captured['history'] = history or []
        return {'response': 'Sure, happy to explain!', 'thinking': 'checking'}

    with patch('studio.ollama.list_models', return_value={'online': True, 'models': [{'name': 'qwen3:8b'}]}), \
         patch('studio.ollama.chat', side_effect=fake_chat):
        res = router.handle_chat_turn(c['id'], 'how do I tune a flute?', mode='chat')
    assert all('Composing audio with' not in h['content'] for h in captured['history'])
    assert res['assistant_message']['meta'].get('thinking') == 'checking'
