from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import adapters, app_bridge, capabilities, character_bridge, civitai, comfyui, core, creative_tools, db_backup, director, discovery, documents, engine_manager as manager, local_models, maintenance, mcp_registry, memory, model_registry, ollama, orchestrator, plugins, procedural_3d, projects, resource_manager, router, security_scan, self_check, showcase, skills, trainer, updates, watchdog, web_builder, workflow_profiles


_shutdown_hook = None
_shutdown_lock = threading.Lock()
_shutdown_result = None
_show_window_hook = None
_SESSION_SECRET = secrets.token_bytes(32)
_AUTH_LOCK = threading.Lock()
_AUTH_FAILURES: dict[str, list[float]] = {}
_AUTH_WINDOW_SEC = 300.0
_AUTH_LOCKOUT_SEC = 60.0
_AUTH_MAX_FAILURES = 8
_AUTH_BURST_DEDUP_SEC = 1.5
_LOOPBACK_CLIENTS = {'127.0.0.1', '::1', 'testclient'}


def _is_loopback_request(request: Request) -> bool:
    client_ip = (request.client.host if request.client else '127.0.0.1')
    return client_ip in _LOOPBACK_CLIENTS


def _require_loopback(request: Request, detail: str = 'This action is restricted to localhost on the PC.') -> None:
    if not _is_loopback_request(request):
        raise HTTPException(403, detail)


def _session_token(remote_pin: str) -> str:
    return hmac.new(_SESSION_SECRET, f'ibrahims-studio:{remote_pin}'.encode('utf-8'), hashlib.sha256).hexdigest()


def _is_rate_limited(client_ip: str) -> bool:
    now = time.monotonic()
    with _AUTH_LOCK:
        hits = [t for t in _AUTH_FAILURES.get(client_ip, []) if now - t < _AUTH_WINDOW_SEC]
        if hits:
            _AUTH_FAILURES[client_ip] = hits
        else:
            _AUTH_FAILURES.pop(client_ip, None)
        return len(hits) >= _AUTH_MAX_FAILURES and (now - hits[-1]) < _AUTH_LOCKOUT_SEC


def _record_auth_failure(client_ip: str, *, allow_burst_dedup: bool = True) -> None:
    now = time.monotonic()
    with _AUTH_LOCK:
        hits = [t for t in _AUTH_FAILURES.get(client_ip, []) if now - t < _AUTH_WINDOW_SEC]
        # Parallel requests from a single page load (e.g. Promise.all) count as ONE strike,
        # so mistyping your PIN once never causes an instant lockout.
        if allow_burst_dedup and hits and (now - hits[-1]) < _AUTH_BURST_DEDUP_SEC:
            return
        hits.append(now)
        _AUTH_FAILURES[client_ip] = hits[-20:]


def _clear_auth_failures(client_ip: str) -> None:
    with _AUTH_LOCK:
        _AUTH_FAILURES.pop(client_ip, None)


def _is_sensitive_setting(key: str) -> bool:
    return key in {'unreal_project','unreal_editor','default_checkpoint','default_chat_model','setup_complete','remote_pin', 'remote_mode', 'wol_mac', 'wol_broadcast', 'wol_port', 'ace_exe', 'llm_backend', 'openai_base_url', 'civitai_api_key'} or key.endswith(('_dir', '_python', '_url'))


def set_shutdown_hook(fn) -> None:
    global _shutdown_hook, _shutdown_result
    _shutdown_hook = fn
    _shutdown_result = None


def set_show_window_hook(fn) -> None:
    global _show_window_hook
    _show_window_hook = fn


@asynccontextmanager
async def lifespan(app: FastAPI):
    core.init()
    # Initialize M1 extensible core safely — broken optional plugins never stop Studio!
    for init_fn in (
        lambda: projects.ensure_tables(),
        lambda: memory.get_provider().ensure_tables(),
        lambda: capabilities.ensure_tables(),
        lambda: plugins.discover_and_sync(),
    ):
        try:
            init_fn()
        except Exception:
            pass
    character_bridge.auto_import_if_empty()
    db_backup.maybe_daily_backup()
    discovery.start()
    try:
        yield
    finally:
        discovery.stop()


app = FastAPI(title='Atelier AI', version='0.5.0', docs_url='/api/docs', redoc_url=None, lifespan=lifespan)

FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="16" fill="#18191e" stroke="#e59164" stroke-width="3"/>'
    '<text x="50%" y="55%" dominant-baseline="middle" text-anchor="middle" '
    'font-family="Segoe UI,Arial,sans-serif" font-size="34" font-weight="800" fill="#f3c1a2">A·</text>'
    '</svg>'
)


@app.middleware('http')
async def local_browser_guard(request: Request, call_next):
    origin = request.headers.get('origin')
    raw_host = request.headers.get('host', '')
    if raw_host.startswith('['):
        host = raw_host.split(']', 1)[0].lstrip('[')
    else:
        host = raw_host.split(':', 1)[0]
    client_ip = (request.client.host if request.client else '127.0.0.1')
    is_loopback_client = client_ip in {'127.0.0.1', '::1', 'testclient'}
    cfg = core.settings()
    remote_enabled = bool(cfg.get('remote_mode', False))
    remote_pin = str(cfg.get('remote_pin') or '').strip()

    if not remote_enabled and (not is_loopback_client or host not in {'127.0.0.1','localhost','::1','testserver'}):
        return JSONResponse({'detail': 'Studio is localhost-only. Enable Remote Mode with a PIN in Settings for WireGuard/LAN.'}, status_code=403)
    if remote_enabled and host not in {'localhost','testserver'}:
        import ipaddress
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if is_loopback_client or not host.endswith(('.local','.ts.net')):
                return JSONResponse({'detail':'Use the Studio IP address or local hostname.'}, status_code=403)
    if origin and origin != f'http://{raw_host}' and origin != f'https://{raw_host}':
        return JSONResponse({'detail': 'Cross-origin requests are not allowed'}, status_code=403)
    if remote_enabled and not is_loopback_client and request.url.path.startswith('/api/') and request.url.path != '/api/health':
        if not remote_pin:
            return JSONResponse({'detail': 'Remote Mode requires a PIN set in Settings.'}, status_code=403)
        if _is_rate_limited(client_ip):
            return JSONResponse({'detail': 'Too many failed PIN attempts. Wait 60 seconds and try again.'}, status_code=429)
        auth = request.headers.get('authorization', '')
        header_pin = auth.removeprefix('Bearer ').strip() if auth.startswith('Bearer ') else request.headers.get('x-studio-pin', '').strip()
        cookie_tok = request.cookies.get('studio_session', '').strip()
        expected_tok = _session_token(remote_pin)
        header_ok = bool(header_pin) and hmac.compare_digest(header_pin, remote_pin)
        cookie_ok = bool(cookie_tok) and hmac.compare_digest(cookie_tok, expected_tok)
        if not (header_ok or cookie_ok):
            _record_auth_failure(client_ip)
            return JSONResponse({'detail': 'Invalid or missing Studio PIN.'}, status_code=401)
        _clear_auth_failures(client_ip)
        path = request.url.path.rstrip('/')
        if request.method not in {'GET','HEAD','OPTIONS'} and (
                path.startswith(('/api/manager/', '/api/studio/', '/api/comfyui/open'))
                or path in {'/api/jobs','/api/settings'} or path.endswith('/retry')):
            return JSONResponse({'detail':'Manage settings, raw workflows and system operations on the host PC.'},status_code=403)
        response = await call_next(request)
        if header_ok and not cookie_ok:
            response.set_cookie('studio_session', expected_tok, httponly=True, samesite='strict', secure=request.url.scheme=='https', path='/')
        return response
    return await call_next(request)


class AddAsset(BaseModel):
    path: str
    name: str | None = None
    kind: str = 'reference'
    license: str = 'unreviewed'
    tags: list[str] = Field(default_factory=list)


class QueueJob(BaseModel):
    engine: str
    payload: dict[str, Any] = Field(default_factory=dict)


class Assist(BaseModel):
    prompt: str = Field(min_length=1, max_length=10000)
    model: str = 'qwen3:8b'
    history: list[dict[str, str]] = Field(default_factory=list)
    keep_alive: str | int = '5m'
    num_ctx: int | None = None


class OllamaUnload(BaseModel):
    model: str | None = None


class UnrealStage(BaseModel):
    asset_ids: list[str]
    destination: str = '/Game/SlumdawgStudio/Incoming'


class MusicEdit(BaseModel):
    asset_id: str
    start: float = 0
    duration: float = 30
    gain: float = 0
    fade_in: float = 0
    fade_out: float = 0
    format: str = 'wav'


class DownloadPlan(BaseModel):
    key: str
    files: list[str]


class ConfirmPlan(BaseModel):
    token: str
    confirmed: bool = False


class SetupAction(BaseModel):
    key: str
    action: str
    confirmed: bool = False


class ComfyValidate(BaseModel):
    workflow: dict[str, Any] | str


class ChatCreate(BaseModel):
    title: str = 'New Chat'


class ChatPatch(BaseModel):
    title: str | None = None
    pinned: bool | None = None


class PresetSave(BaseModel):
    id: str | None = None
    name: str
    category: str = 'general'
    prompt: str
    mode: str = 'auto'
    checkpoint: str = ''
    use_loras: bool = True
    upscale: bool = False
    batch: int = 1


class UnrealPackChat(BaseModel):
    destination: str = '/Game/IbrahimsStudio'
    include_unapproved: bool = False


class ChatSend(BaseModel):
    h3_mode: str = Field(default='classic', pattern='^(classic|motion|bridge|preview)$')
    review_details: str = Field(default='', max_length=300)
    review_attempts: int = Field(default=1,ge=1,le=4)
    h3_detail: bool = False
    compare_id: str | None = None
    wardrobe: dict[str, str] = Field(default_factory=dict, max_length=2)
    painted_mask: bool = False
    attachment_ids: list[str] = Field(default_factory=list, max_length=16)
    auto_director: bool = True  # Preserve older clients. Desktop sends False.
    prompt: str = Field(min_length=1, max_length=10000)
    mode: str = 'auto'
    asset_id: str | None = None
    pose_asset_id: str | None = None
    profile_id: str | None = None
    checkpoint: str | None = None
    model: str | None = None
    keep_alive: str | int = '5m'
    use_loras: bool = True
    upscale: bool = False
    seed: int | None = None
    batch: int = 1
    quality: str = 'balanced'
    aspect: str = Field(default='auto', max_length=16)
    negative_prompt: str = Field(default='', max_length=2000)
    hires_fix: bool = False
    face_detailer: bool = False
    extra_loras: list[dict[str, Any]] = Field(default_factory=list, max_length=6)


class AutoFixReq(BaseModel):
    asset_id: str
    user_prompt: str
    profile_id: str | None = None
    checkpoint: str | None = None


class AnimateReq(BaseModel):
    prompt: str = 'subtle cinematic motion, natural camera movement'
    fast_4step: bool = True
    length: int = 49
    engine: str = 'auto'


class WolReq(BaseModel):
    mac: str | None = None
    broadcast: str | None = None
    port: int | None = None


class PluginEnableReq(BaseModel):
    approved_permissions: list[str] = Field(default_factory=list)


class CapabilityRouteReq(BaseModel):
    capability: str
    profile: str = 'production'
    preferred_provider: str | None = None
    commercial_only: bool = False


class ProjectCreateReq(BaseModel):
    name: str
    kind: str = 'general'
    description: str = ''
    settings: dict[str, Any] = Field(default_factory=dict)
    workflow_ids: list[str] = Field(default_factory=list)
    reference_asset_ids: list[str] = Field(default_factory=list)


class ProjectPatchReq(BaseModel):
    name: str | None = None
    kind: str | None = None
    description: str | None = None
    settings: dict[str, Any] | None = None
    workflow_ids: list[str] | None = None
    reference_asset_ids: list[str] | None = None


class ProjectAssetReq(BaseModel):
    asset_id: str
    role: str = 'generated'


class MemoryCreateReq(BaseModel):
    content: str
    scope: str = 'personal'
    scope_id: str = ''
    title: str = ''
    tags: list[str] = Field(default_factory=list)
    importance: float = 0.5
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryPatchReq(BaseModel):
    title: str | None = None
    content: str | None = None
    tags: list[str] | None = None
    importance: float | None = None
    feedback_score: float | None = None
    metadata: dict[str, Any] | None = None


class ProductionCreate(BaseModel):
    prompt: str = Field(min_length=3, max_length=10000)
    chat_id: str | None = None
    project_mode: str = 'cinematic'
    profile: str = 'production'
    character_ids: list[str] = Field(default_factory=list)
    use_ollama: bool = True
    auto_run: bool = False


class ShotPatch(BaseModel):
    title: str | None = None
    visual_prompt: str | None = None
    camera_movement: str | None = None
    lighting: str | None = None
    costume: str | None = None
    duration_sec: float | None = None
    dialogue: str | None = None
    sfx_prompt: str | None = None
    seed: int | None = None


class ProductionMusicReq(BaseModel):
    music_prompt: str | None = None


class ProductionRunReq(BaseModel):
    include_video: bool = True
    include_music: bool = True


class ProfileSave(BaseModel):
    id: str
    name: str
    payload: dict[str, Any] = Field(default_factory=dict)


class ImportDir(BaseModel):
    path: str | None = None


class TrainDataset(BaseModel):
    dataset_dir: str


class TrainCaption(BaseModel):
    dataset_dir: str
    trigger: str
    model: str | None = None
    overwrite: bool = False


class TrainStart(BaseModel):
    name: str
    trigger: str
    dataset_dir: str
    preset: str = 'face_lock'
    base_model: str = ''
    epochs: int | None = None
    rank: int | None = None
    alpha: int | None = None
    resolution: int | None = None


@app.get('/favicon.ico', include_in_schema=False)
def favicon():
    return Response(content=FAVICON_SVG, media_type='image/svg+xml')


@app.get('/', response_class=HTMLResponse)
def home():
    return (core.ROOT / 'web' / 'index.html').read_text(encoding='utf8')


@app.get('/mobile', response_class=HTMLResponse)
def mobile_home():
    # Serve the full responsive Atelier AI (not a stripped-down lite page)
    return (core.ROOT / 'web' / 'index.html').read_text(encoding='utf8')


@app.get('/mobile/manifest.json')
def mobile_manifest():
    return FileResponse(core.ROOT / 'web' / 'manifest.json', media_type='application/manifest+json')


@app.get('/mobile/sw.js')
def mobile_sw():
    return FileResponse(core.ROOT / 'web' / 'sw.js', media_type='text/javascript')


@app.get('/continuity.js')
def continuity_js():
    return FileResponse(core.ROOT / 'web' / 'continuity.js', media_type='text/javascript')


@app.get('/vendor/{name}')
def viewer_module(name: str):
    if name not in {'viewer.js','three.module.min.js','GLTFLoader.js','OrbitControls.js','BufferGeometryUtils.js','qrcode.min.js'}:
        raise HTTPException(404)
    return FileResponse(core.ROOT / 'web' / 'vendor' / name, media_type='text/javascript')


@app.get('/activity.js')
def activity_js():
    return FileResponse(core.ROOT / 'web' / 'activity.js',media_type='text/javascript')


@app.get('/creative_ui.js')
def creative_ui_js():
    return FileResponse(core.ROOT / 'web' / 'creative_ui.js', media_type='text/javascript')


@app.get('/studio_next.js')
def studio_next_js():
    return FileResponse(core.ROOT / 'web' / 'studio_next.js', media_type='text/javascript')


@app.get('/studio_pro.js')
def studio_pro_js():
    return FileResponse(core.ROOT / 'web' / 'studio_pro.js', media_type='text/javascript')


@app.get('/retouch.js')
def retouch_js():
    return FileResponse(core.ROOT / 'web' / 'retouch.js', media_type='text/javascript')


@app.get('/studio_ux.js')
def studio_ux_js():
    return FileResponse(core.ROOT / 'web' / 'studio_ux.js', media_type='text/javascript')


@app.get('/studio_craft.js')
def studio_craft_js():
    return FileResponse(core.ROOT / 'web' / 'studio_craft.js', media_type='text/javascript')


@app.get('/studio_lab.js')
def studio_lab_js():
    return FileResponse(core.ROOT / 'web' / 'studio_lab.js', media_type='text/javascript')


@app.get('/studio_suite.js')
def studio_suite_js():
    return FileResponse(core.ROOT / 'web' / 'studio_suite.js', media_type='text/javascript')


@app.get('/web_builder.js')
def web_builder_js():
    return FileResponse(core.ROOT / 'web' / 'web_builder.js', media_type='text/javascript')


