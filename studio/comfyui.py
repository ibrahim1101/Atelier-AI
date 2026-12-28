"""Local ComfyUI HTTP adapter for safe workflow execution, progress polling, and VRAM release."""
from __future__ import annotations

import copy
import json
import mimetypes
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

from . import core, ws_progress

_job_prompts: dict[str, str] = {}
_job_prompts_lock = threading.Lock()


def job_progress(job_id: str) -> dict[str, Any] | None:
    with _job_prompts_lock:
        pid = _job_prompts.get(job_id)
    if not pid:
        return None
    return ws_progress.get_progress(pid)

DEFAULT_COMFYUI_URL = 'http://127.0.0.1:8188'
LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}
PLACEHOLDER_RE = re.compile(r'\{\{([a-zA-Z_][a-zA-Z0-9_]*)\}\}')
ALLOWED_OUTPUT_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.mp4', '.webm', '.mov', '.mkv', '.wav', '.flac', '.mp3', '.ogg', '.glb', '.gltf', '.obj', '.fbx'}
_owned_proc = None


def start_server() -> dict[str, Any]:
    """Start local ComfyUI Windows Portable if detected and currently offline."""
    global _owned_proc
    import os
    import subprocess
    from . import local_models

    if status(timeout=1.5).get('online'):
        return {'ok': True, 'already_running': True, 'url': base_url()}
    comfy_dir = local_models.default_comfyui_dir()
    if not comfy_dir:
        return {'ok': False, 'error': 'ComfyUI folder not found. Set comfyui_dir in Settings (e.g. C:\\AI-Studio\\ComfyUI_windows_portable).'}
    candidates = [
        comfy_dir / 'run_nvidia_gpu.bat',
        comfy_dir / 'python_embeded' / 'python.exe',
    ]
    bat = candidates[0]
    emb_py = candidates[1]
    main_py = comfy_dir / 'ComfyUI' / 'main.py'
    if emb_py.is_file() and main_py.is_file():
        cmd = [str(emb_py), '-s', str(main_py), '--windows-standalone-build', '--disable-auto-launch']
        config = core.DATA / 'h3-extension' / 'paths.yaml'
        if config.is_file():
            cmd += ['--extra-model-paths-config', str(config.resolve())]
    elif bat.is_file():
        cmd = ['cmd.exe', '/c', str(bat), '--disable-auto-launch']
    else:
        return {'ok': False, 'error': f'Could not find ComfyUI launcher inside {comfy_dir}'}
    log_path = core.DATA / 'comfyui_server.log'
    log_path.parent.mkdir(parents=True, exist_ok=True)
    lf = log_path.open('a', encoding='utf8')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    _owned_proc = subprocess.Popen(cmd, cwd=str(comfy_dir), stdout=lf, stderr=subprocess.STDOUT, creationflags=flags)
    return {'ok': True, 'started': True, 'pid': _owned_proc.pid, 'log': str(log_path), 'dir': str(comfy_dir)}


def stop_server(force_all: bool = True) -> dict[str, Any]:
    global _owned_proc
    stopped = []
    if _owned_proc is not None and _owned_proc.poll() is None:
        core.runner.terminate(_owned_proc)
        stopped.append(_owned_proc.pid)
        _owned_proc = None
    if force_all and not stopped:
        try:
            import psutil
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                cmd = ' '.join(proc.info.get('cmdline') or []).lower()
                if 'comfyui' in cmd and 'main.py' in cmd:
                    try:
                        proc.terminate()
                        stopped.append(proc.pid)
                    except psutil.Error:
                        pass
        except Exception:
            pass
    if not stopped:
        return {'ok': False, 'error': 'No running ComfyUI process found'}
    return {'ok': True, 'stopped_pids': stopped}


def base_url(override: str | None = None) -> str:
    raw = (override if override is not None else core.settings().get('comfyui_url') or DEFAULT_COMFYUI_URL).strip().rstrip('/')
    if not raw:
        raw = DEFAULT_COMFYUI_URL
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in {'http', 'https'} or parsed.hostname not in LOOPBACK_HOSTS:
        raise ValueError('ComfyUI address must be local (http://127.0.0.1:<port> or http://localhost:<port>)')
    return raw


