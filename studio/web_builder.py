"""Local AI Web Builder for Atelier AI.

Stores multi-turn website projects in SQLite, selects the best installed local
coding LLM (Ollama), injects optional ComfyUI / Gallery assets safely, tracks
version snapshots, and exports clean deploy-ready .zip bundles.
"""
from __future__ import annotations

import base64
import io
import json
import re
import uuid
import zipfile
from pathlib import Path
from typing import Any

from . import core, ollama

RECOMMENDED_MODELS = [
    {
        'name': 'qwen2.5-coder:14b',
        'vram': '~9.0 GB',
        'fit': '16 GB VRAM (Full GPU)',
        'cmd': 'ollama pull qwen2.5-coder:14b',
        'note': 'Best fast all-round HTML/CSS/JS fit inside 16 GB VRAM.',
    },
    {
        'name': 'devstral:latest',
        'vram': '~14.0 GB',
        'fit': '16 GB VRAM (Tight GPU)',
        'cmd': 'ollama pull devstral',
        'note': 'Strong instruction-following for multi-section layouts & UI.',
    },
    {
        'name': 'qwen3-coder:30b',
        'vram': '~18.5 GB MoE',
        'fit': '16 GB + Light RAM Offload',
        'cmd': 'ollama pull qwen3-coder:30b',
        'note': 'MoE coder (~3B active params) — great frontend quality with fast tokens.',
    },
]

SYSTEM_PROMPT = """You are an elite frontend web designer & engineer inside Atelier AI.
Output ONE complete, self-contained, production-quality HTML5 document (`<!doctype html>...</html>`) with all CSS in `<style>` and all JS in `<script>`.

Design & quality rules:
- Modern, high-craft visual design: strong typography hierarchy, generous spacing, refined color palette (CSS custom properties), subtle gradients, crisp borders, smooth hover states, and lightweight scroll-reveal animations using IntersectionObserver.
- Fully responsive (mobile, tablet, desktop) using CSS Grid / Flexbox.
- Clean inline SVG icons and tasteful visual placeholders (unless image URLs/placeholders like `{{ASSET:<id>}}` are explicitly provided in the prompt — use those EXACT `src` attributes when supplied!).
- No external broken links, no missing local files, no heavy frameworks required.
- Accessible contrast, semantic HTML5 (`<header>`, `<main>`, `<section>`, `<footer>`), working interactive UI (mobile nav menu, smooth scrolling, tabs/modals/forms with clean JS feedback).
- When editing an existing HTML document, preserve everything the user didn't ask to change and return the FULL updated HTML document.
- Return ONLY the HTML document inside a single ```html ... ``` code block with NO commentary before or after."""


THEMES_KEY = 'web_design_themes'
DEFAULT_THEMES = [
    {'id': 'obsidian', 'name': 'Atelier Obsidian', 'prompt': 'Deep obsidian (#0a0b0e) background, warm amber (#e59164) accents, hairline translucent borders, crisp sans typography.'},
    {'id': 'minimal-light', 'name': 'Minimal Light', 'prompt': 'Clean pure white & warm stone surfaces (#fafaf9), bold charcoal typography (#111827), subtle shadows, generous whitespace.'},
    {'id': 'cyber-neon', 'name': 'Cyber Neon', 'prompt': 'Dark indigo-slate canvas, electric cyan (#22d3ee) and magenta accents, glowing subtle card borders, crisp monospace details.'},
    {'id': 'editorial', 'name': 'Editorial Serif', 'prompt': 'Cream paper background (#f7f4ee), classic serif headings paired with clean sans body, thin ink rules, magazine layout.'},
]

_ERROR_SHIM = """<script>(function(){
  function send(msg){try{parent.postMessage({type:'atelier-preview-error',message:String(msg).slice(0,400)},'*');}catch(_){}}
  window.addEventListener('error',function(e){send((e.message||'Error')+(e.lineno?' (line '+e.lineno+')':''));});
  window.addEventListener('unhandledrejection',function(e){send('Promise: '+(e.reason?.message||e.reason));});
})();</script>"""

