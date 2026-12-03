# v0.8.13 — NEXT (not shipped)

Post-v0.8.11 work, retargeted from [NEXT-0.8.12.md](NEXT-0.8.12.md) by Nink's decision: **v0.8.13** is the next version
to ship and must include the Agent Zero start fixes and the Strata flat-tarball fix. Nothing here is in any ISO yet.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.11.iso`** | SHIPPED (N). Does **not** contain anything below. |
| **Branch `cursor/v0.8.12-integration`** | Holds every row below as local commits (`b3502ba`…`07a80dc`, including A0 boot fixes, Q1–Q7, Strata flat tarball `0d78fa5`, VF1/MR1/JK1/WS1/QR2/MX1/SL3/WS2, EN1, `0.8.13` version bump + commit/build_time stamp). Not pushed, not tagged. |
| **Lab ISO (`StickLLM-v0.8.13.iso`)** | Built cleanly from `07a80dc` at `C:\Users\peter\stickllm-v0812-build-wt\out\v0.8.13\StickLLM-v0.8.13.iso` (`9,466,810,368` bytes, SHA-256 `89695700fbe913a869fcf8ed4ac2ee7083d83b3d355b3a192a0089e723e33f70`; `build_time`: `2026-12-03T20:56:22Z`). `iso-integrity` PASS, `lab secret check` PASS (pre/post-build + `/etc/stickllm/sticklink-factory.env` absent), squashfs verified (13/13 critical files match `07a80dc` byte-for-byte; `/opt/stickllm/docker`, `llama-server`, `speech`, `vmlinuz`, `initrd.img` present). Flashed with full 9.47 GB readback verify PASS onto 64 GB `Lexar USB Flash Drive` (`Disk 2`, serial `0000000005\x06\x18`). **Not yet booted/verified on lab hardware — not shipped.** |
| **Lab stick (`10.0.0.165`)** | Prior `0.8.13` test stick with all hotfixes applied live (`230/239` overlay files byte-identical to `07a80dc`, zero missing fixes). Ready to boot the freshly flashed `07a80dc` Lexar USB. |
| **This file** | Must-bake list for **v0.8.13** |

## Release blockers (Nink: v0.8.13 must not ship without these)

1. **Agent Zero not starting (ISS-136, ISS-139 … ISS-145; BT1, BT4 … BT10).** A0 not starting has recurred across versions. Needs the ISO **and** the hardware gate: locked boot, unlock after 60+ s, A0 healthy ([HW-BOOT-CHECKLIST.md](HW-BOOT-CHECKLIST.md)); also confirm the Vault → Ephemeral switch (BT7) on real hardware.
2. **Strata flat-tarball loading (ISS-146, ST2).** Strata v0.2.24+ / engine 0.1.72 must load via Set default; commit `0d78fa5` + `tests/test_experimental_detect.py::test_find_strata_engine_pack_supports_flat_and_nested_layouts`. Hotfixed on the lab stick only; must be in the ISO checksum before it counts as shipped.

## Beta gate

- **ISS-135 / EN1** blocks beta: stick side is in tree (token-free, owner-code enrollment); still needs the worker deploy and rollout A→E, then a re-flash from a token-free ISO. v0.8.11 / v0.8.12 ISOs still carry the shared token (private operator note).

## Must bake — release-blocking

| # | Item | Status | Notes |
|---|------|--------|-------|
| **BT1** | **RELEASE-BLOCKING.** A0 starts after locked-vault boot + late unlock (ISS-136) | In tree → bake v0.8.13 | `prepare_portable`/`sync_model` use `portable_root()` (ephemeral when locked); `stickllm-agent start` = `reset-failed` + `start`, 3-try bound. Tests: `tests/test_v0812_a0_boot_resilience.py`. Needs hardware gate. |
| **BT2** | **RELEASE-BLOCKING.** exp-engine no crash-loop without model; StartLimit in `[Unit]` (ISS-137) | In tree → bake v0.8.13 | Serve exit 78 + `SuccessExitStatus`/`RestartPreventExitStatus`; also fixed `stickllm-sticklink-ensure-identity.service`. |
| **BT3** | **RELEASE-BLOCKING.** Cheaper A0 start: no chmod on RO binds, single seed, After=usb (ISS-138) | In tree → bake v0.8.13 | See ISSUES ISS-138. |
| **BT4** | **RELEASE-BLOCKING.** Locked boot: plugins/open-app token via `addon_root()`/`portable_root()` (ISS-139, Q1) | In tree → bake v0.8.13 | Part of BT1 gate. |
| **BT5** | **RELEASE-BLOCKING.** Unlock restarts an ephemeral A0 onto the vault profile (ISS-140, Q2) | In tree → bake v0.8.13 | `/run/stickllm/agent-profile` marker. Part of BT1 gate. |
| **BT6** | **RELEASE-BLOCKING.** Remove `403 vault_needed` + `desktop.js` locked-vault gates (ISS-141, Q3) | In tree → bake v0.8.13 | `ui/desktop.js` = overlay copy. |
| **BT7** | **RELEASE-BLOCKING.** Serialize Vault → Ephemeral switch, no dockerd halt (ISS-142, Q4) | In tree → bake v0.8.13 | `vault lock --keep-dockerd`. Needs HW check. |
| **BT8** | **RELEASE-BLOCKING.** `Restart=on-failure` for `stickllm-agent.service` (ISS-143, Q5) | In tree → bake v0.8.13 | Clean early exits don't loop. |
| **BT9** | **RELEASE-BLOCKING.** Atomic `write_status()`; HTTP readiness instead of raw TCP `:5099` (ISS-144, Q6) | In tree → bake v0.8.13 | |
| **BT10** | **RELEASE-BLOCKING.** Sentinel-gated overlay +x repair (ISS-145, Q7) | In tree → bake v0.8.13 | Not-yet: R1–R4 supervisor redesign (out of scope). |
| **ST2** | **RELEASE-BLOCKING.** Strata v0.2.24+/engine 0.1.72 flat tarball: `find_strata_engine_pack` + component install (ISS-146) | In tree + lab stick → bake v0.8.13 | Commit `0d78fa5`; hotfixed live on lab stick 2026-12-03; NOT in any ISO. |
| **VF1** | **RELEASE-BLOCKING.** Setup Wizard finds an existing vault: read find-vault `best`/`candidates`, not `hits`/`exists` (ISS-147) | In tree → bake v0.8.13 | `vaultFindList`/`vaultFindMatch` in `ui/app.js` (= overlay copy); fixes `probeBootVault`, STEP_STOR, STEP_VAULT. Found on lab stick `10.0.0.165` (v0.8.13 offered a 4 GiB SSD vault over an intact 32 GiB one). **Not hotfixed on any stick; not in the flashed `c1570328…` ISO** (needs a rebuild). Tests: `tests/test_vault_find_wizard_schema.py`, `tests/vault_find_schema.test.js`. |
| **MR1** | Models list auto-refreshes after vault unlock / SSD select / mount / setup (no manual "Refresh models") (ISS-148) | In tree → bake v0.8.13 | Control invalidates the GGUF index after (not only before) storage actions + mount actions; UI uses `refreshModels({fresh:true})` at every such point. Found on lab stick `10.0.0.165`; **not hotfixed, not in the flashed `c1570328…` ISO**. Test: `tests/test_models_list_auto_refresh.py`. |
| **JK1** | "Create join key" works on a Wi-Fi-only boot: ensure-identity retries forever; gateway kicks it + says "connect to internet"; peer waits for identity instead of crash-looping (ISS-149) | In tree + lab stick → bake v0.8.13 | Root cause: `b030ee2` start limit exhausted before Wi-Fi was joined → no `device.ids.json`. **Lab stick `10.0.0.165` only:** unstuck 2026-12-03 ~01:35 EST via manual `reset-failed` + `restart` (identity registered, join key minted); **code fix not on the stick and not in the flashed `c1570328…` ISO**. Test: `tests/test_sticklink_identity_retry.py`. |

| **WS1** | Direct Chat web search works: SearXNG primary + Bing/DDG fallback, DDG bot challenge = explicit failure + journal, no prompt rewrite on failure, Web chip defaults to Auto (Auto/On/Off) (ISS-150) | In tree + lab stick → bake v0.8.13 | Root cause: DuckDuckGo HTTP 202 bot challenge parsed as "no results", forced by Web=On default, which also replaced the system prompt. Respects Web mode none/tor. Lab stick `10.0.0.165` only, hotfixed + live-verified 2026-12-03 (SearXNG auto weather/news, `off`, `/api/web/search`, Bing fallback; see ISSUES Lab action); **not in the flashed `c1570328…` ISO**. Test: `tests/test_iss150_direct_chat_web_search.py`. |
| **WS2** | Direct Chat web search quality, hard timeouts, observability, and `<tool_call>` guard: disable `seznam`/`yahoo`, `safe_search: 1`, `request_timeout: 3.5`, 4s/8s hard timeouts, adult/off-language filtering, curly-quote/apostrophe & wrapper-clean query simplification + Bing off-topic detection + Bing News RSS & DDG Lite fallback, Open-Meteo weather supplement/fallback, `stream_events: true` SSE/`chat_meta`, per-search journal summary, UI titles/URLs + failure notice, no-tools prompt + one-shot `<tool_call>` retry/strip (ISS-154) | In tree + lab stick → bake v0.8.13 | Deployed live on `10.0.0.165` 2026-12-03 (`stickllm-gateway` `400e1c98b942`, `app.js` `840e98a043e1`, `stickllm-agent-entrypoint` `5e22a918a719`, SearXNG live settings patched + `run_searxng` restarted). Live verified on kiosk and phone-shaped `web:"on"`/`"auto"` probes (`"What’s the weather in markham today"` → `markham weather today`, `searxng` + Open-Meteo, `chat_meta` emitted). ISO bake on hold. Test: `tests/test_iss154_direct_chat_web_quality.py`. |
| **SL3** | StickLink `StickWS.req()` preserves interleaved `sess.frame` during WSS resume-token rotation (ISS-153) | In tree + lab stick → bake v0.8.13 | Deployed live on `10.0.0.165` 2026-12-03 (`methodc_peer.py` `8fd88aa3fc10`, `stickllm-methodc-peer` active + durable resume verified). ISO bake on hold. Test: `tests/test_stickws_no_drop.py`. |


## Must bake — carried over from NEXT-0.8.12 (unshipped)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **MP1** | One mode control + popup; Ephemeral locks the vault (ISS-127) | In tree → bake v0.8.13 | Tray shows the active mode as one item; click opens one popup (Ephemeral / Vault / Public). Vault: locked -> unlock form, unlocked -> lock. Ephemeral locks the vault. Hosted keys removed from Agent Zero outside Public; more cloud hosts blocked at egress. |
| **KY1** | Settings > API keys tab; central key store; HF token moved (ISS-128) | In tree → bake v0.8.13 | `stickllm_keystore.py`; keys in LUKS settings (0600) + vault mirror. Downloads, NInfer/Strata, Agent Zero and cloud config read it. HF field removed from Models. Passphrase gate deferred (hook only). |
| **KY2** | Remote write-only keys + two-way mode sync (ISS-129) | In tree → bake v0.8.13 | `/api/keys` over the mux and paired browser; reveal is kiosk-only. `stick_event` adds `vault_unlocked` and `source`; `session_mode_request` prompts the kiosk. See [STICKAPP-MODE-KEYS-CONTRACT.md](STICKAPP-MODE-KEYS-CONTRACT.md). |
| **VM1** | Move the vault to the SSD or to the USB (ISS-130) | In tree → bake v0.8.13 | Two choices only: Move vault to SSD, Move vault to USB. Logical copy (new LUKS blob + fresh ext4 + rsync, passphrase re-test) so exFAT is safe. Background job with progress + cancel (cancel refused once cutover starts). Atomic cutover with a journal; boot/unlock reconcile rolls back or finishes forward. Existing vault at the destination is renamed `.backup-<ts>` and replaced; old source blob kept as `.migrated-<ts>`. Never two live vaults. Passphrase on stdin only. USB-first creation untouched. Engine: `stickllm_vault_migrate.py`; tests: `tests/test_vault_migrate.py`. No sync / merge / delete handling (deferred). |
| **DC1** | Direct Chat restore + StickApp streaming & error contract (ISS-131) | In tree → bake v0.8.13 | Unified kiosk + StickApp Direct Chat (`/api/chat`, `/api/chat/status`, `/api/chat/stop`), stick-selected model, typed errors (`unsupported` 501, `busy` 409, `engine_unavailable` 503, `cloud_blocked_in_mode` 403), local-only Vault/Ephemeral, mid-reply mode/lock cancel + `session_mode` event, incremental `stick_event` / `http_chunk` streaming + `scripts/test-direct-chat-stream-lab.py`. See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **SM5** | StickApp mode state + Public confirm + Vault lock revocation (ISS-132) | In tree → bake v0.8.13 | `allowed_transitions`, `state` (`pending`/`confirmed`), `confirm_public: true` (`409 confirmation_required`), fresh chat on Public entry, `/api/keys` LLM validate/test blocked outside Public (`403 cloud_blocked_in_mode`), `stick_event` `vault_locked` + attachment revocation. See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **AT1** | Structured A0 attachments + Range downloads over StickLink (ISS-133) | In tree → bake v0.8.13 | Allowlisted (`png`, `jpg`, `pdf`, `pptx`, `xlsx`, `csv`) attachments registered from A0 polls + `/api/docs`, served via `/api/files/attachments/<id>[/content]` with `Range` (`206`/`416`) and open-time Vault-lock/mode enforcement (`423`/`403`). See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **UP1** | Read-only `/api/update/status` contract stub (ISS-134) | In tree → bake v0.8.13 | `GET /api/pair/status` `stick_version` + `api_capabilities`; `GET`/`HEAD /api/update/status` stub + `update_status` `stick_event`; write `/api/update/*` blocked over StickLink (`403 update_write_blocked`). See [STICKAPP-STICK-CONTRACT.md](STICKAPP-STICK-CONTRACT.md). |
| **QR2** | Shorter kiosk pairing QR for older cameras: `#sl1:` default (no `ws=`), ECC L + integer cells + 4-module quiet zone, opt-in sealed `#p=<token>` short link (ISS-151) | In tree + lab stick → bake v0.8.13 | 215 -> 153 chars (`#sl1:`) -> 50 chars (`#p=`); kiosk QR 61 -> 49 -> 29 modules, px/module 3.28 -> 5 -> 8. `short` stays OFF until the worker has CORS on `/v1/resume` and StickApp redeems `#p=` (spec: `docs/sticklink/SHORT-JOIN-LINK.md`). Lab-hotfixed on `10.0.0.165` only (2026-12-03, `c105245` files, verified live: 153 chars / 49 modules / 5 px / 4-module quiet, decodes, deployed StickApp parses); not in any ISO. Test: `tests/test_iss151_short_qr_link.py`, `tests/short_qr_layout.test.js`. |
| **MX1** | StickLink mux logs every `http_req` arrival, forbidden-path 403s and `id=` on replies (ISS-152) | In tree + lab stick → bake v0.8.13 | Diagnostics only, no behaviour change. Lab-hotfixed on `10.0.0.165` 2026-12-03; stick-side v0.8.13 items (`ISS-135`, `150`, `151`, `152`) verified with rolled-back StickApp (ISO bake on hold). Test: `tests/test_app_mux_trace_log.py`. |
| **EN1** | Per-stick owner-approved enrollment; drop the shared lab provision token (ISS-135) | In tree + lab stick → bake v0.8.13 | Lab-hotfixed on `10.0.0.165` only (2026-12-03, `5f529a6` files; enrolled identity untouched; enroll form state verified, real code enrollment and fresh grant-mint not exercised live; not in any ISO). Stick side done on `cursor/v0.8.12-integration`: token-free ensure-identity (seed persisted before `POST /v1/enroll`, same seed on retry, all error codes), kiosk/gateway `needs_enrollment` state + code entry (`/api/pair/sticklink-enroll`, `sticklink_enroll` on `/api/pair/status`), no token in `build.sh` / `docker-build-live.sh` / hook `0110` / `stickllm-hotfix`, `scripts/lib/check-no-lab-secrets.sh` build gate, dev/lab switches off, `pair_qr_lab` replaced by the loopback `stickllm-sticklink-grant`. **Needs the worker (private repo `c7ce56f`, not deployed) before a stick can enroll**; Nink: mint codes offline (`worker/scripts/enroll-mint.mjs`), rollout A→E (deploy with `LEGACY_LAB_PROVISION="1"`, ship token-free stick, confirm no `dev.provision` audit rows, set `LEGACY_LAB_PROVISION="0"`, then rotate/delete the shared token). Drive ISO lockdown and the `dev.provision` audit review stay Nink decisions. Not lab-hotfixed on any stick. |

## Needs hardware verification

- **Release gate (BT1 / BT4 / BT5):** boot with the vault locked, wait 60+ s, unlock, confirm `systemctl is-active stickllm-agent` and `/api/health` + A0 `:5099` reach healthy without manual `reset-failed`; confirm `stickllm-exp-engine` has no restart loop with no NInfer model.
- **BT7:** Vault → Ephemeral with a live A0: vault locks first, A0 restarts on the ephemeral profile, dockerd is not halted, no half-state.
- **ST2:** Set default on a Strata v0.2.24+ / engine 0.1.72 download from a fresh ISO (not the hotfixed stick).
- Carried-over checks from [NEXT-0.8.12.md](NEXT-0.8.12.md) (Direct Chat streaming, attachments, `/api/keys`, mode popup, real stick vault move).

## Deferred

Vault-passphrase gate for the keys tab (hook: `KEYS_REQUIRE_PASSPHRASE`, `keys_gate()`, `keysGate()`). R1–R4 A0 supervisor redesign (out of scope for the quick wins).

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
