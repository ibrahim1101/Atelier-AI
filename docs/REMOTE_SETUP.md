# Remote Access Setup — Ibrahim's Studio (WireGuard + Pi 5 WoL + Headless Boot)

Use your RTX 5080 PC safely from your Android phone anywhere — **never port-forward TCP `8765` or `8767` to the open internet.**

## Architecture
- **At home (Wi-Fi):** Android app auto-discovers your PC via UDP `8766` → connects straight to `http://<PC-LAN-IP>:8765`.
- **Outside home (WireGuard via Raspberry Pi 5):**
  1. Phone connects to your WireGuard VPN.
  2. App checks PC status first (`GET /api/health`) — **no Wake-on-LAN packet is ever sent blindly if your PC is already online**.
  3. If PC is offline, the app asks your permission before calling `POST http://<PI5-IP>:8767/wake` with `X-Studio-Pin`.
  4. Pi 5 broadcasts the real Layer-2 magic packet on `192.168.1.255:9`.
  5. PC boots → Windows Scheduled Task (`IbrahimsStudioHeadless`) starts the Studio server (`0.0.0.0:8765`), UDP discovery (`8766`), Ollama, and ComfyUI **without needing Windows unlock**.
  6. App detects `/api/health` → fades straight into the full Studio!

## 1. Windows Headless Auto-Start (PC, Admin PowerShell)
```powershell
powershell -ExecutionPolicy Bypass -File "E:\AI-Studio\slumdawg-studio\tools\setup_headless_autostart.ps1"
```
To test immediately:
```powershell
Start-ScheduledTask -TaskName "IbrahimsStudioHeadless"
```
To remove later:
```powershell
Unregister-ScheduledTask -TaskName "IbrahimsStudioHeadless" -Confirm:$false
```

## 2. Raspberry Pi 5 WoL Relay (`systemd`)
1. Copy `tools/pi5_wol_relay.py` → `/home/pi/studio-relay/pi5_wol_relay.py` on your Pi 5.
2. Copy `tools/pi5-wol-relay.service` → `/etc/systemd/system/pi5-wol-relay.service`.
3. Edit `User=`, `STUDIO_WOL_MAC`, `STUDIO_WOL_BROADCAST`, and `STUDIO_PIN` to match your PC Settings.
4. Enable and start:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now pi5-wol-relay.service
   curl http://127.0.0.1:8767/health
   ```

## 3. BIOS & Windows NIC Checklist
- Motherboard BIOS: enable **Wake on LAN / Power On by PCI-E** (disable ErP Ready if it cuts NIC power).
- Device Manager → Ethernet Adapter → Power Management: enable **Allow this device to wake the computer** & **Only allow a magic packet**.

## 4. Security Notes
- Use a strong alphanumeric Remote PIN (Settings → Android Companion / Remote Access).
- Raw PINs are never returned by `GET /api/settings` or stored in cookies (sessions use an `HttpOnly; SameSite=Lax` HMAC-SHA256 cookie).
- Failed PIN attempts are burst-deduplicated and rate-limited (`429` after 8 distinct misses).
- Path/endpoint overrides (`*_dir`, `*_python`, `*_url`, `remote_pin`), arbitrary local file imports, training, and browser-open routes are strictly **localhost-only**.
- Android backups are disabled (`allowBackup="false"`), external URLs open outside the privileged WebView, and `StudioBridge` is strictly origin-gated.

## Troubleshooting
- **Home Wi-Fi can't find PC:** Check `http://192.168.1.6:8765/api/health` in mobile Chrome. Verify Windows Firewall allows TCP `8765` / UDP `8766` on `Private`, and that your router doesn't have AP/client isolation enabled.
- **Wrong PIN lockout (`429`):** Wait 60 seconds and re-enter your PIN.
- **WoL fails outside home:** Confirm Pi 5 relay `/health` responds over WireGuard and `STUDIO_WOL_BROADCAST` matches your subnet (e.g. `192.168.1.255`).
- **MiniMax H3 video errors:** Ensure portable ComfyUI is updated to `0.30+` for native `MiniMaxH3ImageToVideo` / `VAEDecodeAudio` nodes, and leave `auto_unload_ollama` enabled for 16 GB VRAM headroom.
