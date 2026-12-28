import io
import zipfile
from fastapi.testclient import TestClient

from studio import web_builder
from studio.api import app


def test_extract_html_strips_think_and_fences():
    raw = '<think>planning layout</think>\n```html\n<!doctype html><html><body><h1>Hi</h1></body></html>\n```\nDone!'
    out = web_builder.extract_html(raw)
    assert out.lower().startswith('<!doctype html>')
    assert '<h1>Hi</h1>' in out
    assert '<think>' not in out


def test_coding_model_ranking():
    assert web_builder._score_coding_model('qwen3-coder:30b') > web_builder._score_coding_model('qwen3:14b')
    assert web_builder._score_coding_model('qwen2.5-coder:14b') > web_builder._score_coding_model('qwen3:14b')
    assert web_builder._score_coding_model('qwen3:14b') > web_builder._score_coding_model('qwen3-vl:8b')


def test_web_builder_api_crud_restore_export():
    c = TestClient(app)
    assert c.get('/web_builder.js').status_code == 200
    m = c.get('/api/web/models')
    assert m.status_code == 200 and 'suggested_pulls' in m.json()

    created = c.post('/api/web/projects', json={
        'title': 'Test Site',
        'html': '<!doctype html><html><body><h1>V1</h1></body></html>',
    }).json()
    wid = created['id']
    try:
        patched = c.patch(f'/api/web/projects/{wid}', json={
            'html': '<!doctype html><html><body><h1>V2</h1></body></html>',
            'save_version': True,
            'version_label': 'Bump heading',
        }).json()
        assert len(patched['versions']) == 2
        assert 'V2' in patched['html']

        restored = c.post(f'/api/web/projects/{wid}/restore', json={'version': 1}).json()
        assert 'V1' in restored['html']

        z = c.get(f'/api/web/projects/{wid}/export-zip')
        assert z.status_code == 200
        with zipfile.ZipFile(io.BytesIO(z.content), 'r') as zf:
            assert 'index.html' in zf.namelist()
            assert 'V1' in zf.read('index.html').decode('utf-8')
    finally:
        assert c.delete(f'/api/web/projects/{wid}').status_code == 200


def test_multifile_themes_shim_and_self_check():
    raw = '```html\n<!doctype html><html><head><link rel="stylesheet" href="styles.css"></head><body><h1>Hi</h1><script src="app.js" defer></script></body></html>\n```\n```css\nh1{color:red}\n```\n```js\nconsole.log(1)\n```'
    files = web_builder.extract_multi_files(raw)
    assert 'styles.css' in files and 'color:red' in files['styles.css']
    assert 'console.log(1)' in files['app.js']
    inlined = web_builder.resolve_preview_html({'html': files['index.html'], 'files': files, 'assets': []}, with_error_shim=True)
    assert 'atelier-preview-error' in inlined and 'color:red' in inlined and 'console.log(1)' in inlined

    c = TestClient(app)
    assert c.get('/studio_ux.js').status_code == 200
    th = c.get('/api/web/themes')
    assert th.status_code == 200 and len(th.json()['themes']) >= 4
    sc = c.get('/api/system/self-check')
    assert sc.status_code == 200 and 'checks' in sc.json() and len(sc.json()['checks']) >= 5
