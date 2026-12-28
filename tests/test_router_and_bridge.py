"""Tests for Atelier AI v0.4: Character Bridge, Local Model Scanner, Smart Router, Linked Assets, Chats."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import api, character_bridge, comfyui, core, local_models, ollama, router


class StudioV4Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old_data = core.DATA
        core.DATA = self.root / 'data'
        core.init()
        self.client = TestClient(api.app)

    def tearDown(self):
        if core.runner.thread:
            core.runner.thread.join(timeout=10)
        core.DATA = self.old_data
        self.temp.cleanup()

    def test_link_only_asset_and_safe_delete(self):
        ext_file = self.root / 'external_outputs' / 'render_01.png'
        ext_file.parent.mkdir(parents=True)
        ext_file.write_bytes(b'external png bytes')
        a, dup = core.register(str(ext_file), kind='concept', link_only=True)
        self.assertFalse(dup)
        self.assertEqual(Path(a['stored_path']).resolve(), ext_file.resolve())
        self.assertEqual(self.client.delete(f'/api/assets/{a["id"]}').status_code, 200)
        # External linked file MUST survive deletion from Studio library
        self.assertTrue(ext_file.is_file())
        self.assertIsNone(core.find_asset(a['id']))

    def test_character_studio_import_and_index_outputs(self):
        cs = self.root / 'cs'
        cs.mkdir()
        (cs / 'profiles.json').write_text(json.dumps({
            'profiles': {
                'bai_chilian': {
                    'name': 'Bai Chilian',
                    'identity': 'porcelain half-mask',
                    'costume': 'red and gold armor',
                    'loras': [{'role': 'identity', 'filename': 'BaiChilian_SDXL_V2.safetensors', 'strength_model': 1, 'strength_clip': 1, 'enabled': False, 'trigger': 'bai'}],
                }
            }
        }), encoding='utf8')
        r = self.client.post('/api/bridge/import-profiles', json={'path': str(cs)})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['count'], 1)
        profs = self.client.get('/api/profiles').json()
        self.assertEqual(profs[0]['name'], 'Bai Chilian')

        out = self.root / 'outputs'
        out.mkdir()
        (out / 'img1.png').write_bytes(b'img1')
        (out / 'img2.png').write_bytes(b'img2')
        idx = self.client.post('/api/bridge/index-outputs', json={'path': str(out)}).json()
        self.assertEqual(idx['added'], 2)
        idx2 = self.client.post('/api/bridge/index-outputs', json={'path': str(out)}).json()
        self.assertEqual(idx2['added'], 0)
        self.assertEqual(idx2['duplicates_skipped'], 2)

    def test_local_models_flags_broken_and_part_files(self):
        mdir = self.root / 'Models'
        (mdir / 'checkpoints').mkdir(parents=True)
        (mdir / 'diffusion_models').mkdir(parents=True)
        (mdir / 'checkpoints' / 'Juggernaut-XL_v9.safetensors').write_bytes(b'ok')
        (mdir / 'diffusion_models' / 'empty.safetensors').write_bytes(b'')
        (mdir / 'diffusion_models' / 'partial.safetensors.part').write_bytes(b'123')
        core.save_settings({'model_dir': str(mdir)})
        s = local_models.scan()
        self.assertEqual(s['counts']['checkpoints'], 1)
        self.assertEqual(s['counts']['diffusion_models'], 0)
        self.assertEqual(len(s['broken']), 2)
        self.assertEqual(local_models.pick_best_checkpoint(s['models']), 'Juggernaut-XL_v9.safetensors')

    def test_build_sdxl_workflow_optional_lora_ipadapter_pose(self):
        mdir = self.root / 'Models'
        (mdir / 'checkpoints').mkdir(parents=True)
        (mdir / 'loras').mkdir(parents=True)
        (mdir / 'upscale_models').mkdir(parents=True)
        (mdir / 'checkpoints' / 'RealVisXL_V5.0_fp16.safetensors').write_bytes(b'ok')
        (mdir / 'loras' / 'BaiChilian_SDXL_V2.safetensors').write_bytes(b'ok')
        (mdir / 'upscale_models' / 'RealESRGAN_x4plus.pth').write_bytes(b'ok')
        core.save_settings({'model_dir': str(mdir)})

        # Plain text-only graph (no IP-Adapter, no ControlNet)
        wf_plain = character_bridge.build_sdxl_workflow(
            prompt='hero portrait',
            loras=[{'filename': 'BaiChilian_SDXL_V2.safetensors', 'enabled': True, 'strength_model': 0.9, 'strength_clip': 0.9}],
            use_ipadapter=False,
            use_pose=False,
            upscale=False,
        )
        self.assertTrue(comfyui.validate_workflow(wf_plain)['valid'])
        self.assertEqual(comfyui.find_placeholders(wf_plain), [])
        self.assertTrue(any(n['class_type'] == 'LoraLoader' for n in wf_plain.values()))
        self.assertFalse(any(n['class_type'] == 'IPAdapterAdvanced' for n in wf_plain.values()))

        # Full graph with IP-Adapter + OpenPose + Upscale
        wf_full = character_bridge.build_sdxl_workflow(
            prompt='hero pose',
            use_ipadapter=True,
            use_pose=True,
            upscale=True,
        )
        self.assertIn('image', comfyui.find_placeholders(wf_full))
        self.assertIn('pose_image', comfyui.find_placeholders(wf_full))
        self.assertTrue(any(n['class_type'] == 'IPAdapterAdvanced' for n in wf_full.values()))
        self.assertTrue(any(n['class_type'] == 'ControlNetApplyAdvanced' for n in wf_full.values()))
        self.assertTrue(any(n['class_type'] == 'ImageUpscaleWithModel' for n in wf_full.values()))

    def test_intent_router_and_persistent_chat(self):
        core.save_profile('bai_chilian', 'Bai Chilian', {
            'name': 'Bai Chilian',
            'identity': 'half-mask',
            'costume': 'red armor',
            'loras': [{'role': 'identity', 'filename': 'BaiChilian_SDXL_V2.safetensors', 'enabled': False, 'trigger': 'bai'}],
        })
        self.assertEqual(router.detect_intent('create a cyberpunk alley image')[0], 'image')
        self.assertEqual(router.detect_intent('a black car driving in heavy rain')[0], 'image')
        self.assertEqual(router.detect_intent('driver pov of a car driving through storm')[0], 'image')
        self.assertEqual(router.detect_intent('generate now')[0], 'followup_generate')
        self.assertEqual(router.detect_intent('something abstract', checkpoint='RealVisXL_V5.0_fp16.safetensors')[0], 'image')
        self.assertEqual(router.detect_intent('generate Bai Chilian in rain')[0], 'character')
        self.assertEqual(router.detect_intent('make an animation of the mannequin vaulting')[0], 'animation')
        self.assertEqual(router.detect_intent('create a cinematic video shot of ocean waves')[0], 'video')
        self.assertEqual(router.detect_intent('compose a 30s combat music track')[0], 'music')
        self.assertEqual(router.detect_intent('speak: Watch out!')[0], 'speech')
        self.assertEqual(router.detect_intent('generate a 3D model of a rusty barrel')[0], '3d')
        self.assertEqual(router.detect_intent('how do I optimize Unreal Lumen?')[0], 'chat')

        # Persistent chat turn (Kimodo missing -> inline needs_setup card)
        chat = self.client.post('/api/chats', json={'title': 'New Chat'}).json()
        r = self.client.post(f'/api/chats/{chat["id"]}/send', json={'prompt': 'make an animation of the mannequin vaulting'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['intent'], 'animation')
        self.assertEqual(r.json()['assistant_message']['meta']['status'], 'needs_setup')

        # Chat list should now be auto-titled from the prompt
        chats = self.client.get('/api/chats').json()
        self.assertIn('mannequin', chats[0]['title'].lower())
        msgs = self.client.get(f'/api/chats/{chat["id"]}/messages').json()
        self.assertEqual(len(msgs), 2)

        # ComfyUI offline -> inline needs_start card for character prompt
        mdir = self.root / 'Models'
        (mdir / 'checkpoints').mkdir(parents=True)
        (mdir / 'checkpoints' / 'Juggernaut-XL_v9.safetensors').write_bytes(b'ok')
        core.save_settings({'model_dir': str(mdir)})
        with patch.object(comfyui, 'status', return_value={'online': False}):
            r2 = self.client.post(f'/api/chats/{chat["id"]}/send', json={'prompt': 'generate Bai Chilian in rain'})
            self.assertEqual(r2.json()['intent'], 'character')
            self.assertEqual(r2.json()['assistant_message']['meta']['status'], 'needs_start')
            self.assertIn('Character: Bai Chilian', r2.json()['assistant_message']['meta']['chips'])

        # Ollama online -> chat reply
        with patch.object(ollama, 'list_models', return_value={'online': True, 'models': [{'name': 'qwen3:8b'}]}), \
             patch.object(ollama, 'chat', return_value={'response': 'Use a CharacterMovement Montage.'}):
            r3 = self.client.post(f'/api/chats/{chat["id"]}/send', json={'prompt': 'how do I trigger a vault montage in UE5?'})
            self.assertEqual(r3.json()['intent'], 'chat')
            self.assertIn('Montage', r3.json()['assistant_message']['content'])

        # Delete chat cleans up messages
        self.assertEqual(self.client.delete(f'/api/chats/{chat["id"]}').status_code, 200)
        self.assertEqual(self.client.get(f'/api/chats/{chat["id"]}/messages').json(), [])

    def test_intelligent_prompting_caps_loras_and_protects_anatomy(self):
        prof = {
            'id': 'bai_chilian',
            'name': 'Bai Chilian',
            'payload': {
                'name': 'Bai Chilian',
                'identity': 'porcelain half-mask',
                'costume': 'ornate red armor, open midriff, cape',
                'loras': [
                    {'role': 'identity', 'filename': 'BaiChilian_SDXL_V2.safetensors', 'strength_model': 1.0, 'strength_clip': 1.0, 'trigger': 'bai'},
                    {'role': 'costume', 'filename': 'BaiChilian_OG_Costume_V1.safetensors', 'strength_model': 1.0, 'strength_clip': 0.5, 'trigger': 'bc_og_costume'},
                ],
            },
        }
        pos, neg, loras, size = character_bridge.build_intelligent_prompt(
            'Bai Chilian on a throne', prof, enable_loras=True, use_ollama_director=False,
        )
        self.assertIn('seated regally on a grand ornate throne', pos)
        self.assertIn('Bai Chilian on a throne', pos)
        self.assertNotIn(':1.22)', pos)
        self.assertNotIn('open midriff', pos)
        self.assertIn('bad anatomy', neg)
        self.assertIn('nsfw', neg)
        self.assertEqual(size, (896, 1152))
        id_lora = next(l for l in loras if l['role'] == 'identity')
        cos_lora = next(l for l in loras if l['role'] == 'costume')
        self.assertLessEqual(id_lora['strength_model'], 0.75)
        self.assertLessEqual(cos_lora['strength_model'], 0.65)
        self.assertGreater(cos_lora['strength_clip'], 0.0)
        self.assertLessEqual(cos_lora['strength_clip'], 0.55)

        # Explicit outfit change bypasses costume LoRA and negates THIS profile's costume terms
        pos2, neg2, loras2, _ = character_bridge.build_intelligent_prompt(
            'Bai Chilian wearing a modern leather jacket', prof, enable_loras=True, use_ollama_director=False,
        )
        cos_lora2 = next(l for l in loras2 if l['role'] == 'costume')
        id_lora2 = next(l for l in loras2 if l['role'] == 'identity')
        self.assertFalse(cos_lora2['enabled'])
        self.assertLessEqual(id_lora2['strength_model'], 0.58)
        self.assertNotIn('ornate red armor', pos2)
        self.assertIn('ornate red armor', neg2)

        # Standalone "bikini" without "wearing" also bypasses costume LoRA & pushes armor out
        pos3, neg3, loras3, _ = character_bridge.build_intelligent_prompt(
            'Bai Chilian bikini on a beach', prof, enable_loras=True, use_ollama_director=False,
        )
        cos_lora3 = next(l for l in loras3 if l['role'] == 'costume')
        self.assertFalse(cos_lora3['enabled'])
        self.assertNotIn('ornate red armor', pos3)
        self.assertIn('red armor', neg3)
        self.assertNotIn('nsfw', neg3)

    def test_query_gpu_uses_create_no_window_flag(self):
        import subprocess
        if hasattr(subprocess, 'CREATE_NO_WINDOW'):
            with patch('subprocess.run') as mock_run:
                mock_run.return_value.returncode = 1
                core.query_gpu()
                self.assertEqual(mock_run.call_args.kwargs.get('creationflags'), subprocess.CREATE_NO_WINDOW)

    def test_diffusion_workflow_builders(self):
        z = character_bridge.build_zimage_workflow(prompt='neon alley', seed=7)
        self.assertTrue(comfyui.validate_workflow(z)['valid'])
        self.assertEqual(z['2']['inputs']['type'], 'lumina2')

        k = character_bridge.build_krea2_workflow(prompt='portrait', seed=9)
        self.assertTrue(comfyui.validate_workflow(k)['valid'])
        self.assertEqual(k['2']['inputs']['type'], 'krea2')

        w = character_bridge.build_wan_ti2v_workflow(prompt='rain on rooftop', seed=11)
        self.assertTrue(comfyui.validate_workflow(w)['valid'])
        self.assertEqual(w['2']['inputs']['type'], 'wan')

        # MiniMax H3 T2V with 8-step turbo + stereo audio
        self.assertEqual(character_bridge.snap_minimax_h3_frames(120), 124)
        self.assertEqual(character_bridge.snap_minimax_h3_frames(124), 124)
        h3 = character_bridge.build_minimax_h3_workflow(prompt='neon chase with rain audio', width=960, height=540, length=120, seed=13)
        self.assertTrue(comfyui.validate_workflow(h3)['valid'])
        self.assertEqual(h3['2']['inputs']['type'], 'minimax')
        self.assertEqual(h3['7']['class_type'], 'MiniMaxH3ImageToVideo')
        self.assertEqual(h3['7']['inputs']['height'], 544)
        self.assertEqual(h3['7']['inputs']['length'], 124)
        self.assertEqual(h3['11']['inputs']['steps'], 8)
        self.assertEqual(h3['14']['class_type'], 'VAEDecodeAudio')
        self.assertEqual(h3['15']['inputs']['audio'], ['14', 0])
        self.assertNotIn('first_frame', h3['7']['inputs'])

        # MiniMax H3 I2V without turbo (20 steps + {{image}} placeholder)
        h3_i2v = character_bridge.build_minimax_h3_workflow(prompt='slow pan', use_turbo_8step=False, use_first_frame=True, seed=14)
        self.assertTrue(comfyui.validate_workflow(h3_i2v)['valid'])
        self.assertEqual(h3_i2v['11']['inputs']['steps'], 20)
        self.assertIn('image', comfyui.find_placeholders(h3_i2v))
        self.assertEqual(h3_i2v['7']['inputs']['first_frame'], ['6', 0])

    def test_minimax_h3_detection_and_routing(self):
        mdir = self.root / 'Models'
        for sub in ('diffusion_models', 'text_encoders', 'vae', 'loras'):
            (mdir / sub).mkdir(parents=True)
        (mdir / 'diffusion_models' / 'minimax_h3_fl2va_pruned_w6a8.safetensors').write_bytes(b'ok')
        (mdir / 'text_encoders' / 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors').write_bytes(b'ok')
        (mdir / 'vae' / 'minimax_h3_video_vae_int8_convrot.safetensors').write_bytes(b'ok')
        (mdir / 'vae' / 'minimax_h3_audio_vae_fp32.safetensors').write_bytes(b'ok')
        (mdir / 'loras' / 'minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors').write_bytes(b'ok')
        core.save_settings({'model_dir': str(mdir)})

        s = local_models.scan()
        h3 = s['models']['diffusion_models'][0]
        self.assertEqual(h3['family'], 'minimax_h3_fl2va')
        self.assertTrue(h3['ready'])
        self.assertEqual(h3['kind'], 'video')
        self.assertIn('W6A8', h3['label'])
        self.assertEqual(router.detect_intent('make a minimax h3 clip of ocean waves')[0], 'video')
        self.assertEqual(router.detect_intent('ocean waves', checkpoint='diff:minimax_h3_fl2va_pruned_w6a8.safetensors')[0], 'video')

        chat = self.client.post('/api/chats', json={'title': 'H3'}).json()
        with patch.object(comfyui, 'status', return_value={'online': True}), \
             patch.object(core.runner, 'kick', return_value=None):
            res = self.client.post(f'/api/chats/{chat["id"]}/send', json={'prompt': 'create a video of rain in neon alley'})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()['intent'], 'video')
        self.assertIn('MiniMax H3', res.json()['assistant_message']['content'])
        self.assertIn('8-step Turbo', res.json()['assistant_message']['meta']['chips'])

    def test_onetrainer_config_builder(self):
        from studio import trainer
        ot = self.root / 'OneTrainer'
        (ot / 'scripts').mkdir(parents=True)
        (ot / 'scripts' / 'train.py').write_text('# stub', encoding='utf8')
        (ot / 'venv' / 'Scripts').mkdir(parents=True)
        (ot / 'venv' / 'Scripts' / 'python.exe').write_bytes(b'')
        ds = self.root / 'dataset'
        ds.mkdir()
        (ds / '01.png').write_bytes(b'png')
        (ds / '01.txt').write_text('bai_face, wearing a red dress', encoding='utf8')
        core.save_settings({'onetrainer_dir': str(ot)})
        info = trainer.inspect_dataset(str(ds))
        self.assertEqual(info['image_count'], 1)
        self.assertEqual(info['captioned_count'], 1)
        cfg_path, out_file, name = trainer.build_training_config({
            'name': 'Bai_Face_V5',
            'trigger': 'bai_face',
            'dataset_dir': str(ds),
            'preset': 'face_lock',
            'base_model': 'E:\\AI-Studio\\Models\\checkpoints\\Juggernaut-XL_v9.safetensors',
        }, self.root / 'job')
        cfg = json.loads(cfg_path.read_text(encoding='utf8'))
        self.assertEqual(cfg['lora_rank'], 16)
        self.assertEqual(cfg['lora_alpha'], 8)
        self.assertEqual(cfg['output_model_format'], 'KOHYA_LORA')
        self.assertEqual(name, 'Bai_Face_V5')
        self.assertTrue(str(out_file).endswith('Bai_Face_V5.safetensors'))


if __name__ == '__main__':
    unittest.main()