def _request_json(path: str, method: str = 'GET', payload: dict[str, Any] | None = None, timeout: float = 10, url: str | None = None) -> Any:
    target = base_url(url) + path
    data = json.dumps(payload).encode('utf8') if payload is not None else None
    headers = {'Content-Type': 'application/json'} if data is not None else {}
    req = urllib.request.Request(target, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return json.loads(raw.decode('utf8')) if raw else {}


def _download_bytes(path: str, timeout: float = 60, url: str | None = None) -> bytes:
    target = base_url(url) + path
    with urllib.request.urlopen(target, timeout=timeout) as resp:
        return resp.read()


def _upload_image(file_path: Path, timeout: float = 60, url: str | None = None) -> str:
    boundary = f'----Slumdawg{uuid.uuid4().hex}'
    content_type = mimetypes.guess_type(file_path.name)[0] or 'application/octet-stream'
    file_bytes = file_path.read_bytes()
    parts = [
        f'--{boundary}\r\n'.encode('utf8'),
        f'Content-Disposition: form-data; name="image"; filename="{file_path.name}"\r\n'.encode('utf8'),
        f'Content-Type: {content_type}\r\n\r\n'.encode('utf8'),
        file_bytes,
        b'\r\n',
        f'--{boundary}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'.encode('utf8'),
        f'--{boundary}--\r\n'.encode('utf8'),
    ]
    body = b''.join(parts)
    req = urllib.request.Request(
        base_url(url) + '/upload/image',
        data=body,
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode('utf8'))
    name = data.get('name') or file_path.name
    subfolder = data.get('subfolder') or ''
    return f'{subfolder}/{name}' if subfolder else name


def status(timeout: float = 3) -> dict[str, Any]:
    try:
        url = base_url()
    except ValueError as e:
        return {'online': False, 'url': '', 'error': str(e)}
    try:
        stats = _request_json('/system_stats', timeout=timeout, url=url)
        queue = _request_json('/queue', timeout=timeout, url=url)
        devices = stats.get('devices', []) if isinstance(stats, dict) else []
        gpu = devices[0] if devices else None
        return {
            'online': True,
            'url': url,
            'system': stats.get('system', {}),
            'devices': devices,
            'vram_total_mb': round(gpu['vram_total'] / 1024**2) if gpu and gpu.get('vram_total') else None,
            'vram_free_mb': round(gpu['vram_free'] / 1024**2) if gpu and gpu.get('vram_free') else None,
            'queue_running': len(queue.get('queue_running', [])) if isinstance(queue, dict) else 0,
            'queue_pending': len(queue.get('queue_pending', [])) if isinstance(queue, dict) else 0,
        }
    except (OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
        return {'online': False, 'url': url, 'error': f'ComfyUI offline: {e}'}


def list_checkpoints(timeout: float = 6) -> dict[str, Any]:
    try:
        info = _request_json('/object_info/CheckpointLoaderSimple', timeout=timeout)
        names = info.get('CheckpointLoaderSimple', {}).get('input', {}).get('required', {}).get('ckpt_name', [[]])[0]
        if not isinstance(names, list):
            names = []
        return {'online': True, 'checkpoints': [str(n) for n in names]}
    except ValueError as e:
        return {'online': False, 'checkpoints': [], 'error': str(e)}
    except (OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
        return {'online': False, 'checkpoints': [], 'error': f'Unable to query checkpoints: {e}'}


def free_memory(unload_models: bool = True, free_mem: bool = True, timeout: float = 10, url: str | None = None) -> dict[str, Any]:
    try:
        _request_json('/free', method='POST', payload={'unload_models': unload_models, 'free_memory': free_mem}, timeout=timeout, url=url)
        return {'ok': True}
    except (ValueError, OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
        return {'ok': False, 'error': str(e)}


def interrupt(timeout: float = 6, url: str | None = None) -> dict[str, Any]:
    try:
        _request_json('/interrupt', method='POST', payload={}, timeout=timeout, url=url)
        return {'ok': True}
    except (ValueError, OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
        return {'ok': False, 'error': str(e)}


def find_placeholders(obj: Any) -> list[str]:
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, str):
            for match in PLACEHOLDER_RE.finditer(node):
                found.add(match.group(1))
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(obj)
    return sorted(found)


def validate_workflow(workflow: Any) -> dict[str, Any]:
    if not isinstance(workflow, dict) or not workflow:
        raise ValueError('Workflow must be a non-empty ComfyUI API-format JSON object')
    for node_id, node in workflow.items():
        if not isinstance(node, dict) or 'class_type' not in node or 'inputs' not in node:
            raise ValueError(
                f'Node "{node_id}" is missing class_type/inputs. '
                'Export the workflow in ComfyUI using "Save (API Format)".'
            )
    placeholders = find_placeholders(workflow)
    return {'valid': True, 'node_count': len(workflow), 'placeholders': placeholders}


def substitute_workflow(workflow: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Safely replace {{key}} placeholders while preserving native int/float/bool types."""
    def replace(node: Any) -> Any:
        if isinstance(node, str):
            full = PLACEHOLDER_RE.fullmatch(node)
            if full:
                key = full.group(1)
                if key in params and params[key] is not None:
                    return params[key]
                return node
            return PLACEHOLDER_RE.sub(lambda m: str(params[m.group(1)]) if m.group(1) in params and params[m.group(1)] is not None else m.group(0), node)
        if isinstance(node, dict):
            return {k: replace(v) for k, v in node.items()}
        if isinstance(node, list):
            return [replace(v) for v in node]
        return node

    return replace(copy.deepcopy(workflow))


def starter_t2i_workflow(checkpoint: str = '{{checkpoint}}') -> dict[str, Any]:
    """Standard SDXL/SD1.5 API-format template using ComfyUI built-in nodes only."""
    return {
        '3': {
            'class_type': 'KSampler',
            'inputs': {
                'seed': '{{seed}}',
                'steps': '{{steps}}',
                'cfg': '{{cfg}}',
                'sampler_name': 'euler',
                'scheduler': 'normal',
                'denoise': 1.0,
                'model': ['4', 0],
                'positive': ['6', 0],
                'negative': ['7', 0],
                'latent_image': ['5', 0],
            },
        },
        '4': {
            'class_type': 'CheckpointLoaderSimple',
            'inputs': {'ckpt_name': checkpoint},
        },
        '5': {
            'class_type': 'EmptyLatentImage',
            'inputs': {'width': '{{width}}', 'height': '{{height}}', 'batch_size': 1},
        },
        '6': {
            'class_type': 'CLIPTextEncode',
            'inputs': {'text': '{{prompt}}', 'clip': ['4', 1]},
        },
        '7': {
            'class_type': 'CLIPTextEncode',
            'inputs': {'text': '{{negative_prompt}}', 'clip': ['4', 1]},
        },
        '8': {
            'class_type': 'VAEDecode',
            'inputs': {'samples': ['3', 0], 'vae': ['4', 2]},
        },
        '9': {
            'class_type': 'SaveImage',
            'inputs': {'filename_prefix': 'Slumdawg', 'images': ['8', 0]},
        },
    }


def _extract_output_items(history_entry: dict[str, Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    outputs = history_entry.get('outputs', {})
    if not isinstance(outputs, dict):
        return items
    for node_output in outputs.values():
        if not isinstance(node_output, dict):
            continue
        for bucket in ('images', 'gifs', 'videos', 'audio', 'meshes', 'gltf', 'glb', 'models', '3d'):
            entries = node_output.get(bucket)
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, dict) and entry.get('filename'):
                    items.append({
                        'filename': str(entry['filename']),
                        'subfolder': str(entry.get('subfolder') or ''),
                        'type': str(entry.get('type') or 'output'),
                    })
    return items


def _continuous_video(payload, dest, cancel_check, log_fn):
    import math
    import subprocess
    import tempfile
    from .character_bridge import snap_minimax_h3_frames

    seconds = float(payload['continuous_seconds'])
    if not 10 < seconds <= 120:
        raise ValueError('Unsupported continuous video duration')
    count = math.ceil(seconds / 6)
    span = seconds / count
    out = dest / 'generated'
    out.mkdir(exist_ok=True, parents=True)

    def ff(*args, cwd=None):
        subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-y', *args],
                       check=True, cwd=cwd, timeout=240, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        root = Path(tmp)
        clips = []
        for index in range(count):
            if cancel_check():
                raise RuntimeError('Video cancelled')
            log_fn(f'Video section {index + 1}/{count} ({span:.2f}s)')
            part = copy.deepcopy(payload)
            del part['continuous_seconds']
            graph = part['workflow']
            h3 = graph['7']['class_type'] == 'MiniMaxH3ImageToVideo'
            ti = graph['6']['class_type'] == 'Wan22ImageToVideoLatent' if '6' in graph else False
            fps = 24 if h3 or ti else 16
            frames = snap_minimax_h3_frames(math.ceil(span * fps)) if h3 else math.ceil(span * fps / 4) * 4 + 1
            target = graph['7' if h3 else '6' if ti else '8']['inputs']
            target['length'] = frames
            for node in graph.values():
                inputs = node['inputs']
                if node['class_type'] == 'WanCameraEmbedding':
                    inputs['length'] = frames
                for key in ('seed', 'noise_seed'):
                    if key in inputs and isinstance(inputs[key], int):
                        inputs[key] += index
            if index:
                part.pop('asset_id', None)
                part['params']['image'] = _upload_image(frame)
                graph['continuation'] = {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}}
                target['first_frame' if h3 else 'start_image'] = ['continuation', 0]
            folder = root / str(index)
            folder.mkdir()
            files = execute_job(part, folder, cancel_check, log_fn)
            raw = next(f for f in files if f.suffix.lower() in {'.mp4','.webm','.mov','.mkv'})
            clip = root / f'{index}.mp4'
            ff('-i', raw, '-t', str(span), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-c:a', 'aac', clip)
            clips.append(clip)
            if index + 1 < count:
                frame = root / f'{uuid.uuid4().hex}.png'
                ff('-sseof', '-0.25', '-i', clip, '-update', '1', frame)
        listing = root / 'clips.txt'
        listing.write_text(''.join(f"file '{f.name}'\n" for f in clips), encoding='utf8')
        result = out / 'continuous.mp4'
        ff('-f', 'concat', '-i', listing.name, '-t', str(seconds), '-c', 'copy', result.resolve(), cwd=root)
        return [result]


def execute_job(
    payload: dict[str, Any],
    dest: Path,
    cancel_check: Callable[[], bool],
    log_fn: Callable[[str], None],
    *,
    poll_interval: float = 0.5,
    timeout: float = 1800,
) -> list[Path]:
    url = base_url()
    if payload.get('review'):
        from .reference_review import render
        return render(payload, dest, cancel_check, log_fn)
    if payload.get('h3_mode'):
        from .continuity import render
        return render(payload, dest, cancel_check, log_fn)
    if payload.get('continuous_seconds'):
        return _continuous_video(payload, dest, cancel_check, log_fn)
    raw_wf = payload.get('workflow')
    if isinstance(raw_wf, str):
        raw_wf = json.loads(raw_wf)
    if not raw_wf:
        raw_wf = starter_t2i_workflow()
    validate_workflow(raw_wf)

    params: dict[str, Any] = dict(payload.get('params') or {})
    if 'prompt' in payload and 'prompt' not in params:
        params['prompt'] = str(payload['prompt'])
    if 'negative_prompt' in payload and 'negative_prompt' not in params:
        params['negative_prompt'] = str(payload['negative_prompt'])
    params.setdefault('negative_prompt', '')
    params.setdefault('seed', int(time.time() * 1000) % 2147483647)
    params.setdefault('width', 1024)
    params.setdefault('height', 1024)
    params.setdefault('steps', 25)
    params.setdefault('cfg', 7.0)
    if payload.get('checkpoint'):
        params['checkpoint'] = str(payload['checkpoint'])

    # Upload optional registered Studio image asset for img2img/controlnet/i2v/ipadapter workflows
    if payload.get('asset_id'):
        asset = core.find_asset(payload['asset_id'])
        if not asset or not Path(asset['stored_path']).is_file():
            raise ValueError('Selected input asset does not exist')
        log_fn(f'Uploading reference image to ComfyUI: {asset["name"]}')
        uploaded_name = _upload_image(Path(asset['stored_path']), url=url)
        params['image'] = uploaded_name
        log_fn(f'Uploaded as: {uploaded_name}')

    for role, aid in (payload.get('wardrobe') or {}).items():
        item = core.find_asset(aid)
        if role not in {'garment','fabric'} or not item or Path(item['stored_path']).suffix.lower() not in {'.jpg','.jpeg','.webp','.png'}:
            raise ValueError('Invalid garment or fabric image.')
        params[role] = _upload_image(Path(item['stored_path']), url=url)

    if payload.get('extra_face_ids'):
        from .character_bridge import identity_refs
        refs = identity_refs({'face_refs': [payload['asset_id'], *payload['extra_face_ids']]})
        for index, aid in enumerate(refs[1:], 1):
            params[f'face_{index}'] = _upload_image(Path(core.find_asset(aid)['stored_path']), url=url)

    # Upload optional pose reference image for OpenPose ControlNet workflows
    if payload.get('pose_asset_id'):
        pose_asset = core.find_asset(payload['pose_asset_id'])
        if not pose_asset or not Path(pose_asset['stored_path']).is_file():
            raise ValueError('Selected pose image asset does not exist')
        log_fn(f'Uploading pose image to ComfyUI: {pose_asset["name"]}')
        uploaded_pose = _upload_image(Path(pose_asset['stored_path']), url=url)
        params['pose_image'] = uploaded_pose
        log_fn(f'Uploaded pose as: {uploaded_pose}')

    if payload.get('mask_asset_id'):
        mask = core.find_asset(payload['mask_asset_id'])
        if not mask or not Path(mask['stored_path']).is_file():
            raise ValueError('Edit mask is missing. Reattach the mask and retry.')
        params['mask_image'] = _upload_image(Path(mask['stored_path']), url=url)

    workflow = substitute_workflow(raw_wf, params)
    remaining = find_placeholders(workflow)
    if remaining:
        raise ValueError(f'Workflow still has unset placeholders: {", ".join(remaining)}')

    from .compatibility import resolve_graph
    try:
        catalog = _request_json('/object_info', timeout=12, url=url)
    except (ValueError, OSError, TimeoutError) as exc:
        log_fn('Node catalog unavailable. Using ComfyUI validation: '+str(exc))
    else:
        if isinstance(catalog,dict) and catalog:
            for change in resolve_graph(workflow,catalog):
                log_fn('Resolved model path: '+change)
    out_dir = dest / 'generated'
    out_dir.mkdir(parents=True, exist_ok=True)
    (dest / 'workflow.json').write_text(json.dumps(workflow, indent=2), encoding='utf8')

    client_id = f'slumdawg-{uuid.uuid4().hex[:12]}'
    prompt_id_ref: dict[str, str] = {'id': ''}
    ws_stop = threading.Event()
    ws_thread = threading.Thread(target=ws_progress.listen_comfy_progress, args=(url, client_id, prompt_id_ref, ws_stop), daemon=True)
    ws_thread.start()
    log_fn(f'Submitting workflow ({len(workflow)} nodes) to {url}/prompt')
    res = _request_json('/prompt', method='POST', payload={'prompt': workflow, 'client_id': client_id}, timeout=30, url=url)
    node_errors = res.get('node_errors')
    if node_errors:
        ws_stop.set()
        raise RuntimeError(f'ComfyUI node validation errors: {json.dumps(node_errors)}')
    prompt_id = res.get('prompt_id')
    if not prompt_id:
        ws_stop.set()
        raise RuntimeError(f'ComfyUI did not return prompt_id: {res}')
    prompt_id_ref['id'] = prompt_id
    job_id = payload.get("_progress_parent") or dest.name
    with _job_prompts_lock:
        _job_prompts[job_id] = prompt_id
    log_fn(f'Queued ComfyUI prompt_id={prompt_id}')

    deadline = time.monotonic() + timeout
    history_entry = None
    last_status = ''
    try:
        while time.monotonic() < deadline:
            if cancel_check():
                log_fn('Cancellation requested; sending /interrupt to ComfyUI')
                interrupt(url=url)
                raise InterruptedError('Cancelled by user')
            history = _request_json(f'/history/{urllib.parse.quote(prompt_id)}', timeout=15, url=url)
            if isinstance(history, dict) and prompt_id in history:
                entry = history[prompt_id]
                st = entry.get('status', {})
                if st.get('status_str') == 'error':
                    msgs = st.get('messages', [])
                    for event, detail in reversed(msgs):
                        if event == 'execution_error':
                            raise RuntimeError(f"{detail.get('node_type', 'ComfyUI')}: {detail.get('exception_message', 'Execution failed')}")
                    raise RuntimeError('ComfyUI stopped before completing this job.')
                if st.get('completed') or entry.get('outputs'):
                    history_entry = entry
                    break
            if last_status != 'running':
                log_fn('Waiting for ComfyUI execution...')
                last_status = 'running'
            time.sleep(poll_interval)
    finally:
        ws_stop.set()
        with _job_prompts_lock:
            _job_prompts.pop(job_id, None)
        ws_progress.clear_progress(prompt_id)

    if not history_entry:
        raise TimeoutError(f'ComfyUI prompt {prompt_id} timed out after {int(timeout)}s')

    items = _extract_output_items(history_entry)
    if workflow.get('31', {}).get('class_type') == 'H3ResultPreview':
        clip = history_entry['outputs']['31']['h3_result'][0]['clip']
        if not re.fullmatch(r'StudioH3/[a-f0-9-]+/[a-zA-Z0-9_.-]+\.mp4', clip):
            raise ValueError('Unexpected H3 output path')
        (dest/'h3.txt').write_text(clip,encoding='utf8')
        folder, name = clip.rsplit('/',1)
        items = [{'filename':name,'subfolder':folder,'type':'output'}]
    if not items:
        raise RuntimeError('ComfyUI finished without recognized output files')

    saved: list[Path] = []
    for idx, item in enumerate(items, 1):
        suffix = Path(item['filename']).suffix.lower()
        if suffix not in ALLOWED_OUTPUT_EXT:
            log_fn(f'Skipping unsupported output extension: {item["filename"]}')
            continue
        query = urllib.parse.urlencode({'filename': item['filename'], 'subfolder': item['subfolder'], 'type': item['type']})
        raw = _download_bytes(f'/view?{query}', timeout=120, url=url)
        safe_name = re.sub(r'[^a-zA-Z0-9._-]', '_', item['filename'])
        target = out_dir / f'{idx:02d}_{safe_name}'
        target.write_bytes(raw)
        log_fn(f'Saved output {idx}/{len(items)}: {target.name} ({len(raw):,} bytes)')
        saved.append(target)

    if not saved:
        raise RuntimeError('ComfyUI outputs contained no supported media files')
    return saved


def _pick_enum_value(spec: Any, preferred: tuple[str, ...] = ()) -> Any:
    """Choose the first matching choice from a ComfyUI COMBO input spec."""
    if not (isinstance(spec, list) and spec and isinstance(spec[0], list) and spec[0]):
        return None
    opts = spec[0]
    for pref in preferred:
        for opt in opts:
            if pref.lower() in str(opt).lower():
                return opt
    return opts[0]


def _default_input_value(spec: Any, preferred: tuple[str, ...] = ()) -> Any:
    """Derive a safe default value for a ComfyUI required/optional input spec."""
    if not isinstance(spec, list) or not spec:
        return None
    first = spec[0]
    meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if 'default' in meta:
        return meta['default']
    if isinstance(first, list) and first:
        return _pick_enum_value(spec, preferred)
    if first == 'INT':
        return int(meta.get('min', 0))
    if first == 'FLOAT':
        return float(meta.get('min', 1.0))
    if first == 'BOOLEAN':
        return False
    if first == 'STRING':
        return ''
    return None


def detect_trellis2_nodes(timeout: float = 3.0) -> dict[str, Any]:
    """Detect ComfyUI-Trellis2 node availability via live /object_info or disk fallback."""
    from . import local_models

    online = False
    try:
        info = _request_json('/object_info', timeout=timeout)
        online = True
        if isinstance(info, dict):
            t2_keys = sorted(k for k in info if 'trellis2' in k.lower() or 'trellis' in k.lower())
            if t2_keys:
                loader = next((k for k in t2_keys if 'loadmodel' in k.lower()), None)
                gen = next((k for k in t2_keys if 'meshwithvoxel' in k.lower() or 'imageto3d' in k.lower()), None)
                exporter = next((k for k in t2_keys if 'export' in k.lower() or 'saveglb' in k.lower() or 'toglb' in k.lower()), None)
                native_stages = [k for k in t2_keys if any(x in k.lower() for x in ('shapestage', 'texturestage', 'vaedecodeshape', 'vaedecodetexture'))]
                unets = info.get('UNETLoader', {}).get('input', {}).get('required', {}).get('unet_name', [[]])[0]
                cvs = info.get('CLIPVisionLoader', {}).get('input', {}).get('required', {}).get('clip_name', [[]])[0]
                vaes = info.get('VAELoader', {}).get('input', {}).get('required', {}).get('vae_name', [[]])[0]
                has_native_weights = (
                    isinstance(unets, list) and any('trellis2' in str(x).lower().replace('_','').replace('-','') for x in unets)
                    and isinstance(cvs, list) and any('dino_v3' in str(x).lower() for x in cvs)
                    and isinstance(vaes, list) and any('trellis_2_shape_vae' in str(x).lower() for x in vaes)
                )
                subset = {k: info[k] for k in t2_keys}
                if has_native_weights:
                    subset.update({k:info[k] for k in ('UNETLoader','CLIPVisionLoader','VAELoader')})
                return {
                    'online': True,
                    'installed': bool((loader and (gen or exporter)) or (has_native_weights and all(node['class_type'] in info for node in build_trellis2_native_workflow().values()))),
                    'native_stages_found': bool(native_stages),
                    'native_stages': native_stages,
                    'has_native_weights': has_native_weights,
                    'mode': 'comfyui-trellis2-native' if (native_stages and not loader) else 'comfyui-trellis2',
                    'loader': loader,
                    'generator': gen,
                    'exporter': exporter,
                    'nodes': t2_keys,
                    'object_info': subset,
                }
    except Exception:
        pass

    comfy_dir = local_models.default_comfyui_dir()
    disk_node = (comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-Trellis2') if comfy_dir else None
    disk_found = bool(disk_node and disk_node.is_dir())
    return {
        'online': online,
        'installed': False,
        'disk_found': disk_found,
        'node_dir': str(disk_node) if disk_found else None,
        'mode': 'comfyui-trellis2',
        'nodes': [],
    }


def _wire_node_inputs(
    spec_dict: dict[str, Any],
    outputs_by_type: dict[str, list[Any]],
    *,
    seed: int,
    texture_size: int = 1024,
) -> tuple[dict[str, Any], list[str]]:
    """Fill a node's required inputs by linking upstream ComfyUI outputs or safe defaults."""
    inputs: dict[str, Any] = {}
    missing: list[str] = []
    req = (spec_dict.get('input') or {}).get('required') or {}
    for name, spec in req.items():
        if not isinstance(spec, list) or not spec:
            continue
        typ = spec[0]
        if isinstance(typ, str) and typ.isupper() and typ not in {'INT', 'FLOAT', 'STRING', 'BOOLEAN', 'COMBO'}:
            if typ in outputs_by_type:
                inputs[name] = outputs_by_type[typ]
            else:
                missing.append(f'{name}:{typ}')
            continue
        low = name.lower()
        if 'seed' in low and typ == 'INT':
            inputs[name] = seed
        elif 'texture' in low and 'size' in low and typ == 'INT':
            inputs[name] = texture_size
        elif 'attn' in low or 'attention' in low or 'backend' in low:
            inputs[name] = _pick_enum_value(spec, ('sdpa',)) if isinstance(typ, list) else 'sdpa'
        else:
            val = _default_input_value(spec, ('TRELLIS.2-4B', '4B', 'fp8', 'sdpa', '1024'))
            if val is not None:
                inputs[name] = val
    return inputs, missing


def build_trellis2_native_workflow(
    *,
    unet_name: str = 'trellis_2_int8_convrot.safetensors',
    clip_vision_name: str = 'dino_v3_vit_l.safetensors',
    shape_vae_name: str = 'trellis_2_shape_vae_bf16.safetensors',
    texture_vae_name: str = 'trellis_2_texture_vae_bf16.safetensors',
    textured: bool = True,
    bake_pbr: bool = False,
    game_ready: bool = False,
    target_faces: int = 50000,
    texture_size: int = 1024,
    steps: int = 20,
    cfg: float = 4.5,
    resolution: str = '64',
    seed: int = 11,
    filename_prefix: str = '3d/Atelier_Trellis2',
) -> dict[str, Any]:
    """Native ComfyUI 0.39+ TRELLIS.2 Image-to-3D GLB workflow (geo, PaintMesh, PBR UV, or Game-Ready Normal+AO!)."""
    wf: dict[str, Any] = {
        '1': {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}},
        '2': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
        '3': {'class_type': 'CLIPVisionLoader', 'inputs': {'clip_name': clip_vision_name}},
        '4': {'class_type': 'VAELoader', 'inputs': {'vae_name': shape_vae_name}},
        '5': {'class_type': 'Trellis2Conditioning', 'inputs': {'clip_vision_model': ['3', 0], 'image': ['1', 0]}},
        '6': {'class_type': 'EmptyTrellis2LatentStructure', 'inputs': {'batch_size': 1}},
        '7': {
            'class_type': 'KSampler',
            'inputs': {
                'seed': int(seed), 'steps': int(steps), 'cfg': float(cfg),
                'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
                'model': ['2', 0], 'positive': ['5', 0], 'negative': ['5', 1], 'latent_image': ['6', 0],
            },
        },
        '8': {'class_type': 'VaeDecodeStructureTrellis2', 'inputs': {'samples': ['7', 0], 'vae': ['4', 0], 'resolution': str(resolution)}},
        '9': {'class_type': 'Trellis2ShapeStage', 'inputs': {'positive': ['5', 0], 'negative': ['5', 1], 'voxel': ['8', 0]}},
        '10': {
            'class_type': 'KSampler',
            'inputs': {
                'seed': int(seed), 'steps': int(steps), 'cfg': float(cfg),
                'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
                'model': ['2', 0], 'positive': ['9', 0], 'negative': ['9', 1], 'latent_image': ['9', 2],
            },
        },
        '11': {'class_type': 'VaeDecodeShapeTrellis', 'inputs': {'samples': ['10', 0], 'vae': ['4', 0]}},
    }
    if textured and texture_vae_name:
        wf['12'] = {'class_type': 'VAELoader', 'inputs': {'vae_name': texture_vae_name}}
        wf['13'] = {'class_type': 'Trellis2TextureStage', 'inputs': {'positive': ['5', 0], 'negative': ['5', 1], 'shape_latent': ['10', 0]}}
        wf['14'] = {
            'class_type': 'KSampler',
            'inputs': {
                'seed': int(seed), 'steps': int(steps), 'cfg': float(cfg),
                'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
                'model': ['2', 0], 'positive': ['13', 0], 'negative': ['13', 1], 'latent_image': ['13', 2],
            },
        }
        wf['15'] = {'class_type': 'VaeDecodeTextureTrellis', 'inputs': {'samples': ['14', 0], 'vae': ['12', 0], 'shape_subdivides': ['11', 1]}}
        if bake_pbr:
            ts = max(512, min(4096, int(texture_size or 1024)))
            if game_ready:
                faces = max(2000, min(500000, int(target_faces or 50000)))
                wf['16'] = {'class_type': 'FillHoles', 'inputs': {'mesh': ['11', 0], 'max_perimeter': 0.03, 'weld_epsilon_rel': 1e-5, 'max_vertices': 16, 'fill_chains': False}}
                wf['17'] = {'class_type': 'DecimateMesh', 'inputs': {'mesh': ['16', 0], 'target_face_count': faces, 'placement_mode': 'midpoint'}}
                wf['18'] = {'class_type': 'UnwrapMesh', 'inputs': {'mesh': ['17', 0], 'segmenter': 'pec', 'resolution': ts, 'padding': 2, 'weld_distance': 0.0}}
                wf['19'] = {'class_type': 'BakeTextureFromVoxel', 'inputs': {'mesh': ['18', 0], 'voxel_colors': ['15', 0], 'texture_size': ts, 'reference_mesh': ['16', 0]}}
                wf['20'] = {'class_type': 'BakeNormalMapFromMesh', 'inputs': {'low_poly': ['18', 0], 'high_poly': ['16', 0], 'resolution': ts, 'cage_distance': 0.05, 'ignore_backfaces': True}}
                wf['21'] = {'class_type': 'BakeAmbientOcclusion', 'inputs': {'low_poly': ['18', 0], 'high_poly': ['16', 0], 'resolution': ts, 'samples': 32, 'max_distance': 0.5, 'strength': 1.0, 'bias': 0.01}}
                wf['22'] = {'class_type': 'ApplyTextureToMesh', 'inputs': {'mesh': ['18', 0], 'base_color': ['19', 0], 'metallic': ['19', 1], 'roughness': ['19', 2], 'occlusion': ['21', 0], 'normal_map': ['20', 0]}}
                wf['23'] = {'class_type': 'SaveGLB', 'inputs': {'mesh': ['22', 0], 'filename_prefix': filename_prefix}}
            else:
                wf['16'] = {'class_type': 'UnwrapMesh', 'inputs': {'mesh': ['11', 0], 'segmenter': 'pec', 'resolution': ts, 'padding': 2, 'weld_distance': 0.0}}
                wf['17'] = {'class_type': 'BakeTextureFromVoxel', 'inputs': {'mesh': ['16', 0], 'voxel_colors': ['15', 0], 'texture_size': ts}}
                wf['18'] = {'class_type': 'ApplyTextureToMesh', 'inputs': {'mesh': ['16', 0], 'base_color': ['17', 0], 'metallic': ['17', 1], 'roughness': ['17', 2]}}
                wf['19'] = {'class_type': 'SaveGLB', 'inputs': {'mesh': ['18', 0], 'filename_prefix': filename_prefix}}
        else:
            wf['16'] = {'class_type': 'PaintMesh', 'inputs': {'mesh': ['11', 0], 'voxel_colors': ['15', 0]}}
            wf['17'] = {'class_type': 'SaveGLB', 'inputs': {'mesh': ['16', 0], 'filename_prefix': filename_prefix}}
    else:
        wf['12'] = {'class_type': 'SaveGLB', 'inputs': {'mesh': ['11', 0], 'filename_prefix': filename_prefix}}
    return wf


def build_trellis2_workflow(
    object_info: dict[str, Any],
    *,
    seed: int | None = None,
    texture_size: int = 1024,
    resolution: str = '64',
    steps: int = 20,
    textured: bool = True,
    bake_pbr: bool = True,
    game_ready: bool = False,
    target_faces: int = 50000,
    preferred: str | None = None,
) -> dict[str, Any]:
    """Dynamically assemble a ComfyUI-Trellis2 API workflow from live /object_info."""
    if not isinstance(object_info, dict) or not object_info:
        raise ValueError('ComfyUI-Trellis2 object_info is empty')
    use_seed = int(seed if seed is not None else time.time() * 1000) % 2147483647
    keys = sorted(object_info.keys())
    loader = next((k for k in keys if 'loadmodel' in k.lower()), None)
    if not loader and 'Trellis2ShapeStage' in object_info and 'VaeDecodeShapeTrellis' in object_info:
        def names(kind,field,token):
            choices=object_info.get(kind,{}).get('input',{}).get('required',{}).get(field,[[]])[0]
            return [v for v in choices if token.replace('_','') in str(v).lower().replace('_','').replace('-','')] if isinstance(choices,list) else []
        args={}
        for key,kind,field,token in [('unet_name','UNETLoader','unet_name','trellis_2'),
                                     ('clip_vision_name','CLIPVisionLoader','clip_name','dino_v3'),
                                     ('shape_vae_name','VAELoader','vae_name','trellis_2_shape_vae')]:
            available=names(kind,field,token)
            if key=='unet_name' and preferred:
                args[key]=preferred
            elif available:
                args[key]=available[0]
        tex_vaes = names('VAELoader', 'vae_name', 'trellis_2_texture_vae')
        has_tex_nodes = all(n in object_info for n in ('Trellis2TextureStage', 'VaeDecodeTextureTrellis'))
        has_bake_nodes = all(n in object_info for n in ('UnwrapMesh', 'BakeTextureFromVoxel', 'ApplyTextureToMesh'))
        has_game_nodes = all(n in object_info for n in ('FillHoles', 'DecimateMesh', 'BakeNormalMapFromMesh', 'BakeAmbientOcclusion'))
        has_paint_node = 'PaintMesh' in object_info
        use_tex = bool(textured and tex_vaes and has_tex_nodes and (has_bake_nodes or has_paint_node))
        use_bake = bool(use_tex and bake_pbr and has_bake_nodes)
        use_game = bool(use_bake and game_ready and has_game_nodes)
        if use_tex:
            args['texture_vae_name'] = tex_vaes[0]
        res_clean = str(resolution) if str(resolution) in {'32', '64', '128'} else '64'
        return build_trellis2_native_workflow(
            seed=use_seed, resolution=res_clean, steps=max(8, min(40, int(steps))),
            textured=use_tex, bake_pbr=use_bake, game_ready=use_game,
            target_faces=int(target_faces or 50000), texture_size=int(texture_size or 1024), **args,
        )
    gen = next((k for k in keys if 'meshwithvoxeladvanced' in k.lower()), None) or \
          next((k for k in keys if 'meshwithvoxel' in k.lower()), None) or \
          next((k for k in keys if 'imageto3d' in k.lower()), None)
    exporter = next((k for k in keys if 'exportmesh' in k.lower() or 'exportglb' in k.lower() or 'toglb' in k.lower() or 'saveglb' in k.lower()), None)
    if not loader or not gen:
        raise RuntimeError(
            'Could not find TRELLIS 2 loader/generator nodes in ComfyUI. '
            'Make sure visualbruno/ComfyUI-Trellis2 is installed and restart ComfyUI.'
        )

    wf: dict[str, Any] = {
        '1': {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}},
    }
    outputs: dict[str, list[Any]] = {'IMAGE': ['1', 0], 'MASK': ['1', 1]}

    def register_outputs(nid: str, cls_name: str) -> None:
        ret = object_info.get(cls_name, {}).get('output') or []
        for idx, t in enumerate(ret):
            if isinstance(t, str) and t not in outputs:
                outputs[t] = [nid, idx]

    # Node 2: Loader
    l_in, l_miss = _wire_node_inputs(object_info[loader], outputs, seed=use_seed, texture_size=texture_size)
    if l_miss:
        raise RuntimeError(f'{loader} requires unsupported upstream inputs: {", ".join(l_miss)}')
    wf['2'] = {'class_type': loader, 'inputs': l_in}
    register_outputs('2', loader)

    # Optional Node 3: Background removal helper if generator expects preprocessed image/mask
    rembg = next((k for k in keys if 'rembg' in k.lower() or 'removebackground' in k.lower()), None)
    gen_in, gen_miss = _wire_node_inputs(object_info[gen], outputs, seed=use_seed, texture_size=texture_size)
    next_id = 3
    if gen_miss and rembg:
        r_in, r_miss = _wire_node_inputs(object_info[rembg], outputs, seed=use_seed, texture_size=texture_size)
        if not r_miss:
            rid = str(next_id)
            next_id += 1
            wf[rid] = {'class_type': rembg, 'inputs': r_in}
            register_outputs(rid, rembg)
            gen_in, gen_miss = _wire_node_inputs(object_info[gen], outputs, seed=use_seed, texture_size=texture_size)
    if gen_miss:
        raise RuntimeError(
            f'{gen} needs upstream nodes not auto-wired ({", ".join(gen_miss)}). '
            'Open ComfyUI-Trellis2/example_workflows/MeshWithTexturing.json in ComfyUI and verify node setup.'
        )
    gid = str(next_id)
    next_id += 1
    wf[gid] = {'class_type': gen, 'inputs': gen_in}
    register_outputs(gid, gen)

    # Optional Exporter node to write .glb file
    if exporter:
        e_in, e_miss = _wire_node_inputs(object_info[exporter], outputs, seed=use_seed, texture_size=texture_size)
        if not e_miss:
            if 'filename_prefix' in (object_info[exporter].get('input', {}).get('required') or {}):
                e_in['filename_prefix'] = 'Ibrahims_3D'
            wf[str(next_id)] = {'class_type': exporter, 'inputs': e_in}
    return wf
