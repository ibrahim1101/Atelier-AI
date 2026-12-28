# Engine integration registry — research snapshot (2026-12-22)

**Interpretation:** `backend adapter` means Studio has written an executable command adapter; it does not mean the exact checkpoint has been verified with Windows 11 + RTX 5080. `planned` means registry/library support only, not working generation. The **source license is NOT the weights/data/output license**.

| Engine | Status | Target workflow | Important constraints |
|---|---|---|---|
| NVIDIA Kimodo | Command adapter (untested on target GPU) | Text → motion | `kimodo_gen`, uses `TEXT_ENCODER_DEVICE=cpu`; official repo Apache 2.0, SOMA/RP weights NVIDIA Open Model, SMPL-X RP R&D license. |
| FlowHMR | Command adapter (untested on target GPU) | Video → motion | Upstream V2M uses Python 3.10, torch 2.5.1 cu118; CUDA/Blackwell compatibility needs independent verification. Optional `--camera simplevo`; SAM 3D access required. |
| GEM-X | Planned | Body pose & video motion | `gem-infer motion-video`, separate SOMA assets/checkpoints, PyTorch 2.10. |
| ARDY | Planned | Streaming controllable motion | Separate release/weights and real-time implementation. |
| MotionBricks | Planned | Motion in-betweening | Check weights under NVIDIA Open Model terms. |
| HY-Motion | Planned | Text to motion | Model/precision/VRAM review needed. |
| LTX 2.5 / LTX Desktop | Catalog integration only | Video shots | 16 GB supported with partitioned generation in upstream desktop; SDK integration not verified. Weights gated; check LTX terms. |
| TripoSR, SPAR3D, Stable Fast 3D, Hunyuan3D, TRELLIS, SAM 3D Objects, UniRig | Planned | Asset creation/rigging | Versions, dependencies and commercial model licensing to be reviewed individually. |
| IndicF5, Indic-Speak, Kokoro, Stable Audio Open, ACE-Step, Faster Whisper | Planned | Speech/audio/transcription | Voice consent, language quality, weights and output terms to validate. |
| Ollama | Functional local HTTP adapter (not target-PC tested) | Local assistant | Localhost only; no tool execution. |
| Unreal 5.9 | File staging + editor Python script (not tested inside Unreal) | Safe imports | Editor-side import API subject to installed import pipelines. No file overwrite. |

**Recommended development sequence:** verify Kimodo CLI, output resolution and model license; validate FlowHMR sample video and dependency/kernel compatibility; implement real NPZ → Blender animation retarget; Unreal import smoke test; follow with native LTX server/IPC adapter; then expand 3D and audio. All features remain part of a unified UI.

## Official references

- Kimodo: https://github.com/nv-tlabs/kimodo and https://research.nvidia.com/labs/sil/projects/kimodo/docs/getting_started/installation.html
- FlowHMR: https://github.com/flowhmr/flowhmr/blob/main/docs/install.md and https://github.com/flowhmr/flowhmr/blob/main/docs/inference.md
- GEM-X: https://github.com/NVlabs/GEM-X
- ARDY: https://github.com/nv-tlabs/ardy
- MotionBricks: https://github.com/NVlabs/motionbricks
- LTX Desktop: https://github.com/Lightricks/LTX-Desktop
- Unreal Interchange Python: https://dev.epicgames.com/documentation/en-us/unreal-engine/importing-assets-using-interchange-in-unreal-engine
