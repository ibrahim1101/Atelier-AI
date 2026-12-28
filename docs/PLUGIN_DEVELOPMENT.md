# Plugin Development Guide — Ibrahim's Studio (`PLUGIN_API_VERSION = "1.0"`)

Add new engines, models, CLI tools, Rust binaries, Node scripts, or MCP servers without modifying Ibrahim's Studio core.

## Directory Layout
```text
plugins/
  <plugin_id>/
    manifest.json     # Required — validated before activation
    adapter.py        # Optional — health_check() / execute() entry
    README.md         # Recommended documentation
```
See [plugins/example_echo/](file:///e:/AI-Studio/slumdawg-studio/plugins/example_echo/manifest.json) for a working zero-dependency template.

## Required Manifest Fields
- `id`: lowercase alphanumeric, `_` or `-` (2–63 chars)
- `name`: display name
- `version`: semantic version (e.g. `1.0.0`)
- `api_version`: major must match Studio's `1.0`
- `capabilities`: non-empty list (e.g. `["document_extraction"]`, `["procedural_3d"]`)
- `runtime`: one of `python`, `cli`, `rest`, `local_server`, `mcp`, `node`, `rust`, `docker`, `remote`

## Permission Scopes (Default-Deny)
- Safe: `none`, `filesystem_read`, `gpu`
- High-risk (require explicit user approval on enable): `filesystem_write`, `network`, `shell`, `external_account`, `unreal_project_modify`

## Lifecycle & Rollback API
- `POST /api/plugins/sync` — safely scan `plugins/` (malformed JSON is isolated as `status: "error"`, never crashes Studio)
- `POST /api/plugins/{id}/enable` — pass `{"approved_permissions": [...]}` for high-risk scopes
- `POST /api/plugins/{id}/disable` — disables cleanly
- `POST /api/plugins/{id}/health` — runs `health_check()` inside a safe error boundary
- `POST /api/plugins/{id}/rollback` — restores previous validated manifest snapshot
- `POST /api/plugins/{id}/quarantine` — disables & isolates a failing/untrusted plugin
- `GET /api/plugins/{id}/history` — version/rollback/quarantine audit trail
- `DELETE /api/plugins/{id}` — safe removal (never deletes user assets)

## Windows Isolation Limits (Honest Note)
- Python subprocesses inside isolated `.venv`s prevent **dependency conflicts** (`torch`/`numpy` collisions), NOT hostile OS-level syscalls.
- Full sandboxing on Windows requires Docker containers, Windows Job Objects / AppContainer, or explicit least-privilege user accounts. Treat third-party plugins as untrusted code and review manifests/scripts before enabling.
