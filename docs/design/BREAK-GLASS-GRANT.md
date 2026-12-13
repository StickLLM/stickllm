# Break-glass grant

**Status:** Implemented in tree → bake v0.8.28 (ISS-318 / BG1). Not in a shipping ISO yet.  
**Date:** 2026-12-11 (America/Toronto)  
**Trigger:** Lab stick `10.0.0.165` (v0.8.27 lab) — filled qwengine pin could not be installed. `stickllm-test` has no password-sudo outside a fixed NOPASSWD list; `stickllm-hotfix` is not on that list; release images have no maintenance SSH; there is no shared root password by design.

## Decisions (Nink-approved)

| Decision | Choice |
|---|---|
| **stick_id** | `/etc/machine-id` (trimmed). Shown in kiosk Settings → About and `stickllm-break-glass --stick-id` / `--help` so Nink can type it into the signer. |
| **Lab enablement** | Enabled when `stickllm.ssh` on cmdline **or** `etc/stickllm/break-glass-enabled` exists. Lab bakes create the empty flag file (`docker-build-live.sh` when `KIND=lab`). |
| **Release enablement** | **Default OFF.** Enabled only if `etc/stickllm/break-glass-enabled` is present **or** cmdline `stickllm.breakglass=1`. Release bakes do **not** ship the flag. |
| **v1 actions** | `install_allowlisted_file` (only `/usr/local/lib/stickllm-qwengine.pin`, PINHF1 validation, stage at `/tmp/stickllm-break-glass/stickllm-qwengine.pin`); `run_named_maintenance` (only `stickllm-hotfix` with `SRC=/tmp/stickllm-hotfix`); `root_shell_boxed` (`ttl_seconds` ≤ remaining token TTL, max 900). |
| **F10** | Stays. Grants do not replace test-mode SSH. |
| **Verify** | Baked `/usr/local/share/stickllm/update-pubkey.json` via existing `stickllm_ed25519` + `stickllm_updater.canonical` (same as livepatch). No new signing crypto. |
| **UX v1** | CLI redeem is enough; About shows `stick_id`. No kiosk paste dialog in v1. |

## In tree

| Piece | Path |
|---|---|
| Library | `overlay/usr/local/lib/stickllm_break_glass.py` |
| Stick helper (root) | `overlay/usr/local/sbin/stickllm-break-glass` |
| Signer | `scripts/sign-break-glass.py --seed-file <outside repo>` (mirrors `sign-livepatch.py`; never prints seed) |
| Lab flag | `etc/stickllm/break-glass-enabled` (empty; lab only) |
| Nonce store | `/var/lib/stickllm/break-glass/used/<nonce>` |
| Log | `/var/log/stickllm-break-glass.log` |
| Token kind | `stickllm-break-glass-v1` |
| Tests | `tests/test_break_glass.py` |

### Twin vs release diff

Lab vs release squashfs already differs on SSH / sudoers / `build-kind` / `release-no-maintenance-ssh`. **Known addition:** lab has empty `etc/stickllm/break-glass-enabled`; release does not. Document that in twin-diff allow-lists when comparing.

### Redeem (lab SSH example)

```bash
# On stick (as anyone who can read machine-id):
stickllm-break-glass --stick-id

# Offline (Nink USB seed):
python scripts/sign-break-glass.py --seed-file /path/on/usb/update-signing-seed.bin \
  --stick-id <id> --version 0.8.28 --build-kind lab \
  --action install_allowlisted_file \
  --arg path=/usr/local/lib/stickllm-qwengine.pin \
  --out /tmp/grant.json

# Stage pin, then redeem over lab SSH (test-mode sudoers, ISS-322 / BG2):
mkdir -p /tmp/stickllm-break-glass
cp stickllm-qwengine.pin /tmp/stickllm-break-glass/
sudo -n stickllm-break-glass redeem /tmp/grant.json
```

Lab `stickllm.ssh` boots write NOPASSWD for `/usr/local/sbin/stickllm-break-glass` only (not `stickllm-hotfix`, not `ALL`). The **signed grant** remains the privilege boundary. Release images never install test-mode sudoers.

### Lab helper: A0SYM1 one-shot repair (maintainer PC)

For the v0.8.29 lab twin empty-`overlay2/l` case (ISS-337), Nink can run a single PowerShell script that signs a fresh `root_shell_boxed` grant, scps it, redeems with the **exact** NOPASSWD form `sudo -n /usr/local/sbin/stickllm-break-glass redeem …` (do not insert `env` — that misses the sudoers rule), feeds repair commands on stdin to the root `bash -i`, and prints `:5099` / `l` counts. Password is typed once via `Read-Host` (SSH askpass); the signing seed is never printed.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File D:\stickllm-build\a0-break-glass-repair.ps1
```

Repo copy (same script): `scripts/lab/a0-break-glass-repair.ps1`. Requires USB seed at `G:\stickllm-update-key-prod-2026-12\update-signing-seed.bin` (change only the drive letter if needed) and host files under `out/stick-repair-overlay2-l.sh` + `out/a0-overlay2-l-fix.tgz`.

## 1. Goal

Give **only Nink** a way to perform a narrow, audited maintenance action on a specific stick for a few minutes, without:
- a shared root password baked into every ISO,
- widening everyday test-mode sudoers beyond the break-glass helper invoke,
- inventing a new signing key or a one-off wrapper around Update Admin.

## 2. Token (normative)

```text
kind        = "stickllm-break-glass-v1"
key_id      = same id as update-pubkey.json
stick_id    = /etc/machine-id (trimmed)
version     = stick’s StickLLM version
build_kind  = lab | release
action      = install_allowlisted_file | run_named_maintenance | root_shell_boxed
args        = action-specific (no free shell)
nonce       = 128-bit hex (32 chars)
issued_at   = UTC Z
expires_at  = UTC Z (≤ 15 minutes after issued_at)
sig         = Ed25519 over stickllm_updater.canonical(payload)
```

## 3. Threat model

Unchanged from the design proposal: short TTL + stick_id + nonce replay; seed never in repo/chat; release default off; allow-list only expanded by bake.

## 4. Interaction with sudoers / livepatch / hotfix

Test-mode sudoers stay narrow: explicit systemctl units, livepatch, updater verbs, and (ISS-322 / BG2) the break-glass helper only — so `stickllm-test` can `sudo -n stickllm-break-glass redeem …` on lab SSH. Livepatch stays narrow; pin installs go through the grant action or `stickllm-hotfix` (PINHF1), not livepatch. F10 remains for everyday lab SSH. Release boots do not write `/etc/sudoers.d/stickllm-testmode`.

## 5. Non-goals

Shared root passwords; giving `stickllm-hotfix` or `ALL` NOPASSWD; StickApp; agents holding the seed; remote network grants in v1; kiosk paste UI in v1.
