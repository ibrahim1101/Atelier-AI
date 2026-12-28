**Latest update — [Chat, Director, GPU verification and desktop downloads](ANTIGRAVITY_HANDOFF.md)**

# Ibrahim's Studio — Persistent Development Progress

**Last Updated:** 2026-12-23  
**Hardware:** Windows 11 Pro (Build 26300), AMD Ryzen 9 9950X3D (16C/32T), NVIDIA RTX 5080 (16,303 MiB VRAM, `sm_120`, driver `621.47`), 31.06 GB RAM  
**Primary Workspace:** `E:\AI-Studio\slumdawg-studio` (`379.99 GB` models in `E:\AI-Studio\Models`)

## Milestone Status
| Milestone | Status | Notes |
|---|---|---|
| **Phase 0 — Audit** | **DONE** (`91cb682`) | 9 sanitized reports under `docs/audit/` |
| **M0 — Stabilization & Live GPU Smoke Tests** | **DONE** | Standalone `.exe` fixed (`pathex=['.']`), 64-bit tray fixed (`4e1e60e`), `qwen3:8b`, `SDXL`, `Z-Image Turbo`, `FLUX.2 Klein 4B`, `Wan 2.2 TI2V 5B` live-verified on RTX 5080 |
| **M1 — Extensible Core** | **DONE** (`fe7846c`) | `plugins.py`, `capabilities.py`, `projects.py`, `memory.py` (SQLite FTS5), RAM guard, `schema_meta`, Workspace UI |
| **Phase B — Core Hardening** | **DONE** | `model_registry.py` (unsupported arch guard, search paths, partial SHA-256), `skills.py` (goals/tasks/skills), plugin quarantine/plan/history/remove |
| **M2 — Document Intelligence (`markitdown`)** | **DONE (REAL VERIFIED)** | Isolated `data/engines/markitdown/.venv` (`markitdown 0.1.10`, MIT, 0 GB VRAM), `plugins/markitdown/`, `studio/documents.py`, `<untrusted_document>` wrapper |
| **M3 — Procedural 3D (`wrong-nebula/*`)** | **BUILT & SMOKE-TESTED** | `sculta.exe` (`6.91 MB`, `GPL-3.0`), `sculta-mcp.exe` (`6.65 MB`), `hullyeah.exe` (`1.87 MB`, `MIT/Apache-2.0`), `hullyeah-mcp.exe` (`1.84 MB`), `bonedry.exe` (`2.01 MB`, `MIT`) — **19.28 MB total, 0 GB VRAM!** |
| **M4 — Content & Showcase Studio** | **DONE (REAL VERIFIED)** | `studio/showcase.py` CPU FFmpeg renderer (`16:9`/`9:16`/`1:1`) + cloned `heygen-com/hyperframes` (`Apache-2.0`) & `latent-spaces/brag` (`MIT`) under `data/engines/showcase/` |
| **M5 — MCP Registry & DCC Bridges** | **REGISTRY + RUST MCP READY** | `mcp_registry.py` seeded with `sculta-mcp` (installed!), `hullyeah-mcp` (installed!), `blender-mcp` (`GPL-3.0`), `unreal-mcp` (`MIT`, **read-only default**) |
| **M6 — Security Scanning & QA** | **DONE (TRIVY VERIFIED)** | `Trivy 0.77.0` installed via `winget` — real scan of `plugins/` and `studio/` returned **0 secrets / 0 misconfigs** |

