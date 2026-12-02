# Pending for v0.8.10

Post–**v0.8.9 lab flash** punch list. Shipping tag/ISO must be a **new** name
(`v0.8.10` / `StickLLM-v0.8.10.iso`) — never overwrite `v0.8.9` lab ISO
(`47d2d510…`) or shipped `v0.8.8` (`c5aa2305…`).

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.8.iso`** | N (shipped) · checksum `c5aa2305…` · not overwritten |
| **Local bake `StickLLM-v0.8.9.iso`** | Lab-flashed Lexar 2026-12-01 · `47d2d510…` · **not SHIPPED** · not overwritten |
| **Local bake `StickLLM-v0.8.10.iso`** | `E:\stickllm-build\out\v0.8.10\StickLLM-v0.8.10.iso` · `88e00ae64724a98804796f2c97ad5fe1fc09723d41cf67f16419352bb5292fac` · 9466605568 bytes · built 2026-12-01 11:17 PM ET · **not flashed, not tagged** |
| **This file** | Must-bake rows below are in that v0.8.10 ISO, including Agent Zero start (ISS-099 / AZ4 plus AZ1–AZ3). Not on the running stick until it is flashed. |

## Must bake

In the local v0.8.10 ISO above. Not flashed. Not a git tag. Squashfs check: every `/usr/local/bin/stickllm-*` is BOM-free with an LF shebang, `stickllm-agent` health subshell has no `local`, `stickllm-agent.service` is enabled with `ExecCondition=image-ready`, and the Agent Zero docker seed is at `/opt/stickllm/docker`.

| # | Item | Status | Notes |
|---|------|--------|-------|
| **SG5** | Delete clears a failed Strata download from the queue (ISS-109) | In tree + lab stick → bake v0.8.10 | Finished Inkling error jobs were rebuilt into the queue on every refresh. Delete dismisses that job id. A still-running download is cancelled. Lab @ 10.0.0.165 2026-12-01: Inkling-2-Mini SQ-20 removed, queue empty, Ornith stayed ready. |
| **SG4** | Inkling download does not unload the loaded model (ISS-108) | In tree + lab stick → bake v0.8.10 | Refuse before Strata install when the shape engine is missing. Loaded model stays up. |
| **SM2** | System monitor reads Strata tok/s (ISS-107) | In tree + lab stick → bake v0.8.10 | “peak 0 tok/s” was a missing llama.cpp gauge. Strata JSON `live.tok_s` feeds the same spark. |
| **SM1** | System monitor follows the Strata/NInfer unit (ISS-106) | In tree + lab stick → bake v0.8.10 | “Service inactive” was `stickllm-llama` parked while Strata served :8080. Card now reads the engine’s own unit. |
| **EU1** | Engine Delete + Update under Download and Set default (ISS-105) | In tree + lab stick → bake v0.8.10 | Four-button block per engine (Strata, NInfer, future). Delete requires typing `DELETE_ENGINE`. Update checks GitHub latest and downloads when the tag is newer. |
| **SG3** | Strata Models list is Strata-only on the machine and on Hugging Face (ISS-104) | In tree + lab stick → bake v0.8.10 | Active engine Strata: no GGUF catalog fallback; HF search `format=strata` keeps Ornith / Inkling / Qwen3.6; banner matches NInfer (“other GGUF stays under llama.cpp”). Lab hotfixed @ 10.0.0.165 2026-12-01. |
| **NM1** | System monitor network block (ISS-103) | In tree + lab stick → bake v0.8.10 | `/api/system` `network` section + per-interface monitor tile (Wi-Fi signal dBm/quality, state, IP, rx/tx rate, errors/drops, sparkline). `tests/test_monitor_network_103.py`. Lab hotfixed @ 10.0.0.165 (`/api/system` network section live; gateway restarted via `stickllm-ui`). |
| **PM1** | Disable PCIe ASPM + MT7921e hang fix (ISS-102) | In tree → bake v0.8.10 | `pcie_aspm=off` on all GRUB/ISOLINUX entries; `stickllm-pcie-pm` early-boot helper (`power/control=on` + `disable_aspm=Y`); `modprobe.d` `pcie_aspm policy=performance` + `mt7921e disable_aspm=1`. Lab live-tested (`lspci` ASPM Disabled, ping 0% loss). Ornith soak FAILED 2026-12-01 21:25 ET with these settings live and the RX 570 present, so this does NOT fix the lockup. With the RX 570 (x1 riser) disabled the download completed with no freeze, so the AMD GPU/riser is the prime suspect (keep PM1 as hardening only; ISS-102 open). |
| **SG2** | Strata Models Download/Load/Unload/Delete wired to Strata host :47831 (ISS-101) | In tree + lab stick → bake v0.8.10 | Control drives `/api/native` (install/load/remove/cancel/unload); SSD download dir; honest `:8080` 503; catalog rows from live Strata. Lab @ 10.0.0.165: `no_model` health, 40-row catalog, Ornith install started/resumed. **Live E2E passed 2026-12-01:** Ornith download, Load (3090 VRAM 142 MiB → 23.5 GiB), `:8080` 200 + chat, Unload (VRAM freed). Strata rejects generic llama.cpp GGUFs (19/19 SSD files) — catalog models only. Inkling-2-Mini has no engine in update feed. Reboot resets lab hotfixes. |
| **BP1** | StickApp Open browser page (ISS-100) | In tree + lab stick → bake v0.8.10 | Kiosk `/browser-pages/<token>/` + StickApp exact Programs `files_href`. Chown Programs to stickllm (files helper). No double `.html`. Lab dual-path animated Hello World OK @ 10.0.0.165. Test preview: https://test-stickapp-bp1-integrated.stickllm-com.pages.dev/app/ (not production). |
| **AZ4** | UTF-8 BOM + health-poller `local` + ISO build/smoke A0 gate (ISS-099) | In tree + lab stick → bake v0.8.10 | Shebang must start at byte 0; hotfix strips BOM; health `(…)` subshell must not use `local` under `set -e`. Hardened `docker-build-live.sh` (auto-strip BOM/CRLF + pre-bake `bash -n`/`py_compile`/A0 gate), `smoke-iso-verify.sh` (post-build squashfs check on all `/usr/local/bin/stickllm-*`, `stickllm-agent.service`, and A0 seed), `.gitattributes`, and `tests/test_overlay_integrity_099.py`. Lab Lexar @ 10.0.0.165 2026-12-01 (hotfix reapplied after reboot; A0 `running`, `:5099` 200). Not AZ1/AZ2/AZ3. |
| **VD1** | Delete corrupt / present-locked vault (ISS-096) | In tree + lab stick → bake v0.8.10 | find-vault lists non-LUKS; destroy/erase-setup + Settings/Setup UI can wipe damaged `stickllm-vault.img` without passcode; LUKS still requires pass. Lab Lexar @ 10.0.0.165 hotfixed 2026-12-01 (synthetic corrupt blob delete kept sibling `models/`). |
| **VS1** | Vault create shrink to free space (ISS-097) | In tree + lab stick → bake v0.8.10 | Default 32 GiB; if free &lt; requested, shrink to free − reserve; hard refuse only when too small for usable vault. No auto SPACE-OK past shortage. Lab Lexar hotfixed 2026-12-01. |
| **AZS1** | Move A0 to SSD free-space precheck (ISS-097) | In tree + lab stick → bake v0.8.10 | Refuse move before copy when SSD free &lt; seed need + headroom; clear UI error. Lab Lexar hotfixed 2026-12-01 (agent.py). |
| **VT1** | Vault create gateway timeout (ISS-098) | In tree + lab stick → bake v0.8.10 | Gateway `vault_setup`/`vault_create_file`/`vault_grow`/`vault_unlock`/`vault_attach`/`vault_use` → **1800 s**; control setup/grow → **1800 s**. Lab: create ~5 min; gateway 180 s → BrokenPipe on success JSON. Lexar @ 10.0.0.165 hotfixed 2026-12-01; working vault left intact. |

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
