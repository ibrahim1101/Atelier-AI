"""Autonomous AI Director & Cinematic Production Engine for Atelier AI.

Independently implements the multi-shot film/game-trailer production architecture
inspired by MIT-licensed open-higgsfield-skills (video-director, story bible,
shot list, continuity, Draft/Production/Max profiles, FFmpeg assembly), using
Atelier AI's own local SQLite persistence, Ollama planner, ComfyUI/ACE/Kimodo
adapters, and centralized VRAM resource manager.

Honesty rule:
  - AI video shots are tagged `ue_asset_class='reference_video'` (NOT mocap).
  - Skeletal animation assets (`ue_asset_class='skeletal_motion'`) come ONLY from
    motion engines like NVIDIA Kimodo + Blender FBX retargeting.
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

from . import adapters, character_bridge, comfyui, core, engine_manager as em, local_models, ollama, resource_manager, router

_DIRECTOR_INTENT_RE = re.compile(
    r'\b('
    r'trailer|teaser|cutscene|short\s+film|cinematic\s+(?:video|trailer|sequence|scene)|'
    r'storyboard|shot\s+list|fight\s+sequence|action\s+sequence|opening\s+cinematic|'
    r'character\s+introduction|complete\s+animated\s+video|turn\s+this\s+storyboard|'
    r'(?:\d+)\s*[- ]?(?:sec|second|min|minute)s?\s+(?:cinematic|trailer|video|cutscene|short)|'
    r'slumdawg\s+(?:trailer|cutscene|teaser|intro|cinematic)|'
    r'with\s+camera\s+movement.*(?:music|dialogue)|'
    r'background\s+music\s+and\s+dialogue'
    r')\b',
    re.I,
)

_NUMBER_WORDS = {
    'one': 1, 'first': 1, '1st': 1,
    'two': 2, 'second': 2, '2nd': 2,
    'three': 3, 'third': 3, '3rd': 3,
    'four': 4, 'fourth': 4, '4th': 4,
    'five': 5, 'fifth': 5, '5th': 5,
    'six': 6, 'sixth': 6, '6th': 6,
    'seven': 7, 'eighth': 8, 'eight': 8,
}


def ensure_tables() -> None:
    with core.connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS productions(
            id TEXT PRIMARY KEY,
            chat_id TEXT,
            title TEXT NOT NULL,
            prompt TEXT NOT NULL,
            project_mode TEXT NOT NULL DEFAULT 'cinematic',
            profile TEXT NOT NULL DEFAULT 'production',
            style_bible TEXT NOT NULL DEFAULT '{}',
            character_ids TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'planned',
            music_prompt TEXT NOT NULL DEFAULT '',
            music_asset_id TEXT,
            subtitle_asset_id TEXT,
            final_asset_id TEXT,
            storage_est TEXT NOT NULL DEFAULT '{}',
            logs TEXT NOT NULL DEFAULT '[]',
            error TEXT,
            created TEXT NOT NULL,
            updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS production_shots(
            id TEXT PRIMARY KEY,
            production_id TEXT NOT NULL,
            shot_index INTEGER NOT NULL,
            title TEXT NOT NULL,
            visual_prompt TEXT NOT NULL,
            camera_movement TEXT NOT NULL DEFAULT 'slow push-in',
            lighting TEXT NOT NULL DEFAULT 'cinematic moody lighting',
            costume TEXT NOT NULL DEFAULT '',
            duration_sec REAL NOT NULL DEFAULT 4.0,
            dialogue TEXT NOT NULL DEFAULT '',
            sfx_prompt TEXT NOT NULL DEFAULT '',
            ue_asset_class TEXT NOT NULL DEFAULT 'reference_video',
            seed INTEGER NOT NULL DEFAULT 0,
            keyframe_asset_id TEXT,
            video_asset_id TEXT,
            voice_asset_id TEXT,
            sfx_asset_id TEXT,
            status TEXT NOT NULL DEFAULT 'planned',
            error TEXT,
            updated TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_prod_shots ON production_shots(production_id, shot_index);
        ''')


def is_director_request(prompt: str) -> bool:
    text = (prompt or '').strip()
    if len(text) < 12:
        return False
    return bool(_DIRECTOR_INTENT_RE.search(text))


def _parse_shot_number(text: str) -> int | None:
    m = re.search(r'\bshot\s+(?:#)?(\d+|one|two|three|four|five|six|seven|eight|first|second|third|fourth|fifth|sixth|1st|2nd|3rd|4th|5th|6th)\b', text, re.I)
    if not m:
        return None
    tok = m.group(1).lower()
    if tok.isdigit():
        return int(tok)
    return _NUMBER_WORDS.get(tok)


def detect_followup_command(prompt: str) -> dict[str, Any] | None:
    """Detect natural-language edit commands targeting the active production in chat."""
    text = (prompt or '').strip()
    low = text.lower()
    if not text:
        return None

    shot_num = _parse_shot_number(text)
    if re.search(r'\b(replace|change|swap|update)\b.*\b(background\s+)?(music|soundtrack|ost|score)\b', low):
        m = re.search(r'\b(?:with|to)\s+(.+)$', text, re.I)
        return {'action': 'replace_music', 'music_prompt': (m.group(1).strip(' .') if m else text)}

    if re.search(r'\bextend\b.*\b(scene|shot|video|clip)\b', low):
        sec_m = re.search(r'(\d+(?:\.\d+)?)\s*(?:s|sec|second)', low)
        return {'action': 'extend_shot', 'shot_index': shot_num or 1, 'add_sec': float(sec_m.group(1)) if sec_m else 5.0}

    if re.search(r'\b(keep\s+the\s+character|same\s+character|character\s+identical)\b', low) and re.search(r'\b(costume|outfit|clothes|armor|dress|suit)\b', low):
        m = re.search(r'\b(?:to|into|with)\s+(.+)$', text, re.I)
        return {'action': 'change_costume', 'shot_index': shot_num or 1, 'costume': (m.group(1).strip(' .') if m else text)}

    if re.search(r'\bcamera\b.*\b(slower|faster|closer|wider|pan|dolly|orbit|zoom|static|handheld)\b', low):
        move = 'very slow cinematic dolly' if 'slower' in low else ('fast dynamic tracking shot' if 'faster' in low else text)
        return {'action': 'update_camera', 'shot_index': shot_num or 1, 'camera_movement': move}

    if re.search(r'\b(regenerate|redo|rerender|re-render|remake|update|fix)\b', low) and shot_num is not None:
        m = re.search(r'\b(?:with|to|in)\s+(.+)$', text, re.I)
        return {'action': 'regenerate_shot', 'shot_index': shot_num, 'note': (m.group(1).strip(' .') if m else text)}

    return None


def _append_log(prod_id: str, msg: str) -> None:
    with core.connect() as c:
        r = c.execute('SELECT logs FROM productions WHERE id=?', (prod_id,)).fetchone()
        if not r:
            return
        try:
            logs = json.loads(r['logs'])
        except Exception:
            logs = []
        logs.append(f'[{core.now()}] {msg}')
        logs = logs[-200:]
        c.execute('UPDATE productions SET logs=?, updated=? WHERE id=?', (json.dumps(logs), core.now(), prod_id))


def _row_to_production(row: Any, shots: list[Any] | None = None) -> dict[str, Any]:
    d = dict(row)
    for k in ('style_bible', 'character_ids', 'storage_est', 'logs'):
        try:
            d[k] = json.loads(d[k])
        except Exception:
            d[k] = {} if k in {'style_bible', 'storage_est'} else []
    if shots is not None:
        d['shots'] = [dict(s) for s in shots]
    return d


def get_production(prod_id: str) -> dict[str, Any] | None:
    ensure_tables()
    with core.connect() as c:
        r = c.execute('SELECT * FROM productions WHERE id=?', (prod_id,)).fetchone()
        if not r:
            return None
        shots = c.execute('SELECT * FROM production_shots WHERE production_id=? ORDER BY shot_index ASC', (prod_id,)).fetchall()
    return _row_to_production(r, shots)


def list_productions(chat_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        if chat_id:
            rows = c.execute('SELECT * FROM productions WHERE chat_id=? ORDER BY created DESC LIMIT ?', (chat_id, min(limit, 100))).fetchall()
        else:
            rows = c.execute('SELECT * FROM productions ORDER BY created DESC LIMIT ?', (min(limit, 100),)).fetchall()
        out = []
        for r in rows:
            shots = c.execute('SELECT * FROM production_shots WHERE production_id=? ORDER BY shot_index ASC', (r['id'],)).fetchall()
            out.append(_row_to_production(r, shots))
    return out


def delete_production(prod_id: str) -> bool:
    ensure_tables()
    with core.connect() as c:
        c.execute('DELETE FROM production_shots WHERE production_id=?', (prod_id,))
        cur = c.execute('DELETE FROM productions WHERE id=?', (prod_id,))
        return cur.rowcount > 0


def _default_duration_from_prompt(prompt: str) -> int:
    m = re.search(r'(\d+)\s*[- ]?(?:sec|second)', prompt, re.I)
    if m:
        return max(8, min(120, int(m.group(1))))
    m2 = re.search(r'(\d+)\s*[- ]?(?:min|minute)', prompt, re.I)
    if m2:
        return max(15, min(120, int(m2.group(1)) * 60))
    return 20


def _fallback_plan(prompt: str, project_mode: str, character_ids: list[str]) -> dict[str, Any]:
    """Deterministic local production plan used when Ollama is offline or invalid."""
    total_sec = _default_duration_from_prompt(prompt)
    shot_count = max(3, min(6, round(total_sec / 5))) if total_sec >= 15 else 3
    dur_each = round(total_sec / shot_count, 1)
    is_slum = project_mode == 'slumdawg' or 'slumdawg' in prompt.lower()
    is_fight = 'fight' in prompt.lower() or 'combat' in prompt.lower()
    is_rain = 'rain' in prompt.lower() or 'night' in prompt.lower()

    palette = 'neon cyan and warm amber streetlights on wet asphalt' if is_rain else 'high-contrast cinematic chiaroscuro, rich blacks, warm rim highlights'
    lighting = 'rain-soaked volumetric neon backlighting, deep shadows' if is_rain else 'dramatic moody three-point cinematic lighting, soft atmospheric haze'

    char_prefix = ''
    if character_ids:
        names = []
        for cid in character_ids:
            p = core.get_profile(cid)
            if p:
                names.append(p['name'])
        if names:
            char_prefix = f"{', '.join(names)}, "

    beats = [
        ('Establishing Shot', 'slow cinematic wide aerial push-in', f'{char_prefix}wide establishing shot of {prompt}', 'distant ambient atmosphere, rising tension'),
        ('Character Focus', 'medium tracking dolly-in', f'{char_prefix}medium close-up focusing on protagonist expression and silhouette, {prompt}', 'subtle breathing, footsteps on ground'),
        ('Escalation' if not is_fight else 'Combat Clash', 'dynamic handheld low-angle tracking shot', f'{char_prefix}dynamic motion beat, intense kinetic energy, {prompt}', 'impact hits, whoosh, dramatic tension'),
        ('Hero Moment', 'slow-motion orbit camera', f'{char_prefix}heroic framed climax shot, dramatic atmosphere, {prompt}', 'deep cinematic bass boom, wind'),
        ('Final Reveal', 'slow pull-back fade out', f'{char_prefix}wide closing shot with strong silhouette and mood, {prompt}', 'fading resonant echo'),
    ]
    shots = []
    for i in range(shot_count):
        bt, cam, vis, sfx = beats[min(i, len(beats) - 1)]
        shots.append({
            'title': bt,
            'visual_prompt': vis,
            'camera_movement': cam,
            'lighting': lighting,
            'costume': '',
            'duration_sec': dur_each,
            'dialogue': '',
            'sfx_prompt': sfx,
            'ue_asset_class': 'reference_video',
        })
    return {
        'title': ('Slumdawg: ' if is_slum else '') + prompt.strip()[:48],
        'style_bible': {
            'tone': 'gritty cinematic game trailer' if is_slum else 'cinematic narrative',
            'lighting': lighting,
            'palette': palette,
            'environment': 'urban rain-drenched streets' if is_rain else 'atmospheric cinematic environment',
            'continuity_notes': 'Maintain identical character face, costume silhouette, lighting direction, and color grade across every shot.',
            'planner': 'deterministic-fallback',
        },
        'music_prompt': 'dark gritty hybrid orchestral synthwave trailer soundtrack with heavy percussive hits' if is_slum else 'cinematic atmospheric background score matching the scene mood',
        'shots': shots,
    }


def _ollama_plan(prompt: str, project_mode: str, character_ids: list[str], model: str | None = None) -> dict[str, Any] | None:
    ol = ollama.list_models(timeout=1.5)
    if not ol.get('online'):
        return None
    installed = [m.get('name') for m in ol.get('models', []) if m.get('name')]
    chosen = model or ('qwen3:8b' if 'qwen3:8b' in installed else (installed[0] if installed else ''))
    if not chosen:
        return None
    char_names = [core.get_profile(cid)['name'] for cid in character_ids if core.get_profile(cid)]
    sys_prompt = (
        'You are a film director AI inside Ibrahim\'s Studio. Respond with STRICT JSON ONLY (no markdown fences, no commentary). '
        'Schema: {"title":"...","style_bible":{"tone":"...","lighting":"...","palette":"...","environment":"...","continuity_notes":"..."},'
        '"music_prompt":"...","shots":[{"title":"...","visual_prompt":"...","camera_movement":"...","lighting":"...",'
        '"costume":"...","duration_sec":4,"dialogue":"","sfx_prompt":"...","ue_asset_class":"reference_video"}]}. '
        'Plan 3 to 5 coherent cinematic shots with consistent visual style, camera movement, and continuity. '
        f'Mode: {project_mode}. Locked characters: {", ".join(char_names) if char_names else "none"}.'
    )
    try:
        res = ollama.chat(f'{sys_prompt}\n\nUSER BRIEF: {prompt}', chosen, history=[], keep_alive='1m')
        raw = str(res.get('response') or '').strip()
        # Strip accidental markdown fences or <think> blocks
        raw = re.sub(r'<think>.*?</think>', '', raw, flags=re.S).strip()
        if raw.startswith('```'):
            raw = re.sub(r'^```[a-zA-Z]*\s*', '', raw)
            raw = re.sub(r'\s*```$', '', raw)
        m = re.search(r'\{.*\}', raw, re.S)
        if not m:
            return None
        parsed = json.loads(m.group(0))
        shots = parsed.get('shots')
        if not isinstance(shots, list) or not shots:
            return None
        sb = parsed.get('style_bible') if isinstance(parsed.get('style_bible'), dict) else {}
        sb['planner'] = f'ollama:{chosen}'
        clean_shots = []
        for s in shots[:8]:
            if not isinstance(s, dict):
                continue
            clean_shots.append({
                'title': str(s.get('title') or 'Shot')[:80],
                'visual_prompt': str(s.get('visual_prompt') or prompt)[:1500],
                'camera_movement': str(s.get('camera_movement') or 'slow push-in')[:160],
                'lighting': str(s.get('lighting') or sb.get('lighting') or 'cinematic lighting')[:200],
                'costume': str(s.get('costume') or '')[:200],
                'duration_sec': max(2.0, min(15.0, float(s.get('duration_sec') or 4.0))),
                'dialogue': str(s.get('dialogue') or '')[:400],
                'sfx_prompt': str(s.get('sfx_prompt') or '')[:300],
                'ue_asset_class': 'reference_video',
            })
        if not clean_shots:
            return None
        return {
            'title': str(parsed.get('title') or prompt[:48])[:100],
            'style_bible': sb,
            'music_prompt': str(parsed.get('music_prompt') or 'cinematic background score')[:400],
            'shots': clean_shots,
        }
    except Exception:
        return None


def create_production(
    prompt: str,
    *,
    chat_id: str | None = None,
    project_mode: str = 'cinematic',
    profile: str = 'production',
    character_ids: list[str] | None = None,
    use_ollama: bool = True,
    ollama_model: str | None = None,
) -> dict[str, Any]:
    """Create a structured multi-shot production plan persisted in SQLite."""
    ensure_tables()
    prof = adapters.normalize_profile(profile)
    chars = [c for c in (character_ids or []) if c]
    mode = 'slumdawg' if (project_mode == 'slumdawg' or 'slumdawg' in prompt.lower()) else 'cinematic'

    plan = _ollama_plan(prompt, mode, chars, model=ollama_model) if use_ollama else None
    if not plan:
        plan = _fallback_plan(prompt, mode, chars)

    requested = router.clip_seconds(prompt)
    if requested and 1.5 * len(plan['shots']) <= requested <= 10 * len(plan['shots']):
        for shot in plan['shots']:
            shot['duration_sec'] = round(requested / len(plan['shots']), 3)

    pid = f'prod_{uuid.uuid4().hex[:12]}'
    ts = core.now()
    base_seed = int(time.time() * 1000) % 2147483000
    est = resource_manager.estimate_production_storage_mb(len(plan['shots']), profile=prof, include_audio=True)

    with core.connect() as c:
        c.execute(
            '''INSERT INTO productions(
                id, chat_id, title, prompt, project_mode, profile, style_bible,
                character_ids, status, music_prompt, storage_est, logs, created, updated
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (
                pid, chat_id, plan['title'], prompt, mode, prof,
                json.dumps(plan['style_bible']), json.dumps(chars),
                'planned', plan['music_prompt'], json.dumps(est),
                json.dumps([f'[{ts}] Production planned ({len(plan["shots"])} shots, profile={prof}, planner={plan["style_bible"].get("planner", "auto")})']),
                ts, ts,
            ),
        )
        for idx, s in enumerate(plan['shots'], 1):
            sid = f'shot_{uuid.uuid4().hex[:10]}'
            c.execute(
                '''INSERT INTO production_shots(
                    id, production_id, shot_index, title, visual_prompt, camera_movement,
                    lighting, costume, duration_sec, dialogue, sfx_prompt, ue_asset_class,
                    seed, status, updated
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (
                    sid, pid, idx, s['title'], s['visual_prompt'], s['camera_movement'],
                    s['lighting'], s['costume'], float(s['duration_sec']), s['dialogue'],
                    s['sfx_prompt'], s.get('ue_asset_class', 'reference_video'),
                    base_seed + idx * 17, 'planned', ts,
                ),
            )
    return get_production(pid)  # type: ignore[return-value]


def update_shot(shot_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    ensure_tables()
    allowed = {'title', 'visual_prompt', 'camera_movement', 'lighting', 'costume', 'duration_sec', 'dialogue', 'sfx_prompt', 'seed', 'ue_asset_class'}
    clean = {k: v for k, v in patch.items() if k in allowed}
    if not clean:
        with core.connect() as c:
            r = c.execute('SELECT * FROM production_shots WHERE id=?', (shot_id,)).fetchone()
        return dict(r) if r else None
    if clean.keys() & {'visual_prompt', 'camera_movement', 'lighting', 'costume', 'duration_sec', 'seed'}:
        clean['status'] = 'planned'
    clean['updated'] = core.now()
    with core.connect() as c:
        c.execute('UPDATE production_shots SET ' + ','.join(f'{k}=?' for k in clean) + ' WHERE id=?', (*clean.values(), shot_id))
        r = c.execute('SELECT * FROM production_shots WHERE id=?', (shot_id,)).fetchone()
    return dict(r) if r else None


def _wait_job(jid: str, timeout_s: float = 900.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        j = core.job(jid)
        if not j:
            raise RuntimeError(f'Job {jid} disappeared')
        if j['status'] in {'completed', 'failed', 'cancelled', 'interrupted'}:
            return j
        time.sleep(1.0)
    raise TimeoutError(f'Job {jid} timed out after {int(timeout_s)}s')


def _find_job_asset(jid: str, exts: set[str] | None = None) -> dict[str, Any] | None:
    for a in core.asset_list(limit=300):
        try:
            meta = json.loads(a.get('metadata') or '{}')
        except Exception:
            meta = {}
        if meta.get('job_id') == jid:
            if not exts or Path(a['stored_path']).suffix.lower() in exts:
                return a
    return None


def _set_shot_status(shot_id: str, status: str, **extra: Any) -> None:
    fields: dict[str, Any] = {'status': status, 'updated': core.now(), **extra}
    with core.connect() as c:
        c.execute('UPDATE production_shots SET ' + ','.join(f'{k}=?' for k in fields) + ' WHERE id=?', (*fields.values(), shot_id))


def _set_prod_status(prod_id: str, status: str, **extra: Any) -> None:
    fields: dict[str, Any] = {'status': status, 'updated': core.now(), **extra}
    with core.connect() as c:
        c.execute('UPDATE productions SET ' + ','.join(f'{k}=?' for k in fields) + ' WHERE id=?', (*fields.values(), prod_id))


def render_shot(prod_id: str, shot_id: str, *, include_video: bool = True) -> dict[str, Any]:
    """Render a single shot's keyframe and optional conditioned video clip."""
    prod = get_production(prod_id)
    if not prod:
        raise LookupError('Production not found')
    shot = next((s for s in prod['shots'] if s['id'] == shot_id), None)
    if not shot:
        raise LookupError('Shot not found')
    if not comfyui.status(timeout=2.0).get('online'):
        raise RuntimeError('ComfyUI is offline — start ComfyUI before rendering shots.')

    prof = adapters.get_profile(prod['profile'])
    sb = prod.get('style_bible') or {}
    char_id = prod['character_ids'][0] if prod.get('character_ids') else None
    full_prompt = ', '.join(
        p for p in [
            shot['visual_prompt'],
            f"wearing {shot['costume']}" if shot.get('costume') else '',
            shot.get('lighting', ''),
            sb.get('palette', ''),
            f"camera: {shot['camera_movement']}" if shot.get('camera_movement') else '',
        ] if p
    )
    _set_shot_status(shot_id, 'running', error=None)
    _append_log(prod_id, f'Shot #{shot["shot_index"]} ({shot["title"]}): generating keyframe ({prof["label"]})…')

    # 1. Keyframe image via router (reuses Character DNA / LoRA / intelligent negative prompting)
    chat_id = prod.get('chat_id') or core.create_chat(prod['title'])['id']
    r = router.handle_chat_turn(
        chat_id,
        full_prompt,
        mode='character' if char_id else 'image',
        profile_id=char_id,
        use_loras=bool(char_id),
        upscale=bool(prof.get('image_upscale')),
        seed=int(shot['seed'] or 0) or None,
    )
    img_job = r.get('job')
    if not img_job:
        msg = r.get('assistant_message', {}).get('content') or 'Keyframe job failed to enqueue'
        _set_shot_status(shot_id, 'failed', error=msg)
        raise RuntimeError(msg)
    done_img = _wait_job(img_job['id'])
    if done_img['status'] != 'completed':
        err = done_img.get('error') or f'Keyframe {done_img["status"]}'
        _set_shot_status(shot_id, 'failed', error=err)
        raise RuntimeError(err)
    kf = _find_job_asset(img_job['id'], {'.png', '.jpg', '.jpeg', '.webp'})
    if not kf:
        msg = 'Keyframe job returned no registered image. Check the job output.'
        _set_shot_status(shot_id, 'failed', error=msg)
        raise RuntimeError(msg)
    if kf:
        _set_shot_status(shot_id, 'running', keyframe_asset_id=kf['id'])
        _append_log(prod_id, f'Shot #{shot["shot_index"]}: keyframe ready ({kf["name"]})')

    # 2. Conditioned Video Clip (start-frame = keyframe) with OOM fallback chain
    if include_video and kf:
        scan = local_models.scan()
        vid_adapter = adapters.select_best_adapter('video', profile=prod['profile'], has_first_frame=True, scan=scan)
        attempts = [vid_adapter['id']] if vid_adapter else []
        if vid_adapter:
            fb = adapters.resolve_fallback(vid_adapter['id'], scan=scan)
            if fb and fb['id'] not in attempts:
                attempts.append(fb['id'])
        last_err = ''
        vid_asset = None
        for aid in attempts:
            try:
                _append_log(prod_id, f'Shot #{shot["shot_index"]}: animating via {aid}…')
                wf = _build_video_wf_for_adapter(aid, full_prompt, shot, prof, scan)
                vj = core.runner.enqueue('comfyui', {'workflow': wf, 'asset_id': kf['id'], 'params': {'seed': int(shot['seed'] or 1)}})
                done_vid = _wait_job(vj['id'])
                if done_vid['status'] != 'completed':
                    raise RuntimeError(done_vid.get('error') or f'Video {done_vid["status"]}')
                vid_asset = _find_job_asset(vj['id'], {'.mp4', '.webm', '.mov', '.mkv'})
                if vid_asset:
                    _set_shot_status(shot_id, 'completed', video_asset_id=vid_asset['id'], error=None)
                    _append_log(prod_id, f'Shot #{shot["shot_index"]}: video ready ({vid_asset["name"]})')
                    break
            except Exception as exc:
                last_err = str(exc)
                _append_log(prod_id, f'Shot #{shot["shot_index"]}: {aid} failed ({last_err})')
                if resource_manager.is_oom_error(exc):
                    resource_manager.recover_from_oom(aid, lambda m: _append_log(prod_id, m))
                    continue
                break
        if not vid_asset:
            _set_shot_status(shot_id, 'failed', error=last_err or 'Video generation failed')
            raise RuntimeError(last_err or 'Video generation failed')
    else:
        _set_shot_status(shot_id, 'completed', error=None)

    return get_production(prod_id)  # type: ignore[return-value]


