# StickLLM

Bootable **Privacy AI USB** — plug in, boot a locked-down Debian live environment,
chat with a local LLM from the machine or a phone on the LAN. Nothing is written
to the USB or internal disks unless you explicitly approve a write.

**Local-only inference. No cloud.**

| | |
|---|---|
| Repo | [github.com/StickLLM/stickllm](https://github.com/StickLLM/stickllm) |
| Current image | **v0.8.29** — flash `StickLLM-v0.8.29.img.xz` (A/B + pre-expanded Agent Zero on Data); raw digests in [`checksums/v0.8.29.sha256`](checksums/v0.8.29.sha256) (img `fc337f0b…` / ISO `d468ebb7…`) |
| Update (OTA) | About → Updates on **stable** (min-from `0.8.16`) |
| Minimum hardware | **16 GB** system RAM · **8 GB** GPU · **64 GB or larger** USB |
| GPU backends | **AMD:** ROCm and Vulkan · **NVIDIA:** CUDA · **Intel GPU:** Vulkan |
| Tested hardware | NVIDIA: single / dual RTX 3090 · AMD: single RX 570 / RX 580 — [HARDWARE.md](docs/HARDWARE.md) |
| Lab profile | AMD desktop CPU · 32 GB RAM · NVIDIA RTX 3090 (24 GB) |
| X / Twitter | [@stickllm](https://x.com/stickllm) |
| Web | [stickllm.com](https://stickllm.com) |

---

## Get StickLLM (v0.8.29)

### Prefer: in-place update

Sticks already on **v0.8.16+** (A/B layout): unlock vault → connect network → **About → Updates → Check** → Install → reboot. Keeps vault and StickLink identity. See [docs/UPGRADE.md](docs/UPGRADE.md).

### Or: flash a new stick

**Consumer flash file:** `StickLLM-v0.8.29.img.xz` (**64 GB or larger** USB; 32 GB unsupported).

| | |
|---|---|
| Download | https://updates.stickllm.com/downloads/v0.8.29/StickLLM-v0.8.29.img.xz |
| SHA256SUMS | https://updates.stickllm.com/downloads/v0.8.29/SHA256SUMS |
| Listing | https://updates.stickllm.com/downloads/latest.json |
| xz sha256 | `e820604162e64212251a9f850448a3da4ec781bc21e8a47275e9baac9292b543` (~9.33 GiB) |
| Raw img sha256 | `fc337f0bb9c4c58736fde4fbb8ab8f816fe78248fd76940005c551080abe4470` ([`checksums/v0.8.29.sha256`](checksums/v0.8.29.sha256)) |

Rufus and balenaEtcher flash the **`.img.xz` without unpacking**. Full steps: [docs/FLASH.md](docs/FLASH.md) · Upgrade paths: [docs/UPGRADE.md](docs/UPGRADE.md).

**Windows:** [Rufus](https://rufus.ie/) → select **`StickLLM-v0.8.29.img.xz`** → **DD Image** → write.

**Linux:**

```bash
xzcat StickLLM-v0.8.29.img.xz | sudo dd of=/dev/sdX bs=16M status=progress conv=fsync
```

After flash, Windows often shows **no drive letter** — confirm with `Get-Disk`, not Explorer. Then boot: [docs/BOOT.md](docs/BOOT.md). First boot: vault/Wi‑Fi → Agent Zero opens from the pre-expanded Data seed → StickLink register or **transfer account** → pair phone.

Rolling window after GO-4: **N** = v0.8.29, **N-1** = v0.8.18 — [docs/RESTORE.md](docs/RESTORE.md).

### Verify (raw image)

```powershell
# After decompress, or stream:
# xz -dc StickLLM-v0.8.29.img.xz | sha256sum
(Get-FileHash .\StickLLM-v0.8.29.img -Algorithm SHA256).Hash
```

```bash
xz -dc StickLLM-v0.8.29.img.xz | sha256sum
# expect fc337f0bb9c4c58736fde4fbb8ab8f816fe78248fd76940005c551080abe4470
```

---

## What's in v0.8.29

Bake commit **`69495084`**. A/B image with **pre-expanded Agent Zero on Data** (A0PRE1 — skips long first-boot `docker load`), **prod** update key `prod-2026-12`, 6 GiB OS slots, 14 GiB Data flash (~26.75 GiB raw IMG). Lab + production OTA and new-stick Rufus `.img.xz` flash **PASS** (2026-12-14 America/Toronto). Full list: [CHANGELOG.md](CHANGELOG.md) Unreleased → v0.8.29 / [docs/NEXT-0.8.29.md](docs/NEXT-0.8.29.md).

## What's in v0.8.18 (N-1)

Previous public download N. ISO `StickLLM-v0.8.18-ab-source.iso` (`4d44e3c2…`) / img `859d2f47…` — [checksums/v0.8.18.sha256](checksums/v0.8.18.sha256). Restore: [docs/RESTORE.md](docs/RESTORE.md).

## What’s older

Older public ships (`v0.8.15`, `v0.8.6` …) may stay under their original names and checksums if still published; they are outside the N/N-1 rolling window and may be removed.

## Threat model (summary)

- Default session is **ephemeral** (RAM overlay; reboot clears chats/config).
- Inference is **local**; StickLLM web UI + pair code on LAN.
- **Persist config** and **Download model** require explicit confirmation.
- Optional encrypted SSD vault unlock from the UI (file blob; Find/Open existing after reflash) — [docs/VAULT.md](docs/VAULT.md).
- Local ≠ safe against LAN sniffers, GPU/firmware vendors, phones, or physical access.
- **Web / Tor / No internet** (taskbar Web, Settings → Network) applies to the **stick kiosk browser** and stick-local Chromium only. Paired phones and PCs on the LAN use their own network — StickLLM cannot force their traffic through Tor or offline. Details: [docs/WEB-MODE.md](docs/WEB-MODE.md).
- High-risk use: [docs/THREAT-MODEL.md](docs/THREAT-MODEL.md).

## Runtime (on the stick)

Set firmware to **boot the USB first** ([docs/BOOT.md](docs/BOOT.md)).

| Entry | What you get |
|---|---|
| **1 Server / Local** | On-stick browser (when display present) + LAN UI. Loopback needs no pair; phone/LAN uses pair code. |
| **2 Terminal** | Console or SSH — diagnose, `stickllm-wifi-setup`, `nvidia-smi`. SSH password is **random per boot**. |
| **3 Test - SSH Enabled** | Server / Local UI + SSH. Same random SSH password on READY. |

| Endpoint | Purpose |
|---|---|
| `http://<lan-ip>/` | Chat UI (pair code on LAN) |
| `http://127.0.0.1/` | Same UI on the stick (Local trusts loopback) |
| `http://<lan-ip>/v1/chat/completions` | **Not supported** — returns **410** for third-party clients (ISS-004). Use the StickLLM UI. |

Helpers on PATH: `stickllm-status`, `stickllm-persist`, `stickllm-download-model`, `stickllm-wifi-setup`.

## Troubleshooting

**Agent Zero shows “127.0.0.1 refused to connect” (or localhost won’t connect) the first time you open it.** Agent Zero may still be starting after setup. Prefer waiting on the **Open Agent Zero** / Starting panel until it opens by itself. If the window already shows that Chromium error: use **Reload** on the desktop (right‑click the StickLLM desk → **Reload**, or press **F5**), then open **Agent Zero** again. More detail: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

**About → Updates says Current Version but you know a newer release exists.** Usually no network (vault/Wi‑Fi). Fix connectivity and Check again — [docs/UPGRADE.md](docs/UPGRADE.md).

## Build from source (first-class)

Anyone can clone this repo and produce a bootable image. Prebuilt llama/CUDA
binaries are **not** in git — the scripts download models and compile
`llama-server` in Docker.

**Needs:** Docker Desktop (Linux containers), Bash (Git Bash on Windows),
**~40 GB** free disk, network. First bake often takes 1–3 hours.

```bash
git clone https://github.com/StickLLM/stickllm.git
cd stickllm
./scripts/verify-host.sh
./scripts/download-model.sh
./scripts/build-llama-server.sh
STICKLLM_VERSION=0.8.29 ./scripts/build.sh --kind release
# → out/v0.8.29/StickLLM-v0.8.29-ab-source.iso + StickLLM-v0.8.29.img
```

Windows (Git Bash):

```bash
"C:\Program Files\Git\bin\bash.exe" -lc "./scripts/build.sh --kind release"
```

Docs index: [docs/README.md](docs/README.md). Cold-start: [docs/BUILD.md](docs/BUILD.md). Release cut: [docs/RELEASE.md](docs/RELEASE.md) / [docs/RELEASE-PROCESS.md](docs/RELEASE-PROCESS.md).  
NInfer how-to: [docs/NINFER.md](docs/NINFER.md). USB layout: [docs/USB-LAYOUT.md](docs/USB-LAYOUT.md).  
Roadmap: [FEATURES.md](FEATURES.md). Bake list: [docs/NEXT-0.8.29.md](docs/NEXT-0.8.29.md). Vault: [docs/VAULT.md](docs/VAULT.md).  
Companion apps: [docs/APPS.md](docs/APPS.md). Troubleshooting: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## What’s public vs maintainer-only

| Artifact | Public? |
|---|---|
| **v0.8.29** `.img.xz` + [`checksums/v0.8.29.sha256`](checksums/v0.8.29.sha256) | Hash in git. Download on [R2](https://updates.stickllm.com/downloads/v0.8.29/) |
| **v0.8.18** (N-1) + [`checksums/v0.8.18.sha256`](checksums/v0.8.18.sha256) | Keep under its own name; do not overwrite |
| Git tags + checksum files in git | Yes |
| Older `StickLLM-v0.8.x.iso` / Drive-era ships | Leave names alone if kept; outside rolling window |
| Maintainer Windows Python flasher, ISO-READY gates, lab hardware notes | [docs/MAINTAINER.md](docs/MAINTAINER.md) |

Restore policy: [docs/RESTORE.md](docs/RESTORE.md).

## Maintainers

Dev loop, SSH iterate, release bake: [docs/DEV-WORKFLOW.md](docs/DEV-WORKFLOW.md).  
Maintainer flash / lab notes: [docs/MAINTAINER.md](docs/MAINTAINER.md).  
OS updates (signing, lab vs stable, lab test stick): [docs/UPDATE-SHIP.md](docs/UPDATE-SHIP.md) — one process, **Update Admin** on `main`, prod key `prod-2026-12`; key handling: [docs/UPDATE-SIGNING-KEY.md](docs/UPDATE-SIGNING-KEY.md).  
Contributing pointers: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

See repository license / NOTICE files as published with each release.