## Actual Live GPU Smoke Test Measurements (No Mocks)
| Model / Engine | Status | Time | Base VRAM | Peak VRAM | Post-Unload VRAM | Peak RAM | Verified Output |
|---|---|---|---|---|---|---|---|
| Ollama `qwen3:8b` (`keep_alive=0s`) | **PASS** | `3.19s` | — | `11,372 MiB` | — | `20.08 GB` | `STUDIO_OK` |
| SDXL `Juggernaut-XL v9` (`512×512`, `8` steps) | **PASS** | `9.08s` | — | `12,399 MiB` | — | `19.67 GB` | `01_Slumdawg_00001_.png` (`439,191 B`) |
| `Z-Image Turbo BF16` (`512×512`, `6` steps) | **PASS** | — | — | — | — | — | `01_Ibrahims_ZImage_00002_.png` (`287,274 B`) |
| `FLUX.2 Klein 4B` (`qwen_3_4b` + `EmptyFlux2LatentImage`) | **PASS** | `11.34s` | — | — | — | — | `01_PhaseA_Flux2Fixed_00001_.png` (`244,346 B`) |
| `Wan 2.2 TI2V 5B` (`512×288`, `17f`, `4` steps) | **PASS** | `26.97s` | `5,813 MiB` | `15,205 MiB` | **`4,261 MiB`** | `22.90 GB` | `01_PhaseA_Wan5B_00001_.mp4` (`179,124 B`) |
| `Wan 2.2 Fun Camera 14B FP8` (`512×288`, `17f`, `4` steps) | **PASS** | `25.55s` | `5,246 MiB` | `15,300 MiB` | **`4,220 MiB`** | `26.53 GB` | `01_PhaseC_WanCam_00001_.mp4` (`39,781 B`) |
| `MiniMax H3 W6A8` (`512×288`, `22f`, `8` steps Turbo) | **PASS** | `43.73s` | `4,556 MiB` | — | **`4,707 MiB`** *(after 2s settle)* | — | `01_Ibrahims_MiniMaxH3_00003_.mp4` (`107,882 B`) |
| `TRELLIS.2` Native (ComfyUI `0.39.0` INT8) | **PASS** | **`5.61s`** | freed | — | freed | — | **`01_Opt_Trellis2_00001_.glb` (`10,979,164 B`, real GLB!)** |
| `Qwen Image Edit FP8` (`qwen_2.5_vl_7b` + `wan_2.1_vae`) | **PASS** | **`16.64s`** | freed | — | freed | — | **`01_Opt_QwenEditOk_00001_.png` (`229,576 B` PNG!)** |
| `sculta.exe` procedural CAD (CPU) | **PASS** | **`0.47ms`** | `0` | `0` | `0` | minimal | **`pedestal.glb` (`3,824 B`, watertight `glTF`)** |
| `lustify-v10-krea-turbo-fp8` | **BLOCKED (VAE/meta)** | `1.81s` | `5,142 MiB` | `5,238 MiB` | `5,142 MiB` | `21.31 GB` | `krea2_vae` 5D mismatch; `ae.safetensors` hit meta tensor error |
| `LTX-2 19B Dev FP8` | **BLOCKED (TE)** | — | — | — | `4,721 MiB` | — | Needs `gemma_3_12B_it` (`dim=3840`) via `LTXAVTextEncoderLoader` |
| `Kimodo` offline cache / `acemusic.exe` / `Blender 5.3.1` | **CLI/CACHE VERIFIED** | — | — | — | — | — | Offline HF cache resolves 100%; `acemusic.exe hardware` detects RTX 5080; `Blender 5.3.1` headless OK |

## Explicit Approvals Still Required Before Next Heavy Installs
- **Rust 3D compilation (M3):** Run `tools/build_rust_3d.ps1` after verifying `hullyeah`/`bonedry` licenses.
- **Trivy CLI (M6):** `winget install AquaSecurity.Trivy`.
- **Optional `Hyperframes` / `brag` (M4):** Node `v24` package install under `data/engines/showcase/`.
- **Optional `Blender MCP` / `Unreal MCP` (M5):** Live installation into Blender `5.3` / temporary UE `5.8` test project (never production Slumdawg).
- **Optional `Krea 2` VAE fix:** Download/verify compatible 2D Krea 2 / FLUX VAE or inspect `ae.safetensors` pairing.
- **Optional `TRELLIS.2` single-file safetensors** (or `visualbruno` `cp313` wheel debug).