def _build_video_wf_for_adapter(adapter_id: str, prompt: str, shot: dict[str, Any], prof: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    seed = int(shot.get('seed') or 1)
    if adapter_id == 'minimax_h3':
        from . import workflow_profiles
        h3_ref = next((d for d in scan['models'].get('diffusion_models', []) if d.get('family') == 'minimax_h3_ref2va' and d.get('ready')), None)
        if h3_ref and shot.get('keyframe_asset_id'):
            wprof = workflow_profiles.match_profile(h3_ref['name'], prompt, intent='video', quality=prof.get('id', 'balanced'))
            return character_bridge.h3_reference_graph(
                prompt, h3_ref, scan['models'],
                seconds=float(shot.get('duration_sec', 4.0)),
                seed=seed,
                quality='quality' if not prof.get('video_turbo') else 'balanced',
                use_loras=True,
                workflow_profile=wprof,
            )
        h3 = next((d for d in scan['models'].get('diffusion_models', []) if d.get('family') == 'minimax_h3_fl2va' and d.get('ready')), None)
        if h3:
            wprof = workflow_profiles.match_profile(h3['name'], prompt, intent='video', quality=prof.get('id', 'balanced'))
            wt = (wprof or {}).get('tuning') or {}
            te = next((t['name'] for t in scan['models'].get('text_encoders', []) if 'qwen3vl_32b_minimax_h3' in t['name'].lower()), 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors')
            vvae = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_video_vae' in v['name'].lower()), 'minimax_h3_video_vae_int8_convrot.safetensors')
            avae = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_audio_vae' in v['name'].lower()), 'minimax_h3_audio_vae_fp32.safetensors')
            turbo = next((l['name'] for l in scan['models'].get('loras', []) if 'minimax_h3_fl2v_turbo_8step' in l['name'].lower()), None)
            frames = max(22, min(243, int(round(float(shot.get('duration_sec', 4.0)) * 24))))
            return character_bridge.build_minimax_h3_workflow(
                prompt=prompt,
                unet_name=str(h3['name']).replace('\\', '/').lstrip('/'),
                clip_name=str(te).replace('\\', '/').lstrip('/'),
                video_vae_name=str(vvae).replace('\\', '/').lstrip('/'),
                audio_vae_name=str(avae).replace('\\', '/').lstrip('/'),
                turbo_lora_name=str(turbo).replace('\\', '/').lstrip('/') if turbo else None,
                use_turbo_8step=bool(turbo and prof['video_turbo']),
                use_first_frame=True,
                length=frames,
                steps=int(wt['steps']) if wt.get('steps') else None,
                seed=seed,
            )
    if adapter_id not in {'wan_ti2v', 'wan_i2v'}:
        raise ValueError(f'Video model unavailable: {adapter_id}')
    return character_bridge.wan_clip(adapter_id, prompt, seed, min(10, float(shot['duration_sec'])), True, scan)


def generate_music_track(prod_id: str, music_prompt: str | None = None) -> dict[str, Any]:
    prod = get_production(prod_id)
    if not prod:
        raise LookupError('Production not found')
    prompt = (music_prompt or prod.get('music_prompt') or 'cinematic background soundtrack').strip()
    if music_prompt:
        _set_prod_status(prod_id, prod['status'], music_prompt=prompt)
    em.ace_executable()
    scan = local_models.scan()
    ggufs = scan['models'].get('audio.cpp', [])
    payload: dict[str, Any] = {'prompt': prompt, 'acknowledge_dependencies': True}
    if ggufs:
        payload['audiocpp_recipe'] = 'flash-q4'
    else:
        payload['duration'] = adapters.get_profile(prod['profile'])['music_duration']
    _append_log(prod_id, f'Generating background score: "{prompt[:80]}"')
    job = core.runner.enqueue('ace', payload)
    done = _wait_job(job['id'])
    if done['status'] != 'completed':
        raise RuntimeError(done.get('error') or f'Music job {done["status"]}')
    aud = _find_job_asset(job['id'], {'.wav', '.mp3', '.flac', '.ogg', '.m4a'})
    if aud:
        _set_prod_status(prod_id, prod['status'], music_asset_id=aud['id'])
        _append_log(prod_id, f'Music track ready: {aud["name"]}')
    return get_production(prod_id)  # type: ignore[return-value]


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    hh, ms = divmod(ms, 3600000)
    mm, ms = divmod(ms, 60000)
    ss, ms = divmod(ms, 1000)
    return f'{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}'


def build_subtitles_srt(prod: dict[str, Any], out_path: Path) -> Path | None:
    lines = []
    t = 0.0
    idx = 1
    for s in prod.get('shots', []):
        dur = max(1.0, float(s.get('duration_sec') or 4.0))
        dlg = str(s.get('dialogue') or '').strip()
        if dlg:
            lines.append(f'{idx}\n{_fmt_srt_time(t)} --> {_fmt_srt_time(t + dur)}\n{dlg}\n')
            idx += 1
        t += dur
    if not lines:
        return None
    out_path.write_text('\n'.join(lines), encoding='utf8')
    return out_path


def assemble_production(prod_id: str, *, transition_sec: float = 0.4) -> dict[str, Any]:
    """Assemble completed shot clips/keyframes + music + subtitles using FFmpeg."""
    prod = get_production(prod_id)
    if not prod:
        raise LookupError('Production not found')
    ff = shutil.which('ffmpeg')
    if not ff:
        raise RuntimeError('FFmpeg not found on PATH — cannot assemble final video.')

    no_win = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    prof = adapters.get_profile(prod['profile'])
    w, h = int(prof['video_w']), int(prof['video_h'])
    work = core.DATA / 'exports' / prod_id
    work.mkdir(parents=True, exist_ok=True)

    norm_clips: list[Path] = []
    for s in prod['shots']:
        dur = max(1.5, float(s.get('duration_sec') or 4.0))
        vid_a = core.find_asset(s['video_asset_id']) if s.get('video_asset_id') else None
        kf_a = core.find_asset(s['keyframe_asset_id']) if s.get('keyframe_asset_id') else None
        clip_out = work / f'shot_{s["shot_index"]:02d}_norm.mp4'
        if vid_a and Path(vid_a['stored_path']).is_file():
            cmd = [
                ff, '-y', '-nostdin', '-v', 'error',
                '-i', vid_a['stored_path'],
                '-t', f'{dur:.2f}',
                '-vf', f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p',
                '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                str(clip_out),
            ]
        elif kf_a and Path(kf_a['stored_path']).is_file():
            cmd = [
                ff, '-y', '-nostdin', '-v', 'error',
                '-loop', '1', '-i', kf_a['stored_path'],
                '-t', f'{dur:.2f}',
                '-vf', f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p',
                '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                str(clip_out),
            ]
        else:
            raise RuntimeError(f"Render shot {s['shot_index']} before assembling the film.")
        subprocess.run(cmd, check=True, timeout=180, capture_output=True, creationflags=no_win)
        norm_clips.append(clip_out)

    if not norm_clips:
        raise RuntimeError('No completed shots or keyframes available to assemble.')

    concat_list = work / 'concat.txt'
    concat_list.write_text('\n'.join(f"file '{p.as_posix()}'" for p in norm_clips), encoding='utf8')
    joined = work / 'joined.mp4'
    subprocess.run(
        [ff, '-y', '-nostdin', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(concat_list), '-c', 'copy', str(joined)],
        check=True, timeout=180, capture_output=True, creationflags=no_win,
    )

    srt_path = build_subtitles_srt(prod, work / 'subtitles.srt')
    sub_asset_id = prod.get('subtitle_asset_id')
    if srt_path:
        sa, _ = core.register(str(srt_path), name=f'{prod_id}_subtitles.srt', kind='document', source='director-srt', metadata={'production_id': prod_id})
        sub_asset_id = sa['id']

    final_mp4 = work / f'{prod_id}_final.mp4'
    music_a = core.find_asset(prod['music_asset_id']) if prod.get('music_asset_id') else None
    if music_a and Path(music_a['stored_path']).is_file():
        cmd_final = [
            ff, '-y', '-nostdin', '-v', 'error',
            '-i', str(joined),
            '-i', music_a['stored_path'],
            '-map', '0:v:0', '-map', '1:a:0',
            '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest',
            str(final_mp4),
        ]
        subprocess.run(cmd_final, check=True, timeout=180, capture_output=True, creationflags=no_win)
    else:
        shutil.copy2(joined, final_mp4)

    final_asset, _ = core.register(
        str(final_mp4),
        name=f'{re.sub(r"[^A-Za-z0-9_-]+", "_", prod["title"]).strip("_")[:40] or prod_id}_final.mp4',
        kind='video',
        source='ai-director',
        metadata={'production_id': prod_id, 'shot_count': len(norm_clips), 'profile': prod['profile'], 'ue_asset_class': 'reference_video'},
    )
    _set_prod_status(prod_id, 'completed', final_asset_id=final_asset['id'], subtitle_asset_id=sub_asset_id, error=None)
    _append_log(prod_id, f'Assembled final video: {final_asset["name"]} ({len(norm_clips)} shots)')
    return get_production(prod_id)  # type: ignore[return-value]


def _run_production_bg(prod_id: str, *, include_video: bool = True, include_music: bool = True) -> None:
    try:
        prod = get_production(prod_id)
        if not prod:
            return
        _set_prod_status(prod_id, 'running', error=None)
        for s in prod['shots']:
            if s.get('status') == 'completed' and (s.get('video_asset_id') if include_video else s.get('keyframe_asset_id')):
                continue
            render_shot(prod_id, s['id'], include_video=include_video)
        if include_music:
            try:
                generate_music_track(prod_id)
            except Exception as me:
                _append_log(prod_id, f'Music step skipped/failed (continuing assembly): {me}')
        assemble_production(prod_id)
    except Exception as exc:
        _append_log(prod_id, f'Production failed: {exc}')
        _set_prod_status(prod_id, 'failed', error=str(exc))


def start_production_run(prod_id: str, *, include_video: bool = True, include_music: bool = True) -> dict[str, Any]:
    prod = get_production(prod_id)
    if not prod:
        raise LookupError('Production not found')
    with core.connect() as c:
        if not c.execute("UPDATE productions SET status='running',error=NULL WHERE id=? AND status!='running'", (prod_id,)).rowcount:
            return get_production(prod_id)
    threading.Thread(
        target=_run_production_bg,
        args=(prod_id,),
        kwargs={'include_video': include_video, 'include_music': include_music},
        name=f'director-{prod_id[-6:]}',
        daemon=True,
    ).start()
    return get_production(prod_id)  # type: ignore[return-value]


def handle_director_chat(
    chat_id: str,
    prompt: str,
    *,
    profile: str = 'production',
    profile_id: str | None = None,
    auto_run: bool = False,
    user_message: dict | None = None,
) -> dict[str, Any]:
    """Create a production plan in chat (and optionally start rendering immediately)."""
    chars = [profile_id] if profile_id else []
    prod = create_production(prompt, chat_id=chat_id, profile=profile, character_ids=chars, use_ollama=True)
    user_msg = user_message or core.add_message(chat_id, 'user', prompt, {'mode': 'director', 'profile': profile})
    shot_lines = '\n'.join(f"**{s['shot_index']}. {s['title']}** ({s['duration_sec']}s · {s['camera_movement']})" for s in prod['shots'])
    est = prod.get('storage_est', {})
    text = (
        f"I created production **{prod['title']}** (**{len(prod['shots'])} shots**, `{prod['profile'].title()}` profile, ~{est.get('estimated_mb', 0)} MB disk est.):\n\n"
        f"{shot_lines}\n\n"
        f"Open **Director** to edit any shot, or click **Run Production** to generate keyframes, clips, score, and assemble the final `.mp4`."
    )
    if auto_run:
        prod = start_production_run(prod['id'])
    reply = core.add_message(
        chat_id, 'assistant', text,
        {
            'intent': 'director',
            'status': prod['status'],
            'production_id': prod['id'],
            'chips': ['AI Director', f'{len(prod["shots"])} Shots', prod['profile'].title(), 'SLUMDAWG' if prod['project_mode'] == 'slumdawg' else 'Cinema'],
        },
    )
    return {'user_message': user_msg, 'assistant_message': reply, 'production': prod, 'intent': 'director'}


def handle_followup_chat(chat_id: str, prompt: str, prod_id: str, cmd: dict[str, Any]) -> dict[str, Any]:
    """Apply natural-language edits to an existing production directly from chat."""
    prod = get_production(prod_id)
    if not prod:
        raise LookupError('Active production not found')
    user_msg = core.add_message(chat_id, 'user', prompt, {'mode': 'director_edit', 'production_id': prod_id})
    action = cmd['action']

    if action == 'replace_music':
        _set_prod_status(prod_id, prod['status'], music_prompt=cmd['music_prompt'])
        _append_log(prod_id, f'Chat edit: music prompt updated -> "{cmd["music_prompt"]}"')
        msg = f'Updated background score for **{prod["title"]}** to: *"{cmd["music_prompt"]}"*. Open **Director** to regenerate audio & re-assemble.'
    else:
        sidx = int(cmd.get('shot_index') or 1)
        shot = next((s for s in prod['shots'] if s['shot_index'] == sidx), prod['shots'][0] if prod['shots'] else None)
        if not shot:
            msg = 'No shots found in that production.'
        elif action == 'extend_shot':
            new_dur = min(15.0, float(shot['duration_sec']) + float(cmd['add_sec']))
            update_shot(shot['id'], {'duration_sec': new_dur})
            _append_log(prod_id, f'Chat edit: extended shot #{shot["shot_index"]} to {new_dur:.1f}s')
            msg = f'Extended **Shot #{shot["shot_index"]} ({shot["title"]})** to **{new_dur:.1f}s**. Re-assemble in **Director** to update the final export.'
        elif action == 'change_costume':
            update_shot(shot['id'], {'costume': cmd['costume']})
            _append_log(prod_id, f'Chat edit: shot #{shot["shot_index"]} costume -> "{cmd["costume"]}" (character lock kept)')
            msg = f'Kept character identity locked and updated **Shot #{shot["shot_index"]}** costume to: *"{cmd["costume"]}"*. Click **Regen Shot** in **Director** to render it.'
        elif action == 'update_camera':
            update_shot(shot['id'], {'camera_movement': cmd['camera_movement']})
            _append_log(prod_id, f'Chat edit: shot #{shot["shot_index"]} camera -> "{cmd["camera_movement"]}"')
            msg = f'Updated **Shot #{shot["shot_index"]}** camera movement to: *"{cmd["camera_movement"]}"*. Click **Regen Shot** in **Director** to re-render.'
        else:
            note = cmd.get('note') or prompt
            update_shot(shot['id'], {'lighting': note, 'visual_prompt': f"{shot['visual_prompt']}, {note}"})
            _append_log(prod_id, f'Chat edit: shot #{shot["shot_index"]} marked for regeneration ({note})')
            msg = f'Updated **Shot #{shot["shot_index"]} ({shot["title"]})** with: *"{note}"*. Click **Regen Shot** in **Director** to render just that shot.'

    reply = core.add_message(
        chat_id, 'assistant', msg,
        {'intent': 'director_edit', 'status': 'updated', 'production_id': prod_id, 'chips': ['AI Director', action.replace('_', ' ').title()]},
    )
    return {'user_message': user_msg, 'assistant_message': reply, 'production': get_production(prod_id), 'intent': 'director_edit'}
