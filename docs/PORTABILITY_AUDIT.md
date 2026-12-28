# Studio portability and local audit

## Findings that matter before sharing

Share only the portable EXE and recipient README. The regular installation still needs its adjacent _internal folder. Never send the project root, data, build tree, engine folders, Android preferences or backups. Portable mode creates per-user state in LocalAppData unless SLUMDAWG_DATA overrides it. The desktop and portable launchers use the same single-instance mechanism.

Remote Mode was enabled with a PIN in the local database. The configured server binds all interfaces when both are present. This review did not check current listeners, firewall rules, port forwarding, public reachability or another device. Keep remote access on a trusted private connection. For local use disable Remote Mode in Settings and restart. The service and Android client support HTTP. There is no built-in transport encryption on that path. Saved PIN material in local SQLite and Android native preferences should be treated as private. A valid remote session still grants broad access to chats, assets, engine operations and job data, including some host paths. This is a single-owner application.

## Changes

- Enforce local client and host checks when remote access is disabled. Restrict remote Host values to IPs and supported local names. Browser origins must match the requested host. Prefer the Studio IP on LAN. Existing custom DNS names may require changes.
- Require host access for setup changes, installs, raw workflow submission, job retries, Studio controls and detailed compatibility inventory. Redact host settings remotely. Added private API caching, frame, MIME and referrer headers. Browser clients clear the old localStorage PIN and use session authentication. The optional native Android PIN bridge remains.
- Source review found no matches for the checked token formats or common key file extensions in app directories. No tracked files under data, build, dist or .venv. Updated ignore rules to include common credential files and make both release specs available for version control. No history rewrite or commits.
- Model detection reads bounded safetensors header metadata and tensor names without loading weights. It falls back to filename heuristics. Known incompatible checkpoints including an LTX model and a video-weight file previously listed as SDXL are filtered. Unknown names can still need manual verification. Paired Wan models need both noise stages.
- Before ComfyUI submission, compare node names and common loader values with object_info. A unique filename can resolve to an installed subfolder. Missing and ambiguous matches produce explanations. When the catalog is unavailable Studio delegates validation to ComfyUI. This does not prove architecture or tensor compatibility. Only run trusted nodes, graphs and models.
- Added CPU, RAM, disk, NVIDIA VRAM and Windows display adapter reporting. The first NVIDIA GPU sets the suggested VRAM budget near 90% of total, capped at 128 GB. A saved override takes precedence. Automatic SDXL sizing reduces large requests to an approximate 640 or 832 pixel square area on lower memory systems. Low RAM adds a 768 pixel cap. This is a heuristic. Other model families and custom workflows retain their own settings. Non-NVIDIA display names do not establish compute support.
- Settings offers optional confirmed installs of supported missing tools through Windows Package Manager. Engine setup uses managed environments. The frozen worker no longer invokes the GUI executable as a Python interpreter. Python 3.11 is recommended for optional runtimes. Git, network access, accepted source terms, Windows permissions and appropriate hardware may be needed. No silent acceptance of license terms. If WinGet requires interaction, complete its prompts outside Studio.
- Removed duplicate Blender command creation from output collection. Added a desktop quick menu for wide layouts, hover and focus treatments, subtle ambient motion, and reduced-motion support.

## Host inventory snapshot

- Detected RTX 5080 with 16,303 MiB VRAM and 31.1 GiB system RAM. Existing 14 GB user budget preserved. Git, FFmpeg, FFprobe, Ollama, Python launcher and WinGet were visible on PATH.
- 73 recognized weights across model categories. No zero-byte or partial entries reported by the scanner. No checksum or tensor integrity tests. The private data/LOCAL_INVENTORY.md lists 7 checkpoints, 13 diffusion weights and 7 LoRAs. Of these, 20 totaling approximately 193.53 GiB lacked primary usage evidence. Only 11 also lacked literal matches in selected external JSON and Studio Python sources. Dynamic loading and untracked external use are possible. No model deletions recommended from this evidence alone.
- All 51 registered Gallery paths existed. No duplicate recorded hashes or orphan job directories were found. Of 69 jobs, 54 completed, 9 were cancelled, 1 interrupted and 5 failed. The failures involved Kimodo three times, engine setup once and ACE once. Available logs included timeout and memory messages. Live reproduction remains pending.
- Before these builds the build tree occupied about 1.5 GiB and data/backups about 0.33 GiB. Three legacy EXEs beside the desktop program, build intermediates, caches and backups are review candidates. Keep a tested rollback and check which shortcuts are in use before removing files. Nothing was deleted.

## Verification limits

Offline checks covered mock hardware, settings, model matching, access controls, setup allowlists, workflows, reference routing and shutdown hooks. No Studio launch, generation, dependency installation, screen interaction, network probing, live WebGL, clean-PC validation or GPU performance test. No signing certificate was provided. This is a local configuration, code and packaging review rather than a guarantee about public exposure or all third-party components.

## User acceptance

1. Fully shut down and reopen Studio. Check Settings > Check hardware & models. Expand the inventory and confirm the intended checkpoint and VRAM budget.
2. Review optional tools. Installation requires a separate confirmation. Skip all installers for a read-only check.
3. Try the floating menu on a wide display, keyboard focus, the existing Chat menu and Workshop drafts. Check Windows reduced motion.
4. On another Windows x64 PC with WebView2, launch the portable EXE and verify a fresh account state. Point it to installed services and scan. Confirm that only that PC's models appear. Verify manual workflows separately.
5. If using mobile access, confirm PIN sign-in and Gallery on the trusted network. Keep system setup on the host. Check any custom DNS setup before relying on it.
