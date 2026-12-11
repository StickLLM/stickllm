# NEXT — v0.8.26

**Status:** Open. v0.8.25 is a lab bake on `main` (tag `v0.8.25`); nothing below is in an ISO yet.

## Must bake

| ID | Item | Status |
|----|------|--------|
| SIGN1 | One update-signing process: Update Admin on `main` with slot guard (ISO = IMG OS-A), key guard (seed = image key), release-only stable, min-from 0.8.16, post-sign verify, seed-path confirmation before any read; launcher pinned to a clean current `main` (ISS-297) | In tree → bake v0.8.26 (maintainer tool + docs; no image change) |
| UA4 | Update Admin step 2: live read-only bake-folder check (`/api/check-bake`, file existence only): "Found: <IMG>, <ISO>" or exactly what is missing; stale out/-tar error dropped (ISS-297; `tests/test_update_admin_bake_check.py`) | In tree → bake v0.8.26 (maintainer tool; no image change) |
| SEEDWIPE1 | Seed copies wiped consistently: one `bytearray` from `read_seed()` passed through signing and zeroed once; `/api/sign` no longer keeps plain `bytes` (ISS-298) | Agreed → implement |

## Truth table

| Item | Proven | Needs Nink |
|------|--------|------------|
| SIGN1 | Unit tests (`tests/test_update_signing_guards.py`); slot guard run on the real v0.8.25 bake without a seed (ISO + IMG match checksums; slot = OS-A; image key `prod-2026-12`; build kind `lab`); launcher refuses a non-`main` branch and a dirty `main` | Confirm the path; create the `main` worktree and repoint the Desktop shortcut; first real signing with the USB |

## Deferred from v0.8.25 hardware run

FIX-LIST items 33–35 (not started; Nink said do not fix them yet).
