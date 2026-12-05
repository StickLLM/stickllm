# StickLLM Update Admin (local)

Localhost-only helper for Nink’s offline sign + publish flow (`docs/UPDATE-SHIP.md`, `scripts/ship-update.py`).

## Desktop launch (Nink’s PC)

Folder on the Desktop:

`C:\Users\peter\Desktop\StickLLM-Update-Admin\`

Double-click **`Update-Admin.bat`**. It starts a Python stdlib server on **127.0.0.1:8765** and opens the browser.

Source of truth in the repo: `tools/update-admin/` (this folder). The Desktop copy is a thin launcher that points at the worktree.

## Safety

- Binds **127.0.0.1 only** (no LAN listen).
- Seed file is read from the USB for signing only; never logged, never returned to the browser, never copied off the USB by this tool.
- Tokens are read from the local R2 token file at publish time only; never shown.
- Stable publish requires typing `PUBLISH-STABLE` (same guard as `scripts/publish-update.py`).

## Offline sign

Steps 1–2 (USB detect + sign/verify) work with no network. Publish needs the R2 token file and network.