@app.get('/gallery_ctx.js')
def gallery_ctx_js():
    return FileResponse(core.ROOT / 'web' / 'gallery_ctx.js', media_type='text/javascript')


@app.get('/lu_features.js')
def lu_features_js():
    return FileResponse(core.ROOT / 'web' / 'lu_features.js', media_type='text/javascript')


@app.get('/workshop.js')
def workshop_js():
    return FileResponse(core.ROOT / 'web' / 'workshop.js', media_type='text/javascript')


@app.get('/api/comfyui/node-types')
def installed_node_types(request: Request):
    _require_loopback(request)
    try:
        return sorted(comfyui._request_json('/object_info', timeout=20).keys())
    except Exception as exc:
        raise HTTPException(503, 'Cannot read nodes. Start ComfyUI and check its connection.') from exc


@app.get('/identity.js')
def identity_js():
    return FileResponse(core.ROOT / 'web' / 'identity.js', media_type='text/javascript')


@app.get('/app.js')
def app_js():
    return FileResponse(core.ROOT / 'web' / 'app.js', media_type='text/javascript')


@app.get('/style.css')
def css():
    return FileResponse(core.ROOT / 'web' / 'style.css', media_type='text/css')


@app.get('/api/health')
def health(request: Request):
    cfg = core.settings()
    client_ip = (request.client.host if request.client else '127.0.0.1')
    is_loopback = client_ip in {'127.0.0.1', '::1', 'testclient'}
    remote_enabled = bool(cfg.get('remote_mode', False))
    pin_required = remote_enabled and bool(str(cfg.get('remote_pin') or '').strip())
    data = {
        'status': 'ok',
        'name': 'Atelier AI',
        'version': '0.5.0',
        'build': 'portable-compatibility-3',
        'remote_mode': remote_enabled,
        'pin_required': pin_required,
    }
    if is_loopback:
        data['data'] = str(core.DATA)
    return data


@app.middleware('http')
async def privacy_headers(request: Request, call_next):
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    if request.url.path.startswith('/api/'):
        response.headers['Cache-Control']='private, no-store'
    return response


@app.middleware('http')
async def chat_job_origin(request: Request, call_next):
    cid=request.headers.get('x-studio-chat')
    path=request.url.path.rstrip('/')
    action=path.split('/')[-1]
    labels={'animate':'Animate','upscale':'Upscale','to-3d':'3D','export-fbx':'FBX',
            'jobs':'Workflow','retry':'Retry','action':'Setup','start':'Download'}
    if cid and request.method=='POST' and not path.startswith('/api/chats/'):
        token=core.job_origin.set((cid,labels.get(action,'Studio')))
        try:
            return await call_next(request)
        finally:
            core.job_origin.reset(token)
    return await call_next(request)


@app.get('/api/compatibility')
def compatibility_report(request: Request):
    _require_loopback(request)
    from .compatibility import report
    return report()


@app.get('/api/diagnostics')
def diagnostics():
    info = core.machine()
    from .compatibility import hardware
    info['automatic']=hardware(info.get('gpu') or [])
    info['tools'] = {tool: (core.find_blender() if tool == 'blender' else shutil.which(tool)) for tool in ['python', 'git', 'ffmpeg', 'ffprobe', 'blender', 'ollama', 'nvidia-smi', 'espeak-ng']}
    info['engines'] = core.catalog()
    return info


@app.get('/api/gpu/status')
def gpu_status():
    from urllib.parse import urlparse
    from . import discovery
    ol = ollama.list_models(timeout=1.2)
    cf = comfyui.status(timeout=1.5)
    cfg = core.settings()
    lan_ip = discovery._pick_lan_ip() or ''
    def _urls(raw: str, default_port: int) -> tuple[str, str]:
        u = str(raw or '').strip().rstrip('/')
        if not u:
            u = f'http://127.0.0.1:{default_port}'
        p = urlparse(u)
        port = p.port or default_port
        host = p.hostname or '127.0.0.1'
        lan = f'{p.scheme or "http"}://{lan_ip}:{port}' if (lan_ip and host in {'127.0.0.1', 'localhost', '0.0.0.0', '::1'}) else u
        return u, lan
    ol_local, ol_lan = _urls(cfg.get('ollama_url', 'http://127.0.0.1:11434'), 11434)
    cf_local, cf_lan = _urls(cfg.get('comfyui_url', 'http://127.0.0.1:8188'), 8188)
    return {
        'gpu': core.query_gpu(),
        'ollama_online': bool(ol.get('online')),
        'ollama_running': ol.get('running', []),
        'ollama_url': ol_local,
        'ollama_lan_url': ol_lan,
        'comfyui': cf,
        'comfyui_url': cf_local,
        'comfyui_lan_url': cf_lan,
        'lan_ip': lan_ip,
    }


@app.get('/api/resource/status')
def api_resource_status():
    return resource_manager.snapshot()


@app.get('/api/resource/fit')
def api_resource_fit(vram_gb: float = 0.0, ram_gb: float = 0.0):
    return resource_manager.check_fit(vram_gb=vram_gb, ram_gb=ram_gb)


# ---------- M1: Plugin Manifest Registry ----------
@app.get('/api/plugins')
def api_list_plugins():
    return {'api_version': plugins.PLUGIN_API_VERSION, 'plugins': plugins.list_plugins()}


@app.post('/api/plugins/sync')
def api_sync_plugins(request: Request):
    _require_loopback(request, 'Syncing local plugin folders is localhost-only.')
    return {'api_version': plugins.PLUGIN_API_VERSION, 'plugins': plugins.discover_and_sync()}


@app.post('/api/plugins/validate')
def api_validate_plugin(manifest: dict[str, Any]):
    return plugins.validate_manifest(manifest)


@app.post('/api/plugins/{pid}/enable')
def api_enable_plugin(pid: str, request: Request, p: PluginEnableReq = PluginEnableReq()):
    _require_loopback(request, 'Enabling plugins is localhost-only.')
    try:
        return plugins.set_enabled(pid, True, approved_permissions=p.approved_permissions)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/plugins/{pid}/disable')
def api_disable_plugin(pid: str, request: Request):
    _require_loopback(request, 'Disabling plugins is localhost-only.')
    try:
        return plugins.set_enabled(pid, False)
    except LookupError as e:
        raise HTTPException(404, str(e))


