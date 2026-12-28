# Example Echo Plugin (`example_echo`)

Minimal template showing how future tools, models, and repositories plug into **Ibrahim's Studio** without editing core files.

## Files
- `manifest.json` — Versioned plugin manifest (`api_version: "1.0"`, capabilities, permissions, resource estimates, config schema, license).
- `adapter.py` — Optional Python health check & execution entry point.

## Lifecycle
1. Drop a folder under `plugins/<your_plugin_id>/`.
2. Call `POST /api/plugins/sync` (or open the **Plugins** view).
3. Review declared permissions before enabling (`POST /api/plugins/{id}/enable`).
4. Roll back anytime if an updated manifest breaks (`POST /api/plugins/{id}/rollback`).
