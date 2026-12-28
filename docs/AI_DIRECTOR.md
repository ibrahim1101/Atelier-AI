# Ibrahim's Studio — Autonomous AI Director & Cinematic Production Engine

## Reference Study (`mojomast/open-higgsfield-skills`)
- **Repository license:** MIT (code, skill definitions, and workflow templates).
- **Model weight licenses:** Separate from MIT — every candidate engine carries its own license check inside `studio/adapters.py` (Apache-2.0, CreativeML Open RAIL++-M, LTX Community License, FLUX non-commercial Dev, NVIDIA Open Model, etc.).
- **What was adapted independently:**
  - `video-director` orchestrator concept (story bible, continuity notes, multi-shot shot list, per-shot prompts, camera movement, lighting, dialogue, music/SFX cues).
  - Three hardware profiles (`Draft`, `Production`, `Maximum Local Quality`) tuned for **RTX 5080 16 GB / Ryzen 9 9950X3D / 32 GB RAM**.
  - Individual shot regeneration and natural-language follow-up edits without re-rendering the entire film.
  - FFmpeg final assembly (`concat`, resolution/FPS normalization, audio muxing, `.srt` subtitles).
- **What was NOT blindly cloned:** No external CLI-agent dependency (`Claude Code`/`Cursor` skill runner) and no cloud API wrappers. Everything executes locally inside Ibrahim's Studio's FastAPI + SQLite + ComfyUI + Ollama + ACE + FFmpeg architecture.

## Architecture
- `studio/adapters.py` — Standardized `EngineAdapter` registry, on-disk model discovery, license/commercial audit, fallback chains (`minimax_h3 -> wan_i2v -> wan_ti2v`, `krea2 -> sdxl -> z_image`), and hardware profile scaling.
- `studio/resource_manager.py` — Centralized GPU/CPU/RAM/VRAM/Disk telemetry, **active-model reference-counting leases** (never unloads a busy model), sequential idle eviction, CUDA OOM detection/recovery, and disk storage estimation.
- `studio/core.py` — Extended `JobRunner` with `paused` status, `pause(jid)`/`resume(jid)`, global `pause_queue()`/`resume_queue()`, restart recovery to `interrupted`, and automatic single-retry OOM recovery.
- `studio/director.py` — Persistent `productions` and `production_shots` SQLite tables, Ollama JSON planner (with deterministic offline fallback), **Project Slumdawg mode**, individual shot rendering, natural-language follow-up editing, `.srt` subtitle export, and FFmpeg assembly.
- `web/index.html`, `web/app.js`, `web/style.css` — New **Director** workspace tab (telemetry strip, production planner, editable storyboard & shot timeline, engine adapter audit table), **🎬 Director** chat mode, inline chat Production Cards, and Queue Pause/Resume controls.

## Project Slumdawg Honesty Rules
- AI video shots are tagged `ue_asset_class = 'reference_video'`. They are **cinematic/reference videos, NOT skeletal motion capture**.
- Actual skeletal motion assets (`ue_asset_class = 'skeletal_motion'`) are produced only by motion engines like **NVIDIA Kimodo** (+ Blender FBX retargeting).

## Hardware Profiles (RTX 5080 16 GB)
| Profile | Image Res / Steps | Video Res / Frames | Turbo | VRAM Target |
|---|---|---|---|---|
| **Draft** | `768×432` / 14 | `640×360` / 49 | On | 10 GB |
| **Production** | `1024×576` / 24 | `832×480` / 81 | On | 14 GB |
| **Maximum Local Quality** | `1280×720` / 32 + Upscale | `960×544` / 124 | Off | 15 GB |

## Missing / Uninstalled Candidates (Approval Required Before Download)
- **FLUX / FLUX.2 Klein** (~18 GB) — not installed; Krea 2 / SDXL cover local image gen.
- **Qwen Image Edit** (~16 GB) — not installed; SDXL img2img/ControlNet fallback.
- **LTX Video** (~14 GB) — not installed; MiniMax H3 & Wan 2.2 already ready.
- **Wan Camera Control** (~6 GB) — not installed; camera moves use prompt guidance.
- **DINOv3 (`facebook/dinov3-vitl16-pretrain-lvd1689m`)** — gated repo (`403`) needed to finish `ComfyUI-Trellis2`.
- **Faster Whisper / Demucs / UniRig** — Python venvs not yet installed.

## Supported Natural-Language Chat Commands
- Create productions: *"Create a 30-second cinematic trailer for Slumdawg."*, *"Generate a fight sequence between these two characters."*, *"Turn this storyboard into a complete animated video."*
- Follow-up edits (targeting the chat's active production):
  - *"Regenerate shot three with better lighting."*
  - *"Keep the character identical but change the costume to red armor."*
  - *"Make the camera movement slower."*
  - *"Replace the background music with dark orchestral drums."*
  - *"Extend this scene by 5 seconds."*

## API Endpoints
- `GET /api/resource/status` — live GPU, VRAM, CPU, RAM, disk, active leases, `queue_paused`.
- `GET /api/adapters?live=true` — full adapter audit + hardware profiles.
- `POST /api/jobs/pause-queue`, `POST /api/jobs/resume-queue`, `POST /api/jobs/{jid}/pause`, `POST /api/jobs/{jid}/resume`.
- `GET/POST /api/productions`, `GET/DELETE /api/productions/{pid}`.
- `POST /api/productions/{pid}/run`, `POST /api/productions/{pid}/music`, `POST /api/productions/{pid}/assemble`.
- `PATCH /api/shots/{sid}`, `POST /api/productions/{pid}/shots/{sid}/render`.

## Verification Summary (Actual Executed Results)
- **Passed (`pytest -q`: 64 passed, 1 warning):**
  - Model discovery, adapter audit, profiles, and OOM fallback chains.
  - Active-model lease guard (blocks unloading busy models) and CUDA OOM detection.
  - Queue persistence, pause/resume, global pause/resume, and restart recovery (`interrupted`).
  - Director intent detection and all 5 follow-up edit commands.
  - Director REST lifecycle (`POST/GET/PATCH/DELETE`).
  - **Real FFmpeg assembly test** (synthetic `lavfi` PNG frames + `.wav` audio -> real `.mp4` + `.srt` subtitle registration).
  - All 59 prior regression tests (router, bridge, MiniMax H3, ComfyUI-Trellis2, orchestrator, v5/v6).
- **Not live-tested in this headless run:**
  - Live ComfyUI image/video shot rendering (`ComfyUI` must be running with RTX 5080 active).
  - Live ACE Music / Chatterbox / Kokoro audio synthesis.
  - Live Kimodo skeletal BVH -> Blender FBX retargeting.
