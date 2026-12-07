# v0.8.12 — NEXT (not shipped; SUPERSEDED by [NEXT-0.8.13.md](NEXT-0.8.13.md))

> **Retargeted to v0.8.13.** Nink set v0.8.13 as the next version; every row below that was still unshipped moved to
> [NEXT-0.8.13.md](NEXT-0.8.13.md), which is now the must-bake source of truth. Kept for history only.

Post-v0.8.11 work. Not in any ISO yet.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.11.iso`** | SHIPPED (N). Does **not** contain anything below. |
| **Branch `cursor/v0.8.12-integration`** | Integration of `vault-move-ssd-usb`, `kiosk-mode-popup-keys`, `direct-chat-restore`, plus StickApp contract gap closures. Not tagged, no ISO built. |
| **Any stick** | Nothing from this file is lab-hotfixed anywhere yet. |
| **This file** | Must-bake list for **v0.8.12** |

## Beta gate

- **ISS-135** blocks beta: first-boot registration is gated by one shared static token embedded in the image and must be replaced by per-stick owner-approved enrollment before any beta image (private operator note).

## Release blockers

- **BT1 / ISS-136**: A0 not starting after a locked-vault boot has recurred across versions. v0.8.12 must not ship without BT1 in the ISO **and** the hardware gate passed (locked boot, unlock after 60+ s, A0 healthy; see [HW-BOOT-CHECKLIST.md](HW-BOOT-CHECKLIST.md)).

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **BT1** | **RELEASE-BLOCKING.** A0 starts after locked-vault boot + late unlock (ISS-136) | In tree → bake v0.8.12 | `prepare_portable`/`sync_model` use `portable_root()` (ephemeral when locked); `stickllm-agent start` = `reset-failed` + `start`, 3-try bound. Tests: `tests/test_v0812_a0_boot_resilience.py`. Needs hardware gate. |
| **BT2** | exp-engine no crash-loop without model; StartLimit in `[Unit]` (ISS-137) | In tree → bake v0.8.12 | Serve exit 78 + `SuccessExitStatus`/`RestartPreventExitStatus`; also fixed `stickllm-sticklink-ensure-identity.service`. |
| **BT3** | Cheaper A0 start: no chmod on RO binds, single seed, After=usb (ISS-138) | In tree → bake v0.8.12 | See ISSUES ISS-138. |
| **BT4** | Locked boot: plugins/open-app token via `addon_root()`/`portable_root()` (ISS-139, Q1) | In tree → bake v0.8.12 | Part of BT1 gate. |
| **BT5** | Unlock restarts an ephemeral A0 onto the vault profile (ISS-140, Q2) | In tree → bake v0.8.12 | `/run/stickllm/agent-profile` marker. Part of BT1 gate. |
| **BT6** | Remove `403 vault_needed` + `desktop.js` locked-vault gates (ISS-141, Q3) | In tree → bake v0.8.12 | `ui/desktop.js` = overlay copy. |
| **BT7** | Serialize Vault → Ephemeral switch, no dockerd halt (ISS-142, Q4) | In tree → bake v0.8.12 | `vault lock --keep-dockerd`. Needs HW check. |
| **BT8** | `Restart=on-failure` for `stickllm-agent.service` (ISS-143, Q5) | In tree → bake v0.8.12 | Clean early exits don't loop. |
| **BT9** | Atomic `write_status()`; HTTP readiness instead of raw TCP `:5099` (ISS-144, Q6) | In tree → bake v0.8.12 | |
| **ST2** | Strata v0.2.24+/engine 0.1.72 flat tarball: `find_strata_engine_pack` + component install (ISS-146) | In tree + lab stick → bake v0.8.12 | Commit `0d78fa5`; hotfixed live on lab stick 2026-12-03; NOT in any ISO. |
| **BT10** | Sentinel-gated overlay +x repair (ISS-145, Q7) | In tree → bake v0.8.12 | Not-yet: R1–R4 supervisor redesign (out of scope). |
| **MP1** | One mode control + popup; Ephemeral locks the vault (ISS-127) | In tree → bake v0.8.12 | Tray shows the active mode as one item; click opens one popup (Ephemeral / Vault / Public). Vault: locked -> unlock form, unlocked -> lock. Ephemeral locks the vault. Hosted keys removed from Agent Zero outside Public; more cloud hosts blocked at egress. |
| **KY1** | Settings > API keys tab; central key store; HF token moved (ISS-128) | In tree → bake v0.8.12 | `stickllm_keystore.py`; keys in LUKS settings (0600) + vault mirror. Downloads, NInfer/Strata, Agent Zero and cloud config read it. HF field removed from Models. Passphrase gate deferred (hook only). |
| **KY2** | Remote write-only keys + two-way mode sync (ISS-129) | In tree → bake v0.8.12 | `/api/keys` over the mux and paired browser; reveal is kiosk-only. `stick_event` adds `vault_unlocked` and `source`; `session_mode_request` prompts the kiosk. See [STICKAPP-MODE-KEYS-CONTRACT.md](STICKAPP-MODE-KEYS-CONTRACT.md). |
| **VM1** | Move the vault to the SSD or to the USB (ISS-130) | In tree → bake v0.8.12 | Two choices only: Move vault to SSD, Move vault to USB. Logical copy (new LUKS blob + fresh ext4 + rsync, passphrase re-test) so exFAT is safe. Background job with progress + cancel (cancel refused once cutover starts). Atomic cutover with a journal; boot/unlock reconcile rolls back or finishes forward. Existing vault at the destination is renamed `.backup-<ts>` and replaced; old source blob kept as `.migrated-<ts>`. Never two live vaults. Passphrase on stdin only. USB-first creation untouched. Engine: `stickllm_vault_migrate.py`; tests: `tests/test_vault_migrate.py`. No sync / merge / delete handling (deferred). |
| **DC1** | Direct Chat restore + StickApp streaming & error contract (ISS-131) | In tree → bake v0.8.12 | Unified kiosk + StickApp Direct Chat (`/api/chat`, `/api/chat/status`, `/api/chat/stop`), stick-selected model, typed errors (`unsupported` 501, `busy` 409, `engine_unavailable` 503, `cloud_blocked_in_mode` 403), local-only Vault/Ephemeral, mid-reply mode/lock cancel + `session_mode` event, incremental `stick_event` / `http_chunk` streaming + `scripts/test-direct-chat-stream-lab.py`. See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **SM5** | StickApp mode state + Public confirm + Vault lock revocation (ISS-132) | In tree → bake v0.8.12 | `allowed_transitions`, `state` (`pending`/`confirmed`), `confirm_public: true` (`409 confirmation_required`), fresh chat on Public entry, `/api/keys` LLM validate/test blocked outside Public (`403 cloud_blocked_in_mode`), `stick_event` `vault_locked` + attachment revocation. See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **AT1** | Structured A0 attachments + Range downloads over StickLink (ISS-133) | In tree → bake v0.8.12 | Allowlisted (`png`, `jpg`, `pdf`, `pptx`, `xlsx`, `csv`) attachments registered from A0 polls + `/api/docs`, served via `/api/files/attachments/<id>[/content]` with `Range` (`206`/`416`) and open-time Vault-lock/mode enforcement (`423`/`403`). See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **UP1** | Read-only `/api/update/status` contract stub (ISS-134) | In tree → bake v0.8.12 | `GET /api/pair/status` `stick_version` + `api_capabilities`; `GET`/`HEAD /api/update/status` stub + `update_status` `stick_event`; write `/api/update/*` blocked over StickLink (`403 update_write_blocked`). See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **EN1** | Per-stick owner-approved enrollment; drop the shared lab provision token (ISS-135) | Agreed → implement | Blocks beta. Single-use code, new enroll endpoint, rate limit and removal of the old endpoint, token-free build, dev/lab switches off, production pairing path replacing `pair_qr_lab`. Detailed plan: private operator note (not in this repo). |

## Known limits (VM1)

- Models stored beside the vault (`<root>/models`) are not part of the blob and do not move.
- `.migrated-<ts>` and `.backup-<ts>` blobs are not deleted automatically; the user removes them after checking the moved vault.
- Needs a lab run on a real stick (SSD to USB, USB to SSD, existing destination, cancel, power-pull during copy) before it ships.

## Needs hardware verification

- **Release gate (BT1):** boot with the vault locked, wait 60+ s (A0 unit may fail/park), unlock the vault, confirm `systemctl is-active stickllm-agent` and `/api/health` + A0 `:5099` reach healthy without manual `reset-failed`; also confirm `stickllm-exp-engine` shows no restart loop with no NInfer model.

- Live Direct Chat token streaming timing over StickLink (`python3 scripts/test-direct-chat-stream-lab.py --stick https://10.0.0.165:8443 ...`) with a real loaded `:8080` model and live mode-switch cancellation mid-stream.
- End-to-end Vault lock/unlock + Agent Zero generated chart/pptx/xlsx attachment downloads over paired StickApp.
- Phone `/api/keys` through a real mux; vault lock on Ephemeral with live Agent Zero; A0 `.env` key push/removal across mode switches; egress block of cloud hosts outside Public; kiosk popup and unlock; 0600/0700 on the settings partition; `session_mode_request` prompt on the kiosk.
- Real stick vault move (SSD to USB, USB to SSD, existing destination, cancel, power-pull during copy).

## Deferred

Vault-passphrase gate for the keys tab (hook: `KEYS_REQUIRE_PASSPHRASE`, `keys_gate()`, `keysGate()`).

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
