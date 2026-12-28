# Ibrahim's Studio — Android Companion App (WireGuard + Auto-Discovery)

Use your RTX 5080 PC from anywhere (safely over **WireGuard** — never expose port `8765` to the open internet!).

## Option A — Instant Android PWA (Works Today, Zero Build!)
1. On your PC, open **Ibrahim's Studio → Settings → Android Companion / Remote Access (WireGuard)**:
   - Enable **Remote Mode**
   - Set a strong **Studio PIN**
   - Save & restart Studio.
2. Connect your Android phone to your **WireGuard VPN** (or be on your home Wi-Fi).
3. On Android Chrome, open `http://<YOUR-PC-LAN-OR-WIREGUARD-IP>:8765/mobile`, enter your PIN, tap **⋮ → Add to Home screen**.
   - Snap photos of buildings/monuments/streets right from your camera and tap **Make 3D**, **Animate**, or **Use as Ref**!

## Option B — Native Android APK with Home Wi-Fi Auto-Discovery & Wake-on-LAN
Open `mobile/android/` in **Android Studio** (or build with Gradle) and install `app-debug.apk` onto your phone.
- On **home Wi-Fi**, the app **automatically finds and connects** to your PC (UDP port `8766`) — zero manual IP needed!
- Tap **⚙** to set your **Studio PIN**, **MAC Address** (WoL), and optional **PC / WireGuard IP** (e.g. `192.168.1.6` or your WireGuard tunnel IP) for outside-home access.
- Tap **⚡ Wake PC** → sends a real UDP **Wake-on-LAN** magic packet, waits for your PC to boot, auto-starts **Ollama** and **ComfyUI**, and drops you straight into the Chat interface!

### BIOS / Windows Checklist for Wake-on-LAN
1. In Motherboard BIOS: enable **Wake on LAN / Power On by PCI-E**.
2. In Windows **Device Manager → Network Adapters → your Ethernet adapter → Power Management**: enable **Allow this device to wake the computer** & **Only allow a magic packet**.
3. Over WireGuard (away from home), Wake-on-LAN broadcast packets work best via your **always-on Raspberry Pi 5** or router on your home LAN (`192.168.1.255`).