MULTI_SYSTEM_PROMPT = """You are an elite frontend web engineer inside Atelier AI.
Return a clean multi-file static website with EXACTLY three fenced blocks:
```html
<!doctype html>... (link `<link rel="stylesheet" href="styles.css">` and `<script src="app.js" defer></script>`) ...</html>
```
```css
/* styles.css */
...
```
```js
// app.js
...
```
Use modern responsive CSS Grid/Flexbox, smooth micro-interactions, accessible contrast, and semantic HTML5. Output ONLY those three code blocks with no commentary."""


def list_themes() -> list[dict[str, Any]]:
    with core.connect() as c:
        row = c.execute('SELECT value FROM schema_meta WHERE key=?', (THEMES_KEY,)).fetchone()
    custom = json.loads(row['value']) if row and row['value'] else []
    return DEFAULT_THEMES + [x for x in custom if isinstance(x, dict)]


def save_theme(name: str, prompt_text: str) -> dict[str, Any]:
    clean_name = (name or '').strip()[:40]
    clean_prompt = (prompt_text or '').strip()[:360]
    if not clean_name or not clean_prompt:
        raise ValueError('Enter both theme name and style rules.')
    with core.connect() as c:
        row = c.execute('SELECT value FROM schema_meta WHERE key=?', (THEMES_KEY,)).fetchone()
        custom = json.loads(row['value']) if row and row['value'] else []
        entry = {'id': 'th-' + uuid.uuid4().hex[:8], 'name': clean_name, 'prompt': clean_prompt, 'custom': True}
        custom.append(entry)
        c.execute('INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)', (THEMES_KEY, json.dumps(custom[-20:]), core.now()))
    return entry


