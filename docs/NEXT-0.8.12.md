# v0.8.12 — NEXT (not shipped)

Post-v0.8.11 work. Not in any ISO yet.

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **MP1** | One mode control + popup; Ephemeral locks the vault (ISS-127) | In tree → bake v0.8.12 | Tray shows the active mode as one item; click opens one popup (Ephemeral / Vault / Public). Vault: locked -> unlock form, unlocked -> lock. Ephemeral locks the vault. Hosted keys removed from Agent Zero outside Public; more cloud hosts blocked at egress. |
| **KY1** | Settings > API keys tab; central key store; HF token moved (ISS-128) | In tree → bake v0.8.12 | `stickllm_keystore.py`; keys in LUKS settings (0600) + vault mirror. Downloads, NInfer/Strata, Agent Zero and cloud config read it. HF field removed from Models. Passphrase gate deferred (hook only). |
| **KY2** | Remote write-only keys + two-way mode sync (ISS-129) | In tree → bake v0.8.12 | `/api/keys` over the mux and paired browser; reveal is kiosk-only. `stick_event` adds `vault_unlocked` and `source`; `session_mode_request` prompts the kiosk. See [STICKAPP-MODE-KEYS-CONTRACT.md](STICKAPP-MODE-KEYS-CONTRACT.md). |

## Needs hardware verification

Phone `/api/keys` through a real mux; vault lock on Ephemeral with live Agent Zero; A0 `.env` key push/removal across mode switches; egress block of cloud hosts outside Public; kiosk popup and unlock; 0600/0700 on the settings partition; `session_mode_request` prompt on the kiosk.

## Deferred

Vault-passphrase gate for the keys tab (hook: `KEYS_REQUIRE_PASSPHRASE`, `keys_gate()`, `keysGate()`).
