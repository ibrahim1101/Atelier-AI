from studio import character_bridge as bridge


def test_action_reference():
    prompt = "the girl in the attached image riding a horse"
    assert bridge.scene_change(prompt)
    text, _, loras, size = bridge.build_intelligent_prompt(prompt, use_ollama_director=False)
    assert "girl riding a horse" in text and "attached" not in text
    assert "single subject" not in text and not loras
    assert size[0] > size[1]


def test_closeup_preserves_adapter():
    assert not bridge.scene_change("close-up of rider riding a horse")
    graph = bridge.build_sdxl_workflow(prompt="close-up", checkpoint="example.safetensors", use_ipadapter=True)
    assert graph["8"]["inputs"]["weight"] == 0.8
    assert graph["8"]["inputs"]["start_at"] == 0


def test_reference_selection_and_fallback():
    face = 'ip-adapter-plus-face_sdxl_vit-h.safetensors'
    models = {'ipadapter':[{'name': face}]}
    assert bridge.reference_plan('her riding a bike', models)[:3] == (face, .68, .2)
    assert bridge.reference_plan('close-up of a girl on a bike', models)[:3] == (face, .8, 0)
    assert bridge.reference_plan('show me a car', models)[0] != face
    assert bridge.reference_plan('her riding a bike', {})[1:3] == (.45, .3)
    assert bridge.reference_plan('same person', models, pose=True)[1:3] == (.68, .2)