def ensure_tables() -> None:
    with core.connect() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS web_projects (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                html TEXT NOT NULL DEFAULT '',
                files_json TEXT NOT NULL DEFAULT '{}',
                assets_json TEXT NOT NULL DEFAULT '[]',
                history_json TEXT NOT NULL DEFAULT '[]',
                versions_json TEXT NOT NULL DEFAULT '[]',
                model TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL DEFAULT 'single',
                created TEXT NOT NULL,
                updated TEXT NOT NULL
            )"""
        )
        cols = {r['name'] for r in c.execute('PRAGMA table_info(web_projects)').fetchall()}
        if 'files_json' not in cols:
            c.execute("ALTER TABLE web_projects ADD COLUMN files_json TEXT NOT NULL DEFAULT '{}'")
        if 'mode' not in cols:
            c.execute("ALTER TABLE web_projects ADD COLUMN mode TEXT NOT NULL DEFAULT 'single'")


def _decode_row(row: Any) -> dict[str, Any]:
    keys = row.keys()
    return {
        'id': row['id'],
        'title': row['title'],
        'description': row['description'],
        'html': row['html'],
        'files': json.loads((row['files_json'] if 'files_json' in keys else '') or '{}'),
        'mode': (row['mode'] if 'mode' in keys else '') or 'single',
        'assets': json.loads(row['assets_json'] or '[]'),
        'history': json.loads(row['history_json'] or '[]'),
        'versions': json.loads(row['versions_json'] or '[]'),
        'model': row['model'],
        'created': row['created'],
        'updated': row['updated'],
    }


def list_projects() -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        rows = c.execute(
            'SELECT id, title, description, html, assets_json, history_json, versions_json, model, created, updated '
            'FROM web_projects ORDER BY updated DESC'
        ).fetchall()
    out = []
    for r in rows:
        d = _decode_row(r)
        # Keep list response lightweight
        out.append({
            'id': d['id'],
            'title': d['title'],
            'description': d['description'],
            'model': d['model'],
            'has_html': bool(d['html'].strip()),
            'version_count': len(d['versions']),
            'asset_count': len(d['assets']),
            'updated': d['updated'],
            'created': d['created'],
        })
    return out


def get_project(wid: str) -> dict[str, Any] | None:
    ensure_tables()
    with core.connect() as c:
        r = c.execute('SELECT * FROM web_projects WHERE id=?', (wid,)).fetchone()
    return _decode_row(r) if r else None


def create_project(title: str = 'Untitled Website', description: str = '', html: str = '', model: str = '') -> dict[str, Any]:
    ensure_tables()
    wid = 'web-' + uuid.uuid4().hex[:10]
    ts = core.now()
    clean_title = (title or 'Untitled Website').strip()[:80]
    versions = [{'v': 1, 'label': 'Initial', 'html': html, 'ts': ts}] if html.strip() else []
    with core.connect() as c:
        c.execute(
            'INSERT INTO web_projects(id, title, description, html, assets_json, history_json, versions_json, model, created, updated) '
            'VALUES (?,?,?,?,?,?,?,?,?,?)',
            (wid, clean_title, (description or '').strip()[:240], html, '[]', '[]', json.dumps(versions), model.strip(), ts, ts),
        )
    return get_project(wid) or {}


def update_project(wid: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    existing = get_project(wid)
    if not existing:
        return None
    title = str(patch.get('title', existing['title'])).strip()[:80] or existing['title']
    desc = str(patch.get('description', existing['description'])).strip()[:240]
    model = str(patch.get('model', existing['model'])).strip()
    html = str(patch.get('html', existing['html']))
    versions = list(existing['versions'])
    if 'html' in patch and patch.get('save_version') and html.strip() and html != existing['html']:
        versions.append({'v': len(versions) + 1, 'label': str(patch.get('version_label') or 'Manual edit')[:48], 'html': html, 'ts': core.now()})
        versions = versions[-25:]
    with core.connect() as c:
        c.execute(
            'UPDATE web_projects SET title=?, description=?, html=?, model=?, versions_json=?, updated=? WHERE id=?',
            (title, desc, html, model, json.dumps(versions), core.now(), wid),
        )
    return get_project(wid)


def delete_project(wid: str) -> bool:
    ensure_tables()
    with core.connect() as c:
        cur = c.execute('DELETE FROM web_projects WHERE id=?', (wid,))
    return cur.rowcount > 0


def _score_coding_model(name: str) -> int:
    low = name.lower()
    if 'qwen3-coder' in low:
        return 100
    if 'qwen2.5-coder' in low:
        return 95
    if 'devstral' in low:
        return 92
    if 'deepseek-coder' in low or 'codestral' in low:
        return 88
    if 'qwen3:14b' in low:
        return 84
    if 'qwen3:32b' in low:
        return 80  # slight offload on 16GB VRAM
    if 'qwen3:8b' in low or 'gemma3:12b' in low:
        return 72
    if 'vl' in low:
        return 25
    return 50


def list_models() -> dict[str, Any]:
    ol = ollama.list_models(timeout=2.0)
    installed = []
    for m in (ol.get('models') or []):
        name = str(m.get('name') or m.get('model') or '').strip()
        if not name:
            continue
        size_gb = round(float(m.get('size') or 0) / (1024 ** 3), 2) if m.get('size') else None
        installed.append({'name': name, 'size_gb': size_gb, 'score': _score_coding_model(name)})
    installed.sort(key=lambda x: (-x['score'], x['name']))
    return {
        'online': bool(ol.get('online')),
        'recommended_default': installed[0]['name'] if installed else '',
        'installed': installed,
        'suggested_pulls': RECOMMENDED_MODELS,
    }


def extract_html(raw: str) -> str:
    txt = str(raw or '').strip()
    # Strip <think>...</think> reasoning blocks cleanly
    txt = re.sub(r'<think>.*?</think>', '', txt, flags=re.S | re.I).strip()
    m = re.search(r'```(?:html|htm)?\s*(.*?)\s*```', txt, flags=re.S | re.I)
    if m:
        candidate = m.group(1).strip()
    else:
        candidate = txt
    start = re.search(r'(<!doctype\s+html|<html[\s>])', candidate, flags=re.I)
    if start:
        candidate = candidate[start.start():]
    end = re.search(r'</html>', candidate, flags=re.I)
    if end:
        candidate = candidate[:end.end()]
    if '<' not in candidate or '>' not in candidate:
        raise RuntimeError('The model did not return valid HTML. Try a larger coding model (e.g. qwen3:14b or qwen2.5-coder:14b).')
    if '<!doctype' not in candidate.lower() and '<html' not in candidate.lower():
        candidate = f'<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>\n<body>\n{candidate}\n</body>\n</html>'
    return candidate.strip()


def resolve_preview_html(project: dict[str, Any], with_error_shim: bool = True) -> str:
    """Inline multi-file CSS/JS + {{ASSET:<id>}} data URIs for sandboxed preview,
    and optionally inject a tiny error-capture postMessage shim."""
    html = str(project.get('html') or '')
    files = project.get('files') or {}
    if isinstance(files, dict) and (files.get('styles.css') or files.get('app.js')):
        css = str(files.get('styles.css') or '')
        js = str(files.get('app.js') or '')
        if css:
            if re.search(r'<link[^>]+href=["\'](?:\./)?styles\.css["\'][^>]*>', html, re.I):
                html = re.sub(r'<link[^>]+href=["\'](?:\./)?styles\.css["\'][^>]*>', f'<style>\n{css}\n</style>', html, flags=re.I)
            elif '</head>' in html:
                html = html.replace('</head>', f'<style>\n{css}\n</style>\n</head>', 1)
        if js:
            if re.search(r'<script[^>]+src=["\'](?:\./)?app\.js["\'][^>]*>\s*</script>', html, re.I):
                html = re.sub(r'<script[^>]+src=["\'](?:\./)?app\.js["\'][^>]*>\s*</script>', f'<script>\n{js}\n</script>', html, flags=re.I)
            elif '</body>' in html:
                html = html.replace('</body>', f'<script>\n{js}\n</script>\n</body>', 1)
    if '{{ASSET:' in html:
        for item in project.get('assets') or []:
            aid = str(item.get('id') or '')
            token = '{{ASSET:' + aid + '}}'
            if token not in html:
                continue
            asset = core.find_asset(aid)
            if not asset:
                continue
            p = Path(asset['stored_path'])
            if not p.is_file() or p.stat().st_size > 12 * 1024 * 1024:
                continue
            ext = p.suffix.lower().lstrip('.')
            mime = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp', 'gif': 'image/gif', 'svg': 'image/svg+xml'}.get(ext)
            if not mime:
                continue
            b64 = base64.b64encode(p.read_bytes()).decode('ascii')
            html = html.replace(token, f'data:{mime};base64,{b64}')
    if with_error_shim and html.strip():
        if re.search(r'<head[^>]*>', html, re.I):
            html = re.sub(r'(<head[^>]*>)', r'\1\n' + _ERROR_SHIM, html, count=1, flags=re.I)
        else:
            html = _ERROR_SHIM + '\n' + html
    return html


def extract_multi_files(raw: str) -> dict[str, str]:
    txt = re.sub(r'<think>.*?</think>', '', str(raw or ''), flags=re.S | re.I).strip()
    html_m = re.search(r'```(?:html|htm)\s*(.*?)\s*```', txt, flags=re.S | re.I)
    css_m = re.search(r'```css\s*(.*?)\s*```', txt, flags=re.S | re.I)
    js_m = re.search(r'```(?:js|javascript)\s*(.*?)\s*```', txt, flags=re.S | re.I)
    html = extract_html(html_m.group(1) if html_m else txt)
    return {
        'index.html': html,
        'styles.css': css_m.group(1).strip() if css_m else '',
        'app.js': js_m.group(1).strip() if js_m else '',
    }


def generate_site(wid: str, prompt: str, model: str = '', style_tags: list[str] | None = None, multi_file: bool = False, theme_id: str = '') -> dict[str, Any]:
    proj = get_project(wid)
    if not proj:
        raise KeyError('Project not found')
    user_prompt = str(prompt or '').strip()
    if not user_prompt:
        raise ValueError('Enter a prompt describing the website or change.')

    chosen_model = (model or proj.get('model') or '').strip()
    if not chosen_model:
        info = list_models()
        chosen_model = info.get('recommended_default') or ''
    if not chosen_model:
        raise RuntimeError('Ollama has no models installed or is offline. Start Ollama first.')

    tags_line = f'\nPreferred style/sections: {", ".join(t for t in (style_tags or []) if t)}.' if style_tags else ''
    theme_line = ''
    if theme_id:
        th = next((t for t in list_themes() if t.get('id') == theme_id), None)
        if th:
            theme_line = f'\nDesign theme ("{th["name"]}"): {th["prompt"]}'
    assets = proj.get('assets') or []
    assets_line = ''
    if assets:
        bullets = '\n'.join(f'- `{a["label"]}` → use exact src `{{{{ASSET:{a["id"]}}}}}`' for a in assets)
        assets_line = f'\nAvailable project images (embed these naturally where relevant):\n{bullets}\n'

    use_multi = bool(multi_file or proj.get('mode') == 'multi')
    current_html = proj.get('html') or ''
    current_files = proj.get('files') or {}
    if use_multi:
        if current_html.strip():
            msg_user = (
                f'Update this multi-file website.\n```html\n{current_html}\n```\n'
                f'```css\n{current_files.get("styles.css","")}\n```\n'
                f'```js\n{current_files.get("app.js","")}\n```\n'
                f'Change requested:\n{user_prompt}{tags_line}{theme_line}{assets_line}'
            )
        else:
            msg_user = f'Build a high-end multi-file website from this brief:\n{user_prompt}{tags_line}{theme_line}{assets_line}'
        sys_prompt = MULTI_SYSTEM_PROMPT
    else:
        if current_html.strip():
            msg_user = (
                f'Update this existing website HTML according to my instructions.\n'
                f'Current HTML:\n```html\n{current_html}\n```\n\n'
                f'Requested change:\n{user_prompt}{tags_line}{theme_line}{assets_line}\n'
                f'Return the FULL updated standalone HTML document.'
            )
        else:
            msg_user = (
                f'Build a high-end, complete, responsive website from this brief:\n{user_prompt}'
                f'{tags_line}{theme_line}{assets_line}\n'
                f'Return the FULL standalone HTML5 document.'
            )
        sys_prompt = SYSTEM_PROMPT

    raw = ollama.chat(
        chosen_model,
        [{'role': 'system', 'content': sys_prompt}, {'role': 'user', 'content': msg_user}],
        options={'temperature': 0.45, 'num_ctx': 16384},
        timeout=240.0,
    )
    if use_multi:
        files_dict = extract_multi_files(raw)
        new_html = files_dict['index.html']
        mode_val = 'multi'
    else:
        new_html = extract_html(raw)
        files_dict = {}
        mode_val = 'single'

    history = list(proj['history'])
    history.append({'role': 'user', 'text': user_prompt, 'ts': core.now()})
    history.append({'role': 'assistant', 'text': f'Updated {"multi-file " if use_multi else ""}site with {chosen_model} ({len(new_html):,} chars).', 'model': chosen_model, 'ts': core.now()})
    history = history[-40:]

    versions = list(proj['versions'])
    versions.append({'v': len(versions) + 1, 'label': user_prompt[:44], 'html': new_html, 'files': files_dict, 'model': chosen_model, 'ts': core.now()})
    versions = versions[-25:]

    new_title = proj['title']
    if new_title == 'Untitled Website' and len(user_prompt) >= 4:
        new_title = user_prompt[:44].rstrip('. ')

    with core.connect() as c:
        c.execute(
            'UPDATE web_projects SET title=?, html=?, files_json=?, mode=?, history_json=?, versions_json=?, model=?, updated=? WHERE id=?',
            (new_title, new_html, json.dumps(files_dict), mode_val, json.dumps(history), json.dumps(versions), chosen_model, core.now(), wid),
        )
    return get_project(wid) or {}


def generate_site_stream(wid: str, prompt: str, model: str = '', style_tags: list[str] | None = None, multi_file: bool = False, theme_id: str = ''):
    """Yield SSE JSON dicts with live Ollama token deltas, then save & emit the final project."""
    import urllib.request
    proj = get_project(wid)
    if not proj:
        yield {'type': 'error', 'message': 'Project not found'}
        return
    user_prompt = str(prompt or '').strip()
    if not user_prompt:
        yield {'type': 'error', 'message': 'Enter a prompt.'}
        return

    chosen_model = (model or proj.get('model') or '').strip()
    if not chosen_model:
        chosen_model = list_models().get('recommended_default') or ''
    if not chosen_model:
        yield {'type': 'error', 'message': 'Ollama is offline or has no models installed.'}
        return

    tags_line = f'\nPreferred style/sections: {", ".join(t for t in (style_tags or []) if t)}.' if style_tags else ''
    theme_line = ''
    if theme_id:
        th = next((t for t in list_themes() if t.get('id') == theme_id), None)
        if th:
            theme_line = f'\nDesign theme ("{th["name"]}"): {th["prompt"]}'
    assets = proj.get('assets') or []
    assets_line = ''
    if assets:
        bullets = '\n'.join(f'- `{a["label"]}` → use exact src `{{{{ASSET:{a["id"]}}}}}`' for a in assets)
        assets_line = f'\nAvailable project images:\n{bullets}\n'

    use_multi = bool(multi_file or proj.get('mode') == 'multi')
    current_html = proj.get('html') or ''
    current_files = proj.get('files') or {}
    if use_multi:
        sys_prompt = MULTI_SYSTEM_PROMPT
        msg_user = (
            f'Update this multi-file website.\n```html\n{current_html}\n```\n```css\n{current_files.get("styles.css","")}\n```\n```js\n{current_files.get("app.js","")}\n```\nChange:\n{user_prompt}{tags_line}{theme_line}{assets_line}'
            if current_html.strip()
            else f'Build a high-end multi-file website:\n{user_prompt}{tags_line}{theme_line}{assets_line}'
        )
    else:
        sys_prompt = SYSTEM_PROMPT
        msg_user = (
            f'Update this existing website HTML:\n```html\n{current_html}\n```\n\nRequested change:\n{user_prompt}{tags_line}{theme_line}{assets_line}'
            if current_html.strip()
            else f'Build a high-end, complete, responsive website:\n{user_prompt}{tags_line}{theme_line}{assets_line}'
        )

    yield {'type': 'status', 'model': chosen_model}
    base = str(core.settings().get('ollama_url') or 'http://127.0.0.1:11434').rstrip('/')
    body = json.dumps({
        'model': chosen_model,
        'stream': True,
        'messages': [{'role': 'system', 'content': sys_prompt}, {'role': 'user', 'content': msg_user}],
        'options': {'temperature': 0.45, 'num_ctx': 16384},
    }).encode('utf-8')
    req = urllib.request.Request(f'{base}/api/chat', data=body, headers={'Content-Type': 'application/json'}, method='POST')
    chunks: list[str] = []
    try:
        with urllib.request.urlopen(req, timeout=240.0) as resp:
            for raw_line in resp:
                if not raw_line.strip():
                    continue
                obj = json.loads(raw_line.decode('utf-8', 'replace'))
                piece = str((obj.get('message') or {}).get('content') or '')
                if piece:
                    chunks.append(piece)
                    yield {'type': 'delta', 'text': piece}
                if obj.get('done'):
                    break
        raw = ''.join(chunks)
        if use_multi:
            files_dict = extract_multi_files(raw)
            new_html = files_dict['index.html']
            mode_val = 'multi'
        else:
            new_html = extract_html(raw)
            files_dict = {}
            mode_val = 'single'
        history = list(proj['history'])
        history.append({'role': 'user', 'text': user_prompt, 'ts': core.now()})
        history.append({'role': 'assistant', 'text': f'Streamed {"multi-file " if use_multi else ""}site with {chosen_model} ({len(new_html):,} chars).', 'model': chosen_model, 'ts': core.now()})
        versions = list(proj['versions'])
        versions.append({'v': len(versions) + 1, 'label': user_prompt[:44], 'html': new_html, 'files': files_dict, 'model': chosen_model, 'ts': core.now()})
        new_title = proj['title']
        if new_title == 'Untitled Website' and len(user_prompt) >= 4:
            new_title = user_prompt[:44].rstrip('. ')
        with core.connect() as c:
            c.execute(
                'UPDATE web_projects SET title=?, html=?, files_json=?, mode=?, history_json=?, versions_json=?, model=?, updated=? WHERE id=?',
                (new_title, new_html, json.dumps(files_dict), mode_val, json.dumps(history[-40:]), json.dumps(versions[-25:]), chosen_model, core.now(), wid),
            )
        yield {'type': 'done', 'project': get_project(wid) or {}}
    except Exception as e:
        yield {'type': 'error', 'message': str(e)[:260]}


def restore_version(wid: str, version_num: int) -> dict[str, Any]:
    proj = get_project(wid)
    if not proj:
        raise KeyError('Project not found')
    hit = next((v for v in proj['versions'] if int(v.get('v', -1)) == int(version_num)), None)
    if not hit:
        raise ValueError(f'Version {version_num} not found.')
    with core.connect() as c:
        c.execute('UPDATE web_projects SET html=?, updated=? WHERE id=?', (hit['html'], core.now(), wid))
    return get_project(wid) or {}


def attach_asset(wid: str, asset_id: str, label: str = '') -> dict[str, Any]:
    proj = get_project(wid)
    if not proj:
        raise KeyError('Project not found')
    a = core.find_asset(asset_id)
    if not a:
        raise ValueError('Asset not found.')
    assets = list(proj['assets'])
    if not any(x.get('id') == asset_id for x in assets):
        assets.append({'id': asset_id, 'label': (label or a['name'])[:48], 'name': a['name']})
    with core.connect() as c:
        c.execute('UPDATE web_projects SET assets_json=?, updated=? WHERE id=?', (json.dumps(assets), core.now(), wid))
    return get_project(wid) or {}


def remove_asset(wid: str, asset_id: str) -> dict[str, Any]:
    proj = get_project(wid)
    if not proj:
        raise KeyError('Project not found')
    assets = [x for x in proj['assets'] if x.get('id') != asset_id]
    with core.connect() as c:
        c.execute('UPDATE web_projects SET assets_json=?, updated=? WHERE id=?', (json.dumps(assets), core.now(), wid))
    return get_project(wid) or {}


def auto_inject_asset(wid: str, asset_id: str, slot: str = 'hero') -> dict[str, Any]:
    """Instantly inject {{ASSET:<id>}} into the project HTML with zero LLM latency."""
    proj = attach_asset(wid, asset_id, label=slot.title() + ' Image')
    html = str(proj.get('html') or '')
    token = '{{ASSET:' + asset_id + '}}'
    if not html.strip():
        html = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<style>body{margin:0;background:#0a0b0e;color:#f5f4f0;font-family:system-ui,sans-serif}'
            '.hero{min-height:70vh;display:grid;place-items:center;padding:32px;text-align:center}'
            '.hero img{max-width:960px;width:100%;border-radius:18px;box-shadow:0 24px 60px rgba(0,0,0,.55)}</style>'
            f'</head><body><main><section class="hero"><img src="{token}" alt="Hero artwork"></section></main></body></html>'
        )
    elif re.search(r'<img[^>]+src=["\'][^"\']*["\']', html, re.I):
        html = re.sub(r'(<img[^>]+src=["\'])[^"\']*(["\'])', rf'\1{token}\2', html, count=1, flags=re.I)
    elif re.search(r'<body[^>]*>', html, re.I):
        snippet = f'\n<div style="max-width:1100px;margin:24px auto;padding:0 16px"><img src="{token}" alt="{slot}" style="width:100%;border-radius:16px;display:block"></div>\n'
        html = re.sub(r'(<body[^>]*>)', rf'\1{snippet}', html, count=1, flags=re.I)
    else:
        html += f'\n<img src="{token}" alt="{slot}" style="max-width:100%;border-radius:12px">'
    return update_project(wid, {'html': html, 'save_version': True, 'version_label': f'Auto-inject {slot}'}) or proj


def export_zip(wid: str) -> tuple[str, io.BytesIO]:
    proj = get_project(wid)
    if not proj:
        raise KeyError('Project not found')
    html = str(proj.get('html') or '')
    if not html.strip():
        raise ValueError('Generate a website first before exporting.')
    buf = io.BytesIO()
    slug = re.sub(r'[^a-zA-Z0-9_-]+', '-', proj['title']).strip('-').lower() or 'atelier-site'
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for item in proj.get('assets') or []:
            aid = str(item.get('id') or '')
            token = '{{ASSET:' + aid + '}}'
            if token not in html:
                continue
            a = core.find_asset(aid)
            if not a:
                continue
            p = Path(a['stored_path'])
            if not p.is_file():
                continue
            safe_fname = re.sub(r'[^a-zA-Z0-9._-]+', '_', p.name)
            rel = f'assets/{aid[:8]}_{safe_fname}'
            zf.write(p, arcname=rel)
            html = html.replace(token, rel)
        zf.writestr('index.html', html.encode('utf-8'))
        files = proj.get('files') or {}
        if isinstance(files, dict):
            if files.get('styles.css'):
                zf.writestr('styles.css', str(files['styles.css']).encode('utf-8'))
            if files.get('app.js'):
                zf.writestr('app.js', str(files['app.js']).encode('utf-8'))
    buf.seek(0)
    return f'{slug}.zip', buf
