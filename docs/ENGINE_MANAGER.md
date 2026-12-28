# Slumdawg Studio 0.2 — Engine Manager

This is a cumulative source update to the Music Update release. It keeps the user's existing database and asset files, and does NOT download model weights when installed or started.

## Run

Close the existing Studio terminal (Ctrl+C), then extract this ZIP into a separate folder. In Windows PowerShell:

```powershell
$Update = "$env:USERPROFILE\Downloads\Slumdawg_Studio_0.2_Engine_Manager"
Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\Slumdawg_Studio_0.2_Engine_Manager.zip" -DestinationPath $Update
Set-Location $Update
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\update_windows.ps1
```

The script backs up application source files and SQLite using its backup API; copies only named source directories/files; adds Hugging Face Hub client to the existing isolated virtualenv; and runs tests. It refuses to update when a listener is active at port 8765. If you changed that port, stop Studio manually first. It does not overwrite the data directory, models, Character Studio, or Unreal project. If the installation or tests fail, read its backup location and stop; do not delete your data. The backup is not a full backup of model/asset files or Python packages.

Start as usual using `E:\AI-Studio\slumdawg-studio\start_windows.bat` or run its `.venv\Scripts\python.exe -m studio` from the Studio directory. Open http://127.0.0.1:8765.

## Suggested order for Ibrahim's PC

1. Open Engine Manager → Scan shared models. Default on this PC is `E:\AI-Studio\Models`. Set custom path in Settings if necessary. Scan detects weight files; directories without weights are not counted. It lists local paths, not proof that files are the correct revision or usable in a specific engine.
2. Set ACE executable to `E:\AI-Studio\ACE Music\acemusic.exe` in Settings if detection fails. Choose CLI version. Then Preview native downloads; review the Job Queue log. ACE owns its native models/environment. Only if necessary choose Native setup and Native download. Those individual operations require confirmation and ACE determines their size. Do not download its whole HF model repository as a substitute.
3. In Music Studio queue an original 30-second instrumental. If ACE exits successfully and writes a nonempty WAV, it is automatically registered into the gallery, with prompt/settings and unknown commercial status. This does not guarantee musical quality or legal clearance. ACE's shared service can stay alive after generation. Stop it via Engine Manager only when no work is running in Desktop or Studio. Canceling a Studio CLI job may not stop its native service/song; check ACE Desktop before doing another heavy job.
4. Kimodo → Install runtime. The recipe clones the official repository, builds a separate venv, installs PyTorch 2.7.1/cu128, and installs the repo editable. Upstream Windows support is experimental, and dependency resolution may fail. Probe verifies import + a tiny CUDA kernel, not inference. Inspect Kimodo files and choose the SOMA-RP v1.2 model subset. It also needs a separate gated encoder; opt in to Kimodo's own dependency downloads only after checking access/storage. Keep text encoder on CPU. First run may use substantial RAM. No automatic decoder/retarget guarantees.
5. Faster Whisper → Install runtime; inspect model files and choose suggested subset; download. Open Audio Studio to transcribe English, Telugu, Hindi or auto. CPU INT8 avoids VRAM contention. Runtime installer and inference untested on target machine. If the model is already downloaded elsewhere, enter its **local CTranslate2 snapshot folder** in Settings. 
6. Kokoro → Install runtime and download the suggested subset; generates English WAV via af_heart. CPU torch. Windows phonemizer/eSpeak dependencies may require manual setup. Optional existing Kokoro model folder must contain config.json, kokoro-v1_0.pth, voices/af_heart.pt. No voice cloning.
7. Demucs → Install runtime, select existing audio in Music Studio, approve the first-use checkpoint retrieval, and separate. CPU only. Demucs is archived; torchaudio/codec compatibility needs a smoke test.
8. GEM-X / FlowHMR → clone source, then follow upstream installation docs in isolated Python. Set actual repo and Python paths. GEM-X needs the native weights config and detector assets placed where upstream expects. Studio does raw body/video inference to PT (not skeletal FBX). FlowHMR produces NPZ/FBX if upstream supports it; weights are non-commercial and its generated assets are blocked from Unreal staging. It is for research, not a commercial Slumdawg pipeline.
9. LTX, TRELLIS, UniRig, IndicF5 are source/catalog workflows, not automatic working inference. LTX suggested download selects an NVFP4 + Comfy-oriented component subset, not a complete validated workflow. Do not download before installing a compatible runtime. Use official guides. 
10. Other required engines remain explicit planned registry entries.

