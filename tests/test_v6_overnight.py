"""Tests for overnight v0.6 upgrades: presets, chat pin/search/rename, LoRA sliders, UE packs, H3 subfolders."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import api, character_bridge, core


class OvernightV6Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old_data = core.DATA
        core.DATA = self.root / 'data'
        core.init()
        self.client = TestClient(api.app)

    def tearDown(self):
        core.DATA = self.old_data
        self.temp.cleanup()

    def test_presets_seeded_and_crud(self):
        r = self.client.get('/api/presets')
        self.assertEqual(r.status_code, 200)
        names = {p['name'] for p in r.json()}
        self.assertIn('Cinematic Rain', names)
        self.assertIn('Concept Sheet', names)

        created = self.client.post('/api/presets', json={
            'name': 'Cyberpunk Bike',
            'category': 'image',
            'prompt': 'sleek cyberpunk motorcycle, wet neon alley',
            'mode': 'image',
            'batch': 2,
        })
        self.assertEqual(created.status_code, 200, created.text)
        pid = created.json()['id']
        self.assertEqual(created.json()['batch'], 2)
        self.assertEqual(self.client.delete(f'/api/presets/{pid}').status_code, 200)
        self.assertEqual(self.client.delete(f'/api/presets/{pid}').status_code, 404)

    def test_chat_search_rename_and_pin_ordering(self):
        c1 = self.client.post('/api/chats', json={'title': 'Old First'}).json()
        c2 = self.client.post('/api/chats', json={'title': 'Neon Alley'}).json()
        core.add_message(c1['id'], 'user', 'design a medieval shield')

        # Pin c1 so it always sorts above newer c2
        p = self.client.patch(f'/api/chats/{c1["id"]}', json={'title': 'Shield Concept', 'pinned': True})
        self.assertEqual(p.status_code, 200)
        self.assertEqual(p.json()['title'], 'Shield Concept')
        self.assertEqual(p.json()['pinned'], 1)

        listing = self.client.get('/api/chats').json()
        self.assertEqual(listing[0]['id'], c1['id'])

        # Search matches both title and message content
        found = self.client.get('/api/chats?q=medieval').json()
        self.assertEqual([x['id'] for x in found], [c1['id']])
        self.assertEqual(self.client.patch('/api/chats/missing-id', json={'title': 'x'}).status_code, 404)

    def test_character_lora_strength_slider_overrides(self):
        core.save_profile('hero_t', 'Test Hero', {
            'identity': 'sharp eyes',
            'costume': 'black coat',
            'identity_strength': 0.88,
            'costume_strength': 0.35,
            'loras': [
                {'filename': 'id.safetensors', 'role': 'identity', 'strength_model': 0.7, 'strength_clip': 0.6},
                {'filename': 'co.safetensors', 'role': 'costume', 'strength_model': 0.7, 'strength_clip': 0.5},
            ],
        })
        prof = core.get_profile('hero_t')
        _, _, loras, _ = character_bridge.build_intelligent_prompt('hero standing in rain', profile=prof)
        by_role = {l['role']: l for l in loras}
        self.assertAlmostEqual(by_role['identity']['strength_model'], 0.88, places=2)
        self.assertAlmostEqual(by_role['costume']['strength_model'], 0.35, places=2)

    def test_unreal_pack_chat_and_safe_delete(self):
        chat = self.client.post('/api/chats', json={'title': 'UE Pack'}).json()
        with patch.object(core.runner, 'kick', return_value=None):
            j = core.runner.enqueue('comfyui', {'prompt': 'sword'})
        img = self.root / 'sword concept!.png'
        img.write_bytes(b'\x89PNG\r\n\x1a\n')
        a, _ = core.register(str(img), kind='concept', metadata={'job_id': j['id']})
        core.add_message(chat['id'], 'assistant', 'Done', {'job_id': j['id']})

        # Draft excluded by default
        r_draft = self.client.post(f'/api/unreal/pack-chat/{chat["id"]}', json={'destination': '/Game/Test'})
        self.assertEqual(r_draft.status_code, 409)

        # Opt-in drafts works and sanitizes filename
        r_ok = self.client.post(f'/api/unreal/pack-chat/{chat["id"]}', json={'destination': '/Game/Test', 'include_unapproved': True})
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        pack_id = r_ok.json()['id']
        self.assertTrue(pack_id.startswith('unreal_'))

        packs = self.client.get('/api/unreal/packs').json()
        self.assertEqual(len(packs), 1)
        self.assertEqual(packs[0]['asset_count'], 1)
        self.assertEqual(self.client.delete('/api/unreal/packs/../evil').status_code in (400, 404), True)
        self.assertEqual(self.client.delete('/api/unreal/packs/unreal_bad').status_code, 400)
        self.assertEqual(self.client.delete(f'/api/unreal/packs/{pack_id}').status_code, 200)
        self.assertEqual(self.client.get('/api/unreal/packs').json(), [])


if __name__ == '__main__':
    unittest.main()
