"""Deterministic multi-step workflow orchestrator for Atelier AI.

Splits compound prompts (e.g. "Generate a character, animate her walking and add
background music") into sequential stages executed under the existing GPU/VRAM
resource manager:

    Image (Stage 1) -> Video I2V using Stage 1 output (Stage 2) -> Music/SFX (Stage 3) -> ffmpeg mux (Stage 4)

The LLM never touches GPU memory directly; each stage goes through core.runner's
deterministic _preflight_vram() guard before executing.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import character_bridge, comfyui, core, engine_manager as em, local_models, router

QUALITY_PROFILES = ('fast', 'balanced', 'quality')

_VIDEO_CLAUSE_RE = re.compile(
    r'\b(animate(?:\s+(?:her|him|it|them|this))?|turn\s+(?:it|her|him)\s+into\s+a?\s*video|make\s+(?:it|her|him)\s+(?:walk|run|move|dance|wave|blink|breathe)|video\s+of)\b',
    re.I,
)
_MUSIC_CLAUSE_RE = re.compile(
    r'\b(add\s+(?:a\s+)?(?:background\s+)?(?:music|soundtrack|ost|song|beat|audio|sfx|sound\s*effects?)|compose\s+(?:a\s+)?(?:music|track|song|ost)|background\s+(?:music|soundtrack|ost|score)|with\s+(?:background\s+)?(?:music|soundtrack|ost|song))\b',
    re.I,
)
_IMAGE_CLAUSE_RE = re.compile(
    r'\b(?:generate|create|draw|render|make|design|paint)\s+(?!(?:an?|the|some)?\s*(?:short\s+|cinematic\s+|dark\s+|epic\s+|fast\s+)?(?:video|clip|animation|movie|music|song|track|ost|soundtrack|beat|audio|sfx|sound\s*effects?)\b)\S+',
    re.I,
)
_NON_IMAGE_MEDIA_RE = re.compile(
    r'^\s*(?:generate|create|make|render|produce|compose)\s+(?:an?\s+|the\s+|some\s+)?(?:short\s+|cinematic\s+|dark\s+|epic\s+)?(?:video|clip|animation|movie|music|song|track|ost|soundtrack|beat|audio|sfx|sound\s*effects?)\b',
    re.I,
)


def normalize_quality(quality: str | None) -> str:
    q = str(quality or 'balanced').strip().lower()
    return q if q in QUALITY_PROFILES else 'balanced'


def detect_pipeline(prompt: str) -> list[dict[str, str]] | None:
    """Return ordered stage descriptors if prompt asks for 2+ chained modalities, else None."""
    text = (prompt or '').strip()
    if len(text) < 12:
        return None
    vid_m = _VIDEO_CLAUSE_RE.search(text)
    mus_m = _MUSIC_CLAUSE_RE.search(text)
    has_vid = bool(vid_m)
    has_mus = bool(mus_m)

    # Guard against single-intent phrases like "create a video of rain" or "make a song"
    first_cut = min([m.start() for m in (vid_m, mus_m) if m], default=len(text))
    prefix = text[:first_cut].strip(' ,;.-')
    has_img = bool(prefix) and bool(_IMAGE_CLAUSE_RE.search(prefix)) and not bool(_NON_IMAGE_MEDIA_RE.search(text))

    # Only chain when 2+ distinct media actions are requested in one sentence.
    active_count = sum((has_img, has_vid, has_mus))
    if active_count < 2:
        return None

    base_subject = prefix or text

    stages: list[dict[str, str]] = []
    if has_img:
        stages.append({'kind': 'image', 'label': 'Generate Image', 'prompt': base_subject, 'status': 'pending'})
    if has_vid:
        if mus_m and vid_m and mus_m.start() > vid_m.start():
            vid_prompt = text[vid_m.start():mus_m.start()].strip(' ,;.-')
        elif vid_m:
            vid_prompt = text[vid_m.start():].strip(' ,;.-')
        else:
            vid_prompt = f'subtle natural motion, {base_subject}'
        vid_prompt = re.sub(r'\s+(?:and|then)\s*$', '', vid_prompt, flags=re.I).strip()
        stages.append({'kind': 'video', 'label': 'Animate Video', 'prompt': f'{vid_prompt}, {base_subject}', 'status': 'pending'})
    if has_mus:
        mus_prompt = text[mus_m.start():].strip(' ,;.-') if mus_m else f'cinematic background music for {base_subject}'
        mus_prompt = re.sub(r'^(?:and\s+)?(?:add|with)\s+', '', mus_prompt, flags=re.I).strip()
        stages.append({'kind': 'music', 'label': 'Compose Audio', 'prompt': mus_prompt or 'cinematic ambient background music', 'status': 'pending'})
    if has_vid and has_mus:
        stages.append({'kind': 'mux', 'label': 'Merge Video + Audio', 'prompt': 'ffmpeg mux', 'status': 'pending'})
    return stages if len(stages) >= 2 else None


def _ensure_table() -> None:
    with core.connect() as c:
        c.execute('''
            CREATE TABLE IF NOT EXISTS pipelines(
                id TEXT PRIMARY KEY,
                chat_id TEXT NOT NULL,
                prompt TEXT NOT NULL,
                quality TEXT NOT NULL DEFAULT 'balanced',
                status TEXT NOT NULL DEFAULT 'running',
                stages TEXT NOT NULL DEFAULT '[]',
                final_asset_id TEXT,
                error TEXT,
                created TEXT NOT NULL,
                updated TEXT NOT NULL
            )
        ''')


def get_pipeline(pid: str) -> dict[str, Any] | None:
    _ensure_table()
    with core.connect() as c:
        r = c.execute('SELECT * FROM pipelines WHERE id=?', (pid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    try:
        d['stages'] = json.loads(d['stages'])
    except Exception:
        d['stages'] = []
    return d


def list_pipelines(chat_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    _ensure_table()
    with core.connect() as c:
        if chat_id:
            rows = c.execute('SELECT * FROM pipelines WHERE chat_id=? ORDER BY created DESC LIMIT ?', (chat_id, min(limit, 100))).fetchall()
        else:
            rows = c.execute('SELECT * FROM pipelines ORDER BY created DESC LIMIT ?', (min(limit, 100),)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['stages'] = json.loads(d['stages'])
        except Exception:
            d['stages'] = []
        out.append(d)
    return out


def _save_pipeline(pid: str, status: str, stages: list[dict[str, Any]], final_asset_id: str | None = None, error: str | None = None) -> None:
    with core.connect() as c:
        c.execute(
            'UPDATE pipelines SET status=?, stages=?, final_asset_id=?, error=?, updated=? WHERE id=?',
            (status, json.dumps(stages), final_asset_id, error, core.now(), pid),
        )


def _wait_for_job(jid: str, timeout_s: float = 900.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        j = core.job(jid)
        if not j:
            raise RuntimeError(f'Job {jid} disappeared')
        if j['status'] in {'completed', 'failed', 'cancelled', 'interrupted'}:
            return j
        time.sleep(1.0)
    raise TimeoutError(f'Job {jid} timed out after {int(timeout_s)}s')


def _find_job_asset(jid: str, ext_group: set[str] | None = None) -> dict[str, Any] | None:
    for a in core.asset_list(limit=200):
        try:
            meta = json.loads(a.get('metadata') or '{}')
        except Exception:
            meta = {}
        if meta.get('job_id') == jid:
            if not ext_group or Path(a['stored_path']).suffix.lower() in ext_group:
                return a
    return None


def _mux_video_audio(video_path: Path, audio_path: Path, out_path: Path) -> Path:
    ff = shutil.which('ffmpeg')
    if not ff:
        raise RuntimeError('ffmpeg not found on PATH — cannot merge video and audio')
    no_win = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    cmd = [
        ff, '-y', '-nostdin', '-v', 'error',
        '-i', str(video_path),
        '-i', str(audio_path),
        '-map', '0:v:0', '-map', '1:a:0',
        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
        '-shortest', str(out_path),
    ]
    subprocess.run(cmd, check=True, timeout=180, capture_output=True, creationflags=no_win)
    return out_path


def _execute_pipeline(
    pid: str,
    chat_id: str,
    stages: list[dict[str, Any]],
    quality: str,
    profile_id: str | None,
    checkpoint: str | None,
    use_loras: bool,
    seed: int | None,
) -> None:
    last_image_asset: dict[str, Any] | None = None
    last_video_asset: dict[str, Any] | None = None
    last_audio_asset: dict[str, Any] | None = None
    final_asset_id: str | None = None

    try:
        for st in stages:
            kind = st['kind']
            st['status'] = 'running'
            _save_pipeline(pid, 'running', stages, final_asset_id)

            if kind == 'image':
                upscale = quality == 'quality'
                r = router.handle_chat_turn(
                    chat_id,
                    st['prompt'],
                    mode='character' if profile_id else 'image',
                    profile_id=profile_id,
                    checkpoint=checkpoint,
                    use_loras=use_loras,
                    upscale=upscale,
                    seed=seed,
                )
                job = r.get('job')
                if not job:
                    raise RuntimeError(r.get('assistant_message', {}).get('content') or 'Image stage could not start')
                st['job_id'] = job['id']
                _save_pipeline(pid, 'running', stages, final_asset_id)
                done = _wait_for_job(job['id'])
                if done['status'] != 'completed':
                    raise RuntimeError(done.get('error') or f'Image stage {done["status"]}')
                last_image_asset = _find_job_asset(job['id'], {'.png', '.jpg', '.jpeg', '.webp'})
                if last_image_asset:
                    st['asset_id'] = last_image_asset['id']
                    final_asset_id = last_image_asset['id']

            elif kind == 'video':
                if not comfyui.status(timeout=2.0).get('online'):
                    raise RuntimeError('ComfyUI is offline for video animation stage')
                scan = local_models.scan()
                h3 = next((d for d in scan['models'].get('diffusion_models', []) if d.get('family') == 'minimax_h3_fl2va' and d.get('ready')), None)
                use_seed = seed if seed is not None else int(time.time() * 1000) % 2147483647
                if h3:
                    te_name = next((t['name'] for t in scan['models'].get('text_encoders', []) if 'qwen3vl_32b_minimax_h3' in t['name'].lower()), 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors')
                    vvae_name = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_video_vae' in v['name'].lower()), 'minimax_h3_video_vae_int8_convrot.safetensors')
                    avae_name = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_audio_vae' in v['name'].lower()), 'minimax_h3_audio_vae_fp32.safetensors')
                    turbo_name = next((l['name'] for l in scan['models'].get('loras', []) if 'minimax_h3_fl2v_turbo_8step' in l['name'].lower()), None)
                    wf = character_bridge.build_minimax_h3_workflow(
                        prompt=st['prompt'],
                        unet_name=str(h3['name']).replace('\\', '/').lstrip('/'),
                        clip_name=str(te_name).replace('\\', '/').lstrip('/'),
                        video_vae_name=str(vvae_name).replace('\\', '/').lstrip('/'),
                        audio_vae_name=str(avae_name).replace('\\', '/').lstrip('/'),
                        turbo_lora_name=str(turbo_name).replace('\\', '/').lstrip('/') if turbo_name else None,
                        use_turbo_8step=bool(turbo_name and quality != 'quality'),
                        use_first_frame=last_image_asset is not None,
                        length=73 if quality == 'fast' else 124,
                        seed=use_seed,
                    )
                else:
                    wf = character_bridge.build_wan_i2v_workflow(
                        prompt=st['prompt'],
                        length=33 if quality == 'fast' else 49,
                        seed=use_seed,
                        use_lightx2v_4step=quality != 'quality',
                    )
                payload: dict[str, Any] = {'workflow': wf, 'params': {'seed': use_seed}}
                if last_image_asset:
                    payload['asset_id'] = last_image_asset['id']
                job = core.runner.enqueue('comfyui', payload)
                st['job_id'] = job['id']
                _save_pipeline(pid, 'running', stages, final_asset_id)
                done = _wait_for_job(job['id'])
                if done['status'] != 'completed':
                    raise RuntimeError(done.get('error') or f'Video stage {done["status"]}')
                last_video_asset = _find_job_asset(job['id'], {'.mp4', '.webm', '.mov', '.mkv'})
                if last_video_asset:
                    st['asset_id'] = last_video_asset['id']
                    final_asset_id = last_video_asset['id']

            elif kind == 'music':
                em.ace_executable()
                scan_a = local_models.scan()
                audio_ggufs = scan_a['models'].get('audio.cpp', [])
                job_payload: dict[str, Any] = {'prompt': st['prompt'], 'acknowledge_dependencies': True}
                if audio_ggufs:
                    low_p = st['prompt'].lower()
                    if any(k in low_p for k in ('sfx', 'sound effect', 'foley', 'footstep', 'explosion', 'thunder')):
                        job_payload['audiocpp_recipe'] = 'moss-sfx'
                    else:
                        job_payload['audiocpp_recipe'] = 'flash-q4'
                else:
                    job_payload['duration'] = 20 if quality == 'fast' else 30
                job = core.runner.enqueue('ace', job_payload)
                st['job_id'] = job['id']
                _save_pipeline(pid, 'running', stages, final_asset_id)
                done = _wait_for_job(job['id'])
                if done['status'] != 'completed':
                    raise RuntimeError(done.get('error') or f'Music stage {done["status"]}')
                last_audio_asset = _find_job_asset(job['id'], {'.wav', '.mp3', '.flac', '.ogg', '.m4a'})
                if last_audio_asset:
                    st['asset_id'] = last_audio_asset['id']
                    if not last_video_asset:
                        final_asset_id = last_audio_asset['id']

            elif kind == 'mux':
                if not last_video_asset or not last_audio_asset:
                    raise RuntimeError('Mux stage needs both a video and an audio output')
                out_dir = core.DATA / 'exports' / f'pipe_{pid[:8]}'
                out_dir.mkdir(parents=True, exist_ok=True)
                out_mp4 = out_dir / 'final_with_audio.mp4'
                _mux_video_audio(Path(last_video_asset['stored_path']), Path(last_audio_asset['stored_path']), out_mp4)
                mux_asset, _ = core.register(
                    str(out_mp4),
                    name=f'pipeline_{pid[:8]}_final.mp4',
                    kind='video',
                    source='orchestrator-mux',
                    metadata={'pipeline_id': pid, 'video_asset': last_video_asset['id'], 'audio_asset': last_audio_asset['id']},
                )
                st['asset_id'] = mux_asset['id']
                final_asset_id = mux_asset['id']

            st['status'] = 'completed'
            _save_pipeline(pid, 'running', stages, final_asset_id)

        _save_pipeline(pid, 'completed', stages, final_asset_id)
    except Exception as exc:
        for st in stages:
            if st.get('status') == 'running':
                st['status'] = 'failed'
                st['error'] = str(exc)
        _save_pipeline(pid, 'failed', stages, final_asset_id, str(exc))


def start_pipeline(
    chat_id: str,
    prompt: str,
    stages: list[dict[str, str]],
    *,
    quality: str = 'balanced',
    profile_id: str | None = None,
    checkpoint: str | None = None,
    use_loras: bool = True,
    seed: int | None = None,
) -> dict[str, Any]:
    _ensure_table()
    q = normalize_quality(quality)
    pid = str(uuid.uuid4())
    ts = core.now()
    user_msg = core.add_message(chat_id, 'user', prompt, {'mode': 'pipeline', 'quality': q})
    with core.connect() as c:
        c.execute(
            'INSERT INTO pipelines(id, chat_id, prompt, quality, status, stages, created, updated) VALUES (?,?,?,?,?,?,?,?)',
            (pid, chat_id, prompt, q, 'running', json.dumps(stages), ts, ts),
        )
    plan_txt = ' → '.join(s['label'] for s in stages)
    assistant_msg = core.add_message(
        chat_id,
        'assistant',
        f'Running multi-step pipeline (**{q.title()}** mode): **{plan_txt}**…',
        {'intent': 'pipeline', 'status': 'running', 'pipeline_id': pid, 'chips': ['Orchestrator', f'{len(stages)} steps', q.title()]},
    )
    threading.Thread(
        target=_execute_pipeline,
        args=(pid, chat_id, stages, q, profile_id, checkpoint, use_loras, seed),
        name=f'pipeline-{pid[:8]}',
        daemon=True,
    ).start()
    return {
        'user_message': user_msg,
        'assistant_message': assistant_msg,
        'pipeline': get_pipeline(pid),
        'intent': 'pipeline',
    }