@app.post('/api/plugins/{pid}/rollback')
def api_rollback_plugin(pid: str, request: Request):
    _require_loopback(request, 'Rolling back plugins is localhost-only.')
    try:
        return plugins.rollback_plugin(pid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/plugins/{pid}/health')
def api_plugin_health(pid: str):
    try:
        return plugins.health_check(pid)
    except LookupError as e:
        raise HTTPException(404, str(e))


# ---------- M1: Capability-Based Router ----------
@app.get('/api/capabilities')
def api_list_capabilities(live: bool = False):
    return capabilities.list_capabilities(check_live=live)


@app.post('/api/capabilities/route')
def api_route_capability(p: CapabilityRouteReq):
    snap = resource_manager.snapshot()
    g = snap['gpu'][0] if snap['gpu'] else None
    free_vram = (int(g.get('free_mb', 0)) / 1024) if g else None
    picked = capabilities.route(
        p.capability,
        profile=p.profile,
        preferred_provider=p.preferred_provider,
        free_vram_gb=free_vram,
        free_ram_gb=snap.get('ram_free_gb'),
        commercial_only=p.commercial_only,
    )
    return {'capability': p.capability, 'selected': picked, 'ram_pressure': snap.get('ram_pressure', False)}


# ---------- M1: General-Purpose Projects ----------
@app.get('/api/projects')
def api_list_projects():
    return projects.list_projects()


@app.post('/api/projects')
def api_create_project(p: ProjectCreateReq):
    try:
        return projects.create_project(
            p.name, kind=p.kind, description=p.description, settings=p.settings,
            workflow_ids=p.workflow_ids, reference_asset_ids=p.reference_asset_ids,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/projects/{pid}')
def api_get_project(pid: str):
    p = projects.get_project(pid)
    if not p:
        raise HTTPException(404, 'Project not found')
    return p


@app.patch('/api/projects/{pid}')
def api_patch_project(pid: str, p: ProjectPatchReq):
    data = {k: v for k, v in p.model_dump().items() if v is not None}
    updated = projects.update_project(pid, data)
    if not updated:
        raise HTTPException(404, 'Project not found')
    return updated


@app.delete('/api/projects/{pid}')
def api_delete_project(pid: str):
    try:
        if not projects.delete_project(pid):
            raise HTTPException(404, 'Project not found')
        return {'deleted': pid}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/projects/{pid}/assets')
def api_link_project_asset(pid: str, p: ProjectAssetReq):
    try:
        return projects.link_asset(pid, p.asset_id, role=p.role)
    except LookupError as e:
        raise HTTPException(404, str(e))


# ---------- M1: Scoped Personal Memory (SQLite + FTS5) ----------
@app.get('/api/memory/providers')
def api_memory_providers():
    return {'active': memory.get_provider().name, 'providers': memory.list_providers()}


@app.get('/api/memory/export')
def api_memory_export(scope: str | None = None, scope_id: str | None = None):
    return memory.export_all(scope=scope, scope_id=scope_id)


@app.get('/api/memory/search')
def api_memory_search(q: str = '', scope: str | None = None, scope_id: str | None = None, limit: int = 20):
    return memory.search(q, scope=scope, scope_id=scope_id, limit=limit)


@app.get('/api/memory')
def api_list_memory(scope: str | None = None, scope_id: str | None = None, limit: int = 100):
    return memory.list_memories(scope=scope, scope_id=scope_id, limit=limit)


@app.post('/api/memory')
def api_create_memory(p: MemoryCreateReq):
    try:
        return memory.add(
            p.content, scope=p.scope, scope_id=p.scope_id, title=p.title,
            tags=p.tags, importance=p.importance, metadata=p.metadata,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch('/api/memory/{mid}')
def api_patch_memory(mid: str, p: MemoryPatchReq):
    data = {k: v for k, v in p.model_dump().items() if v is not None}
    try:
        updated = memory.update(mid, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not updated:
        raise HTTPException(404, 'Memory item not found')
    return updated


@app.delete('/api/memory/{mid}')
def api_delete_memory(mid: str):
    if not memory.delete(mid):
        raise HTTPException(404, 'Memory item not found')
    return {'deleted': mid}


# ---------- Phase B: Model Registry, Goals, Tasks, Skills & Plugin Lifecycle ----------
@app.post('/api/plugins/plan')
def api_plan_plugin(manifest: dict[str, Any]):
    return plugins.plan_install(manifest)


@app.post('/api/plugins/{pid}/quarantine')
def api_quarantine_plugin(pid: str, request: Request, body: dict[str, Any] = {}):
    _require_loopback(request, 'Quarantining plugins is localhost-only.')
    try:
        return plugins.quarantine_plugin(pid, str(body.get('reason') or 'manual_quarantine'))
    except LookupError as e:
        raise HTTPException(404, str(e))


@app.get('/api/plugins/{pid}/history')
def api_plugin_history(pid: str):
    return plugins.plugin_history(pid)


@app.delete('/api/plugins/{pid}')
def api_remove_plugin(pid: str, request: Request):
    _require_loopback(request, 'Removing plugins is localhost-only.')
    try:
        if not plugins.remove_plugin(pid):
            raise HTTPException(404, 'Plugin not found')
        return {'deleted': pid}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/models/registry')
def api_list_model_registry(architecture: str | None = None, health_status: str | None = None):
    return {'search_paths': model_registry.list_search_paths(), 'models': model_registry.list_models(architecture=architecture, health_status=health_status)}


@app.post('/api/models/registry/sync')
def api_sync_model_registry(request: Request, compute_hashes: bool = False):
    _require_loopback(request, 'Syncing model inventory is localhost-only.')
    return model_registry.sync_inventory(compute_hashes=compute_hashes)


@app.post('/api/models/registry/paths')
def api_add_model_search_path(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Adding model search paths is localhost-only.')
    return model_registry.add_search_path(str(body.get('path') or ''), str(body.get('label') or ''))


@app.get('/api/goals')
def api_list_goals(project_id: str | None = None):
    return skills.list_goals(project_id=project_id)


@app.post('/api/goals')
def api_create_goal(body: dict[str, Any]):
    return skills.add_goal(str(body.get('title') or ''), project_id=str(body.get('project_id') or 'general'), description=str(body.get('description') or ''), priority=int(body.get('priority') or 2))


@app.get('/api/tasks')
def api_list_tasks(project_id: str | None = None, goal_id: str | None = None):
    return skills.list_tasks(project_id=project_id, goal_id=goal_id)


@app.post('/api/tasks')
def api_create_task(body: dict[str, Any]):
    return skills.add_task(str(body.get('title') or ''), project_id=str(body.get('project_id') or 'general'), goal_id=body.get('goal_id'))


@app.get('/api/skills')
def api_list_skills(capability: str | None = None):
    return skills.list_skills(capability=capability)


@app.post('/api/skills')
def api_create_skill(body: dict[str, Any]):
    return skills.register_skill(str(body.get('name') or ''), str(body.get('instructions') or ''), version=str(body.get('version') or '1.0.0'), capability=str(body.get('capability') or 'general'), schema=body.get('schema'))


# ---------- M2: Document Intelligence (MarkItDown Isolated Plugin) ----------
@app.post('/api/documents/extract')
def api_doc_extract(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Local document path extraction is localhost-only.')
    try:
        return documents.extract_document(str(body.get('path') or ''), project_id=str(body.get('project_id') or 'general'), save_to_memory=bool(body.get('save_to_memory', True)), max_chars=int(body.get('max_chars') or 50000))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@app.post('/api/documents/compare')
def api_doc_compare(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Local document comparison is localhost-only.')
    try:
        return documents.compare_documents(str(body.get('path_a') or ''), str(body.get('path_b') or ''))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


# ---------- M3: Procedural 3D Studio (Standalone Rust CLIs) ----------
@app.get('/api/3d/procedural/status')
def api_proc3d_status():
    return procedural_3d.status()


# ---------- M4: Content & Showcase Video Studio ----------
@app.get('/api/showcase/status')
def api_showcase_status():
    return showcase.hyperframes_status()


@app.post('/api/showcase/analyze')
def api_showcase_analyze(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Project directory analysis is localhost-only.')
    try:
        return showcase.analyze_project_dir(str(body.get('project_dir') or ''))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))


@app.post('/api/showcase/render')
def api_showcase_render(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Rendering showcase videos is localhost-only.')
    try:
        return showcase.render_showcase_video(
            str(body.get('title') or 'Atelier AI'),
            list(body.get('slides') or []),
            aspect=str(body.get('aspect') or 'landscape'),
            seconds_per_slide=float(body.get('seconds_per_slide') or 3.0),
            music_asset_id=body.get('music_asset_id'),
        )
    except (RuntimeError, subprocess.SubprocessError) as e:
        raise HTTPException(400, str(e))


# ---------- M5: Studio-Managed MCP Server Registry ----------
@app.get('/api/mcp/servers')
def api_list_mcp():
    return mcp_registry.list_servers()


@app.post('/api/mcp/servers')
def api_register_mcp(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Registering MCP servers is localhost-only.')
    try:
        return mcp_registry.register_server(
            str(body.get('id') or ''), str(body.get('name') or ''), str(body.get('command') or ''),
            args=body.get('args'), cwd=str(body.get('cwd') or ''),
            license_name=str(body.get('license') or 'unspecified'),
            read_only_default=bool(body.get('read_only_default', True)),
            permissions=body.get('permissions'), notes=str(body.get('notes') or ''),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/mcp/servers/{sid}/stop')
def api_stop_mcp(sid: str, request: Request):
    _require_loopback(request, 'Stopping MCP servers is localhost-only.')
    return mcp_registry.stop_server(sid)


@app.get('/api/mcp/servers/{sid}/logs')
def api_mcp_logs(sid: str):
    return mcp_registry.get_logs(sid)


# ---------- M6: Security & Vulnerability Scanning ----------
@app.get('/api/security/plugins')
def api_security_scan_plugins():
    return security_scan.scan_plugins()


@app.get('/api/security/trivy')
def api_security_trivy_status():
    return security_scan.trivy_status()


@app.post('/api/security/trivy/scan')
def api_security_trivy_scan(request: Request, body: dict[str, Any] | None = None):
    _require_loopback(request, 'Running filesystem security scans is localhost-only.')
    return security_scan.run_trivy_fs((body or {}).get('target_dir'))


@app.get('/api/adapters')
def api_adapters(live: bool = True):
    return {
        'profiles': list(adapters.PROFILES.values()),
        'adapters': adapters.audit_engines(check_live=live),
    }


@app.post('/api/jobs/pause-queue')
def api_pause_queue():
    core.runner.pause_queue()
    return {'paused': True}


@app.post('/api/jobs/resume-queue')
def api_resume_queue():
    core.runner.resume_queue()
    return {'paused': False}


@app.post('/api/jobs/{jid}/pause')
def api_pause_job(jid: str):
    j = core.runner.pause(jid)
    if not j:
        raise HTTPException(404, 'Job not found')
    return j


@app.post('/api/jobs/{jid}/resume')
def api_resume_job(jid: str):
    j = core.runner.resume(jid)
    if not j:
        raise HTTPException(404, 'Job not found')
    return j


@app.post('/api/gpu/free')
def gpu_free():
    cfg = core.settings()
    ol = ollama.unload()
    cf = comfyui.free_memory() if comfyui.status(timeout=2).get('online') else {'ok': False, 'error': 'ComfyUI offline'}
    return {'ollama': ol, 'comfyui': cf, 'vram_budget_gb': cfg.get('vram_budget_gb', 14), 'gpu': core.query_gpu()}


@app.get('/api/engines')
def engines():
    return core.catalog()


@app.get('/api/settings')
def settings(request: Request):
    cfg = dict(core.settings())
    has_pin = bool(str(cfg.get('remote_pin') or '').strip())
    has_civitai = bool(str(cfg.get('civitai_api_key') or '').strip())
    cfg['remote_pin'] = ''
    cfg['remote_pin_set'] = has_pin
    cfg['civitai_api_key'] = ''
    cfg['civitai_api_key_set'] = has_civitai
    if not _is_loopback_request(request):
        cfg = {k:v for k,v in cfg.items() if k in {'remote_mode','remote_pin','remote_pin_set','vram_budget_gb','adaptive_images'}}
    if _is_loopback_request(request):
        cfg['desktop_tools']=desktop_tools()
    cfg['portable_build'] = bool(getattr(core,'PORTABLE',False))
    return cfg


@app.patch('/api/settings')
def patch_settings(p: dict[str, Any], request: Request):
    if not _is_loopback_request(request):
        blocked = sorted(k for k in p if _is_sensitive_setting(k))
        if blocked:
            raise HTTPException(403, f'Cannot modify sensitive host settings remotely: {", ".join(blocked)}')
    try:
        saved = dict(core.save_settings(p))
        has_pin = bool(str(saved.get('remote_pin') or '').strip())
        has_civitai = bool(str(saved.get('civitai_api_key') or '').strip())
        saved['remote_pin'] = ''
        saved['remote_pin_set'] = has_pin
        saved['civitai_api_key'] = ''
        saved['civitai_api_key_set'] = has_civitai
        if not _is_loopback_request(request):
            return settings(request)
        return saved
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/assets')
def assets(q: str = '', kind: str | None = None, commercial_status: str | None = None):
    return core.asset_list(q, kind, commercial_status)


@app.post('/api/assets')
def add_asset(p: AddAsset, request: Request):
    _require_loopback(request, 'Importing arbitrary local file paths is localhost-only. Use /api/upload from mobile.')
    try:
        asset, duplicate = core.register(p.path, p.name, p.kind, p.license, tags=p.tags)
        return {'asset': asset, 'duplicate': duplicate}
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@app.post('/api/upload')
async def upload(file: UploadFile = File(...), kind: str = 'reference', license: str = 'unreviewed', chat: bool = False):
    ext = Path(file.filename or '').suffix.lower()
    if chat and (not ext or len(ext) > 32 or not ext[1:].replace('-', '').replace('_', '').isalnum()):
        ext = '.attachment'
    if not chat and ext not in core.MEDIA:
        raise HTTPException(400, 'Unsupported file type')
    temporary = core.DATA / 'staging' / f'{uuid.uuid4()}{ext}'
    total = 0
    try:
        with temporary.open('wb') as dst:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > 2 * 1024**3:
                    raise HTTPException(413, 'Browser uploads are limited to 2 GiB. Use path import for larger files.')
                dst.write(chunk)
        asset, duplicate = core.register(str(temporary), file.filename, kind, license, source='browser-upload', chat_upload=chat)
        return {'asset': asset, 'duplicate': duplicate}
    finally:
        temporary.unlink(missing_ok=True)


@app.get('/api/assets/{aid}')
def asset(aid: str):
    result = core.find_asset(aid)
    if not result:
        raise HTTPException(404, 'Asset not found')
    return result


@app.patch('/api/assets/{aid}')
def update_asset(aid: str, patch: dict[str, Any]):
    try:
        result = core.amend_asset(aid, patch)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not result:
        raise HTTPException(404, 'Asset not found')
    return result


@app.delete('/api/assets/{aid}')
def remove_asset(aid: str):
    if not core.delete_asset(aid):
        raise HTTPException(404, 'Asset not found')
    return {'deleted': aid}


@app.post('/api/assets/batch-delete')
def batch_delete_assets(body: dict[str, Any]):
    ids = body.get('ids') or []
    if not isinstance(ids, list) or len(ids) > 200:
        raise HTTPException(400, 'Provide up to 200 asset IDs.')
    deleted: list[str] = []
    for raw in ids:
        aid = str(raw or '').strip()
        if aid and core.delete_asset(aid):
            deleted.append(aid)
    return {'ok': True, 'deleted': deleted}


@app.post('/api/assets/batch-zip')
def batch_zip_assets(body: dict[str, Any]):
    import io, zipfile
    from fastapi.responses import StreamingResponse
    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids or len(ids) > 100:
        raise HTTPException(400, 'Provide 1 to 100 asset IDs.')
    buf = io.BytesIO()
    seen: dict[str, int] = {}
    total_bytes = 0
    max_total = 512 * 1024 * 1024
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for raw in ids:
            aid = str(raw or '').strip()
            a = core.find_asset(aid) if aid else None
            if not a:
                continue
            p = Path(a['stored_path'])
            if not p.is_file():
                continue
            sz = p.stat().st_size
            if total_bytes + sz > max_total:
                break
            total_bytes += sz
            base_name = Path(a.get('name') or p.name).name.replace('..', '_')
            cnt = seen.get(base_name, 0)
            seen[base_name] = cnt + 1
            if cnt > 0:
                stem, suf = Path(base_name).stem, Path(base_name).suffix
                arc_name = f'{stem}_{cnt}{suf}'
            else:
                arc_name = base_name
            zf.write(p, arcname=arc_name)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type='application/zip',
        headers={'Content-Disposition': f'attachment; filename="atelier-assets-{len(ids)}.zip"', 'X-Content-Type-Options': 'nosniff'},
    )


@app.get('/api/assets/{aid}/file')
def asset_file(aid: str, download: bool = False):
    a = core.find_asset(aid)
    if not a:
        raise HTTPException(404, 'Asset not found')
    stored = Path(a['stored_path'])
    if not stored.is_file():
        raise HTTPException(404, 'Asset file missing on disk')
    if download or stored.suffix.lower() not in core.MEDIA:
        return FileResponse(stored, filename=Path(a['name']).name, media_type='application/octet-stream',
                            headers={'X-Content-Type-Options': 'nosniff'})
    return FileResponse(stored)


@app.get('/api/assets/{aid}/inspect')
def asset_inspect(aid: str):
    a = core.find_asset(aid)
    if not a:
        raise HTTPException(404, 'Asset not found')
    try:
        return core.inspect_motion(a)
    except Exception as e:
        raise HTTPException(422, f'Inspection failed: {e}')


@app.get('/api/jobs')
def jobs():
    return core.jobs()


@app.post('/api/jobs')
def new_job(p: QueueJob):
    try:
        return core.runner.enqueue(p.engine, p.payload)
    except (ValueError, json.JSONDecodeError) as e:
        raise HTTPException(400, str(e))


@app.get('/api/jobs/{jid}')
def single_job(jid: str):
    j = core.job(jid)
    if not j:
        raise HTTPException(404, 'Job not found')
    return j


@app.delete('/api/jobs/{jid}')
def remove_job(jid: str):
    try:
        if not core.delete_job(jid):
            raise HTTPException(404, 'Job not found')
        return {'deleted': jid}
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post('/api/jobs/{jid}/retry')
def retry_job(jid: str):
    try:
        j = core.runner.retry(jid)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not j:
        raise HTTPException(404, 'Job not found')
    return j


@app.get('/api/jobs/{jid}/log')
def job_log(jid: str):
    j = core.job(jid)
    if not j:
        raise HTTPException(404, 'Job not found')
    p = core.DATA / 'jobs' / jid / 'output.log'
    if not p.is_file():
        return {'log': '', 'status': j['status']}
    with p.open('rb') as f:
        f.seek(max(0, p.stat().st_size - 64000))
        raw = f.read()
    return {'log': raw.decode('utf8', 'replace'), 'status': j['status']}


@app.post('/api/jobs/{jid}/cancel')
def cancel_job(jid: str):
    j = core.runner.cancel(jid)
    if not j:
        raise HTTPException(404, 'Job not found')
    return j


@app.get('/api/jobs/{jid}/results')
def job_results(jid: str):
    if not core.job(jid):
        raise HTTPException(404, 'Job not found')
    p = core.DATA / 'jobs' / jid / 'results.json'
    return json.loads(p.read_text(encoding='utf8')) if p.is_file() else []


@app.get('/api/jobs/{jid}/progress')
def job_progress_route(jid: str):
    j = core.job(jid)
    if not j:
        raise HTTPException(404, 'Job not found')
    return {'status': j['status'], 'progress': comfyui.job_progress(jid)}


@app.post('/api/assets/{aid}/animate')
def asset_animate(aid: str, p: AnimateReq = AnimateReq()):
    a = core.find_asset(aid)
    if not a or not Path(a['stored_path']).is_file():
        raise HTTPException(404, 'Asset not found')
    import time
    seed = int(time.time() * 1000) % 2147483647
    scan = local_models.scan()
    h3_entry = next((d for d in scan['models'].get('diffusion_models', []) if d.get('family') == 'minimax_h3_fl2va' and d.get('ready')), None)
    if p.engine=='minimax_h3' and not h3_entry:
        raise HTTPException(400,'MiniMax first-frame weights unavailable. Rescan installed models.')
    if p.engine in {'auto', 'minimax_h3'} and h3_entry:
        te_name = next((t['name'] for t in scan['models'].get('text_encoders', []) if 'qwen3vl_32b_minimax_h3' in t['name'].lower()), 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors')
        vvae_name = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_video_vae' in v['name'].lower()), 'minimax_h3_video_vae_int8_convrot.safetensors')
        avae_name = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_audio_vae' in v['name'].lower()), 'minimax_h3_audio_vae_fp32.safetensors')
        turbo_name = next((l['name'] for l in scan['models'].get('loras', []) if 'minimax_h3_fl2v_turbo_8step' in l['name'].lower()), None)
        wf = character_bridge.build_minimax_h3_workflow(
            prompt=p.prompt,
            unet_name=str(h3_entry['name']).replace('\\', '/').lstrip('/'),
            clip_name=str(te_name).replace('\\', '/').lstrip('/'),
            video_vae_name=str(vvae_name).replace('\\', '/').lstrip('/'),
            audio_vae_name=str(avae_name).replace('\\', '/').lstrip('/'),
            turbo_lora_name=str(turbo_name).replace('\\', '/').lstrip('/') if turbo_name else None,
            use_turbo_8step=bool(turbo_name and p.fast_4step),
            use_first_frame=True,
            length=max(22, min(243, p.length if p.length > 49 else 124)),
            seed=seed,
        )
        return core.runner.enqueue('comfyui', {'workflow': wf, 'direction':p.prompt, 'asset_id': aid, 'params': {'seed': seed}})
    family=next((fam for fam in ('wan_i2v','wan_ti2v') if any(
        m.get('family')==fam and m.get('ready') for m in scan['models']['diffusion_models'])),None)
    if not family:
        raise HTTPException(400,'Animation needs first-frame MiniMax H3 or a complete Wan installation.')
    wf=character_bridge.wan_clip(family,p.prompt,seed,(max(17,min(81,p.length))-1)/16,True,scan,fast=p.fast_4step)
    return core.runner.enqueue('comfyui', {'workflow': wf, 'direction':p.prompt, 'asset_id': aid, 'params': {'seed': seed}})


@app.post('/api/assets/{aid}/upscale')
def asset_upscale(aid: str):
    a = core.find_asset(aid)
    if not a or not Path(a['stored_path']).is_file():
        raise HTTPException(404, 'Asset not found')
    scan = local_models.scan()['models']
    upscalers = scan.get('upscale_models', [])
    if not upscalers:
        raise HTTPException(400, 'No upscaler found in Models/upscale_models')
    wf = character_bridge.build_upscale_workflow(upscaler_name=upscalers[0]['name'])
    return core.runner.enqueue('comfyui', {'workflow': wf, 'asset_id': aid, 'params': {}})


@app.get('/api/3d/status')
def status_3d():
    t2 = dict(comfyui.detect_trellis2_nodes(timeout=2.5))
    t2.pop('object_info', None)
    _, py = manager.engine_path('trellis')
    return {
        'ready': bool(t2.get('installed') or py.is_file()),
        'comfyui_trellis2': t2,
        'standalone_venv': bool(py.is_file()),
    }


@app.post('/api/assets/{aid}/to-3d')
async def asset_to_3d(aid: str, request: Request):
    a = core.find_asset(aid)
    if not a or not Path(a['stored_path']).is_file():
        raise HTTPException(404, 'Asset not found')
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}
    resolution = str(body.get('resolution') or '64')
    steps = int(body.get('steps') or (10 if resolution == '32' else (28 if resolution == '128' else 20)))
    textured = bool(body.get('textured', True))
    bake_pbr = bool(body.get('bake_pbr', True))
    game_ready = bool(body.get('game_ready', False))
    target_faces = int(body.get('target_faces') or 50000)
    texture_size = int(body.get('texture_size') or 1024)
    # Prefer ComfyUI-Trellis2 (Blackwell-friendly, shared VRAM guard) over standalone venv
    t2 = comfyui.detect_trellis2_nodes(timeout=3.0)
    if t2.get('installed'):
        try:
            if not body:
                wf = comfyui.build_trellis2_workflow(t2['object_info'])
            else:
                wf = comfyui.build_trellis2_workflow(
                    t2['object_info'], resolution=resolution, steps=steps, textured=textured,
                    bake_pbr=bake_pbr, game_ready=game_ready, target_faces=target_faces, texture_size=texture_size,
                )
            return core.runner.enqueue('comfyui', {'workflow': wf, 'asset_id': aid, 'params': {'kind': '3d', 'resolution': resolution, 'steps': steps, 'textured': textured, 'bake_pbr': bake_pbr, 'game_ready': game_ready, 'target_faces': target_faces, 'texture_size': texture_size}})
        except RuntimeError as e:
            raise HTTPException(400, str(e))
    _, py = manager.engine_path('trellis')
    if py.is_file():
        return core.runner.enqueue('trellis', {'asset_id': aid})
    if t2.get('disk_found') and not t2.get('online'):
        raise HTTPException(400, 'ComfyUI-Trellis2 is installed, but ComfyUI is offline. Start ComfyUI first.')
    raise HTTPException(
        400,
        'ComfyUI-Trellis2 is not installed yet. Run tools\\setup_comfyui_trellis2.ps1 and restart ComfyUI.',
    )


@app.post('/api/assets/{aid}/export-fbx')
def asset_export_fbx(aid: str):
    a = core.find_asset(aid)
    if not a or not Path(a['stored_path']).is_file():
        raise HTTPException(404, 'Asset not found')
    if Path(a['stored_path']).suffix.lower() not in {'.npz','.bvh','.fbx'}:
        raise HTTPException(400,'Choose a Kimodo SOMA 77 NPZ, BVH or FBX animation.')
    if not core.find_blender():
        raise HTTPException(400, 'Blender is not installed. Install Blender to convert BVH/animations to Unreal FBX.')
    return core.runner.enqueue('blender_fbx', {'asset_id': aid})


@app.post('/api/chats/{cid}/auto-fix')
def chat_auto_fix(cid: str, p: AutoFixReq):
    try:
        return router.auto_fix_image(cid, p.asset_id, p.user_prompt, profile_id=p.profile_id, checkpoint=p.checkpoint)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ConnectionError as e:
        raise HTTPException(503, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/wol/send')
def send_wol(p: WolReq = WolReq()):
    """Send a Wake-on-LAN magic packet (for waking a target PC from an always-on host/LAN)."""
    import re, socket
    cfg = core.settings()
    mac = (p.mac or cfg.get('wol_mac') or '').strip()
    clean = re.sub(r'[^0-9a-fA-F]', '', mac)
    if len(clean) != 12:
        raise HTTPException(400, 'Valid 12-hex MAC address required (e.g. AA:BB:CC:DD:EE:FF)')
    broadcast = (p.broadcast or cfg.get('wol_broadcast') or '255.255.255.255').strip()
    port = int(p.port or cfg.get('wol_port') or 9)
    packet = b'\xff' * 6 + bytes.fromhex(clean) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(packet, (broadcast, port))
    return {'ok': True, 'mac': mac, 'broadcast': broadcast, 'port': port}


@app.post('/api/assistant')
def assistant(p: Assist):
    try:
        return ollama.chat(p.prompt, p.model, history=p.history, keep_alive=p.keep_alive, num_ctx=p.num_ctx)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (ConnectionError, RuntimeError) as e:
        raise HTTPException(503, str(e))


@app.get('/api/ollama/models')
def ollama_models():
    return ollama.list_models()


@app.post('/api/ollama/unload')
def ollama_unload(p: OllamaUnload = OllamaUnload()):
    return ollama.unload(p.model)


@app.post('/api/ollama/start')
def ollama_start():
    return ollama.start_server()


@app.post('/api/ollama/stop')
def ollama_stop():
    return ollama.stop_server()


@app.post('/api/window/show')
def window_show(request: Request):
    client_ip = (request.client.host if request.client else '127.0.0.1')
    if client_ip not in {'127.0.0.1', '::1', 'testclient'}:
        raise HTTPException(403, 'Localhost only')
    if _show_window_hook is not None:
        _show_window_hook()
        return {'ok': True, 'shown': True}
    return {'ok': False, 'shown': False}


@app.post('/api/studio/shutdown')
def studio_shutdown():
    """Bound engine cleanup and close the server that actually owns the port."""
    global _shutdown_result
    with _shutdown_lock:
        if _shutdown_result is not None:
            return _shutdown_result
        results = {}

        def stop(name, engine):
            try:
                results[name] = engine.stop_server(force_all=True)
            except Exception as exc:
                results[name] = {'ok': False, 'error': str(exc)}

        workers = [threading.Thread(target=stop, args=pair, daemon=True)
                   for pair in [('ollama', ollama), ('comfyui', comfyui)]]
        deadline = time.monotonic() + 10
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(max(0, deadline - time.monotonic()))
        result = {name: results.get(name, {'ok': False, 'error': 'Stop timed out'})
                  for name in ('ollama', 'comfyui')}
        result.update(ok=_shutdown_hook is not None, closing_window=_show_window_hook is not None and _shutdown_hook is not None,
                      stopping_server=_shutdown_hook is not None)
        if _shutdown_hook is not None:
            _shutdown_result = result
            # Give the local HTTP client time to receive the acknowledgement.
            timer = threading.Timer(0.35, _shutdown_hook)
            timer.daemon = True
            timer.start()
        return result



@app.post('/api/comfyui/open')
def comfyui_open(request: Request):
    _require_loopback(request, 'Opening host desktop browser is localhost-only.')
    import webbrowser
    try:
        url = comfyui.base_url()
        webbrowser.open(url)
        return {'ok': True, 'url': url}
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get('/api/comfyui/status')
def comfyui_status():
    return comfyui.status()


@app.get('/api/comfyui/checkpoints')
def comfyui_checkpoints():
    return comfyui.list_checkpoints()


@app.post('/api/comfyui/free')
def comfyui_free():
    return comfyui.free_memory()


@app.post('/api/comfyui/interrupt')
def comfyui_interrupt():
    return comfyui.interrupt()


@app.post('/api/comfyui/start')
def comfyui_start():
    return comfyui.start_server()


@app.post('/api/comfyui/stop')
def comfyui_stop():
    return comfyui.stop_server()


# ---------- Unified Studio Chat ----------
@app.get('/api/chats')
def list_chats(q: str = ''):
    return core.list_chats(q=q)


@app.post('/api/chats')
def create_chat(p: ChatCreate = ChatCreate()):
    return core.create_chat(p.title)


@app.patch('/api/chats/{cid}')
def patch_chat(cid: str, p: ChatPatch):
    updated = core.update_chat(cid, title=p.title, pinned=p.pinned)
    if not updated:
        raise HTTPException(404, 'Chat not found')
    return updated


@app.post('/api/chats/{cid}/jobs/{jid}')
def display_job(cid: str, jid: str):
    job=core.job(jid)
    if not job:
        raise HTTPException(404,'Job unavailable')
    for row in core.get_chat_messages(cid):
        meta=row.get('meta') or {}
        if meta.get('job_id')==jid or jid in (meta.get('job_ids') or []):
            return row
    try:
        payload=json.loads(job['payload'])
        return core.add_message(cid,'assistant','Studio job',dict(job_id=jid,status=job['status'],
            chips=[job['engine']],source_id=payload.get('asset_id')))
    except ValueError as exc:
        raise HTTPException(400,str(exc))


@app.get('/api/chats/{cid}/messages')
def chat_messages(cid: str):
    rows=core.get_chat_messages(cid)
    for row in rows:
        meta=row.get('meta') or {}
        results={}
        for jid in meta.get('job_ids') or [meta.get('job_id')]:
            if not jid or not isinstance(jid,str) or len(jid)!=36 or not all(ch in '0123456789abcdef-' for ch in jid):
                continue
            path=core.DATA/'jobs'/jid/'results.json'
            if path.is_file():
                try:
                    results[jid]=json.loads(path.read_text('utf8'))
                except (OSError,ValueError):
                    pass
        if results:
            meta['results']=results
    return rows


@app.delete('/api/chats/{cid}')
def delete_chat(cid: str):
    if not core.delete_chat(cid):
        raise HTTPException(404, 'Chat not found')
    return {'deleted': cid}


# ---------- Prompt & Style Presets ----------
@app.get('/api/presets')
def list_presets():
    return core.list_presets()


@app.post('/api/presets')
def create_preset(p: PresetSave):
    try:
        return core.save_preset(
            p.name, p.prompt, pid=p.id, category=p.category, mode=p.mode,
            checkpoint=p.checkpoint, use_loras=p.use_loras, upscale=p.upscale, batch=p.batch,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete('/api/presets/{pid}')
def remove_preset(pid: str):
    if not core.delete_preset(pid):
        raise HTTPException(404, 'Preset not found')
    return {'deleted': pid}


@app.post('/api/chats/{cid}/send')
def chat_send(cid: str, p: ChatSend):
    try:
        if p.painted_mask:
            if len(p.attachment_ids) != 2 or p.pose_asset_id:
                raise ValueError('Painted edits require one original, one mask and no pose.')
            p.mode, p.checkpoint, p.profile_id = 'edit', None, None
        if p.attachment_ids:
            if p.mode == 'director':
                raise ValueError('Director plans from text. Use Video for an attached first frame.')
            p.asset_id = p.attachment_ids[0]
        q = orchestrator.normalize_quality(p.quality)
        prof = adapters.normalize_profile(p.quality)
        if p.mode == 'director' or (p.auto_director and p.mode == 'auto' and not p.asset_id and not p.checkpoint and not router.VIDEO_CONFIRM.fullmatch(p.prompt.strip())):
            # Check natural-language follow-up edits targeting the active production in this chat
            if p.mode == 'auto' or p.mode == 'director':
                follow = director.detect_followup_command(p.prompt)
                if follow:
                    chat_prods = director.list_productions(chat_id=cid, limit=1)
                    if chat_prods:
                        return director.handle_followup_chat(cid, p.prompt, chat_prods[0]['id'], follow)
            # Check explicit Director mode or cinematic/trailer/storyboard intent
            if p.mode == 'director' or (p.mode == 'auto' and director.is_director_request(p.prompt) and not (0 < (router.clip_seconds(p.prompt) or 0) <= 10 and 'video' in p.prompt.lower())):
                return director.handle_director_chat(cid, p.prompt, profile=prof, profile_id=p.profile_id, auto_run=False)
        if p.mode == 'auto' and not p.auto_director and not p.checkpoint and director.is_director_request(p.prompt):
            if not p.asset_id and not router.VIDEO_CONFIRM.fullmatch(p.prompt.strip()):
                p.mode = 'video'
        if p.mode == 'auto' and not p.checkpoint and not p.asset_id:
            stages = orchestrator.detect_pipeline(p.prompt)
            if stages:
                return orchestrator.start_pipeline(
                    cid,
                    p.prompt,
                    stages,
                    quality=q,
                    profile_id=p.profile_id,
                    checkpoint=p.checkpoint,
                    use_loras=p.use_loras,
                    seed=p.seed,
                )
        turn = router.handle_chat_turn(
            cid,
            p.prompt,
            mode=p.mode,
            attachment_ids=p.attachment_ids,
            painted_mask=p.painted_mask, wardrobe=p.wardrobe, h3_quality=p.quality, h3_detail=p.h3_detail or p.quality=='quality',
            h3_mode=p.h3_mode, review_details=p.review_details, review_attempts=p.review_attempts,
            asset_id=p.asset_id,
            pose_asset_id=p.pose_asset_id,
            profile_id=p.profile_id,
            checkpoint=p.checkpoint,
            model=p.model,
            keep_alive=p.keep_alive,
            use_loras=p.use_loras,
            upscale=bool(p.upscale or q == 'quality'),
            seed=p.seed,
            batch=p.batch,
            aspect=p.aspect,
            negative_prompt_override=p.negative_prompt,
            hires_fix=bool(p.hires_fix),
            face_detailer=bool(p.face_detailer),
            extra_loras=p.extra_loras,
        )
        msg=turn.get('assistant_message')
        if msg and msg.get('id') and (turn.get('job') or turn.get('jobs')):
            meta=msg.setdefault('meta',{})
            meta['recipe']=p.model_dump(exclude_none=True,exclude={'compare_id'})
            meta['source_id']=p.compare_id or p.asset_id
            with core.connect() as db:
                db.execute('UPDATE messages SET meta=? WHERE id=? AND chat_id=?',(json.dumps(meta),msg['id'],cid))
        return turn
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- Autonomous AI Director Productions ----------
@app.get('/api/productions')
def api_list_productions(chat_id: str | None = None, limit: int = 30):
    return director.list_productions(chat_id=chat_id, limit=limit)


@app.post('/api/productions')
def api_create_production(p: ProductionCreate):
    try:
        prod = director.create_production(
            p.prompt,
            chat_id=p.chat_id,
            project_mode=p.project_mode,
            profile=p.profile,
            character_ids=p.character_ids,
            use_ollama=p.use_ollama,
        )
        if p.auto_run:
            prod = director.start_production_run(prod['id'])
        return prod
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/productions/{pid}')
def api_get_production(pid: str):
    prod = director.get_production(pid)
    if not prod:
        raise HTTPException(404, 'Production not found')
    return prod


@app.delete('/api/productions/{pid}')
def api_delete_production(pid: str):
    if not director.delete_production(pid):
        raise HTTPException(404, 'Production not found')
    return {'deleted': pid}


@app.post('/api/productions/{pid}/run')
def api_run_production(pid: str, p: ProductionRunReq = ProductionRunReq()):
    try:
        return director.start_production_run(pid, include_video=p.include_video, include_music=p.include_music)
    except LookupError as e:
        raise HTTPException(404, str(e))


@app.post('/api/productions/{pid}/assemble')
def api_assemble_production(pid: str):
    try:
        return director.assemble_production(pid)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (RuntimeError, subprocess.SubprocessError) as e:
        raise HTTPException(400, str(e))


@app.post('/api/productions/{pid}/music')
def api_production_music(pid: str, p: ProductionMusicReq = ProductionMusicReq()):
    try:
        return director.generate_music_track(pid, music_prompt=p.music_prompt)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.patch('/api/shots/{sid}')
def api_patch_shot(sid: str, p: ShotPatch):
    data = {k: v for k, v in p.model_dump().items() if v is not None}
    updated = director.update_shot(sid, data)
    if not updated:
        raise HTTPException(404, 'Shot not found')
    return updated


@app.post('/api/productions/{pid}/shots/{sid}/render')
def api_render_shot(pid: str, sid: str, include_video: bool = True):
    def _bg():
        try:
            director.render_shot(pid, sid, include_video=include_video)
        except Exception as exc:
            director._set_shot_status(sid, 'failed', error=str(exc))
            director._append_log(pid, f'Shot render failed: {exc}')
    prod = director.get_production(pid)
    if not prod or not any(s['id'] == sid for s in prod['shots']):
        raise HTTPException(404, 'Shot not found')
    if prod['status'] == 'running':
        raise HTTPException(409, 'Film is already rendering')
    threading.Thread(target=_bg, name=f'shot-{sid[-6:]}', daemon=True).start()
    return {'ok': True, 'production_id': pid, 'shot_id': sid, 'status': 'running'}


@app.get('/api/pipelines')
def api_list_pipelines(chat_id: str | None = None, limit: int = 30):
    return orchestrator.list_pipelines(chat_id=chat_id, limit=limit)


@app.get('/api/pipelines/{pid}')
def api_get_pipeline(pid: str):
    data = orchestrator.get_pipeline(pid)
    if not data:
        raise HTTPException(404, 'Pipeline not found')
    return data


# ---------- Character DNA & Local AI-Studio Bridge ----------
@app.get('/api/profiles')
def list_profiles():
    return core.list_profiles()


@app.post('/api/profiles')
def save_profile(p: ProfileSave):
    try:
        if 'face_refs' in p.payload:
            character_bridge.identity_refs(p.payload)
        return core.save_profile(p.id, p.name, p.payload)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete('/api/profiles/{pid}')
def delete_profile(pid: str):
    if not core.delete_profile(pid):
        raise HTTPException(404, 'Profile not found')
    with core.connect() as c:
        c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('character_auto_import_done', '1', ?)", (core.now(),))
    return {'deleted': pid}


@app.get('/api/local-models')
def get_local_models():
    return local_models.scan()


@app.post('/api/bridge/import-profiles')
def bridge_import_profiles(request: Request, p: ImportDir = ImportDir()):
    _require_loopback(request, 'Host directory imports are localhost-only.')
    try:
        return character_bridge.import_character_studio_profiles(p.path)
    except (ValueError, OSError, json.JSONDecodeError) as e:
        raise HTTPException(400, str(e))


@app.post('/api/bridge/index-outputs')
def bridge_index_outputs(request: Request, p: ImportDir = ImportDir()):
    _require_loopback(request, 'Host directory indexing is localhost-only.')
    try:
        return character_bridge.index_outputs_folder(p.path)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


# ---------- OneTrainer Face-Lock LoRA Training ----------
@app.get('/api/training/status')
def training_status():
    return trainer.onetrainer_status()


@app.post('/api/training/dataset')
def training_dataset(p: TrainDataset, request: Request):
    _require_loopback(request, 'Training dataset inspection is localhost-only.')
    try:
        return trainer.inspect_dataset(p.dataset_dir)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/training/caption')
def training_caption(p: TrainCaption, request: Request):
    _require_loopback(request, 'Training auto-captioning is localhost-only.')
    try:
        return trainer.auto_caption_dataset(p.dataset_dir, p.trigger, model=p.model, overwrite=p.overwrite)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ConnectionError as e:
        raise HTTPException(503, str(e))
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@app.post('/api/training/start')
def training_start(p: TrainStart, request: Request):
    _require_loopback(request, 'Starting LoRA training is localhost-only.')
    try:
        payload = {k: v for k, v in p.model_dump().items() if v is not None}
        return core.runner.enqueue('train', payload)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@app.get('/api/comfyui/template')
def comfyui_template():
    return {'workflow': comfyui.starter_t2i_workflow()}


@app.post('/api/comfyui/validate')
def comfyui_validate(p: ComfyValidate):
    try:
        wf = json.loads(p.workflow) if isinstance(p.workflow, str) else p.workflow
        return comfyui.validate_workflow(wf)
    except (ValueError, json.JSONDecodeError) as e:
        raise HTTPException(400, str(e))


def desktop_tools():
    import os
    cfg = core.settings()
    roots = [Path(f'{drive}:/') for drive in 'CDE'] if os.name=='nt' else []
    editors = [str(p) for root in roots for folder in ('Games','Program Files/Epic Games')
               for p in (root/folder).glob('UE_*/Engine/Binaries/Win64/UnrealEditor.exe') if p.is_file()]
    projects = [str(p) for base in [Path.home()/'Documents'/'Unreal Projects',*(r/'Projects' for r in roots)]
                for p in base.glob('*/*.uproject') if p.is_file()]
    for key,items in [('unreal_editor',editors),('unreal_project',projects)]:
        if cfg.get(key) and cfg[key] not in items:
            items.insert(0,cfg[key])
    return dict(blender=core.find_blender(),editors=editors,projects=projects)


@app.post('/api/unreal/open-project')
def open_unreal_project(request: Request):
    _require_loopback(request)
    cfg=core.settings()
    editor=Path(cfg.get('unreal_editor') or '')
    project=Path(cfg.get('unreal_project') or '')
    if not editor.is_absolute() or editor.name.lower()!='unrealeditor.exe' or not editor.is_file():
        raise HTTPException(400,'Choose an installed UnrealEditor.exe first.')
    if not project.is_absolute() or project.suffix.lower()!='.uproject' or not project.is_file():
        raise HTTPException(400,'Choose an existing .uproject first.')
    try:
        subprocess.Popen([str(editor),str(project)],cwd=str(editor.parent))
    except OSError as exc:
        raise HTTPException(400,str(exc))
    return {'started':True}


@app.get('/api/unreal/packs')
def unreal_packs():
    exp_dir = core.DATA / 'exports'
    if not exp_dir.is_dir():
        return []
    out = []
    for d in sorted(exp_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not d.is_dir() or not d.name.startswith('unreal_'):
            continue
        mf = d / 'manifest.json'
        info: dict[str, Any] = {'id': d.name, 'directory': str(d), 'destination': '', 'assets': [], 'asset_count': 0}
        if mf.is_file():
            try:
                data = json.loads(mf.read_text(encoding='utf8'))
                info['destination'] = data.get('destination', '')
                info['assets'] = data.get('assets', [])
                info['asset_count'] = len(info['assets'])
            except Exception:
                pass
        out.append(info)
    return out


@app.delete('/api/unreal/packs/{pack_id}')
def unreal_delete_pack(pack_id: str):
    import re
    if not re.fullmatch(r'unreal_[0-9a-f]{12}', pack_id):
        raise HTTPException(400, 'Invalid pack id')
    target = (core.DATA / 'exports' / pack_id).resolve()
    if target.parent != (core.DATA / 'exports').resolve() or not target.is_dir():
        raise HTTPException(404, 'Pack not found')
    shutil.rmtree(target, ignore_errors=True)
    return {'deleted': pack_id}


@app.post('/api/unreal/pack-chat/{cid}')
def unreal_pack_chat(cid: str, p: UnrealPackChat = UnrealPackChat()):
    import re
    if not p.destination.startswith('/Game/') or '..' in p.destination or '//' in p.destination or not all(x.isalnum() or x in '_/' for x in p.destination):
        raise HTTPException(400, 'Destination must be a valid Unreal /Game/... package path')
    msgs = core.get_chat_messages(cid)
    job_ids: set[str] = set()
    for m in msgs:
        meta = m.get('meta') or {}
        if meta.get('job_id'):
            job_ids.add(str(meta['job_id']))
        for jid in (meta.get('job_ids') or []):
            job_ids.add(str(jid))
    if not job_ids:
        raise HTTPException(404, 'No generated assets found in this chat')
    all_assets = core.asset_list(limit=500)
    picked = []
    for a in all_assets:
        try:
            jid = json.loads(a.get('metadata') or '{}').get('job_id')
        except Exception:
            jid = None
        if jid in job_ids:
            if a['source'] == 'flowhmr':
                continue
            if not p.include_unapproved and a['commercial_status'] != 'approved':
                continue
            picked.append(a)
    if not picked:
        raise HTTPException(409, 'No approved assets in this chat (enable Include drafts/unapproved to pack prototypes).')
    dest = core.DATA / 'exports' / ('unreal_' + uuid.uuid4().hex[:12])
    dest.mkdir(parents=True)
    manifest = []
    for a in picked:
        source = Path(a['stored_path'])
        if not source.is_file():
            continue
        clean_stem = re.sub(r'[^A-Za-z0-9_]+', '_', source.stem).strip('_')[:48] or 'Asset'
        filename = f'{a["id"][:6]}_{clean_stem}{source.suffix.lower()}'
        shutil.copy2(source, dest / filename)
        manifest.append({'asset_id': a['id'], 'filename': filename, 'original_name': a['name'], 'sha256': a['sha256'], 'license': a['license'], 'commercial_status': a['commercial_status']})
    (dest / 'manifest.json').write_text(json.dumps({'destination': p.destination.rstrip('/'), 'chat_id': cid, 'assets': manifest}, indent=2), encoding='utf8')
    shutil.copy2(core.ROOT / 'tools' / 'unreal_import.py', dest / 'unreal_import.py')
    return {'id': dest.name, 'staging_directory': str(dest), 'manifest': manifest, 'asset_count': len(manifest)}


@app.post('/api/unreal/stage')
def unreal_stage(p: UnrealStage):
    if not p.destination.startswith('/Game/') or '..' in p.destination or '//' in p.destination or not all(x.isalnum() or x in '_/' for x in p.destination):
        raise HTTPException(400, 'Destination must be a valid Unreal /Game/... package path')
    approved = []
    for aid in p.asset_ids:
        a = core.find_asset(aid)
        if not a:
            raise HTTPException(404, f'Asset not found: {aid}')
        if a['source'] == 'flowhmr':
            raise HTTPException(409, 'FlowHMR-generated assets are research-only in this release')
        if a['commercial_status'] != 'approved':
            raise HTTPException(409, f'Asset {a["name"]} not cleared for commercial use')
        approved.append(a)
    dest = core.DATA / 'exports' / ('unreal_' + uuid.uuid4().hex[:12])
    dest.mkdir(parents=True)
    manifest = []
    for a in approved:
        source = Path(a['stored_path'])
        filename = a['id'][:8] + '_' + source.name
        shutil.copy2(source, dest / filename)
        manifest.append({'asset_id': a['id'], 'filename': filename, 'original_name': a['name'], 'sha256': a['sha256'], 'license': a['license']})
    (dest / 'manifest.json').write_text(json.dumps({'destination': p.destination.rstrip('/'), 'assets': manifest}, indent=2), encoding='utf8')
    shutil.copy2(core.ROOT / 'tools' / 'unreal_import.py', dest / 'unreal_import.py')
    return {'staging_directory': str(dest), 'manifest': manifest, 'instructions': 'Review manifest and run unreal_import.py INSIDE Unreal Editor after backing up project. No Unreal project has been modified.'}


@app.post('/api/music/edit')
def music_edit(p: MusicEdit):
    from .music import edit
    try:
        return edit(**p.model_dump())
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        raise HTTPException(400, str(e))


@app.get('/api/manager')
def manager_index():
    return {'models': manager.model_catalog(), 'engines': manager.engine_status()}


@app.get('/api/manager/inventory')
def manager_inventory():
    return manager.inventory()


@app.get('/api/manager/models/{key}')
def manager_model(key: str):
    try:
        return manager.inspect_model(key)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f'Model metadata unavailable: {e}')


@app.post('/api/manager/download/plan')
def manager_plan(p: DownloadPlan):
    try:
        return manager.prepare_download(p.key, p.files)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f'Download planning failed: {e}')


@app.post('/api/manager/download/start')
def manager_download(p: ConfirmPlan):
    if not p.confirmed:
        raise HTTPException(400, 'Explicit download confirmation required')
    try:
        return core.runner.enqueue('model_download', manager.accept_plan(p.token), internal=True)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/manager/action')
def manager_action(p: SetupAction):
    if not p.confirmed:
        raise HTTPException(400, 'Confirm action and its dependencies first')
    try:
        return core.runner.enqueue('engine_setup', manager.setup_payload(p.key, p.action), internal=True)
    except ValueError as e:
        raise HTTPException(400, str(e))


class RefineRequest(BaseModel):
    width: int = 0
    section: int | None = Field(default=None, ge=1, le=32)


@app.post('/api/chats/{cid}/timeline/{jid}')
def continue_timeline(cid: str, jid: str, req: RefineRequest):
    from .continuity import previous, plan
    try:
        if not any((m.get('meta') or {}).get('job_id') == jid for m in core.get_chat_messages(cid)):
            raise ValueError('Video does not belong to this chat.')
        payload, state = previous(jid)
        total = len(plan(state['seconds'], state['mode']))
        if req.width and (req.width not in (1280,1920) or req.section or len(state['takes']) != total):
            raise ValueError('Refine a completed preview at 720p or 1080p.')
        if req.section and req.section > total:
            raise ValueError('Select an existing section.')
        payload.update(from_timeline=jid, refine_width=req.width, repair=req.section-1 if req.section else None,
                       variation=secrets.randbelow(1000000)+1)
        payload.pop('_oom_retried',None)
        job=core.runner.enqueue('comfyui', payload)
        label = ('Refine to '+str(req.width*9//16)+'p' if req.width else
                 'Repair section '+str(req.section) if req.section else 'Resume H3')
        return core.add_message(cid,'assistant',label,{'intent':'video','job_id':job['id'],
            'status':'queued','chips':['H3',label],'timeline':0 if req.width else total})
    except (ValueError,KeyError,OSError) as exc:
        raise HTTPException(400, str(exc))


@app.post('/api/chats/{cid}/edit-range/{aid}')
def edit_range(cid: str, aid: str, request: dict[str, Any]):
    from .range_edit import command
    try:
        data = dict(request, asset_id=aid)
        command(data,Path('.'))
        job = core.runner.enqueue('range_edit',data)
        return core.add_message(cid,'assistant',f"Editing {data['start']} to {data['end']} seconds",
            {'intent':'edit','chips':['Local edit',data['effect']],'status':'queued','job_id':job['id']})
    except (KeyError,ValueError,TypeError) as exc:
        raise HTTPException(400,str(exc))


# ---------- LU-Inspired: Civitai Model Browser & Remote Pairing ----------
@app.get('/api/civitai/search')
def api_civitai_search(
    request: Request,
    q: str = '',
    kind: str = 'all',
    base_model: str = '',
    sort: str = 'Most Downloaded',
    nsfw: bool = False,
    limit: int = 16,
):
    _require_loopback(request, 'Civitai browsing is localhost-only.')
    try:
        return civitai.search_models(q, kind=kind, base_model=base_model, sort=sort, nsfw=nsfw, limit=limit)
    except (RuntimeError, ConnectionError) as e:
        raise HTTPException(502, str(e))


@app.post('/api/civitai/download')
def api_civitai_download(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Downloading models is localhost-only.')
    try:
        return civitai.start_download(
            str(body.get('download_url') or ''),
            str(body.get('filename') or ''),
            str(body.get('target_category') or 'loras'),
            str(body.get('sha256') or ''),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/civitai/downloads')
def api_civitai_downloads(request: Request):
    _require_loopback(request, 'Download status is localhost-only.')
    return {'downloads': civitai.list_downloads()}


@app.get('/api/remote/info')
def api_remote_info(request: Request):
    _require_loopback(request, 'Network address discovery is localhost-only.')
    import socket
    ips: list[dict[str, str]] = []
    seen: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip in seen or ip.startswith('127.'):
                continue
            seen.add(ip)
            label = 'LAN'
            if ip.startswith('10.'):
                label = 'WireGuard / Private'
            elif ip.startswith('100.'):
                label = 'Tailscale / CGNAT'
            elif ip.startswith('192.168.'):
                label = 'Home LAN'
            ips.append({'ip': ip, 'label': label, 'url': f'http://{ip}:8765'})
    except OSError:
        pass
    cfg = core.settings()
    return {
        'remote_mode': bool(cfg.get('remote_mode', False)),
        'pin_set': bool(str(cfg.get('remote_pin') or '').strip()),
        'port': 8765,
        'endpoints': ips,
    }


# ---------- Auto-Assigned Workflow Profiles per Model ----------
@app.get('/api/workflow-profiles')
def api_list_workflow_profiles(model: str | None = None):
    return {
        'profiles': workflow_profiles.list_profiles(model=model),
        'grouped': workflow_profiles.grouped_by_model(),
    }


@app.get('/api/workflow-profiles/templates')
def api_workflow_profile_templates():
    return {'templates': workflow_profiles.H3_PROMPT_TEMPLATES}


@app.post('/api/workflow-profiles/import')
def api_import_workflow_profile(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Importing workflow profiles is localhost-only.')
    try:
        prof = workflow_profiles.import_profile(
            name=str(body.get('name') or 'Imported Workflow'),
            raw_json=body.get('workflow'),
            tags=body.get('tags') if isinstance(body.get('tags'), list) else None,
            make_default=bool(body.get('make_default', False)),
        )
        # Check installed ComfyUI nodes when ComfyUI is online (non-fatal)
        missing_nodes: list[str] = []
        try:
            st = comfyui.status(timeout=1.0)
            if st.get('online'):
                info = comfyui._request_json('/object_info', timeout=6)
                if isinstance(info, dict):
                    installed = set(info.keys())
                    missing_nodes = [t for t in (prof['tuning'].get('node_types') or []) if t not in installed]
        except Exception:
            pass
        prof['missing_nodes'] = missing_nodes
        return {'ok': True, 'profile': prof}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/workflow-profiles/{pid}/default')
def api_default_workflow_profile(request: Request, pid: str):
    _require_loopback(request, 'Updating workflow profiles is localhost-only.')
    try:
        return {'ok': True, 'profile': workflow_profiles.set_default(pid)}
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.delete('/api/workflow-profiles/{pid}')
def api_delete_workflow_profile(request: Request, pid: str):
    _require_loopback(request, 'Deleting workflow profiles is localhost-only.')
    try:
        ok = workflow_profiles.delete_profile(pid)
        if not ok:
            raise HTTPException(404, 'Workflow profile not found.')
        return {'ok': True}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/workflow-profiles/match')
def api_match_workflow_profile(body: dict[str, Any]):
    prof = workflow_profiles.match_profile(
        model_name=str(body.get('model') or ''),
        prompt=str(body.get('prompt') or ''),
        intent=str(body.get('intent') or 'image'),
        quality=str(body.get('quality') or 'balanced'),
    )
    return {'profile': prof}


# ---------- Dynamic Paths & Endpoints (Zero Hardcoded Assumptions) ----------
@app.get('/api/paths')
def api_list_paths():
    cfg = core.settings()
    items = list(cfg.get('custom_paths') or [])
    enriched = []
    for it in items:
        if not isinstance(it, dict):
            continue
        p = Path(str(it.get('path') or '')).expanduser()
        exists = p.is_dir() or p.is_file()
        enriched.append({**it, 'exists': exists})
    return {
        'paths': enriched,
        'auto_model_dir': str(local_models.default_model_dir()),
        'auto_outputs_dir': str(local_models.default_outputs_dir()),
    }


@app.post('/api/paths')
def api_add_path(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Managing local paths is localhost-only.')
    raw = str(body.get('path') or '').strip()
    if not raw:
        raise HTTPException(400, 'Enter a folder or executable path.')
    p = Path(raw).expanduser()
    if not p.exists():
        raise HTTPException(400, f'Path not found: {raw}')
    kind = str(body.get('kind') or 'auto').strip().lower()
    if kind not in {'auto', 'models', 'outputs', 'workflows', 'executable'}:
        kind = 'auto'
    # Auto-detect kind when set to 'auto'
    if kind == 'auto':
        if p.is_file():
            kind = 'executable'
        elif any((p / cat).is_dir() for cat in ('checkpoints', 'diffusion_models', 'loras', 'vae', 'audio.cpp')):
            kind = 'models'
        elif any(f.suffix.lower() in {'.safetensors', '.ckpt', '.gguf'} for f in list(p.iterdir())[:40] if f.is_file()):
            kind = 'models'
        elif any(f.suffix.lower() == '.json' for f in list(p.iterdir())[:40] if f.is_file()):
            kind = 'workflows'
        else:
            kind = 'models'
    entry = {
        'id': 'p-' + uuid.uuid4().hex[:10],
        'path': str(p.resolve()),
        'kind': kind,
        'label': str(body.get('label') or p.name or raw)[:60],
    }
    items = list(core.settings().get('custom_paths') or [])
    if any(str(x.get('path', '')).lower() == entry['path'].lower() for x in items if isinstance(x, dict)):
        raise HTTPException(400, 'That path is already added.')
    items.append(entry)
    core.save_settings({'custom_paths': items})
    scan_res = local_models.scan()
    return {'ok': True, 'entry': entry, 'counts': scan_res.get('counts', {})}


@app.delete('/api/paths/{pid}')
def api_delete_path(request: Request, pid: str):
    _require_loopback(request, 'Managing local paths is localhost-only.')
    items = [x for x in (core.settings().get('custom_paths') or []) if isinstance(x, dict) and x.get('id') != pid]
    core.save_settings({'custom_paths': items})
    return {'ok': True}


@app.post('/api/paths/scan')
def api_scan_all_paths():
    return local_models.scan()


@app.get('/api/endpoints')
def api_list_endpoints():
    cfg = core.settings()
    defaults = [
        {'id': 'default-comfyui', 'kind': 'comfyui', 'label': 'ComfyUI (Default)', 'url': str(cfg.get('comfyui_url') or 'http://127.0.0.1:8188'), 'builtin': True},
        {'id': 'default-ollama', 'kind': 'ollama', 'label': 'Ollama (Default)', 'url': str(cfg.get('ollama_url') or 'http://127.0.0.1:11434'), 'builtin': True},
    ]
    custom = [x for x in (cfg.get('custom_endpoints') or []) if isinstance(x, dict)]
    return {'endpoints': defaults + custom}


@app.post('/api/endpoints')
def api_add_endpoint(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Managing endpoints is localhost-only.')
    import urllib.parse
    url = str(body.get('url') or '').strip().rstrip('/')
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
        raise HTTPException(400, 'Enter a valid http:// or https:// URL.')
    kind = str(body.get('kind') or 'custom').strip().lower()
    if kind not in {'ollama', 'comfyui', 'openai_compat', 'custom'}:
        kind = 'custom'
    entry = {
        'id': 'ep-' + uuid.uuid4().hex[:10],
        'kind': kind,
        'label': str(body.get('label') or f'{kind.title()} ({parsed.hostname})')[:60],
        'url': url,
    }
    items = list(core.settings().get('custom_endpoints') or [])
    items.append(entry)
    core.save_settings({'custom_endpoints': items})
    return {'ok': True, 'entry': entry}


@app.delete('/api/endpoints/{eid}')
def api_delete_endpoint(request: Request, eid: str):
    _require_loopback(request, 'Managing endpoints is localhost-only.')
    items = [x for x in (core.settings().get('custom_endpoints') or []) if isinstance(x, dict) and x.get('id') != eid]
    core.save_settings({'custom_endpoints': items})
    return {'ok': True}


@app.post('/api/endpoints/test')
def api_test_endpoint(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Testing endpoints is localhost-only.')
    import urllib.request
    import urllib.parse
    url = str(body.get('url') or '').strip().rstrip('/')
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
        raise HTTPException(400, 'Invalid URL.')
    try:
        req = urllib.request.Request(url, method='GET')
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            return {'ok': resp.status < 500, 'status': resp.status}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


# ---------- 2-Stage Draft / Seed Hunt ----------
@app.post('/api/seed-hunt')
def api_seed_hunt(body: dict[str, Any]):
    """Queue 2-4 fast low-res draft jobs with unique seeds so the user picks the winner before full-res."""
    import random
    prompt = str(body.get('prompt') or '').strip()
    if not prompt:
        raise HTTPException(400, 'Enter a prompt for Seed Hunt.')
    count = max(2, min(4, int(body.get('count') or 4)))
    kind = str(body.get('kind') or 'image').lower()
    base_seed = int(body.get('base_seed') if body.get('base_seed') is not None else random.randint(1, 2_000_000_000))
    scan = local_models.scan()
    group_id = 'sh-' + uuid.uuid4().hex[:10]
    drafts = []

    if kind == 'video':
        h3 = next((d for d in scan['models'].get('diffusion_models', []) if d.get('family') == 'minimax_h3_fl2va' and d.get('ready')), None)
        if not h3:
            raise HTTPException(400, 'No ready video model found for Seed Hunt.')
        te = next((t['name'] for t in scan['models'].get('text_encoders', []) if 'qwen3vl_32b_minimax_h3' in t['name'].lower()), 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors')
        vvae = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_video_vae' in v['name'].lower()), 'minimax_h3_video_vae_int8_convrot.safetensors')
        avae = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_audio_vae' in v['name'].lower()), 'minimax_h3_audio_vae_fp32.safetensors')
        for i in range(count):
            seed = (base_seed + i * 97) % 2147483647
            wf = character_bridge.build_minimax_h3_workflow(
                prompt=prompt, unet_name=h3['name'], clip_name=te, video_vae_name=vvae, audio_vae_name=avae,
                use_turbo_8step=False, width=608, height=352, length=73, steps=6, seed=seed,
                filename_prefix=f'AtelierDraft_{group_id}_{i}',
            )
            job = core.runner.enqueue('comfyui', {'workflow': wf, 'params': {'seed': seed, 'seed_hunt_group': group_id, 'stage': 1}})
            drafts.append({'seed': seed, 'job_id': job['id']})
    else:
        ckpt = local_models.pick_best_checkpoint(scan['models'], body.get('checkpoint'), prompt=prompt)
        if not ckpt:
            raise HTTPException(400, 'No ready image checkpoint found for Seed Hunt.')
        for i in range(count):
            seed = (base_seed + i * 97) % 2147483647
            wf = character_bridge.build_sdxl_workflow(
                prompt=prompt, checkpoint=ckpt, width=640, height=640, steps=10, cfg=5.0, seed=seed,
                filename_prefix=f'AtelierDraft_{group_id}_{i}',
            )
            job = core.runner.enqueue('comfyui', {'workflow': wf, 'params': {'seed': seed, 'seed_hunt_group': group_id, 'stage': 1}})
            drafts.append({'seed': seed, 'job_id': job['id']})

    return {'ok': True, 'group_id': group_id, 'kind': kind, 'prompt': prompt, 'drafts': drafts}


@app.post('/api/seed-hunt/promote')
def api_seed_hunt_promote(body: dict[str, Any]):
    """Promote a chosen winning draft seed into a full-resolution quality render."""
    prompt = str(body.get('prompt') or '').strip()
    seed = int(body.get('seed') or 0)
    kind = str(body.get('kind') or 'image').lower()
    if not prompt or seed <= 0:
        raise HTTPException(400, 'Prompt and winning seed are required.')
    scan = local_models.scan()
    if kind == 'video':
        h3 = next((d for d in scan['models'].get('diffusion_models', []) if d.get('family') == 'minimax_h3_fl2va' and d.get('ready')), None)
        if not h3:
            raise HTTPException(400, 'No ready video model found.')
        wprof = workflow_profiles.match_profile(h3['name'], prompt, intent='video', quality='quality')
        te = next((t['name'] for t in scan['models'].get('text_encoders', []) if 'qwen3vl_32b_minimax_h3' in t['name'].lower()), 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors')
        vvae = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_video_vae' in v['name'].lower()), 'minimax_h3_video_vae_int8_convrot.safetensors')
        avae = next((v['name'] for v in scan['models'].get('vae', []) if 'minimax_h3_audio_vae' in v['name'].lower()), 'minimax_h3_audio_vae_fp32.safetensors')
        wf = character_bridge.build_minimax_h3_workflow(
            prompt=prompt, unet_name=h3['name'], clip_name=te, video_vae_name=vvae, audio_vae_name=avae,
            use_turbo_8step=False, width=1280, height=736, length=124,
            steps=int((wprof or {}).get('tuning', {}).get('steps') or 20), seed=seed,
            filename_prefix='AtelierFinal_SeedHunt',
        )
        job = core.runner.enqueue('comfyui', {'workflow': wf, 'params': {'seed': seed, 'stage': 2}})
    else:
        ckpt = local_models.pick_best_checkpoint(scan['models'], body.get('checkpoint'), prompt=prompt)
        if not ckpt:
            raise HTTPException(400, 'No ready image checkpoint found.')
        preset = character_bridge.sdxl_preset(ckpt, 'quality')
        wf = character_bridge.build_sdxl_workflow(
            prompt=prompt, checkpoint=ckpt, width=1024, height=1024,
            steps=preset['steps'], cfg=preset['cfg'], sampler_name=preset['sampler_name'],
            scheduler=preset['scheduler'], seed=seed, hires_fix=True,
            filename_prefix='AtelierFinal_SeedHunt',
        )
        job = core.runner.enqueue('comfyui', {'workflow': wf, 'params': {'seed': seed, 'stage': 2}})
    return {'ok': True, 'job': job, 'seed': seed}


# ---------- One-Click Restart Services & Video Frame Interpolation (RIFE) ----------
@app.post('/api/comfyui/restart')
def api_restart_comfyui(request: Request):
    _require_loopback(request, 'Restarting ComfyUI is localhost-only.')
    comfyui.stop_server()
    time.sleep(1.0)
    return comfyui.start_server()


@app.post('/api/ollama/restart')
def api_restart_ollama(request: Request):
    _require_loopback(request, 'Restarting Ollama is localhost-only.')
    ollama.stop_server()
    time.sleep(0.8)
    return ollama.start_server()


@app.post('/api/video/download-rife')
def api_download_rife(request: Request):
    """Safely download official rife47.pth (~21 MB) into ComfyUI-Frame-Interpolation/ckpts/rife/."""
    import urllib.request
    _require_loopback(request, 'Downloading RIFE weights requires local host.')
    comfy_dir = local_models.default_comfyui_dir()
    if not comfy_dir:
        raise HTTPException(400, 'ComfyUI directory not configured.')
    dest = comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-Frame-Interpolation' / 'ckpts' / 'rife' / 'rife47.pth'
    if dest.is_file() and dest.stat().st_size > 5_000_000:
        return {'ok': True, 'already_installed': True, 'path': str(dest), 'bytes': dest.stat().st_size}
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix('.pth.part')
    urls = (
        'https://huggingface.co/marduk191/rife/resolve/main/rife47.pth',
        'https://huggingface.co/wavespeed/misc/resolve/main/rife/rife47.pth',
        'https://github.com/Fannovel16/ComfyUI-Frame-Interpolation/releases/download/models/rife47.pth',
    )
    last_err = ''
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={'User-Agent': 'Atelier-AI/1.0'})
            total = 0
            with urllib.request.urlopen(req, timeout=90) as resp, part.open('wb') as f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > 120_000_000:
                        raise ValueError('Unexpected file size (>120 MB)')
                    f.write(chunk)
            if total < 5_000_000:
                raise ValueError(f'File too small ({total} bytes)')
            part.replace(dest)
            return {'ok': True, 'downloaded': True, 'source': u, 'path': str(dest), 'bytes': total}
        except Exception as exc:
            last_err = str(exc)
            part.unlink(missing_ok=True)
    raise HTTPException(502, f'Could not download rife47.pth from mirrors: {last_err[:180]}')


@app.get('/api/system/home-health')
def api_home_health():
    try:
        st = creative_tools.storage_stats()
        free_gb = round(st.get('disk_free_bytes', 0) / (1024 ** 3), 1)
    except Exception:
        free_gb = 0.0
    with core.connect() as c:
        row = c.execute("SELECT value FROM schema_meta WHERE key='vram_mode'").fetchone()
        asset_cnt = c.execute('SELECT COUNT(*) AS n FROM assets').fetchone()['n']
    vram_mode = row['value'] if row else 'balanced'
    try:
        up = updates.get_state()
        pending_updates = int(up.get('updates_available') or up.get('count') or 0)
    except Exception:
        pending_updates = 0
    return {
        'assets': int(asset_cnt),
        'disk_free_gb': free_gb,
        'vram_mode': vram_mode,
        'pending_updates': pending_updates,
        'vault_count': len(creative_tools.list_vault()),
    }


@app.get('/api/3d/recent')
def api_recent_3d_sync(auto_import: bool = True):
    """Discover & optionally auto-link generated .glb/.fbx files from ComfyUI/output/3d into Gallery (zero copy)."""
    comfy_dir = local_models.default_comfyui_dir()
    found: list[dict[str, Any]] = []
    if comfy_dir:
        out_3d = comfy_dir / 'ComfyUI' / 'output' / '3d'
        if out_3d.is_dir():
            for fp in sorted(out_3d.glob('*.glb'), key=lambda p: p.stat().st_mtime, reverse=True)[:24]:
                item = {'name': fp.name, 'path': str(fp), 'bytes': fp.stat().st_size}
                if auto_import:
                    try:
                        a, dup = core.register(str(fp), name=fp.name, kind='3d', source='trellis2', link_only=True)
                        item['asset_id'] = a['id']
                        item['imported'] = not dup
                    except Exception:
                        pass
                found.append(item)
    return {'models': found}


@app.get('/api/system/setup-guide')
def api_setup_guide():
    """First-time PC setup & recommended models advisor based on actual local hardware."""
    import shutil as _sh
    comfy_dir = local_models.default_comfyui_dir()
    scan = local_models.scan()['models']
    all_names = ' '.join(
        str(x.get('name', '')).lower()
        for grp in ('checkpoints', 'diffusion_models', 'loras', 'upscale_models', 'vae')
        for x in (scan.get(grp) or [])
    )
    ol = ollama.list_models(timeout=1.5)
    ol_names = [str(m.get('name') or '').lower() for m in (ol.get('models') or [])]
    rife_ok = bool(comfy_dir and (comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-Frame-Interpolation' / 'ckpts' / 'rife' / 'rife47.pth').is_file())
    recs = [
        {'role': 'Image (Fastest)', 'name': 'Z-Image Turbo / FLUX.2 Klein 4B', 'status': 'installed' if ('z-image' in all_names or 'z_image' in all_names or 'klein' in all_names or 'flux' in all_names) else 'recommended', 'note': 'Crisp 2–6s generations, ideal for 16 GB VRAM.'},
        {'role': 'Image (Photoreal)', 'name': 'Krea 2 / Juggernaut XL', 'status': 'installed' if ('krea' in all_names or 'juggernaut' in all_names) else 'recommended', 'note': 'Best prompt adherence & studio portraits.'},
        {'role': '3D PBR (GLB)', 'name': 'TRELLIS.2 + DINOv3 + Shape/Texture VAE', 'status': 'installed' if ('trellis_2' in all_names or 'trellis2' in all_names) else 'recommended', 'note': 'Verified 19-node UV-baked PBR GLB on RTX 5080 (46s).'},
        {'role': 'Video Upscale / FPS', 'name': 'RealESRGAN_x4plus.pth + RIFE 4.7', 'status': 'installed' if ('realesrgan' in all_names and rife_ok) else 'partial', 'note': 'Chain 4× spatial upscale → 48 fps interpolation.'},
        {'role': 'Chat & Web Builder', 'name': 'qwen2.5-coder:14b + qwen3-vl:8b', 'status': 'installed' if any('qwen2.5-coder' in n for n in ol_names) else 'recommended', 'note': 'Best local HTML/CSS/JS coder + image-to-prompt VL.'},
    ]
    return {
        'checks': {
            'comfyui_dir': bool(comfy_dir),
            'ffmpeg': bool(_sh.which('ffmpeg') or creative_tools._find_ffmpeg() if True else False),
            'ollama_online': bool(ol_names),
            'rife47': rife_ok,
        },
        'recommended_models': recs,
    }


@app.get('/api/system/benchmark')
def api_get_benchmark():
    with core.connect() as c:
        row = c.execute("SELECT value FROM schema_meta WHERE key='last_benchmark_v1'").fetchone()
    return {'result': json.loads(row['value']) if row else None}


@app.post('/api/system/benchmark')
def api_run_benchmark(request: Request):
    """Inspect & record quick RTX 5080 readiness + model comparison metadata (non-blocking)."""
    _require_loopback(request, 'Benchmark requires local host.')
    scan = local_models.scan()['models']
    candidates = []
    for grp in ('diffusion_models', 'checkpoints'):
        for m in (scan.get(grp) or []):
            nm = str(m.get('name') or '')
            if any(k in nm.lower() for k in ('krea', 'klein', 'flux', 'z-image', 'z_image', 'juggernaut')):
                candidates.append({'name': nm, 'family': grp, 'size_gb': round(float(m.get('size_mb') or 0) / 1024, 2) if m.get('size_mb') else None})
    # Deduplicate & take top 3 flagship models
    seen, picks = set(), []
    for c_item in candidates:
        if c_item['name'] in seen:
            continue
        seen.add(c_item['name'])
        picks.append(c_item)
        if len(picks) >= 3:
            break
    payload = {'checked_at': core.now(), 'gpu': 'RTX 5080 16 GB', 'models': picks, 'note': 'Ready for live A/B speed test via Prompt A/B Matrix.'}
    with core.connect() as c:
        c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('last_benchmark_v1', ?, ?)", (json.dumps(payload), core.now()))
    return payload


@app.get('/api/video/enhancers')
def api_video_enhancers():
    comfy_dir = local_models.default_comfyui_dir()
    rife_ckpt = (comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-Frame-Interpolation' / 'ckpts' / 'rife' / 'rife47.pth') if comfy_dir else None
    rife_node = bool(comfy_dir and (comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-Frame-Interpolation').is_dir())
    pid_node = bool(comfy_dir and (comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-PiD').is_dir())
    scan = local_models.scan()['models']
    upscalers = [u['name'] for u in (scan.get('upscale_models') or [])]
    return {
        'lanczos': {'ready': True, 'label': 'FFmpeg Lanczos (Instant, 0 VRAM)'},
        'realesrgan': {'ready': bool(upscalers), 'models': upscalers, 'label': 'RealESRGAN 4× (GPU)'},
        'pid': {'ready': pid_node, 'label': 'ComfyUI-PiD 4K (GPU)'},
        'rife': {'ready': bool(rife_node and rife_ckpt and rife_ckpt.is_file()), 'node': rife_node, 'ckpt': bool(rife_ckpt and rife_ckpt.is_file()), 'label': 'RIFE 2× FPS (Interpolation)'},
    }


@app.post('/api/assets/{aid}/enhance-video')
def api_enhance_video(aid: str, body: dict[str, Any]):
    a = core.find_asset(aid)
    if not a or not Path(a['stored_path']).is_file():
        raise HTTPException(404, 'Video asset not found.')
    ext = Path(a['stored_path']).suffix.lower()
    if ext not in {'.mp4', '.mov', '.webm', '.mkv'}:
        raise HTTPException(400, 'Select a video file.')
    mode = str(body.get('mode') or 'lanczos').lower()

    if mode == 'lanczos':
        h = int(body.get('target_height') or 1080)
        try:
            return creative_tools.video_tool(aid, 'upscale', target_height=h)
        except Exception as e:
            raise HTTPException(502, str(e))

    if mode == 'realesrgan':
        upscalers = local_models.scan()['models'].get('upscale_models') or []
        if not upscalers:
            raise HTTPException(400, 'No upscaler found in Models/upscale_models (expected RealESRGAN_x4plus.pth).')
        up_name = upscalers[0]['name']
        wf = {
            '1': {'class_type': 'VHS_LoadVideo', 'inputs': {'video': '{{image}}', 'force_rate': 0, 'force_size': 'Disabled', 'custom_width': 0, 'custom_height': 0, 'frame_load_cap': 0, 'skip_first_frames': 0, 'select_every_nth': 1}},
            '2': {'class_type': 'UpscaleModelLoader', 'inputs': {'model_name': up_name}},
            '3': {'class_type': 'ImageUpscaleWithModel', 'inputs': {'upscale_model': ['2', 0], 'image': ['1', 0]}},
            '4': {'class_type': 'VHS_VideoCombine', 'inputs': {'images': ['3', 0], 'frame_rate': 24, 'loop_count': 0, 'filename_prefix': 'AtelierESRGAN_4x', 'format': 'video/h264-mp4', 'pingpong': False, 'save_output': True}},
        }
        job = core.runner.enqueue('comfyui', {'workflow': wf, 'asset_id': aid, 'params': {'enhancement': 'realesrgan_4x', 'model': up_name}})
        return {'ok': True, 'job': job}

    if mode == 'pid':
        try:
            info = comfyui._request_json('/object_info/PiDUpscale', timeout=5)
            if not info.get('PiDUpscale'):
                raise ValueError('PiDUpscale missing')
        except Exception:
            raise HTTPException(400, 'Restart ComfyUI from Atelier AI so ComfyUI-PiD loads.')
        wf = {
            '1': {'class_type': 'VHS_LoadVideo', 'inputs': {'video': '{{image}}', 'force_rate': 0, 'force_size': 'Disabled', 'custom_width': 0, 'custom_height': 0, 'frame_load_cap': 0, 'skip_first_frames': 0, 'select_every_nth': 1}},
            '2': {'class_type': 'PiDUpscale', 'inputs': {'image': ['1', 0], 'pid_ckpt_type': '2k', 'version': 'v1', 'backbone': 'flux', 'auto_download': True, 'model_precision': 'bf16', 'upscale_factor': '4x', 'strength': 0.4}},
            '3': {'class_type': 'VHS_VideoCombine', 'inputs': {'images': ['2', 0], 'frame_rate': 24, 'loop_count': 0, 'filename_prefix': 'AtelierPiD_4K', 'format': 'video/h264-mp4', 'pingpong': False, 'save_output': True}},
        }
        job = core.runner.enqueue('comfyui', {'workflow': wf, 'asset_id': aid, 'params': {'enhancement': 'pid_4k'}})
        return {'ok': True, 'job': job}

    if mode == 'esrgan_rife':
        upscalers = local_models.scan()['models'].get('upscale_models') or []
        comfy_dir = local_models.default_comfyui_dir()
        rife_ckpt = (comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-Frame-Interpolation' / 'ckpts' / 'rife' / 'rife47.pth') if comfy_dir else None
        if not upscalers:
            raise HTTPException(400, 'RealESRGAN_x4plus.pth is missing in Models/upscale_models.')
        if not rife_ckpt or not rife_ckpt.is_file():
            raise HTTPException(400, 'rife47.pth is missing — click Install rife47.pth first.')
        up_name = upscalers[0]['name']
        wf = {
            '1': {'class_type': 'VHS_LoadVideo', 'inputs': {'video': '{{image}}', 'force_rate': 0, 'force_size': 'Disabled', 'custom_width': 0, 'custom_height': 0, 'frame_load_cap': 0, 'skip_first_frames': 0, 'select_every_nth': 1}},
            '2': {'class_type': 'UpscaleModelLoader', 'inputs': {'model_name': up_name}},
            '3': {'class_type': 'ImageUpscaleWithModel', 'inputs': {'upscale_model': ['2', 0], 'image': ['1', 0]}},
            '4': {'class_type': 'RIFE VFI', 'inputs': {'ckpt_name': 'rife47.pth', 'clear_cache_after_n_frames': 10, 'multiplier': 2, 'fast_mode': True, 'ensemble': True, 'scale_factor': 1.0, 'dtype': 'bfloat16', 'torch_compile': False, 'batch_size': 1, 'frames': ['3', 0]}},
            '5': {'class_type': 'VHS_VideoCombine', 'inputs': {'images': ['4', 0], 'frame_rate': 48, 'loop_count': 0, 'filename_prefix': 'Atelier_4x_48fps', 'format': 'video/h264-mp4', 'pingpong': False, 'save_output': True}},
        }
        job = core.runner.enqueue('comfyui', {'workflow': wf, 'asset_id': aid, 'params': {'enhancement': 'esrgan_rife', 'model': up_name}})
        return {'ok': True, 'job': job}

    if mode != 'rife':
        raise HTTPException(400, 'Unsupported enhancement mode (choose lanczos, realesrgan, pid, rife, or esrgan_rife).')

    # Explicitly verify rife47.pth exists before queuing!
    comfy_dir = local_models.default_comfyui_dir()
    rife_ckpt = (comfy_dir / 'ComfyUI' / 'custom_nodes' / 'ComfyUI-Frame-Interpolation' / 'ckpts' / 'rife' / 'rife47.pth') if comfy_dir else None
    if not rife_ckpt or not rife_ckpt.is_file():
        raise HTTPException(400, 'rife47.pth is missing in ComfyUI-Frame-Interpolation\\ckpts\\rife\\. Download it or use FFmpeg Lanczos / RealESRGAN 4× instead.')
    try:
        info = comfyui._request_json('/object_info/RIFE%20VFI', timeout=5)
        if not info.get('RIFE VFI'):
            raise ValueError('RIFE node missing')
    except Exception:
        raise HTTPException(400, 'Restart ComfyUI from Atelier AI so ComfyUI-Frame-Interpolation (RIFE) loads.')
    wf = {
        '1': {'class_type': 'VHS_LoadVideo', 'inputs': {'video': '{{image}}', 'force_rate': 0, 'force_size': 'Disabled', 'custom_width': 0, 'custom_height': 0, 'frame_load_cap': 0, 'skip_first_frames': 0, 'select_every_nth': 1}},
        '2': {'class_type': 'RIFE VFI', 'inputs': {'ckpt_name': 'rife47.pth', 'clear_cache_after_n_frames': 10, 'multiplier': 2, 'fast_mode': True, 'ensemble': True, 'scale_factor': 1.0, 'dtype': 'bfloat16', 'torch_compile': False, 'batch_size': 1, 'frames': ['1', 0]}},
        '3': {'class_type': 'VHS_VideoCombine', 'inputs': {'images': ['2', 0], 'frame_rate': 48, 'loop_count': 0, 'filename_prefix': 'AtelierRIFE_48fps', 'format': 'video/h264-mp4', 'pingpong': False, 'save_output': True}},
    }
    job = core.runner.enqueue('comfyui', {'workflow': wf, 'asset_id': aid, 'params': {'enhancement': 'rife_2x'}})
    return {'ok': True, 'job': job}


# ---------- Updates Center (Engines, Custom Nodes, Models, Daily/Weekly Schedule) ----------
@app.get('/api/updates')
def api_get_updates():
    return updates.get_state()


@app.post('/api/updates/check')
def api_check_updates(request: Request, body: dict[str, Any] | None = None):
    _require_loopback(request, 'Checking updates is localhost-only.')
    return updates.run_check(include_models=bool((body or {}).get('include_models', True)))


@app.post('/api/updates/check-if-due')
def api_check_updates_if_due():
    res = updates.maybe_check_due()
    return {'ran': res is not None, 'state': res or updates.get_state()}


@app.post('/api/updates/interval')
def api_set_update_interval(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Updating check interval is localhost-only.')
    try:
        val = updates.set_interval(str(body.get('interval') or 'daily'))
        return {'ok': True, 'interval': val}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/updates/apply')
def api_apply_update(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Applying updates is localhost-only.')
    try:
        return updates.apply_update(str(body.get('id') or '').strip())
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- Local AI Web Builder & Sandboxed Live Preview ----------
@app.get('/api/web/models')
def api_web_models():
    return web_builder.list_models()


@app.get('/api/web/themes')
def api_web_themes():
    return {'themes': web_builder.list_themes()}


@app.post('/api/web/themes')
def api_web_save_theme(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Saving themes is localhost-only.')
    try:
        return web_builder.save_theme(str(body.get('name') or ''), str(body.get('prompt') or ''))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/system/self-check')
def api_system_self_check(request: Request):
    _require_loopback(request, 'System self-check is localhost-only.')
    return self_check.run_self_check()


@app.post('/api/system/vram-mode')
def api_set_vram_mode(request: Request, body: dict[str, Any]):
    """Tune safe VRAM guardrail profile for Eco / Balanced / Turbo."""
    _require_loopback(request, 'Changing VRAM mode is localhost-only.')
    mode = str(body.get('mode') or 'balanced').strip().lower()
    presets = {
        'eco': {'vram_budget_gb': 10.0, 'adaptive_images': True},
        'balanced': {'vram_budget_gb': 13.5, 'adaptive_images': True},
        'turbo': {'vram_budget_gb': 15.2, 'adaptive_images': False},
    }
    if mode not in presets:
        raise HTTPException(400, "Mode must be 'eco', 'balanced', or 'turbo'.")
    core.save_settings(presets[mode])
    with core.connect() as c:
        c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('vram_mode', ?, ?)", (mode, core.now()))
    return {'ok': True, 'mode': mode, **presets[mode]}


@app.get('/api/assets/{aid}/palette')
def api_asset_palette(aid: str, count: int = 5):
    try:
        return creative_tools.extract_palette(aid, count)
    except KeyError:
        raise HTTPException(404, 'Asset not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/assets/{aid}/extract-prompt')
def api_extract_prompt(aid: str, request: Request):
    _require_loopback(request, 'Extract Prompt requires local host.')
    try:
        return creative_tools.extract_prompt_from_image(aid)
    except KeyError:
        raise HTTPException(404, 'Asset not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.get('/api/chats/{cid}/export')
def api_export_chat(cid: str, fmt: str = 'md'):
    from fastapi.responses import Response
    try:
        filename, mime, body = creative_tools.export_chat(cid, fmt)
    except KeyError:
        raise HTTPException(404, 'Chat not found.')
    return Response(
        content=body,
        media_type=mime,
        headers={'Content-Disposition': f'attachment; filename="{filename}"', 'X-Content-Type-Options': 'nosniff'},
    )


@app.post('/api/batch/expand-wildcards')
def api_expand_wildcards(body: dict[str, Any]):
    prompts = creative_tools.expand_wildcards(str(body.get('template') or ''), limit=int(body.get('limit') or 40))
    return {'count': len(prompts), 'prompts': prompts}


@app.post('/api/batch/queue')
def api_batch_queue(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Overnight batch queue is localhost-only.')
    try:
        return creative_tools.queue_overnight_batch(
            list(body.get('prompts') or []),
            mode=str(body.get('mode') or 'image'),
            auto_free_vram=bool(body.get('auto_free_vram', True)),
            expand=bool(body.get('expand', True)),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/assets/{aid}/audio-edit')
def api_audio_edit(aid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Audio editing requires local host.')
    try:
        return creative_tools.process_audio(
            aid,
            start_sec=float(body.get('start_sec') or 0.0),
            duration_sec=float(body.get('duration_sec') or 0.0),
            fade_in=float(body.get('fade_in') or 0.0),
            fade_out=float(body.get('fade_out') or 0.0),
            fmt=str(body.get('fmt') or 'mp3'),
        )
    except KeyError:
        raise HTTPException(404, 'Asset not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.get('/api/assets/{aid}/chain')
def api_asset_chain(aid: str):
    try:
        return creative_tools.asset_chain(aid)
    except KeyError:
        raise HTTPException(404, 'Asset not found.')


@app.post('/api/assets/{aid}/chain-link')
def api_asset_chain_link(aid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Linking asset chains requires local host.')
    try:
        return creative_tools.link_asset_parent(
            aid,
            parent_id=str(body.get('parent_id') or ''),
            step=str(body.get('step') or 'Variant'),
        )
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/vault')
def api_list_vault():
    return {'cards': creative_tools.list_vault()}


@app.post('/api/vault')
def api_save_vault(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Saving prompt recipes requires local host.')
    try:
        return creative_tools.save_vault_card(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete('/api/vault/{vid}')
def api_delete_vault(vid: str, request: Request):
    _require_loopback(request, 'Deleting prompt recipes requires local host.')
    if not creative_tools.delete_vault_card(vid):
        raise HTTPException(404, 'Recipe not found.')
    return {'ok': True}


@app.get('/api/vault/export')
def api_export_vault():
    body = json.dumps({'app': 'atelier-ai', 'version': 1, 'cards': creative_tools.list_vault()}, indent=2)
    return Response(
        content=body,
        media_type='application/json',
        headers={'Content-Disposition': 'attachment; filename="atelier-prompt-vault.json"', 'X-Content-Type-Options': 'nosniff'},
    )


@app.post('/api/vault/import')
def api_import_vault(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Importing prompt recipes requires local host.')
    cards = body.get('cards')
    if not isinstance(cards, list):
        raise HTTPException(400, 'Expected a JSON object with a "cards" array.')
    return creative_tools.import_vault_cards(cards)


@app.get('/api/convert/formats')
def api_convert_formats():
    return creative_tools.list_convert_formats()


@app.post('/api/assets/{aid}/convert')
def api_convert_asset(aid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Converting media requires local host.')
    try:
        return creative_tools.convert_media(
            aid,
            str(body.get('fmt') or ''),
            quality=int(body.get('quality') or 90),
            max_width=int(body.get('max_width') or 0),
        )
    except KeyError:
        raise HTTPException(404, 'Asset not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.get('/api/system/storage-stats')
def api_storage_stats(request: Request):
    _require_loopback(request, 'Storage stats are localhost-only.')
    return creative_tools.storage_stats()


@app.post('/api/system/cleanup-staging')
def api_cleanup_staging(request: Request, body: dict[str, Any] | None = None):
    _require_loopback(request, 'Cleaning temp staging is localhost-only.')
    age = int((body or {}).get('min_age_sec', 3600))
    return creative_tools.cleanup_staging(age)


@app.post('/api/batch/matrix')
def api_batch_matrix(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'A/B Matrix generation requires local host.')
    try:
        return creative_tools.queue_ab_matrix(
            str(body.get('prompt') or ''),
            models=body.get('models') if isinstance(body.get('models'), list) else None,
            cfgs=body.get('cfgs') if isinstance(body.get('cfgs'), list) else None,
            seed=body.get('seed'),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/assets/batch-convert-zip')
def api_batch_convert_zip(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Batch converting requires local host.')
    fmt = str(body.get('fmt') or 'webp').strip().lower()
    try:
        data, count, _ = creative_tools.batch_convert_zip_bytes(
            list(body.get('ids') or []),
            fmt,
            quality=int(body.get('quality') or 88),
            max_width=int(body.get('max_width') or 0),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    return Response(
        content=data,
        media_type='application/zip',
        headers={'Content-Disposition': f'attachment; filename="atelier-converted-{count}-{fmt}.zip"', 'X-Content-Type-Options': 'nosniff'},
    )


@app.post('/api/assets/{aid}/transform')
def api_transform_image(aid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Image transform requires local host.')
    try:
        return creative_tools.transform_image(
            aid,
            preset=str(body.get('preset') or 'orig'),
            watermark_text=str(body.get('watermark_text') or ''),
            watermark_pos=str(body.get('watermark_pos') or 'br'),
            fmt=str(body.get('fmt') or 'png'),
        )
    except KeyError:
        raise HTTPException(404, 'Asset not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.post('/api/assets/{aid}/video-tool')
def api_video_tool(aid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Video tools require local host.')
    try:
        return creative_tools.video_tool(
            aid,
            str(body.get('action') or ''),
            time_sec=float(body.get('time_sec') or 0.0),
            speed=float(body.get('speed') or 1.0),
            target_height=int(body.get('target_height') or 1080),
        )
    except KeyError:
        raise HTTPException(404, 'Asset not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.get('/api/collections')
def api_list_collections():
    return {'collections': creative_tools.list_collections()}


@app.post('/api/collections')
def api_save_collection(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Saving smart collections requires local host.')
    try:
        return creative_tools.save_collection(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete('/api/collections/{cid}')
def api_delete_collection(cid: str, request: Request):
    _require_loopback(request, 'Deleting smart collections requires local host.')
    if not creative_tools.delete_collection(cid):
        raise HTTPException(404, 'Collection not found.')
    return {'ok': True}


@app.post('/api/assets/export-pack')
def api_export_pack(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Exporting asset packs requires local host.')
    pack = str(body.get('pack') or 'unreal').strip().lower()
    try:
        data, count, _ = creative_tools.export_pack_zip(list(body.get('ids') or []), pack)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    return Response(
        content=data,
        media_type='application/zip',
        headers={'Content-Disposition': f'attachment; filename="atelier-{pack}-pack-{count}.zip"', 'X-Content-Type-Options': 'nosniff'},
    )


@app.get('/api/macros')
def api_list_macros():
    return {'macros': creative_tools.list_macros()}


@app.post('/api/macros')
def api_save_macro(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Saving action macros requires local host.')
    try:
        return creative_tools.save_macro(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete('/api/macros/{mid}')
def api_delete_macro(mid: str, request: Request):
    _require_loopback(request, 'Deleting action macros requires local host.')
    if not creative_tools.delete_macro(mid):
        raise HTTPException(404, 'Custom macro not found.')
    return {'ok': True}


@app.post('/api/macros/{mid}/run')
def api_run_macro(mid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Running action macros requires local host.')
    try:
        return creative_tools.run_macro(mid, str(body.get('asset_id') or ''))
    except KeyError:
        raise HTTPException(404, 'Macro not found.')
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@app.post('/api/audio/stitch-dialogue')
def api_stitch_dialogue(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Stitching audio stems requires local host.')
    try:
        return creative_tools.stitch_dialogue_audio(
            list(body.get('stem_ids') or []),
            bg_music_id=str(body.get('bg_music_id') or ''),
            gap_sec=float(body.get('gap_sec') or 0.35),
            bg_volume=float(body.get('bg_volume') or 0.22),
            fmt=str(body.get('fmt') or 'mp3'),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.get('/api/system/health-digest')
def api_health_digest():
    return creative_tools.health_digest()


@app.get('/studio_next2.js')
def studio_next2_js():
    return FileResponse(core.ROOT / 'web' / 'studio_next2.js', media_type='text/javascript')


@app.get('/model_toggler.js')
def model_toggler_js():
    return FileResponse(core.ROOT / 'web' / 'model_toggler.js', media_type='text/javascript')


@app.get('/api/system/vram-mode')
def api_get_vram_mode():
    with core.connect() as c:
        row = c.execute("SELECT value FROM schema_meta WHERE key='vram_mode'").fetchone()
    return {'mode': (row['value'] if row else 'balanced')}


# ---------- Rolling SQLite Backups, Maintenance & Watchdog ----------
@app.get('/api/backups')
def api_list_backups(request: Request):
    _require_loopback(request, 'Backups are localhost-only.')
    return {'backups': db_backup.list_backups()}


@app.post('/api/backups')
def api_create_backup(request: Request):
    _require_loopback(request, 'Backups are localhost-only.')
    return db_backup.create_backup('manual')


@app.post('/api/backups/restore')
def api_restore_backup(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Restoring backups is localhost-only.')
    try:
        return db_backup.restore_backup(str(body.get('name') or ''))
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(400, str(e))


@app.get('/api/maintenance/audit')
def api_maintenance_audit(request: Request):
    _require_loopback(request, 'Asset audit is localhost-only.')
    return maintenance.audit_assets()


@app.post('/api/maintenance/clean-missing')
def api_maintenance_clean_missing(request: Request):
    _require_loopback(request, 'Asset cleanup is localhost-only.')
    return maintenance.clean_missing()


@app.post('/api/maintenance/purge-handoffs')
def api_maintenance_purge_handoffs(request: Request, body: dict[str, Any] | None = None):
    _require_loopback(request, 'Purging handoffs is localhost-only.')
    days = int((body or {}).get('max_age_days', 14))
    return maintenance.purge_stale_handoffs(days)


@app.post('/api/assets/{aid}/describe')
def api_describe_asset(aid: str, request: Request):
    _require_loopback(request, 'Auto-tagging requires local host.')
    try:
        return maintenance.describe_and_tag_asset(aid)
    except KeyError:
        raise HTTPException(404, 'Asset not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.post('/api/prompt/enhance')
def api_enhance_prompt(request: Request, body: dict[str, Any]):
    """Expand a short prompt into a crisp detailed image/video/web prompt using local Ollama."""
    _require_loopback(request, 'Prompt enhancement is localhost-only.')
    raw = str(body.get('prompt') or '').strip()
    kind = str(body.get('kind') or 'image').strip().lower()
    if not raw:
        raise HTTPException(400, 'Enter a prompt first.')
    info = web_builder.list_models()
    model = str(body.get('model') or '') or info.get('recommended_default') or ''
    if not model:
        raise HTTPException(502, 'Ollama is offline or has no models installed.')
    sys_msg = {
        'image': 'Rewrite the user prompt into one vivid, accurate photorealistic or stylized image prompt (camera, lighting, composition, textures). Preserve every exact subject, outfit, and color requested. Return ONLY the improved prompt text.',
        'video': 'Rewrite the user prompt into one crisp cinematic video shot description (camera movement, motion, lighting, atmosphere, pacing). Return ONLY the improved prompt text.',
        'web': 'Expand the user brief into a clear, structured website specification (layout sections, color palette, typography, interactions, responsive behavior). Return ONLY the improved brief.',
    }.get(kind, 'Improve and clarify this prompt concisely. Return ONLY the improved prompt.')
    try:
        out = ollama.chat(model, [{'role': 'system', 'content': sys_msg}, {'role': 'user', 'content': raw}], options={'temperature': 0.5}, timeout=60.0)
        import re
        out = re.sub(r'<think>.*?</think>', '', str(out or ''), flags=re.S | re.I).strip().strip('"')
        return {'ok': True, 'model': model, 'prompt': out or raw}
    except Exception as e:
        raise HTTPException(502, str(e)[:180])


@app.post('/api/maintenance/auto-tag-batch')
def api_auto_tag_batch(request: Request, body: dict[str, Any] | None = None):
    """Auto-tag up to N untagged images sequentially using the local vision model."""
    _require_loopback(request, 'Batch auto-tagging is localhost-only.')
    limit = max(1, min(10, int((body or {}).get('limit', 5))))
    tagged = 0
    errors: list[str] = []
    for a in core.asset_list('', None, None):
        if tagged >= limit:
            break
        p = Path(str(a.get('stored_path') or ''))
        if p.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'} or not p.is_file():
            continue
        try:
            meta = json.loads(a.get('metadata') or '{}')
        except Exception:
            meta = {}
        if meta.get('ai_caption'):
            continue
        try:
            maintenance.describe_and_tag_asset(a['id'])
            tagged += 1
        except Exception as e:
            errors.append(f'{a["name"]}: {str(e)[:80]}')
    return {'ok': True, 'tagged': tagged, 'errors': errors[:5]}


@app.post('/api/web/projects/{wid}/auto-inject')
def api_web_auto_inject(wid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Injecting web assets is localhost-only.')
    try:
        return web_builder.auto_inject_asset(wid, str(body.get('asset_id') or ''), slot=str(body.get('slot') or 'hero'))
    except KeyError:
        raise HTTPException(404, 'Web project not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/chats/{cid}/stream')
def api_chat_stream(cid: str, request: Request, body: dict[str, Any]):
    """Real-time cancellable SSE token streaming via Ollama (preserves smart router for normal sends)."""
    _require_loopback(request, 'Streaming chat is localhost-only.')
    import urllib.request
    from fastapi.responses import StreamingResponse
    prompt = str(body.get('prompt') or '').strip()
    if not prompt:
        raise HTTPException(400, 'Enter a prompt.')
    model = str(body.get('model') or '').strip()
    if not model:
        low = prompt.lower()
        if any(k in low for k in ('code', 'html', 'css', 'javascript', 'python', 'website', 'react', 'bug', 'function', 'api')):
            model = web_builder.list_models().get('recommended_default') or ''
        else:
            model = str(core.settings().get('default_chat_model') or '') or (web_builder.list_models().get('recommended_default') or '')
    if not model:
        raise HTTPException(502, 'No Ollama models available.')
    core.add_message(cid, 'user', prompt, {'stream': True})
    base = str(core.settings().get('ollama_url') or 'http://127.0.0.1:11434').rstrip('/')
    msgs = [{'role': m['role'], 'content': m['content']} for m in (core.chat_messages(cid) or [])[-16:] if m['role'] in ('user', 'assistant')]

    def _gen():
        chunks: list[str] = []
        yield f'data: {json.dumps({"type":"status","model":model})}\n\n'
        req = urllib.request.Request(
            f'{base}/api/chat',
            data=json.dumps({'model': model, 'stream': True, 'messages': msgs}).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=180.0) as resp:
                for raw_line in resp:
                    if not raw_line.strip():
                        continue
                    obj = json.loads(raw_line.decode('utf-8', 'replace'))
                    piece = str((obj.get('message') or {}).get('content') or '')
                    if piece:
                        chunks.append(piece)
                        yield f'data: {json.dumps({"type":"delta","text":piece})}\n\n'
                    if obj.get('done'):
                        break
            full = ''.join(chunks)
            saved = core.add_message(cid, 'assistant', full, {'model': model, 'streamed': True})
            yield f'data: {json.dumps({"type":"done","message":saved,"model":model})}\n\n'
        except GeneratorExit:
            if chunks:
                core.add_message(cid, 'assistant', ''.join(chunks) + '\n\n*(stopped)*', {'model': model, 'stopped': True})
            raise
        except Exception as e:
            yield f'data: {json.dumps({"type":"error","message":str(e)[:220]})}\n\n'

    return StreamingResponse(_gen(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.post('/api/watchdog/check')
def api_watchdog_check(request: Request, body: dict[str, Any] | None = None):
    _require_loopback(request, 'Watchdog is localhost-only.')
    b = body or {}
    return watchdog.check_and_recover(bool(b.get('restart_comfy', False)), bool(b.get('restart_ollama', False)))


@app.post('/api/web/projects/{wid}/stream')
def api_web_stream(wid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Streaming web generation is localhost-only.')
    from fastapi.responses import StreamingResponse
    def _gen():
        for evt in web_builder.generate_site_stream(
            wid,
            prompt=str(body.get('prompt') or ''),
            model=str(body.get('model') or ''),
            style_tags=list(body.get('style_tags') or []),
            multi_file=bool(body.get('multi_file', False)),
            theme_id=str(body.get('theme_id') or ''),
        ):
            yield f'data: {json.dumps(evt)}\n\n'
    return StreamingResponse(_gen(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.get('/api/web/projects')
def api_web_list_projects():
    return web_builder.list_projects()


@app.post('/api/web/projects')
def api_web_create_project(request: Request, body: dict[str, Any] | None = None):
    _require_loopback(request, 'Creating web projects is localhost-only.')
    b = body or {}
    return web_builder.create_project(
        title=str(b.get('title') or 'Untitled Website'),
        description=str(b.get('description') or ''),
        html=str(b.get('html') or ''),
        model=str(b.get('model') or ''),
    )


@app.get('/api/web/projects/{wid}')
def api_web_get_project(wid: str):
    p = web_builder.get_project(wid)
    if not p:
        raise HTTPException(404, 'Web project not found.')
    return p


@app.get('/api/web/projects/{wid}/preview')
def api_web_preview_project(wid: str):
    p = web_builder.get_project(wid)
    if not p:
        raise HTTPException(404, 'Web project not found.')
    return {'html': web_builder.resolve_preview_html(p)}


@app.patch('/api/web/projects/{wid}')
def api_web_update_project(wid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Editing web projects is localhost-only.')
    p = web_builder.update_project(wid, body)
    if not p:
        raise HTTPException(404, 'Web project not found.')
    return p


@app.delete('/api/web/projects/{wid}')
def api_web_delete_project(wid: str, request: Request):
    _require_loopback(request, 'Deleting web projects is localhost-only.')
    if not web_builder.delete_project(wid):
        raise HTTPException(404, 'Web project not found.')
    return {'deleted': wid}


@app.post('/api/web/projects/{wid}/generate')
def api_web_generate(wid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Generating websites is localhost-only.')
    try:
        return web_builder.generate_site(
            wid,
            prompt=str(body.get('prompt') or ''),
            model=str(body.get('model') or ''),
            style_tags=list(body.get('style_tags') or []),
            multi_file=bool(body.get('multi_file', False)),
            theme_id=str(body.get('theme_id') or ''),
        )
    except KeyError:
        raise HTTPException(404, 'Web project not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.post('/api/web/projects/{wid}/restore')
def api_web_restore(wid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Restoring web versions is localhost-only.')
    try:
        return web_builder.restore_version(wid, int(body.get('version') or 0))
    except KeyError:
        raise HTTPException(404, 'Web project not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/api/web/projects/{wid}/asset')
def api_web_attach_asset(wid: str, request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Attaching web assets is localhost-only.')
    try:
        return web_builder.attach_asset(wid, str(body.get('asset_id') or ''), label=str(body.get('label') or ''))
    except KeyError:
        raise HTTPException(404, 'Web project not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/web/projects/{wid}/export-zip')
def api_web_export_zip(wid: str):
    from fastapi.responses import StreamingResponse
    try:
        filename, buf = web_builder.export_zip(wid)
    except KeyError:
        raise HTTPException(404, 'Web project not found.')
    except ValueError as e:
        raise HTTPException(400, str(e))
    return StreamingResponse(
        buf,
        media_type='application/zip',
        headers={'Content-Disposition': f'attachment; filename="{filename}"', 'X-Content-Type-Options': 'nosniff'},
    )


# ---------- Safe PC App Bridge (Antigravity, VS Code, Blender, Android Studio, Custom) ----------
@app.get('/api/apps')
def api_list_apps(request: Request):
    _require_loopback(request, 'PC App Bridge is localhost-only.')
    return {'apps': app_bridge.discover_apps(), 'handoffs': app_bridge.list_handoffs()}


@app.post('/api/apps/custom')
def api_add_custom_app(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Registering PC apps is localhost-only.')
    try:
        return app_bridge.add_custom_app(
            str(body.get('name') or ''),
            str(body.get('exe') or ''),
            kind=str(body.get('kind') or 'Custom'),
            description=str(body.get('description') or ''),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete('/api/apps/custom/{app_id}')
def api_delete_custom_app(app_id: str, request: Request):
    _require_loopback(request, 'Removing PC apps is localhost-only.')
    if not app_bridge.remove_custom_app(app_id):
        raise HTTPException(404, 'Custom app not found.')
    return {'ok': True}


@app.post('/api/apps/open')
def api_open_app(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'Launching PC apps is localhost-only.')
    try:
        return app_bridge.launch_app(
            str(body.get('app_id') or '').strip(),
            target_path=(str(body.get('target_path')).strip() if body.get('target_path') else None),
        )
    except KeyError as e:
        raise HTTPException(404, str(e))
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(400, str(e))


@app.post('/api/apps/handoff')
def api_create_handoff(request: Request, body: dict[str, Any]):
    _require_loopback(request, 'App handoffs are localhost-only.')
    try:
        return app_bridge.create_handoff(
            str(body.get('app_id') or 'antigravity').strip(),
            title=str(body.get('title') or 'Atelier AI Task'),
            summary=str(body.get('summary') or ''),
            files=body.get('files') if isinstance(body.get('files'), dict) else None,
            open_now=bool(body.get('open_now', True)),
        )
    except KeyError as e:
        raise HTTPException(404, str(e))
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(400, str(e))
