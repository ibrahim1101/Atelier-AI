"""Standardized adapter registry and hardware profiles for Atelier AI.

Every generation engine exposes a uniform descriptor:
  - category, license & commercial status (verified honestly per weights)
  - estimated VRAM budget & disk footprint
  - actual on-disk availability (no fake "installed" flags)
  - fallback chain when missing or after CUDA OOM
  - profile-scaled parameters for Draft / Production / Maximum Local Quality
"""
from __future__ import annotations

import shutil
from dataclasses import asdict, dataclass, field
from typing import Any

from . import comfyui, core, engine_manager as em, local_models, ollama

PROFILES: dict[str, dict[str, Any]] = {
    'draft': {
        'id': 'draft',
        'label': 'Draft',
        'summary': 'Fast previews, reduced resolution, minimal VRAM footprint.',
        'image_w': 768,
        'image_h': 432,
        'image_steps': 14,
        'image_upscale': False,
        'video_w': 640,
        'video_h': 360,
        'video_frames': 49,
        'video_turbo': True,
        'music_duration': 20,
        'vram_target_gb': 10.0,
        'prefer_quantized': True,
        'sequential_unload': True,
    },
    'production': {
        'id': 'production',
        'label': 'Production',
        'summary': 'Balanced quality and speed tuned for RTX 5080 16 GB.',
        'image_w': 1024,
        'image_h': 576,
        'image_steps': 24,
        'image_upscale': False,
        'video_w': 832,
        'video_h': 480,
        'video_frames': 81,
        'video_turbo': True,
        'music_duration': 35,
        'vram_target_gb': 14.0,
        'prefer_quantized': True,
        'sequential_unload': True,
    },
    'max': {
        'id': 'max',
        'label': 'Maximum Local Quality',
        'summary': 'Highest local quality using sequential unloading, quantization and tiling.',
        'image_w': 1280,
        'image_h': 720,
        'image_steps': 32,
        'image_upscale': True,
        'video_w': 960,
        'video_h': 544,
        'video_frames': 124,
        'video_turbo': False,
        'music_duration': 60,
        'vram_target_gb': 15.0,
        'prefer_quantized': True,
        'sequential_unload': True,
    },
}


def normalize_profile(name: str | None) -> str:
    raw = str(name or '').strip().lower()
    aliases = {
        'fast': 'draft',
        'draft': 'draft',
        'balanced': 'production',
        'standard': 'production',
        'production': 'production',
        'quality': 'max',
        'max': 'max',
        'maximum': 'max',
    }
    return aliases.get(raw, 'production')


def get_profile(name: str | None) -> dict[str, Any]:
    return dict(PROFILES[normalize_profile(name)])


