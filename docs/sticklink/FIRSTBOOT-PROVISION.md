# StickLink first-boot enrollment (EN1 / ISS-135)

Since v0.8.13 a stick holds **no shared credential**. Each stick registers with `link.stickllm.com` by redeeming a **single-use enrollment code** that the owner minted offline and types on the kiosk. (v0.8.11 and v0.8.12 images still carry the retired shared lab token; see the rollout notes below.)

## Why registration matters (v0.7.7 lesson)

v0.7.7 baked `stickllm-methodc-peer` with `SL_JOIN_PUBLIC_BASE=https://link.stickllm.com`, but **never** created `/var/lib/sticklink` device identity or registered the Ed25519 public key (`ak`). The peer's WSS `hello` then 404'd (unknown device). A local-only hotfix that minted random `dev`/`home` **without** cloud registration reproduced the same 404. Do not use that path.

If `pair.open` returns `code:rate` with `retry`, the peer must sleep that many seconds **without** treating `remint.req` as an interrupt, and must **clear** any queued `remint.req`. Phone scan/join must never write `remint.req` — only Devices & Pairing Generate / Refresh.

## Flow

1. The owner mints codes offline (`worker/scripts/enroll-mint.mjs` in the private `sticklink` repo): `XXXXX-XXXXX-XXXXX`, Crockford base32, single use, short TTL (default 30 min).
2. On first boot with no identity, `stickllm-sticklink-ensure-identity` publishes `needs_enrollment` and exits 0. The kiosk (Devices & Pairing) shows **"Enroll this stick"** with a code field. This is separate from the "connect to the internet" message.
3. The owner types the code. The gateway (`POST /api/pair/sticklink-enroll`, kiosk or paired LAN browser, never a StickLink phone session) validates the shape, writes `/var/lib/sticklink/enroll-code` (0600) and restarts the identity unit.
4. The unit generates the Ed25519 seed and **persists it first** (`device-auth-seed.pending`, 0600), then `POST https://link.stickllm.com/v1/enroll {"v":1,"code":…,"ak":…}` with **no Authorization header**. A lost reply is retried with the same seed (the service replays for 15 minutes).
5. On 200 the pending seed becomes `device-auth-seed`, and `device.ids.json` / `device-auth-pub` / `<dev>.ids.json` are written under `/var/lib/sticklink`. The code file is deleted. `stickllm-methodc-peer` then starts normally.

A lab hotfix may instead stage the code as `/var/lib/sticklink/enroll-code` (0600) or set `STICKLINK_ENROLL_CODE` for the unit. Never put a code in a command line, a log, or a chat.

## State and errors

State is published to `/run/stickllm/sticklink-enroll.json` (never the code or seed) and exposed as `sticklink_enroll` on `GET /api/pair/status` and `GET /api/pair/sticklink-enroll`: `needs_enrollment | enrolling | enrolled | bad_code | code_expired | code_used | rate_limited | unreachable | enroll_unavailable | error`. The sticky `bad_code` / `code_expired` / `code_used` states stay on screen until the owner types a new code.

| Server answer | Stick behavior |
|---|---|
| 200 `ok` (or `replayed:true`) | Promote identity, delete code, `enrolled` |
| 403 `bad_code`, 410 `code_expired` | Delete code, show state, exit 0 (wait for a new code) |
| 409 `code_used` | Delete code and pending seed, show state, exit 0 |
| 409 `ak_in_use` | Code not consumed: new key, retry |
| 429 `rate_limited` + `retry_after` | Keep code, show countdown, wait (up to 5 min per run), retry |
| 503, 404 (route not deployed), other | Keep code and key, retry |
| network / DNS / TLS | `unreachable` ("connect to the internet"), retry every 15 s (ISS-149) |

## Build

The build writes no credential. `scripts/lib/check-no-lab-secrets.sh` runs on `config/includes.chroot` before `lb build` and on `chroot/` after it, and fails if `etc/stickllm/sticklink-factory.env` exists or the retired shared-token names appear anywhere. Optionally set `STICKLINK_LAB_TOKEN_CHECK_FILE=<file holding the retired value>` on the build host to also prove the value is absent; the build never reads the operator's secrets directory by itself.

## Release switches

Release images set none of `METHODC_DEV_AUTH`, `STICKLINK_TESTING`, `STICKLINK_LAB`, `STICKLINK_FAST_KDF`. The Method C peer gets its gateway Bearer from the root-only `stickllm-sticklink-grant` helper through the loopback-only `/api/pair/sticklink-grant` route (120 s one-shot grant). `tests/test_iss135_enrollment.py` enforces this.
