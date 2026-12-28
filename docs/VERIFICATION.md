# Verification report

Test machine: isolated Linux Python environment, **not the user's Windows machine**.

## Tested here

- Python syntax and import.
- HTTP API (health, upload, listing, commercial license gating and staging).
- SHA-256 duplicate import and metadata editing.
- Queue rejects unknown jobs and catches backend configuration errors honestly.
- Settings key restrictions.
- Static web UI and JavaScript syntax if Node is present.

## Not verified here

- CUDA kernels, Blackwell compatibility, model weights download, generation speed, low-VRAM offloading stability.
- Kimodo/FlowHMR CLI command signatures against exact locally installed commits; official repository documentation inspected but no GPU inference performed.
- Unreal Engine Editor import (not installed here), FBX/retargeting or root motion quality.
- ComfyUI, LTX, audio or mesh model inference, due to lack of installed backends and checkpoints.

**Security note:** This is a loopback-only single-user workstation app, not a hardened multi-user service. Its local API permits file-path ingestion and user-entered process parameters. Do not forward port 8765, expose it through Cloudflare tunnels, or run it on an untrusted machine.

Music update: six pytest tests passed, including actual FFmpeg WAV editing, output frame count, provenance clearance and invalid range rejection. JavaScript syntax check passed. Browser UI, Windows execution and AI music inference were not tested.

## 0.2 Engine Manager update
- 14 offline unittest checks passed in Linux Python 3.12 (including actual FFmpeg, real subprocess execution and cancellation, simulated Hub metadata/download transport, exact revision/size checks, consent enforcement, file inventory, adapter argument construction, asset registration, commercial research gate and Unreal staging).
- The six legacy pytest tests are retained; pytest was not installed in this runner. They passed on the user's Windows PC for the preceding Music Update only. Equivalent key paths were covered by the new tests.
- Python compilation, Node JavaScript syntax and live localhost health endpoint passed.
- Browser visual/runtime testing attempted; installed Chromium launcher lacks its binary in this environment, so UI is not browser-smoke-tested.
- Network access prevented live Hugging Face metadata or downloads; transport tests use explicit fixtures. No models were downloaded. None of the new AI runtimes, native ACE executable, or CUDA inference were run here. Windows update PowerShell was not executed here; reviewed source only. 
- The Hub client is a new dependency installed by the updater. Model/setup jobs are independent of app startup and require explicit consent; no GPU runtime installation is automatic.