## Model download behavior

Inspect model → live Hugging Face file/size/commit/license metadata. Select explicit files; Review download re-fetches metadata and calculates missing bytes from the configured Hub cache. A one-time confirmation token pins those files and the revision, and expires after 30 minutes. Unknown-size files and path traversal are rejected. A disk safety margin is checked again before download, but disk use can change and temporary storage can exceed estimates. The official Hub client handles cached and partial transfers; queue a **new plan selecting the same files** to retry/resume after cancellation. No guarantee that every transfer backend retains partial data. 
Cache default `Models\StudioHubCache`; set **Existing Hugging Face hub cache** to reuse a standard Hub cache directory rather than redownload. Studio does not automatically move or deduplicate arbitrary ComfyUI files; a filename match doesn't prove exact checkpoint identity. Snapshot paths are displayed. The selected file set may not be enough to run a model. Hub authentication is inherited from local Hugging Face login / environment; gated terms must be accepted by the user outside Studio. Never paste access tokens into Studio logs or settings. Licenses are publisher-reported metadata, not legal approval.
Downloading multiple models means queueing explicit plans for each repository. Model downloads and setup are serialized with inference. Some native engines can start their own background service or download additional dependencies only after explicit consent. Fully offline usage works only after required dependencies and weights are installed.

## Safety / recovery

- Install/repair only targets Studio-owned engine directories under configured engine_root; refuses unmanaged nonempty folders. Source cloning doesn't update existing commits. No destructive uninstall; move/remove a Studio-owned runtime manually only after checking references.
- Setup probe reports Python module import and actual CUDA arithmetic where relevant. Blackwell's SM 12.0 needs a supporting PyTorch build, not just a new driver. No automatic claim of hardware support.
- Jobs run sequentially within Studio, no system-wide GPU memory manager. Native Ollama, ACE, ComfyUI and Unreal processes can still contend for resources. Use the GPU monitor and stop unused external services.
- Job logs are real subprocess output. Silent processes are polled for cancellation. A canceled CLI may leave independent persistent services active. No inference percent is fabricated. Successful generation must produce a recognized nonempty file to register an asset; media validity and quality still need user inspection.
- Existing saved files are not overwritten by generated output. FlowHMR source uses a unique copied job input to avoid caches colliding. Source/weights license review is mandatory; do not take commercial clearance for third-party sources for granted. User controls approval.
- Localhost only; no remote exposure. No unrestricted AI tool execution is added.

## Sources consulted
- Kimodo virtual environment, quickstart and CLI: https://github.com/nv-tlabs/kimodo/tree/main/docs/source and https://huggingface.co/nvidia/Kimodo-SOMA-RP-v1.2
- FlowHMR workflow and research-only weights: https://github.com/flowhmr/flowhmr/blob/main/docs/inference.md and https://huggingface.co/fafsaf1/flowhmr-0.46B
- GEM-X pretrained model usage: https://github.com/NVlabs/GEM-X/blob/main/docs/PRETRAINED_MODELS.md
- ACE Music native CLI and install: https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/docs/CLI.md and https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/docs/INSTALL.md
- Hugging Face cache/download API: https://huggingface.co/docs/huggingface_hub/main/guides/download
- Faster Whisper: https://github.com/SYSTRAN/faster-whisper ; https://huggingface.co/Systran/faster-whisper-small
- Kokoro model and pipeline: https://github.com/hexgrad/kokoro ; https://huggingface.co/hexgrad/Kokoro-82M
- Demucs: https://github.com/facebookresearch/demucs
- LTX checkpoint components: https://huggingface.co/Lightricks/LTX-2.5
- PyTorch: https://pytorch.org/get-started/locally/
