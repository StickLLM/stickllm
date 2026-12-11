# StickLLM

Bootable **Privacy AI USB** — plug in, boot a locked-down Debian live environment,
chat with a local LLM from the machine or a phone on the LAN. Nothing is written
to the USB or internal disks unless you explicitly approve a write.

**Local-only inference. No cloud.**

| | |
|---|---|
| Repo | [github.com/StickLLM/stickllm](https://github.com/StickLLM/stickllm) |
| Current image | **v0.8.18** — `StickLLM-v0.8.18-ab-source.iso` (+ flash `.img`), hash in [`checksums/v0.8.18.sha256`](checksums/v0.8.18.sha256) (`4d44e3c2…` ISO / `859d2f47…` img) |
| GitHub Release | [v0.8.18](https://github.com/StickLLM/stickllm/releases/tag/v0.8.18) (download on R2; checksum in git) |
| Minimum hardware | **16 GB** system RAM · **8 GB** GPU |
| GPU backends | **AMD:** ROCm and Vulkan · **NVIDIA:** CUDA · **Intel GPU:** Vulkan |
| Tested hardware | NVIDIA: single / dual RTX 3090 · AMD: single RX 570 / RX 580 — [HARDWARE.md](docs/HARDWARE.md) |
| Lab profile | AMD desktop CPU · 32 GB RAM · NVIDIA RTX 3090 (24 GB) |
| X / Twitter | [@stickllm](https://x.com/stickllm) |
| Web | [stickllm.com](https://stickllm.com) |

---

## Get StickLLM (v0.8.18)

### 1. Download

Current ship is on **R2** (not Google Drive):

- Listing: https://updates.stickllm.com/downloads/latest.json  
- ISO: https://updates.stickllm.com/downloads/v0.8.18/StickLLM-v0.8.18-ab-source.iso  
- SHA256SUMS: https://updates.stickllm.com/downloads/v0.8.18/SHA256SUMS  

From **v0.8.16** the flashable product is also a partitioned **`.img`** (`StickLLM-v0.8.18.img`, sha `859d2f47…` in [`checksums/v0.8.18.sha256`](checksums/v0.8.18.sha256)). Prefer the **`.img`** for A/B sticks (64 GB+ USB); see [docs/FLASH.md](docs/FLASH.md).

Release notes: [GitHub Release v0.8.18](https://github.com/StickLLM/stickllm/releases/tag/v0.8.18).  
Hash of record is in this repo. Verify the file you download against it.

**Shipped image does not include** VS3 (capacity-aware vault default) or UPB1 (update progress bar) — those are in git on `main` for **v0.8.19**. The lab “0.8.19” relabel was a **test only**, not a public update.

Rolling window: **N** = v0.8.18, **N-1** = v0.8.15 (listed in `latest.json`) — see [docs/RESTORE.md](docs/RESTORE.md).

### 2. Verify checksum

[`checksums/v0.8.18.sha256`](checksums/v0.8.18.sha256) — ISO `4d44e3c2…b026`.

```powershell
(Get-FileHash .\StickLLM-v0.8.18-ab-source.iso -Algorithm SHA256).Hash
```

```bash
sha256sum StickLLM-v0.8.18-ab-source.iso
```

### 3. Flash to USB

Flashing **erases** the stick. Pick the correct disk. **64 GB or larger** for A/B images.

**Windows:** [Rufus](https://rufus.ie/) → select the **`.img`** (or ISO) → **DD Image** mode → write → **full readback**.

**Linux:**

```bash
sudo dd if=StickLLM-v0.8.18.img of=/dev/sdX bs=4M status=progress oflag=sync
sudo cmp -n "$(stat -c%s StickLLM-v0.8.18.img)" StickLLM-v0.8.18.img /dev/sdX
```

After an isohybrid flash, Windows often shows **no drive letter** — confirm with disk number / size (Get-Disk), not Explorer.

Full flash notes: [docs/FLASH.md](docs/FLASH.md). Then boot: [docs/BOOT.md](docs/BOOT.md).

---

## What's in v0.8.18

About / `stickllm.json` say **0.8.18** (bake commit `71d8480`). A/B partitioned image, **prod** update key `prod-2026-12`, 6 GiB OS slots on **new** flashes, ESP remount on Install (ESP1), VER2/STG1/SU2, llama.cpp **b13026**, Spark X2.6 default, StickLink production pairing. Full list: [CHANGELOG.md](CHANGELOG.md) §0.8.18.

**Not in this ship:** VS3, UPB1 (queued for v0.8.19). Lab allow-relabel “0.8.19” was mechanism test only.

## What's in v0.8.15 (N-1)

Previous downloads N-1 in `latest.json`. Artifact `StickLLM-v0.8.15.iso` — do not overwrite. Restore: [docs/RESTORE.md](docs/RESTORE.md).

## What’s older

Older public ships (`v0.8.6` … `v0.8.0`, `v0.4.2`, `v0.3.9`, …) may stay under their original names and checksums if still published; they are outside the N/N-1 rolling window and may be removed.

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

## Build from source (first-class)

Anyone can clone this repo and produce a bootable ISO. Prebuilt llama/CUDA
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
STICKLLM_VERSION=0.8.18 ./scripts/build.sh
# → out/v0.8.18/StickLLM-v0.8.18-ab-source.iso (+ A/B .img via STICKLLM_LAYOUT=ab)
# Exact published-ship tree: git checkout v0.8.18
# From v0.8.26 on, build.sh needs the image kind: ./scripts/build.sh --kind lab   (or --kind release)
```

Windows (Git Bash, v0.8.26+ tree):

```bash
"C:\Program Files\Git\bin\bash.exe" -lc "./scripts/build.sh --kind lab"
```

Docs index: [docs/README.md](docs/README.md). Cold-start: [docs/BUILD.md](docs/BUILD.md). Release process (maintainers, end to end): [docs/RELEASE-PROCESS.md](docs/RELEASE-PROCESS.md).  
NInfer how-to: [docs/NINFER.md](docs/NINFER.md). USB layout: [docs/USB-LAYOUT.md](docs/USB-LAYOUT.md).  
Roadmap: [FEATURES.md](FEATURES.md). Next bake: [docs/NEXT-0.8.19.md](docs/NEXT-0.8.19.md). Vault: [docs/VAULT.md](docs/VAULT.md).  
Companion apps: [docs/APPS.md](docs/APPS.md). Troubleshooting: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## What’s public vs maintainer-only

| Artifact | Public? |
|---|---|
| **v0.8.18** ISO + [`checksums/v0.8.18.sha256`](checksums/v0.8.18.sha256) | Hash in git. Download on [R2](https://updates.stickllm.com/downloads/v0.8.18/) (`latest.json`) |
| **v0.8.15** (N-1 in `latest.json`) + [`checksums/v0.8.15.sha256`](checksums/v0.8.15.sha256) | Keep under its own name; do not overwrite |
| Git tags `v0.8.18`, `v0.8.15`, … + checksum files in git | Yes |
| Older `StickLLM-v0.8.x.iso` / Drive-era ships | Leave names alone if kept; outside rolling window |
| `out/v0.3.0/…` apiready ISO | **No** — local/maintainer restore only |
| Maintainer Windows Python flasher, ISO-READY gates, lab hardware notes | [docs/MAINTAINER.md](docs/MAINTAINER.md) |

Restore policy: [docs/RESTORE.md](docs/RESTORE.md).

## Maintainers

Dev loop, SSH iterate, release bake: [docs/DEV-WORKFLOW.md](docs/DEV-WORKFLOW.md).  
Maintainer flash / lab notes: [docs/MAINTAINER.md](docs/MAINTAINER.md).  
OS updates (signing, lab vs stable, lab test stick): [docs/UPDATE-SHIP.md](docs/UPDATE-SHIP.md) — one process, **Update Admin** on `main`, prod key `prod-2026-12`; key handling: [docs/UPDATE-SIGNING-KEY.md](docs/UPDATE-SIGNING-KEY.md).  
Lab line: **v0.8.25** (tag `v0.8.25`) is on the **lab** update channel only and passed the 0.8.18 → 0.8.25 update test; it is not a public download.  
Contributing pointers: [CONTRIBUTING.md](CONTRIBUTING.md).

## Folder layout

```
stickllm/
├── config/profiles/amd-rtx3090.toml   # sole supported host profile
├── docs/                              # index: docs/README.md (flash, boot, build, …)
├── FEATURES.md                        # working vs planned
├── ISSUES.md                          # open product/bug log
├── ui/                                # StickLLM chat UI (HTTP :80)
├── overlay/                           # files copied into the live rootfs
├── live-build/                        # Debian live-build hooks & package lists
├── scripts/                           # build, model fetch, flash helpers
├── checksums/                         # published ISO digests (in git)
├── models/                            # GGUF cache (not in git)
└── out/                               # ISO output (not in git)
```

## License

StickLLM's own code is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE)
(`PolyForm-Noncommercial-1.0.0`): free for personal and other noncommercial use.
Commercial use, including selling devices that ship with StickLLM or offering paid
services based on it, needs a separate commercial license from Nink Inc. Contact via
GitHub: [github.com/StickLLM](https://github.com/StickLLM).

Bundled and downloaded third-party components (Debian/Linux, llama.cpp, Agent Zero,
NVIDIA drivers, model weights, companion apps, etc.) remain under their own licenses.
The baked default model, Spark X2.6 4B Q8_0 by XHToken / SparkLLM Team, is Apache-2.0
(Copyright 2026 XHToken), shipped unmodified with its licence text; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [licenses/](licenses/).

## StickLink

Rendezvous/signalling server source is private ([StickLLM/sticklink](https://github.com/StickLLM/sticklink)). Prior full monorepo history is private (StickLLM/stickllm-archive).