@dataclass
class EngineAdapter:
    id: str
    name: str
    category: str
    runtime: str
    vram_gb: float
    disk_gb_est: float
    license: str
    commercial_ok: str  # 'yes' | 'conditional' | 'review' | 'no'
    installed: bool = False
    online: bool = False
    ready: bool = False
    models_found: list[str] = field(default_factory=list)
    fallbacks: list[str] = field(default_factory=list)
    notes: str = ''
    ue_asset_class: str = 'reference'
    download_approved_required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def audit_engines(scan: dict[str, Any] | None = None, *, check_live: bool = False) -> list[dict[str, Any]]:
    """Return honest capability audit for all candidate engines on this workstation."""
    s = scan if scan is not None else local_models.scan()
    m = s.get('models', {})
    ckpts = [c['name'] for c in m.get('checkpoints', [])]
    diffs = m.get('diffusion_models', [])
    audio_ggufs = [a['name'] for a in m.get('audio.cpp', [])]
    audio_low = [a.lower() for a in audio_ggufs]

    ol_online = False
    ol_models: list[str] = []
    if check_live:
        try:
            ol = ollama.list_models(timeout=1.0)
            ol_online = bool(ol.get('online'))
            ol_models = [x.get('name', '') for x in ol.get('models', []) if x.get('name')]
        except Exception:
            pass

    cf_online = False
    if check_live:
        try:
            cf_online = bool(comfyui.status(timeout=1.0).get('online'))
        except Exception:
            pass

    def _diff_ready(fam: str) -> list[str]:
        return [d['name'] for d in diffs if d.get('family') == fam and d.get('ready')]

    def _audio_match(*needles: str) -> list[str]:
        return [orig for orig, low in zip(audio_ggufs, audio_low) if any(n in low for n in needles)]

    def _py_ready(key: str) -> bool:
        try:
            _, py = em.engine_path(key)
            return py.is_file()
        except Exception:
            return False

    ffmpeg_path = shutil.which('ffmpeg')
    blender_path = core.find_blender()
    krea_models = _diff_ready('krea2')
    zimg_models = _diff_ready('z_image')
    flux_models = _diff_ready('flux')
    qwen_edit = [d['name'] for d in diffs if d.get('family') == 'qwen_image_edit' or ('qwen' in d['name'].lower() and 'edit' in d['name'].lower())]
    h3_models = _diff_ready('minimax_h3_fl2va')
    wan_i2v = _diff_ready('wan_i2v')
    wan_ti2v = _diff_ready('wan_ti2v')
    wan_cam = [d['name'] for d in diffs if d.get('family') == 'wan_camera' or ('wan' in d['name'].lower() and 'camera' in d['name'].lower())]
    ltx_models = [d['name'] for d in diffs if 'ltx' in d['name'].lower()] + [c for c in ckpts if 'ltx' in c.lower()]
    ace_models = _audio_match('ace-step', 'ace-music', 'heartmula', 'yue2', 'minimax-music', 'stable-audio')
    sfx_models = _audio_match('moss-soundeffect', 'controlfoley')
    chatter_models = _audio_match('chatterbox')
    kokoro_models = _audio_match('kokoro', 'omnivoice', 'moss-voice')
    kimodo_ok = _py_ready('kimodo')
    whisper_ok = _py_ready('whisper')
    ace_exe_ok = False
    try:
        em.ace_executable()
        ace_exe_ok = True
    except Exception:
        pass
    t2_info = comfyui.detect_trellis2_nodes(timeout=1.0) if check_live else {'installed': False, 'disk_found': False}

    adapters = [
        EngineAdapter(
            id='ollama', name='Ollama (Qwen / Llama LLM)', category='reasoning', runtime='ollama',
            vram_gb=6.5, disk_gb_est=5.2, license='Apache-2.0 (Qwen3) / Engine MIT', commercial_ok='yes',
            installed=bool(shutil.which('ollama')), online=ol_online, ready=bool(ol_online or shutil.which('ollama')),
            models_found=ol_models, notes='Plans scripts, shot lists, storyboards & prompt polish. Never manages VRAM directly.',
        ),
        EngineAdapter(
            id='krea2', name='Krea 2 Turbo', category='image', runtime='comfyui',
            vram_gb=11.5, disk_gb_est=24.0, license='Check Krea model card before commercial release', commercial_ok='review',
            installed=bool(krea_models), online=cf_online, ready=bool(krea_models),
            models_found=krea_models, fallbacks=['sdxl', 'z_image'], ue_asset_class='concept_art',
        ),
        EngineAdapter(
            id='z_image', name='Z-Image Turbo', category='image', runtime='comfyui',
            vram_gb=9.5, disk_gb_est=12.0, license='Apache-2.0 / Check checkpoint card', commercial_ok='review',
            installed=bool(zimg_models), online=cf_online, ready=bool(zimg_models),
            models_found=zimg_models, fallbacks=['sdxl'], ue_asset_class='concept_art',
        ),
        EngineAdapter(
            id='sdxl', name='SDXL Checkpoints (Face-Lock / LoRA)', category='image', runtime='comfyui',
            vram_gb=7.5, disk_gb_est=6.5, license='CreativeML Open RAIL++-M (verify fine-tune cards)', commercial_ok='conditional',
            installed=bool(ckpts), online=cf_online, ready=bool(ckpts),
            models_found=ckpts, fallbacks=['z_image'], ue_asset_class='concept_art',
            notes='Best for Character DNA + LoRA face/costume consistency.',
        ),
        EngineAdapter(
            id='flux', name='FLUX / FLUX.2 Klein', category='image', runtime='comfyui',
            vram_gb=12.0, disk_gb_est=18.0, license='FLUX Dev is non-commercial; Schnell/Klein vary', commercial_ok='conditional',
            installed=bool(flux_models), online=cf_online, ready=bool(flux_models),
            models_found=flux_models, fallbacks=['krea2', 'sdxl'], ue_asset_class='concept_art',
            notes='Not installed on disk yet. Use Krea 2 / SDXL unless approved for download.',
        ),
        EngineAdapter(
            id='qwen_edit', name='Qwen Image Edit', category='image_edit', runtime='comfyui',
            vram_gb=11.0, disk_gb_est=16.0, license='Apache-2.0 (verify specific checkpoint)', commercial_ok='review',
            installed=bool(qwen_edit), online=cf_online, ready=bool(qwen_edit),
            models_found=qwen_edit, fallbacks=['sdxl'], ue_asset_class='concept_art',
            notes='Not installed on disk. Edit fallback routes through SDXL img2img/ControlNet.',
        ),
        EngineAdapter(
            id='minimax_h3', name='MiniMax H3 (Video + Native Audio)', category='video', runtime='comfyui',
            vram_gb=14.0, disk_gb_est=22.0, license='Check MiniMax H3 weights license before shipping', commercial_ok='review',
            installed=bool(h3_models), online=cf_online, ready=bool(h3_models),
            models_found=h3_models, fallbacks=['wan_i2v', 'wan_ti2v'], ue_asset_class='reference_video',
            notes='Best local T2V/I2V with synchronized audio. Reference/cinematic video (NOT mocap).',
        ),
        EngineAdapter(
            id='wan_i2v', name='Wan 2.2 I2V (14B FP8)', category='video', runtime='comfyui',
            vram_gb=13.0, disk_gb_est=28.0, license='Apache-2.0 (Wan 2.2)', commercial_ok='yes',
            installed=bool(wan_i2v), online=cf_online, ready=bool(wan_i2v),
            models_found=wan_i2v, fallbacks=['wan_ti2v'], ue_asset_class='reference_video',
            notes='Ideal for animating keyframes into multi-shot clips. Reference video (NOT mocap).',
        ),
        EngineAdapter(
            id='wan_ti2v', name='Wan 2.2 TI2V (5B FP16)', category='video', runtime='comfyui',
            vram_gb=9.5, disk_gb_est=10.0, license='Apache-2.0 (Wan 2.2)', commercial_ok='yes',
            installed=bool(wan_ti2v), online=cf_online, ready=bool(wan_ti2v),
            models_found=wan_ti2v, fallbacks=[], ue_asset_class='reference_video',
            notes='Low-VRAM fallback video model for OOM recovery.',
        ),
        EngineAdapter(
            id='ltx', name='LTX Video', category='video', runtime='comfyui',
            vram_gb=11.0, disk_gb_est=14.0, license='LTX Community License (check revenue threshold)', commercial_ok='conditional',
            installed=bool(ltx_models or _py_ready('ltx')), online=cf_online, ready=bool(ltx_models or _py_ready('ltx')),
            models_found=ltx_models, fallbacks=['wan_i2v', 'wan_ti2v'], ue_asset_class='reference_video',
            notes='Not installed on disk. Wan 2.2 / MiniMax H3 already cover local video.',
        ),
        EngineAdapter(
            id='wan_camera', name='Wan Camera Control', category='camera_control', runtime='comfyui',
            vram_gb=13.5, disk_gb_est=6.0, license='Apache-2.0 / Check LoRA card', commercial_ok='review',
            installed=bool(wan_cam), online=cf_online, ready=bool(wan_cam),
            models_found=wan_cam, fallbacks=['wan_i2v'], ue_asset_class='reference_video',
            notes='No dedicated camera-control weights installed; camera moves use prompt guidance.',
        ),
        EngineAdapter(
            id='kimodo', name='NVIDIA Kimodo (Skeletal Motion)', category='animation', runtime='kimodo',
            vram_gb=12.0, disk_gb_est=18.0, license='NVIDIA Open Model / Check Kimodo + Llama-3 terms', commercial_ok='review',
            installed=kimodo_ok, online=kimodo_ok, ready=kimodo_ok,
            models_found=['Kimodo-SOMA-RP-v1.2 (offline cache)'] if kimodo_ok else [],
            fallbacks=[], ue_asset_class='skeletal_motion',
            notes='Generates real skeletal motion data (BVH/NPZ -> Blender FBX). Distinct from AI video.',
        ),
        EngineAdapter(
            id='ace_music', name='ACE Music / ACE-Step / HeartMuLa / YuE2', category='music', runtime='ace',
            vram_gb=8.0, disk_gb_est=39.0, license='Apache-2.0 / Check individual GGUF model cards', commercial_ok='conditional',
            installed=bool(ace_models), online=ace_exe_ok, ready=bool(ace_models and ace_exe_ok),
            models_found=ace_models, fallbacks=[], ue_asset_class='audio_ost',
        ),
        EngineAdapter(
            id='sfx', name='MOSS SoundEffect / ControlFoley', category='sfx', runtime='ace',
            vram_gb=7.0, disk_gb_est=13.5, license='Check model card before commercial game shipping', commercial_ok='review',
            installed=bool(sfx_models), online=ace_exe_ok, ready=bool(sfx_models and ace_exe_ok),
            models_found=sfx_models, fallbacks=['ace_music'], ue_asset_class='audio_sfx',
        ),
        EngineAdapter(
            id='chatterbox', name='Chatterbox TTS (audio.cpp GGUF)', category='voice', runtime='ace',
            vram_gb=4.0, disk_gb_est=1.2, license='MIT (Chatterbox)', commercial_ok='yes',
            installed=bool(chatter_models), online=ace_exe_ok, ready=bool(chatter_models and ace_exe_ok),
            models_found=chatter_models, fallbacks=['kokoro'], ue_asset_class='voice_line',
            notes='Note: Chatterbox requires a speaker reference audio clip.',
        ),
        EngineAdapter(
            id='kokoro', name='Kokoro / OmniVoice / MOSS VoiceGen', category='voice', runtime='kokoro',
            vram_gb=3.0, disk_gb_est=6.5, license='Apache-2.0 (Kokoro 82M)', commercial_ok='yes',
            installed=bool(kokoro_models or _py_ready('kokoro')), online=bool(_py_ready('kokoro') or ace_exe_ok),
            ready=bool(_py_ready('kokoro') or (kokoro_models and ace_exe_ok)),
            models_found=kokoro_models, fallbacks=['chatterbox'], ue_asset_class='voice_line',
        ),
        EngineAdapter(
            id='whisper', name='Faster Whisper (Transcription / SRT)', category='transcription', runtime='whisper',
            vram_gb=2.5, disk_gb_est=1.5, license='MIT', commercial_ok='yes',
            installed=whisper_ok, online=whisper_ok, ready=whisper_ok,
            models_found=['faster-whisper runtime'] if whisper_ok else [],
            ue_asset_class='subtitle',
            notes='Install via Tools & Models if not yet set up.',
        ),
        EngineAdapter(
            id='trellis2', name='ComfyUI-Trellis2 (Image -> 3D GLB)', category='3d', runtime='comfyui',
            vram_gb=12.0, disk_gb_est=17.5, license='MIT (TRELLIS.2) / Check DINOv3 license', commercial_ok='conditional',
            installed=bool(t2_info.get('installed') or t2_info.get('disk_found')),
            online=bool(t2_info.get('installed')),
            ready=bool(t2_info.get('installed')),
            models_found=['TRELLIS.2-4B'] if t2_info.get('installed') or t2_info.get('disk_found') else [],
            ue_asset_class='mesh_3d',
            notes='Needs cp313 wheels + DINOv3 weights before live execution.',
        ),
        EngineAdapter(
            id='ffmpeg', name='FFmpeg (Assembly, Transitions, Audio Mix)', category='video_post', runtime='ffmpeg',
            vram_gb=0.0, disk_gb_est=0.2, license='LGPL/GPL build (check distro for commercial packaging)', commercial_ok='yes',
            installed=bool(ffmpeg_path), online=bool(ffmpeg_path), ready=bool(ffmpeg_path),
            models_found=[ffmpeg_path] if ffmpeg_path else [],
            ue_asset_class='final_video',
        ),
        EngineAdapter(
            id='blender', name='Blender (FBX Retargeting)', category='dcc', runtime='blender',
            vram_gb=0.0, disk_gb_est=0.8, license='GPL-2.0+ (tool only; outputs are yours)', commercial_ok='yes',
            installed=bool(blender_path), online=bool(blender_path), ready=bool(blender_path),
            models_found=[blender_path] if blender_path else [],
            ue_asset_class='skeletal_motion',
        ),
    ]
    return [a.to_dict() for a in adapters]


