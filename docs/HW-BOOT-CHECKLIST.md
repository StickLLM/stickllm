# Hardware boot checklist (after QEMU PASS)

QEMU with user-net hostfwd proves **guest userspace network + gateway bind on :80**.
It does **not** prove real NIC drivers, Wi‑Fi association, or NVIDIA GPU load.

## Before flash

1. `out/ISO-READY.txt` must contain `SCREENSHOT_PROOF=PASS` (and hostfwd/UI proof lines as applicable).
2. Listed `SCREENSHOT_PATH` / `SCREENSHOT_PATHS` PNG files must exist and have been reviewed.
3. If `out/ISO-NOT-READY.txt` exists → do not flash.
4. Flash a spare stick only. Prefer current **N** (**v0.8.8**); never flash **v0.3.5** (truncated).
   Never overwrite Drive **v0.8.8** / **v0.8.7** (or other published names) with a
   different digest under the same name. On Windows use
   `out/safe-flash-samsung-auth.py` or Rufus DD (see [FLASH.md](FLASH.md)).

## On real hardware

### Term / Server

1. HDMI shows network loading until a LAN IP exists, then **READY** + pair + URL.
2. From another device: open `http://IP/` and `/api/health`.
3. `nvidia-persistenced` must not dominate as a fatal FAILED (optional daemon).

### Local (checkpoint ISO)

1. Cage + Chromium paints the chat UI on the **NVIDIA** monitor.
2. USB keyboard types in the kiosk (DRM + libinput).
3. Screenshot / eyeball proof beats serial breadcrumbs.

### Release gate: locked boot, late unlock (ISS-136, blocks release)

1. Boot with the vault **locked** (do not unlock). Wait **60+ seconds**.
2. `systemctl status stickllm-agent` must not be crash-looping on "settings partition is not mounted"; `systemctl status stickllm-exp-engine` must not restart-loop without a NInfer model.
3. Unlock the vault. Without any manual `reset-failed`, A0 must reach healthy: `systemctl is-active stickllm-agent` is `active`, `curl -fsS http://127.0.0.1:5099/api/health` answers, `/run/stickllm/agent-start.log` has no "repeated too quickly".
4. Repeat once with unlock **inside** the first 30 s.

## In-guest proof (tty2 / SSH)

```bash
nmcli -t -f DEVICE,TYPE,STATE device
ip -4 -o addr show scope global
ss -lntp | grep -E ':80\b'
curl -fsS http://127.0.0.1/api/health
curl -fsS "http://$(hostname -I | awk '{print $1}')/api/health"
```

## Not covered by QEMU

- Real Ethernet/Wi‑Fi PHY drivers and DHCP on your LAN
- NVIDIA modules, CUDA, llama VRAM load
- Local DRM + keyboard on real HDMI
- Phone browser UX on real Wi‑Fi
