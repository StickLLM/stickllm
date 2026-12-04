# v0.8.14 — NEXT (not shipped)

Retargeted from [NEXT-0.8.13.md](NEXT-0.8.13.md) after lab hardware boot of `StickLLM-v0.8.13.iso` (`07a80dc`, SHA-256 `89695700…`) surfaced **ISS-155 … ISS-158** (including release-blocking **ISS-157 / NM3** where NetworkManager detached Agent Zero's Docker `veth*` from `stickllm-a0`). Using a fresh version number (`v0.8.14`) guarantees the rebuilt ISO cannot be confused with `v0.8.13`.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.11.iso`** | SHIPPED (N). Does **not** contain anything below. |
| **`StickLLM-v0.8.13.iso`** | Lab ISO only (`07a80dc`, SHA-256 `89695700fbe913a869fcf8ed4ac2ee7083d83b3d355b3a192a0089e723e33f70`). Superseded by `v0.8.14`; do not overwrite. |
| **Branch `cursor/v0.8.12-integration`** | Holds every row below as local commits through the `v0.8.14` version bump (all carried `v0.8.13` fixes plus `ISS-155`…`ISS-158`). Not pushed, not tagged. |
| **Lab ISO (`StickLLM-v0.8.14.iso`)** | Built cleanly from `f88f8a8` at `C:\Users\peter\stickllm-v0812-build-wt\out\v0.8.14\StickLLM-v0.8.14.iso` (`9,466,773,504` bytes, SHA-256 `6e1b8c557e291acd049412b223ffced3504522d22ff416bff9edc02b8f85fefe`; `build_time`: `2026-12-03T23:00:24Z`). `iso-integrity` PASS, `lab secret check` PASS (pre/post-build + squashfs `/etc/stickllm/sticklink-factory.env` absent), squashfs verified (16/16 critical overlay files match `f88f8a8` byte-for-byte; `stickllm.json` stamped `0.8.14`/`f88f8a8`; `/opt/stickllm/docker`, `llama-server` + vulkan/cpu, `qwen2.5-7b` split GGUFs, `speech`, `vmlinuz`, `initrd.img` present). **Awaiting go-ahead to flash USB; not shipped.** |
| **Second lab stick `10.0.0.165` (clean `v0.8.13` ISO + in-place hotfixes, not the original lab stick)** | Hotfixed 2026-12-03 in place, no ISO: WF2 (ISS-163, committed `9bd69c2`, hashes verified) and TR3 email trial (ISS-162, commits `336c821` + `285e55f`; backup `/var/tmp/tr3-backup-20261203-231720/`). StickLink service selected by `/mnt/stickllm-data/sticklink-endpoint` = the lab Worker (delete the file for production). The `join.conf` drop-in that pinned production was removed. The kiosk reports `needs_enrollment`/`trial_available` with `service` = lab. Not yet verified end to end: needs a real mailbox/OTP and a StickApp scan (relay 4413/4410 checks). Lab hotfix is not an ISO; still **In tree + lab stick -> bake**. |
| **Lab StickApp preview (test only)** | StickApp allowlists exactly `link.stickllm.com` as relay and `stickllm.com`/`www` as app host, so the lab Worker cannot be scanned by production StickApp. Lab copy: repo `C:\Users\peter\stickapp`, local branch `lab/email-trial-stickapp` (worktree `C:\Users\peter\stickapp-lab-wt`, based on `origin/feature/stickapp` 81259f1, not pushed) adds the exact lab relay `wss://sticklink-signalling-lab.stickllm.workers.dev/v1/ws` and app host `lab.stickllm-com.pages.dev`, defaults to the lab Worker, BUILD `stickapp-20261202.27-lab.1`. Deployed 2026-12-03 as Cloudflare Pages PREVIEW deployment `19ed561a-c7b8-4721-96c0-cb10c9f148ed`, branch `lab` (production branch is `feature/stickapp`; production StickApp, DNS and backend untouched; production build still `stickapp-20261202.27`). URL `https://lab.stickllm-com.pages.dev/app/`. An earlier preview deployment `f2beb407-90e3-458c-a02c-48a8cbc97c5c` on branch `lab-email-trial` is superseded and unused. Final scan on unmodified production StickApp waits for a later production backend approval. |
| **Second stick join URL -> lab preview (lab stick only)** | 2026-12-03: on the second stick only, `/etc/stickllm/methodc-peer.env` now has `SL_APP_JOIN_URL=https://lab.stickllm-com.pages.dev/app/` (pre-change copy in `/var/tmp/tr3-backup-20261203-231720/`), peer restarted. Verified: a remint publishes `url` = `https://lab.stickllm-com.pages.dev/app/?ws=<lab relay>&qr=sl1...` and the lab StickApp `parseJoinInput` accepts it. Stick credentials are not stored in any repo, note, commit or log. Not in any ISO. | In tree + lab stick -> bake v0.8.14 |
| **Second stick A0 numpy repair (lab stick only)** | 2026-12-03: first boot ran the `v0.8.13` ISO entrypoint offline and stripped `numpy` from `/opt/venv-a0` (ISS-158, container layer persists). The ISS-158 guard was already on the stick but only prevents a repeat. Repaired in place: `pip install --no-index numpy-2.2.6` in the container, freeze in `/var/tmp/a0numpy-backup-20261203-235420/`. New `stickllm-agent-entrypoint` (adds the missing-numpy reinstall) copied to the stick, sha256 `fe012460...`, old copy in the same backup. Nink's own close/reload of the model did not restart `run_ui.py` (pid 146), so memory recall kept failing (`Numpy is not available`) while chat replied; a service restart was needed. After `systemctl restart stickllm-agent` (2026-12-04 00:13 EST, phone off) an A0 probe replied `pong` with no numpy warning; entrypoint log normal. The missing-numpy reinstall branch itself was not exercised on the stick. Not in any ISO. | In tree + lab stick -> bake v0.8.14 |
| **Lab StickApp relay_cap handling (RC1 / ISS-165, StickApp lab only)** | 2026-12-04: StickApp lab branch `lab/email-trial-stickapp` commit `c57a139` explains the relay allowance (err + close 4413, `/v1/resume` 429/402), shows the local reset time, pauses auto-resume until `resets_at` with one retry and a Try again button, and replaces the hardcoded Direct Chat message. Deployed to the lab Pages preview only (`lab.stickllm-com.pages.dev`, branch alias `lab`); production StickApp and the Worker are unchanged. Lab item, **not an ISO item**; production StickApp needs the same change separately. | Lab StickApp only |
| **This file** | Must-bake list for **v0.8.14** |

## Release blockers (must pass hardware verification before shipping)

1. **Agent Zero container network drop / dead input (`ISS-157 / NM3`).** NetworkManager must leave `veth*` / `stickllm-a0` / `docker*` unmanaged and `stickllm-bootstatus` must restrict Ethernet auto-connect to physical NICs (`/sys/class/net/<dev>/device`). Confirm A0 accepts typing & replies, and `bridge link show` / `nmcli device status` show no `veth*` hijack.
2. **Offline A0 `numpy` preservation (`ISS-158 / A0N1`).** `stickllm-agent-entrypoint` downloads replacement `numpy` wheel before uninstalling existing `numpy`.
3. **Vault Wi-Fi persistence across reflashes (`ISS-155 / WF1`).** Saved Wi-Fi in vault restores automatically on vault unlock and connects.
4. **Agent Zero locked-vault boot + late unlock (`ISS-136`, `ISS-139`…`ISS-145`; `BT1`, `BT4`…`BT10`)** and **Vault → Ephemeral switch (`BT7`)**.
5. **Strata flat-tarball loading (`ISS-146 / ST2`).** Strata v0.2.24+ / engine 0.1.72 loads via Set default.

## Next unreleased version (number open) — not in the v0.8.14 lab ISO

| # | Item | Status | Notes |
|---|------|--------|-------|
| **TR1** | "Start free 30-day trial" button on the kiosk StickLink setup: boot-USB serial read, signed idempotent activation, normal pairing QR, clear errors, trial-ended handling (ISS-159) | Superseded by TR3 (code removed in tree; never shipped) | formerly `stickllm_boot_serial.py`, `stickllm-gateway` (`/api/pair/sticklink-trial`), `stickllm-sticklink-ensure-identity` (`run_trial`), `methodc_peer.py` (trial-ended stop), `ui/app.js` + `index.html`. Contract: sticklink `docs/TRIAL-KIOSK.md`. Tests: `tests/test_trial_kiosk.py`, `tests/sticklink_enroll_ui.test.js`. |
| **TR3** | Free 30-day trial by verified email (6-digit code, signed replay, reflash recovery with confirmation, relay-cap messages, config-selectable endpoint); replaces TR1's USB-serial path (ISS-162) | In tree → bake (integrated against the lab contract `internal/lab-endpoint.md`; offline tests pass; not yet on a stick; no ISO; nothing in production) | `ensure-identity` (`--trial-*` stdin subcommands, `pending-trial.json`), `stickllm_sticklink_endpoint.py` (config-selectable service, default production), gateway `/api/pair/sticklink-trial/*`, `methodc_peer.py` (relay cap 4413, key replaced 4410, mount check, per-session endpoint), UI (`ui/*` = `overlay/opt/stickllm/ui/*`), units/env; build hook `0110-methodc-venv.hook.chroot` no longer pins `SL_JOIN_PUBLIC_BASE` (env file / `join.conf` drop-in would have overridden the config); `stickllm_boot_serial.py` removed. Tests: `tests/test_trial_kiosk.py`, `tests/sticklink_enroll_ui.test.js`, `tests/test_iss135_enrollment.py`. |
| **PX1** | Every in-place patch on the lab stick since `v0.8.13` is in the repo and reapplied to every lab stick: WF1/A0E1 (`8b256c1`), NM3/A0N1 (`093e520`), TR3 (ISS-161) | Agreed → implement (inventory in ISSUES.md; second stick not reachable yet; no build) | Version-label commit `f88f8a8` is not reapplied. TR1 is superseded by TR3; TR2's identity mirror lives on inside TR3. |
| **WF2** | Wi-Fi credentials only in the vault: RAM-only until a vault exists/unlocks, saved straight in when unlocked, never on `STICKLLM-DATA`; existing Wi-Fi entry opens after unlock when offline and the vault has none (ISS-163) | In tree → bake | Code + offline tests in tree. Second stick `10.0.0.165` hotfix/verification: see Truth table. Not in any ISO. |
| **WF1 note** | WF1 (ISS-155) does not fix a stick whose vault holds no saved Wi-Fi profile; see ISSUES.md ISS-155 "Coverage check" | Open question for Nink | Not an agreed fix. |
| **TR2** | Free trial survives reboot (identity mirrored to the USB data partition, restored before ensure-identity logic) and reflash (same serial + new key rebinds with the original expiry; cooldown/limit/expired states) (ISS-160) | In tree → next bake (number open). Not on a stick yet; lab hotfix after go. Backend rebind not deployed. | `stickllm-sticklink-ensure-identity` (`persist_*_identity`, rebound), `stickllm-gateway`, `ui/app.js`. Tests: `tests/test_trial_kiosk.py`. |

## Must bake — new in v0.8.14 (post-`07a80dc`)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **TR4** | Junk-folder hint and sender (`no-reply@mail.stickllm.com`) on the trial code-entry screen and resend state (ISS-164); 2026-12-04 wording now "Check your spam or junk folder ... then mark the email Not junk" (in tree only; the lab stick still has the first wording) | In tree + lab stick (first wording only) -> bake v0.8.14 (second stick `10.0.0.165` only; UI files; backup `/var/tmp/junkhint-backup-20261203-233946/`; not in any ISO) | `ui/index.html`, `ui/app.js` = `overlay/opt/stickllm/ui/*`; `tests/sticklink_enroll_ui.test.js`. |
| **NM3** | **RELEASE-BLOCKING.** NetworkManager no longer hijacks Docker `veth*` with `stickllm-ethernet` (which detached `veth*` from `stickllm-a0` and broke Agent Zero `:5099` with `503` / dead input) (ISS-157) | In tree → bake v0.8.14 | `overlay/etc/NetworkManager/conf.d/stickllm-no-block.conf` (`unmanaged-devices`) + `overlay/usr/local/bin/stickllm-bootstatus` (`is_physical_eth()`). Test: `tests/test_vault_wifi_restore.py`. |
| **A0N1** | Offline A0 startup downloads replacement `numpy` wheel before uninstalling existing `numpy` (ISS-158) | In tree → bake v0.8.14 | Prevents offline `stickllm-agent-entrypoint` from stripping `numpy` out of `/opt/venv-a0`. Test: `tests/test_vault_wifi_restore.py`. |
| **WF1** | Persist Wi-Fi `.nmconnection` in encrypted vault + auto-restore on vault unlock across USB reflashes (ISS-155) | In tree → bake v0.8.14 | `stickllm-wifi-apply` mirrors to `$VAULT/settings/network/`; `stickllm-vault` `sync_vault_wifi()` restores to NM + `STICKLLM-DATA/network/` and connects `stickllm-wifi` on unlock (or backs up a pre-unlock live profile). Test: `tests/test_vault_wifi_restore.py`. |
| **A0E1** | `stickllm-agent-entrypoint` SearXNG engine patch uses `"$A0_PY" ... \|\| true` instead of bare `python3` under `set -eu` (ISS-156) | In tree → bake v0.8.14 | Test: `tests/test_vault_wifi_restore.py`. |

## Must bake — carried over from v0.8.13 (unshipped)

All items from [NEXT-0.8.13.md](NEXT-0.8.13.md) are included in `v0.8.14`:
- **BT1–BT10** (`ISS-136`…`ISS-145`): Agent Zero locked-vault boot / late unlock / Vault→Ephemeral / HTTP readiness / sentinel chmod
- **ST2** (`ISS-146`): Strata flat-tarball loading
- **VF1** (`ISS-147`): Setup Wizard finds existing vault (`best`/`candidates`)
- **MR1** (`ISS-148`): Models list auto-refresh after unlock / mount / SSD select
- **JK1** (`ISS-149`): Create join key retry on Wi-Fi-only boot
- **WS1 / WS2** (`ISS-150`, `ISS-154`): Direct Chat web search (SearXNG/Bing/DDG Lite/Open-Meteo, apostrophe cleanup, SSE `chat_meta`, `<tool_call>` guard)
- **QR2 / MX1 / SL3** (`ISS-151`, `ISS-152`, `ISS-153`): Shorter `#sl1:` QR, mux tracing, `StickWS.req()` frame preservation
- **MP1 / KY1 / KY2 / VM1 / DC1 / SM5 / AT1 / UP1** (`ISS-127`…`ISS-134`): Mode popup, central API key store, vault move, Direct Chat contract, structured attachments, read-only update stub
- **EN1** (`ISS-135`, internal operator gate — kept out of customer-facing notes)

## Hardware retest checklist for v0.8.14

1. **A0 accepts typing & replies** (kiosk Agent Zero window responds to input + Enter; no `503 agent_not_running`).
2. **Wi-Fi restores automatically after vault unlock** (using the profile saved in `$VAULT/settings/network/stickllm-wifi.nmconnection`).
3. **Model loads** (`Qwen2.5-7B Instruct Q4_K_M` or chosen vault model loads cleanly to `Running`).
4. **No `veth*` drop** (`nmcli device status` lists `veth*` / `stickllm-a0` as `unmanaged`, `bridge link show` keeps the container `veth` attached to `stickllm-a0`).
5. Use the **F10 SSH password** from this boot if SSH inspection is needed.

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.

**Observation (not an ISS):** with the phone relay mux idle between sessions the peer flips the kiosk state `connected` / `reconnecting reason=transport-lost` every few minutes (2026-12-03 23:53 to 00:11 EST on the second lab stick, `stickllm-methodc-peer`). Logged for the field read after v0.8.13; no fix agreed.
