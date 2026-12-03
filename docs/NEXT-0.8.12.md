# v0.8.12 — NEXT (not shipped)

Post-v0.8.11 work. Not in any ISO yet.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.11.iso`** | SHIPPED (N). Does **not** contain anything below. |
| **Branch `cursor/v0.8.12-integration`** | Integration of `vault-move-ssd-usb`, `kiosk-mode-popup-keys`, `direct-chat-restore`, plus StickApp contract gap closures. Not tagged, no ISO built. |
| **Any stick** | Nothing from this file is lab-hotfixed anywhere yet. |
| **This file** | Must-bake list for **v0.8.12** |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **MP1** | One mode control + popup; Ephemeral locks the vault (ISS-127) | In tree → bake v0.8.12 | Tray shows the active mode as one item; click opens one popup (Ephemeral / Vault / Public). Vault: locked -> unlock form, unlocked -> lock. Ephemeral locks the vault. Hosted keys removed from Agent Zero outside Public; more cloud hosts blocked at egress. |
| **KY1** | Settings > API keys tab; central key store; HF token moved (ISS-128) | In tree → bake v0.8.12 | `stickllm_keystore.py`; keys in LUKS settings (0600) + vault mirror. Downloads, NInfer/Strata, Agent Zero and cloud config read it. HF field removed from Models. Passphrase gate deferred (hook only). |
| **KY2** | Remote write-only keys + two-way mode sync (ISS-129) | In tree → bake v0.8.12 | `/api/keys` over the mux and paired browser; reveal is kiosk-only. `stick_event` adds `vault_unlocked` and `source`; `session_mode_request` prompts the kiosk. See [STICKAPP-MODE-KEYS-CONTRACT.md](STICKAPP-MODE-KEYS-CONTRACT.md). |
| **VM1** | Move the vault to the SSD or to the USB (ISS-130) | In tree → bake v0.8.12 | Two choices only: Move vault to SSD, Move vault to USB. Logical copy (new LUKS blob + fresh ext4 + rsync, passphrase re-test) so exFAT is safe. Background job with progress + cancel (cancel refused once cutover starts). Atomic cutover with a journal; boot/unlock reconcile rolls back or finishes forward. Existing vault at the destination is renamed `.backup-<ts>` and replaced; old source blob kept as `.migrated-<ts>`. Never two live vaults. Passphrase on stdin only. USB-first creation untouched. Engine: `stickllm_vault_migrate.py`; tests: `tests/test_vault_migrate.py`. No sync / merge / delete handling (deferred). |

## Known limits (VM1)

- Models stored beside the vault (`<root>/models`) are not part of the blob and do not move.
- `.migrated-<ts>` and `.backup-<ts>` blobs are not deleted automatically; the user removes them after checking the moved vault.
- Needs a lab run on a real stick (SSD to USB, USB to SSD, existing destination, cancel, power-pull during copy) before it ships.

## Needs hardware verification

- Phone `/api/keys` through a real mux; vault lock on Ephemeral with live Agent Zero; A0 `.env` key push/removal across mode switches; egress block of cloud hosts outside Public; kiosk popup and unlock; 0600/0700 on the settings partition; `session_mode_request` prompt on the kiosk.
- Real stick vault move (SSD to USB, USB to SSD, existing destination, cancel, power-pull during copy).

## Deferred

Vault-passphrase gate for the keys tab (hook: `KEYS_REQUIRE_PASSPHRASE`, `keys_gate()`, `keysGate()`).

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
