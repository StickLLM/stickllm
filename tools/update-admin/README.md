# StickLLM Update Admin (local)

The one signing + publish process for StickLLM OS updates. Full steps, checks and rules: [docs/UPDATE-SHIP.md](../../docs/UPDATE-SHIP.md).

## Canonical copy and launch

- Source of truth: this folder on `main`, in a local-disk worktree on `main` used only for signing (proposed `C:\Users\peter\stickllm-main-wt`). Not OneDrive.
- The Desktop shortcut **StickLLM Update Admin** points straight at this folder's `Update-Admin.bat`. The Desktop holds no copy, so there is nothing to drift.
- `Update-Admin.bat` runs the checkout it lives in (no hard-coded path) and refuses to start unless that checkout is on `main`, has no local changes under `scripts/ tools/ overlay/ checksums/`, and is not behind GitHub `main`. Lab testing from a branch: set `STICKLLM_ADMIN_ANY_BRANCH=1` first (never for a real release).
- **Network at launch:** to check "not behind", the bat runs `git fetch -q origin main` (read-only: it updates `origin/main` and never pulls, merges or changes files). Offline, it prints a warning and starts anyway against the last fetched `origin/main`. Update it with `git -C <main worktree> pull --ff-only`, by hand, when the bat says so.

## Key file confirmation

When the page finds the seed file itself (the remembered path, or a scan of removable drives for `update-signing-seed.bin`), it shows the exact path and reads **nothing** until you click **Use this key file**. Only that exact path is confirmed; a new or changed path (other USB, other drive letter) asks again. Every read of the seed goes through one gated function (`read_seed` in `server.py`; test `tests/test_update_admin_seed_confirm.py`).
- Server: Python stdlib on **127.0.0.1:8765**; it opens the browser.

## What one "Sign and publish" does

1. ISO + IMG in the bake folder match `checksums/vX.Y.Z.sha256`.
2. Slot guard: `live/*` from the ISO equals `SLOT-MANIFEST` on the IMG's OS-A partition.
3. VER2: version label equals the squashfs `stickllm.json`.
4. Stable only: the image's build kind is `release`.
5. Key guard: the USB seed is the key baked in the image (`update-pubkey.json`).
6. Sign with min-from **0.8.16** (never the published version).
7. Verify after signing (signature with the image key, payload, tar hash, stick read-back, equals OS-A, tamper and other-key rejection).
8. Publish dry-run. Upload happens only after **Yes, publish**.

## Safety

- Binds **127.0.0.1 only** (no LAN listen).
- The seed is read from the USB for signing only, cleared after use, never logged, never returned to the browser, never copied off the USB. Only the seed's *path* is remembered (`%LOCALAPPDATA%\StickLLM\update-admin.json`).
- The R2 token is read from the local token file at publish time only; never shown.
- Stable publish needs the explicit confirm (same `PUBLISH-STABLE` guard as `scripts/publish-update.py`), and never overwrites a published file.

## Break-glass

After the USB key is confirmed (step 1), the **Break-glass** panel mints a short-lived grant with the **same** `read_seed` path used for update signing (no separate signing wrapper; seed never leaves the USB and is never logged).

1. Enter stick-id (`/etc/machine-id`), stick version, build-kind (`lab` / `release`), action (`root_shell_boxed`, `install_allowlisted_file`, or `run_named_maintenance`), and TTL (defaults: token 900 s, shell 300 s).
2. **Sign break-glass grant** writes `grant.json` (default `D:\stickllm-build\grant.json`) and shows the exact `scp` / `sudo -n /usr/local/sbin/stickllm-break-glass redeem …` steps, plus the lab one-shot `scripts/lab/a0-break-glass-repair.ps1` when present.
3. Each issue is appended to `%LOCALAPPDATA%\StickLLM\break-glass-grants.log` (stick-id, action, ttl, time, key_id only — no seed, no signature).

Security model unchanged: stick verifies against baked `update-pubkey.json`; redeem still needs the signed grant. See [docs/design/BREAK-GLASS-GRANT.md](../../docs/design/BREAK-GLASS-GRANT.md).

## Offline sign

Steps 1–7 need no network. Publish needs the R2 token file and network.
