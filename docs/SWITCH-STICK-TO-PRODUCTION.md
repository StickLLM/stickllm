# Switch a stick from the lab StickLink to production

Operational runbook (no code, no ISO). First done 2026-12-04 on the lab stick `10.0.0.165` (ISS-173 / SW1). Back up first so you can roll back. Never print QR fragment keys, tokens, the OTP or the email.

## 1. Preflight (read-only)

- `systemctl is-active stickllm-methodc-peer`
- Endpoint file: `/mnt/stickllm-data/sticklink-endpoint` (one `https://host` line). Absent means production (`https://link.stickllm.com`).
- No override in `/etc/stickllm/methodc-peer.env` or `runtime.env` (`STICKLINK_SIGNALLING_BASE`, `SL_WS`, `SL_JOIN_PUBLIC_BASE`).

## 2. Backup (stick and PC, SHA-256 verified)

Stick, dated dir `/var/lib/sticklink-backups/lab-<UTC stamp>/` (root, 0700): copy `/var/lib/sticklink`, the endpoint file, `/etc/stickllm/methodc-{peer,build}.env`, `web-mode.json`, **and the USB data-partition mirrors** `/mnt/stickllm-data/sticklink-identity` and `/mnt/stickllm-data/sticklink`. Tar each, record `sha256sum`, pull to the PC (`out/backups/<name>/`, git-ignored) and compare checksums.

## 3. Stop the peer and move aside (do not delete)

Stop `stickllm-methodc-peer`, then move into the backup dir (`moved-aside*`):

1. `/mnt/stickllm-data/sticklink-endpoint`
2. everything in `/var/lib/sticklink/`
3. **the USB data-partition mirrors** `/mnt/stickllm-data/sticklink-identity/` and `/mnt/stickllm-data/sticklink/` (the peer and `stickllm-sticklink-ensure-identity` restore identity, pairing, resume token and session key from these on start; moving only `/var/lib/sticklink` brings the old identity back)
4. **the four volatile files in `/run/stickllm/`** (ISS-174): `sticklink-resume.token`, `sticklink-methodc-bearer`, `sticklink-join.json`, `sticklink-join-remint.json`. Also `sticklink-enroll.json` (and any `sticklink-trial-challenge.json` / `sticklink-trial-recovery.json`). Left in place, the peer treats the stale resume token as a paired phone and the kiosk shows "phone reconnecting" with no QR.

Leave the vault (`/var/lib/stickllm/vault`) and `methodc-peer.env` alone.

## 4. Restart and verify

- `systemctl restart stickllm-sticklink-ensure-identity`, then start the peer.
- Endpoint resolves to `https://link.stickllm.com`; peer log shows `join_base=https://link.stickllm.com`, `transport=wss`, "waiting for enrollment", no warnings. Published state `needs_enrollment`.
- Kiosk: enter the email and the 6-digit code (one live OTP and one production trial row). Peer logs "identity registered", "signalling ready", then "mint needed: no join published (kiosk)" and "QR ready". If it says "resume offer for paired phone", the `/run` files in step 3.4 were left behind.

## 5. QR check (no secrets)

`/run/stickllm/sticklink-join.json`: `url` host/path is `stickllm.com/app/`, the long form carries `wss://link.stickllm.com/v1/ws`, and nothing contains `lab` or `workers.dev`. Print only host and path, never the fragment (`sl1:`, `K=`, `P=`).

## 6. Rollback

Stop the peer, restore the tars (or move the files back from `moved-aside*`), put the lab endpoint line back in `/mnt/stickllm-data/sticklink-endpoint`, start the peer.
