# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

from pathlib import Path
datas = [('tools/portable.flag', '.')]
for directory in ('web', 'tools', 'plugins'):
    for item in Path(directory).rglob('*'):
        if item.is_file() and (item.suffix in {'.js','.css','.html','.ico','.json','.py','.md'} and '__pycache__' not in item.parts or item.name == 'LICENSE'):
            datas.append((str(item),str(item.parent)))
binaries = []
hiddenimports = ['studio.api', 'studio.app_bridge', 'studio.core', 'studio.creative_tools', 'studio.discovery', 'studio.ollama', 'studio.comfyui', 'studio.local_models', 'studio.character_bridge', 'studio.civitai', 'studio.workflow_profiles', 'studio.updates', 'studio.web_builder', 'studio.router', 'studio.trainer', 'studio.ws_progress', 'studio.engine_manager', 'studio.engine_worker', 'studio.music', 'studio.orchestrator', 'studio.adapters', 'studio.resource_manager', 'studio.director', 'studio.plugins', 'studio.capabilities', 'studio.projects', 'studio.memory', 'studio.model_registry', 'studio.skills', 'studio.documents', 'studio.procedural_3d', 'studio.showcase', 'studio.mcp_registry', 'studio.security_scan', 'studio.self_check', 'studio.db_backup', 'studio.maintenance', 'studio.watchdog', 'studio.attachments', 'studio.compatibility', 'studio.continuity', 'studio.downloads', 'studio.range_edit', 'studio.reference_review', 'tools.win_tray', 'uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on']
tmp_ret = collect_all('webview')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['tools/desktop_app.pyw'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    a.binaries, a.datas, [],
    name="Atelier AI Portable",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['web/slumdawg.ico'],

)
