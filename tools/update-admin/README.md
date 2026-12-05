# StickLLM Update Admin (local)

Localhost-only helper for Nink’s offline sign + publish flow (`docs/UPDATE-SHIP.md`, `scripts/ship-update.py`).

## Desktop launch (Nink’s PC)

Windows “Desktop” is OneDrive-redirected on this machine. Use:

`C:\Users\peter\OneDrive\Desktop\StickLLM-Update-Admin\Update-Admin.bat`

Or the Desktop shortcut **StickLLM Update Admin**.

It starts a Python stdlib server on **127.0.0.1:8765** and opens the browser. The Desktop folder is a thin launcher only; source of truth is this repo folder on local disk (`C:\Users\peter\stickllm-v0812-int-wt\tools\update-admin\`). Nothing secret is stored on the Desktop / OneDrive copy.

## Safety

- Binds **127.0.0.1 only** (no LAN listen).
- Seed file is read from the USB for signing only; never logged, never returned to the browser, never copied off the USB by this tool.
- Tokens are read from the local R2 token file at publish time only; never shown.
- Stable publish requires typing `PUBLISH-STABLE` (same guard as `scripts/publish-update.py`).

## Offline sign

Steps 1–2 (USB detect + sign/verify) work with no network. Publish needs the R2 token file and network.
