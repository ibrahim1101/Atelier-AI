from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import api, core, orchestrator


def _setup_tmp_db(tmp_path: Path):
    core.DATA = tmp_path
    core.init()


def test_normalize_quality():
    assert orchestrator.normalize_quality('fast') == 'fast'
    assert orchestrator.normalize_quality('QUALITY') == 'quality'
    assert orchestrator.normalize_quality('Balanced') == 'balanced'
    assert orchestrator.normalize_quality('unknown') == 'balanced'
    assert orchestrator.normalize_quality(None) == 'balanced'


def test_detect_pipeline_compound_prompts():
    stages = orchestrator.detect_pipeline(
        'Generate a cyberpunk warrior woman, animate her walking and add dark synthwave background music'
    )
    assert stages is not None
    assert [s['kind'] for s in stages] == ['image', 'video', 'music', 'mux']

    stages_im = orchestrator.detect_pipeline(
        'Create a medieval castle courtyard at dusk with ambient background music'
    )
    assert stages_im is not None
    assert [s['kind'] for s in stages_im] == ['image', 'music']

    # Single-intent prompts must NOT trigger a multi-step pipeline
    assert orchestrator.detect_pipeline('create an image of a black car in rain') is None
    assert orchestrator.detect_pipeline('create a video of rain in neon alley') is None
    assert orchestrator.detect_pipeline('generate a cinematic clip of ocean waves') is None
    assert orchestrator.detect_pipeline('compose a dark boss theme soundtrack') is None
    assert orchestrator.detect_pipeline('hi') is None


def test_api_pipelines_and_compound_routing(tmp_path: Path):
    old_data = core.DATA
    _setup_tmp_db(tmp_path)
    try:
        chat = core.create_chat('Pipeline test')
        client = TestClient(api.app)

        with patch('studio.orchestrator._execute_pipeline') as mock_exec:
            resp = client.post(
                f"/api/chats/{chat['id']}/send",
                json={
                    'prompt': 'Generate a samurai standing in rain, animate him walking and add epic orchestral background music',
                    'mode': 'auto',
                    'quality': 'quality',
                },
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body['intent'] == 'pipeline'
        assert body['pipeline']['quality'] == 'quality'
        assert [s['kind'] for s in body['pipeline']['stages']] == ['image', 'video', 'music', 'mux']
        assert body['assistant_message']['meta']['pipeline_id'] == body['pipeline']['id']
        mock_exec.assert_called_once()

        pid = body['pipeline']['id']
        listed = client.get(f"/api/pipelines?chat_id={chat['id']}")
        assert listed.status_code == 200
        assert any(p['id'] == pid for p in listed.json())

        single = client.get(f'/api/pipelines/{pid}')
        assert single.status_code == 200
        assert single.json()['id'] == pid

        missing = client.get('/api/pipelines/does-not-exist')
        assert missing.status_code == 404
    finally:
        core.DATA = old_data