def select_best_adapter(
    category: str,
    *,
    profile: str = 'production',
    has_character_lock: bool = False,
    has_first_frame: bool = False,
    scan: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Pick the best ready local adapter for a task category and hardware profile."""
    adapters = {a['id']: a for a in audit_engines(scan=scan, check_live=False)}
    prof = normalize_profile(profile)

    if category == 'image':
        order = ['sdxl', 'krea2', 'z_image'] if has_character_lock else (
            ['z_image', 'krea2', 'sdxl'] if prof == 'draft' else ['krea2', 'sdxl', 'z_image']
        )
    elif category == 'video':
        if has_first_frame:
            order = ['wan_ti2v', 'wan_i2v', 'minimax_h3'] if prof == 'draft' else ['minimax_h3', 'wan_i2v', 'wan_ti2v']
        else:
            order = ['wan_ti2v', 'minimax_h3', 'wan_i2v'] if prof == 'draft' else ['minimax_h3', 'wan_ti2v', 'wan_i2v']
    elif category == 'music':
        order = ['ace_music']
    elif category == 'sfx':
        order = ['sfx', 'ace_music']
    elif category == 'voice':
        order = ['kokoro', 'chatterbox']
    elif category == 'animation':
        order = ['kimodo']
    elif category == 'transcription':
        order = ['whisper']
    elif category == '3d':
        order = ['trellis2']
    elif category == 'video_post':
        order = ['ffmpeg']
    else:
        return None

    for aid in order:
        ad = adapters.get(aid)
        if ad and ad['ready']:
            return ad
    return adapters.get(order[0]) if order else None


def resolve_fallback(adapter_id: str, scan: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Return the first ready lower-VRAM fallback adapter after OOM or failure."""
    adapters = {a['id']: a for a in audit_engines(scan=scan, check_live=False)}
    cur = adapters.get(adapter_id)
    if not cur:
        return None
    for fb in cur.get('fallbacks', []):
        cand = adapters.get(fb)
        if cand and cand['ready']:
            return cand
    return None
