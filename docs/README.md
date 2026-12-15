# StickLLM docs

**Current ship:** **v0.8.29** ([`checksums/v0.8.29.sha256`](../checksums/v0.8.29.sha256) → img `fc337f0b…`, ISO `d468ebb7…`; consumer flash **`.img.xz`** sha `e8206041…`) · R2 `https://updates.stickllm.com/downloads/v0.8.29/` · OTA on **stable**  
**N-1:** **v0.8.18** ([`checksums/v0.8.18.sha256`](../checksums/v0.8.18.sha256))  
**Proven:** lab OTA 0.8.24→0.8.29 · prod OTA 0.8.25→0.8.29 · new-stick Rufus `.img.xz` flash + A0 + StickLink transfer · **Next bake list:** [NEXT-0.8.29.md](NEXT-0.8.29.md) · Updates/signing: [UPDATE-SHIP.md](UPDATE-SHIP.md)  
Front door: [README.md](../README.md) · Features: [FEATURES.md](../FEATURES.md) · Changelog: [CHANGELOG.md](../CHANGELOG.md)

## Start here

| Doc | Use |
|-----|-----|
| [FLASH.md](FLASH.md) | Rufus DD / Etcher / `xzcat\|dd` — prefer `.img.xz` (64 GB+); full readback for lab |
| [UPGRADE.md](UPGRADE.md) | In-place About→Updates **or** reflash `.img.xz` + StickLink transfer |
| [BOOT.md](BOOT.md) | Boot menu, Secure Boot off, SSH modes |
| [RESTORE.md](RESTORE.md) | N / N-1 rolling window |
| [HARDWARE.md](HARDWARE.md) | Minimum + tested GPUs |
| [VAULT.md](VAULT.md) | Passcode, settings partition, recovery |
| [USB-LAYOUT.md](USB-LAYOUT.md) | One stick vs dual USB / DATA + settings |
| [NINFER.md](NINFER.md) | Set default → download → Load (NInfer how-to) |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Common kiosk / A0 / pair issues |

## Build & maintain

| Doc | Use |
|-----|-----|
| [BUILD.md](BUILD.md) | Host tools → `STICKLLM_VERSION=… ./scripts/build.sh` |
| [RELEASE.md](RELEASE.md) | Cut checklist: bake → checksum → R2 downloads → docs |
| [RELEASE-NOTES-0.8.29.md](RELEASE-NOTES-0.8.29.md) | GitHub Release / website download blurb for v0.8.29 |
| [RELEASE-NOTES-0.8.27.md](RELEASE-NOTES-0.8.27.md) | v0.8.27 release notes draft (GitHub Release text, known limits) |
| [DEV-WORKFLOW.md](DEV-WORKFLOW.md) | Hotfix loop, product vs A0 fork |
| [MAINTAINER.md](MAINTAINER.md) | Lab flash / integrity / not for end users |
| [ESP1-HOTFIX-0.8.17.md](ESP1-HOTFIX-0.8.17.md) | Stock 0.8.17 Errno 30 / ESP remount; 0.8.18 forward; morning checklist |
| [NEXT-0.8.18.md](NEXT-0.8.18.md) | **SHIPPED** v0.8.18 |
| [NEXT-0.8.19.md](NEXT-0.8.19.md) | Next bake: VS3, UPB1; HC1 decision |
| [StickLLM-USB-Upgrade-Review-v3.pdf](StickLLM-USB-Upgrade-Review-v3.pdf) | Engineering review deck (v3: vault wording; regenerate via `scripts/gen-usb-upgrade-review-pdf.py`) |
| [UPDATE-SHIP.md](UPDATE-SHIP.md) | The one update-signing process (Update Admin on `main`), lab vs stable, lab test stick + SSH login by version |
| [UPDATE-SIGNING-KEY.md](UPDATE-SIGNING-KEY.md) | Production update key `prod-2026-12`: creation, storage, hand-over |
| [MODELS.md](MODELS.md) | Baked vs catalog models |
| [CHANGE-DEFAULT-MODEL.md](CHANGE-DEFAULT-MODEL.md) | Runbook: everything to change (and verify) when the default model changes; verified-default gate |
| [DEBIAN13-EXPERIMENTAL.md](DEBIAN13-EXPERIMENTAL.md) | Experimental tab / NInfer / unlocks |
| [CONTRIBUTING.md](../CONTRIBUTING.md) | PR / ship rules |

## Product areas

| Doc | Use |
|-----|-----|
| [APPS.md](APPS.md) | Apps page catalog + Agent Zero install path |
| [ARCHITECTURE-AGENTZERO.md](ARCHITECTURE-AGENTZERO.md) | Ports, Docker data-root, open_app |
| [A0-CHAIN-RCA-0.8.29.md](A0-CHAIN-RCA-0.8.29.md) | Lab twin A0 chain RCA (A0SYM1→A0SUP1) + bake boot gate |
| [sticklink/README.md](sticklink/README.md) | StickLink is closed-source / commercial |
| [WIFI-PAIR-WP1.md](WIFI-PAIR-WP1.md) | Zero-identity StickApp Wi‑Fi pair (`#wp1:`) — ISS-204 / WP1 |
| [WEB-MODE.md](WEB-MODE.md) | Internet / Tor / No internet |
| [CHATS.md](CHATS.md) | Chat persistence |
| [UI-PHONE.md](UI-PHONE.md) | Phone UI notes |
| [THREAT-MODEL.md](THREAT-MODEL.md) | Threat model (security work parked) |
| [VERIFIED.md](VERIFIED.md) | Hash-pinned add-on digests |

## Bake / issue tracking

| Doc | Use |
|-----|-----|
| [NEXT-0.8.29.md](NEXT-0.8.29.md) | Must-bake for current next ISO (source of truth) |
| [ISSUES.md](../ISSUES.md) | Open ISS ids |
| [NEXT-0.8.19.md](NEXT-0.8.19.md) | Historical punch list (shipped line) |
| [NEXT-0.8.18.md](NEXT-0.8.18.md) … [NEXT-0.8.3.md](NEXT-0.8.3.md) | **SHIPPED** historical punch lists — do not treat as current |
| [HOTFIX-AFTER-STICK-SWAP.md](HOTFIX-AFTER-STICK-SWAP.md) | Historical live hotfix table (v0.8.2 era) |
| [BASELINE-v0.2.md](BASELINE-v0.2.md) | Retired early baseline (not a restore slot) |

## Historical / archive

| Doc | Use |
|-----|-----|
| [CURSOR-HISTORY-agentzero.md](CURSOR-HISTORY-agentzero.md) | What was already built on the A0 fork line |
| [PLUGIN-REVIEWS.md](PLUGIN-REVIEWS.md) | Old plugin allowlist notes |
| [legal/AGENT-ZERO-LOGO.md](legal/AGENT-ZERO-LOGO.md) | Logo attribution |
