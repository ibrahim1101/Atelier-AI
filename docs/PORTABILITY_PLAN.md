# Ibrahim’s Studio portability plan

Status: proposed, no migration applied. First target is a Windows build that runs from any folder and can reuse someone else’s models in place. Cross-platform desktop shells can follow once the engine layer is independent of Windows. Keep the existing FastAPI, SQLite, job queue, WebView and browser UI.

## What a new user should experience

1. Open Studio from a folder on any drive. Choose local data in the user profile or portable data beside the app. Detect a read-only location before writing.
2. Connect existing ComfyUI and Ollama services, or browse for local installations. Add any number of model folders. Show exactly which files would be reused. No weight copies or downloads by default.
3. See a list of tasks with readiness, missing components, memory estimates and an optional short smoke test. Pick defaults for chat, vision, editing, images, video, transcription, audio and 3D.
4. Attach a file or describe a task. Studio resolves a compatible workflow and respects explicit choices. Explain any missing encoder, VAE, node, permission or runtime. Unsupported models stay catalogued.
5. Move the app or reconnect a drive. Relink one root and retain presets, history, project links and model preferences.

## Implementation order and release gates

| Stage | Work | Gate before continuing |
|---|---|---|
| 0. Baseline | Capture a sanitized inventory of current adapters and workflow inputs. Back up SQLite using its online backup API. Test restoration on a copy. Preserve current API payloads, CLI settings and asset IDs. | Reopen a copied profile and compare chat, asset, project and job counts without running the live queue. |
| 1. Locations | Add one location resolver shared by core, desktop, headless, plugins and tools. Separate bundled resources from writable data, caches and user-owned model roots. Use explicit CLI override, existing SLUMDAWG_DATA, saved profile, existing installation discovery, then user default. Keep legacy paths as migration hints. | Start from a different drive with spaces and non-ASCII names, no E: drive, read-only app directory, and a disconnected model disk. Never create a competing empty DB when an existing profile is missing. |
| 2. Inventory | Connect model_registry.search paths to local_models.scan and the actual selection UI. Use root ID plus relative path, with file metadata and lazy fingerprints to help relinking. Preserve old path IDs as aliases. Read safetensors headers, GGUF metadata and model configs without loading pickle. Offer manual family correction. | Renamed checkpoints, subfolders, duplicate names, missing paired Wan weights and unknown architectures give accurate, stable results. Moving roots preserves approvals and choices. |
| 3. Recipes | Extract hardcoded filenames in character_bridge, router, director and orchestrator into versioned recipes. Declare model family, compatible component roles, required ComfyUI node schemas, input types, output type, supported sizes and duration rules. Resolve component names against the connected engine’s actual inventory. | Two different compatible checkpoints work with one recipe. A disk-only model invisible to ComfyUI shows the missing link. An incompatible encoder cannot be queued. Keep existing advanced workflow import. |
| 4. Unified routing | Make Chat, Director, manual tools and pipelines use one capability resolver. Honor explicit selection first, then project defaults, user defaults and compatible measured candidates. Include file readers and vision support. Record successful runs, failures and elapsed time. | The same request picks the same components across views. A manual selection never silently switches providers. Explain fallback and preserve seeds and references. |
| 5. Hardware and setup | Replace RTX 5080 labels and budgets with detected GPU, RAM, free disk and runtime support. Let users choose conservative presets. Probe FFmpeg, Python, Blender and engine APIs. Support a client using hosted engines without local CUDA. | Test CPU-only browsing, a smaller GPU profile and the current 16 GB GPU. Missing optional tools disable only dependent actions. Never terminate a user-owned shared engine on exit. |
| 6. Distribution | Package binaries and assets from the maintained spec with a reproducible dependency lock. Exclude personal prompts, profiles, models, caches, PINs and test outputs. Provide sanitized profile export, root mapping and a dry-run import. | Test a clean Windows account, upgrade and rollback. Verify no original-machine paths are needed and no user models are overwritten. |

## Current code to start with

- studio/core.py, tools/desktop_app.pyw and tools/headless_server.pyw select storage independently. studio/local_models.py embeds drive-specific fallbacks. Bundled resources and writable files need separate roots.
- studio/model_registry.py hashes absolute paths for IDs and syncs the legacy scan. Additional search paths need to influence both selection and runtime resolution.
- studio/capabilities.py can rank providers, but ordinary Chat and Director still have their own routing. Move one family at a time behind the shared resolver. Start with SDXL and Qwen Edit, then paired Wan and MiniMax.
- studio/attachments.py currently has explicit file-type sets. Replace these with plugin reader declarations when the shared resolver exists. Keep store-only handling for everything else.
- web/app.js, web/index.html and mobile views include hardware-specific language. Generate labels and availability from diagnostics.
- Use separate schema versions and additive migrations. Ship each phase behind a switch and retain legacy resolution until parity tests pass. Do not migrate live data during the planning phase.

## First implementable milestone

Build a read-only environment report and path resolver, plus a dry-run profile migration. Show old and proposed paths side by side. Demonstrate on a disposable profile with two model roots. Do not start by rewriting every workflow or bundling the current model collection.
