# Break-glass grant (design only)

**Status:** Design proposal for Nink. No code, no bake scheduled.  
**Date:** 2026-12-11 (America/Toronto)  
**Trigger:** Lab stick `10.0.0.165` (v0.8.27 lab) — filled qwengine pin could not be installed. `stickllm-test` has no password-sudo outside a fixed NOPASSWD list; `stickllm-hotfix` is not on that list; release images have no maintenance SSH; there is no shared root password by design.

## 1. Goal

Give **only Nink** a way to perform a narrow, audited maintenance action on a specific stick for a few minutes, without:

- a shared root password baked into every ISO (offline-crackable; one leak opens every stick),
- widening everyday test-mode sudoers,
- inventing a new signing key or a one-off wrapper around Update Admin.

## 2. Proposal (signed, short-lived, per-stick grant)

| Piece | Where it lives |
|---|---|
| **Public key** | Already on the stick: `/usr/local/share/stickllm/update-pubkey.json` (lab or prod key id, same file the updater trusts). |
| **Private key** | Nink’s existing update-signing seed on his USB only (`update-signing-seed.bin`). Never in the repo, image, chat, or agent stores. Same custody rules as [UPDATE-SIGNING-KEY.md](../UPDATE-SIGNING-KEY.md) / [UPDATE-SHIP.md](../UPDATE-SHIP.md). |
| **Token** | Small signed JSON (or CBOR) Nink produces offline; pasted into a kiosk dialog, dropped as a USB file, or fed over an already-open lab SSH session. |
| **Verifier + helper** | New root helper on the stick, e.g. `stickllm-break-glass`, that verifies then runs **one** allow-listed action. |

### Token contents (normative sketch)

```text
kind        = "stickllm-break-glass-v1"
key_id      = same id as update-pubkey.json (e.g. prod-2026-12 / lab-2026-12)
stick_id    = durable stick identity (see open decisions: serial / machine-id / StickLink ak)
version     = stick’s reported StickLLM version (e.g. 0.8.27)
build_kind  = lab | release
action      = one of the allow-listed action ids below
args        = action-specific, tightly typed (paths, unit names — no free shell)
nonce       = 128-bit random
issued_at   = UTC
expires_at  = UTC (minutes after issued_at; default ≤ 15)
sig         = Ed25519 over a canonical encoding of the fields above
             (same verify path spirit as livepatch / update manifest:
              scripts/sign-livepatch.py style + update-pubkey.json)
```

Signing uses the **existing** seed and the **documented** Update Admin / `sign-livepatch.py` process family — not a new crypto stack. A stick accepts a grant only if `key_id` + public key match the baked `update-pubkey.json` (key guard identical in spirit to update signing).

### Action allow-list (strict; expand only by bake)

| Action id | What the helper may do | Example args |
|---|---|---|
| `install_allowlisted_file` | Atomic install of **one** path from a small allow-list (e.g. `/usr/local/lib/stickllm-qwengine.pin` only, same PINHF1 rules: backup, validate, sha256, rollback line) | `path`, optional `sha256` of payload |
| `run_named_maintenance` | Run one named maintenance entry from a fixed table (no argv injection) | `name` ∈ {`stickllm-hotfix` with staged tree under `/tmp/stickllm-hotfix` only, …} |
| `root_shell_boxed` | Time-boxed interactive root shell (or single `script` session), hard wall-clock expiry, logged | `ttl_seconds` ≤ token expiry |

Anything else (arbitrary `bash -c`, sudoers edits, livepatch widen, key changes) is **refused**.

### Stick-side checks (every grant)

1. Parse token; reject unknown `kind` / oversized payload.
2. Verify Ed25519 against baked `update-pubkey.json` (and refuse if key_id mismatches).
3. `expires_at` strictly in the future; reject clock-skew beyond a small skew budget (or require timesyncd already sane).
4. `stick_id` matches this stick; `version` / `build_kind` match (or are explicitly marked `any` only if Nink opts in — default **exact match**).
5. `nonce` not seen before (persist used nonces under `/var/lib/stickllm/break-glass/used/` until past expiry + grace); reject replays.
6. Log: UTC, key_id, stick_id, action, args digest, nonce, result, helper version → `/var/log/stickllm-break-glass.log` (+ optional journal).
7. Perform **one** action; exit. No standing privilege.

Offline: no network required. Token arrives via kiosk paste, USB file under a fixed path (e.g. `/mnt/stickllm-data/break-glass/*.grant` or a labeled USB), or stdin on lab SSH if already open.

## 3. Threat model

| Threat | Mitigation |
|---|---|
| Shared root hash in every ISO | Not used. Offline dump of squashfs yields only the public key. |
| Stolen F10 / `stickllm-test` password | Cannot elevate; grant still needs Nink’s seed. |
| Stolen grant token | Short TTL + stick_id binding + nonce replay cache. |
| Agent / chat / repo compromise | Seed never there; agents can stage payloads but cannot mint grants. |
| Malicious widen of helper allow-list | Allow-list changes only in a reviewed bake; tests freeze the table. |
| Lab key vs prod key confusion | Key guard: seed must match image pubkey (same rule as Update Admin). |
| Release stick remote attack surface | Feature **default off** on `release` (see §4). |
| Infinite root via `root_shell_boxed` | Hard TTL; log; no persistence of sudoers. |

Out of scope for v1: remote delivery over StickLink, multi-admin keys, customer-facing recovery.

## 4. Lab twin vs release image

| | Lab / test image (`build-kind=lab`, `stickllm.ssh`) | Release (`build-kind=release`) |
|---|---|---|
| Helper binary present? | Yes (so lab can be recovered without a rebake of the helper itself once shipped) | Yes, but **inert unless opted in** |
| Default | Grant path **enabled** when `stickllm.ssh` (or an explicit `stickllm.breakglass=1` cmdline) is present | Grant path **disabled** |
| Opt-in on release | Nink decides: e.g. GRUB “Break-glass” entry setting `stickllm.breakglass=1`, or a bake-time `STICKLLM_BREAK_GLASS=1` that is **not** the customer default | Must be an **explicit** Nink choice per bake or per boot |
| Build-kind diff gate | Twin vs release squashfs already differs on ssh/sudoers/markers; **add** break-glass enablement flag / unit drop-in / cmdline policy to the known-diff allow-list so lab↔release comparison stays honest | Same |

Release today has no maintenance SSH; this design does **not** require opening SSH on release. Kiosk paste / USB file are enough. If release opt-in is never chosen, customer sticks cannot redeem grants (helper returns “disabled on release”).

## 5. How this differs from F10 test-mode SSH

| | F10 → `stickllm-test` | Break-glass grant |
|---|---|---|
| Who | Anyone at the kiosk who knows the vault passcode + F10 | Only holder of the update-signing seed |
| Auth | 5-word single-use password (hand-typed) | Ed25519 grant |
| Privilege | Narrow NOPASSWD list (no hotfix, no arbitrary root) | One allow-listed root action |
| Lifetime | Login / “Keep SSH open” window | Token TTL (minutes) + nonce |
| Identity binding | None (password works on that stick only because SSH is local) | stick_id + version + build_kind |
| Audit | sudo log for listed commands | Dedicated break-glass log every redeem |
| Release | Absent | Default off |

F10 remains the right tool for **everyday lab testing**. Break-glass is for **Nink-only recovery** when the test account cannot reach the file or command (today’s pin).

### Could grants replace F10 passwords?

**Possible later, not required for v1.** A lab-only action `open_test_ssh` could mint the same unlock F10 does, without a typed password — but only if Nink is online with the seed for every lab session (worse UX for routine tests). Recommendation: **keep F10** for day-to-day lab SSH; use grants for elevation. Revisit only if F10 typos / single-use friction dominate.

## 6. What would have fixed today’s pin install

On v0.8.27 lab, after R2 publish and a filled pin in git:

1. Nink signs a grant: `action=install_allowlisted_file`, `path=/usr/local/lib/stickllm-qwengine.pin`, `sha256=<pin file digest>`, `stick_id=<this stick>`, `version=0.8.27`, TTL 10 minutes.
2. Agent (or Nink) stages the pin bytes on the stick (home dir or USB) — no root needed to stage.
3. Redeem: kiosk “Break-glass” or `stickllm-break-glass <token>` over existing SSH.
4. Helper: verify → backup under `/var/lib/stickllm/hotfix-pin-bak/<UTC>/` → atomic replace → sha256 check → log → print rollback.

No shared root password, no sudoers edit, no livepatch widen, no rebake required **once the helper exists in the image**. (Chicken-and-egg: the **first** image that contains the helper still needs a normal bake/update; after that, pin fills and similar allow-listed files do not.)

## 7. Interaction with sudoers, livepatch, hotfix

| Mechanism | Role after break-glass exists |
|---|---|
| **Test-mode sudoers** | Unchanged. Still no `stickllm-hotfix` NOPASSWD for `stickllm-test` (ISS-281). |
| **stickllm-hotfix** | Stays the lab staging installer. Grant action `run_named_maintenance` may invoke it **as root** when Nink’s token says so; everyday SSH users still cannot. PINHF1 pin allow-list inside hotfix remains the content policy for pins. |
| **stickllm-livepatch** | Stays narrow (appagent / share / ui apps). **Do not** widen it to `/usr/local/lib/*.pin`. Grants that install pins go through the pin allow-list action, not livepatch. |
| **stickllm-updater** | Unrelated channel for whole-OS updates; continues to use the same pubkey. Grants must not install unsigned OS slots. |

## 8. Key storage and rotation

- **Private:** Nink’s USB seed only; two offline copies; never OneDrive/repo/chat ([UPDATE-SIGNING-KEY.md](../UPDATE-SIGNING-KEY.md) §§1–2).
- **Public:** baked `update-pubkey.json` (already gated by build kind).
- **Rotation:** same hand-over as updates (new pubkey in OS slot, signed by old key). Old grants become invalid when the stick trusts a new key_id.
- **Lab vs prod seeds:** a lab-key stick only accepts lab-signed grants; prod-key sticks only prod-signed. No cross-signing.

## 9. Test plan (when implemented — not scheduled)

1. Unit: canonical encoding, sig verify, expiry, skew, wrong key_id, wrong stick_id, wrong version, replay nonce, oversized token, unknown action.
2. Pin action: good pin install + backup + rollback line; refuse non-allow-listed path; refuse bad pin content (reuse PINHF1 tests).
3. Release image: helper present but redeem refused without opt-in; with opt-in, exact-match version still enforced.
4. Lab twin vs release diff gate: enablement flag listed in known diffs.
5. Signing: grant signed with Update Admin / livepatch-family tool against USB seed; key guard refuses mismatched seed.
6. Hardware: one lab stick redeem via kiosk paste and via USB file; confirm log line; confirm no standing sudo change after TTL.
7. Negative: stolen token after expiry; token for stick A on stick B.

## 10. Open decisions for Nink

1. **stick_id source:** USB serial of STICKLLM-OSA / data partition, `/etc/machine-id`, StickLink device id, or a bake-time random id written to DATA? (Prefer something visible on the kiosk so Nink can type it into the signer.)
2. **Release default:** keep **off** forever unless a GRUB opt-in, or allow a rare “support” bake flag?
3. **v1 actions:** pin-file only, or also `run stickllm-hotfix`, or also boxed root shell?
4. **UX:** kiosk dialog only vs also CLI on lab SSH?
5. **Replace F10?** Recommendation no for v1 (§5); confirm.
6. **Clock:** require NTP before redeem, or allow “expires within ±N minutes of issued_at” with a larger skew for air-gapped sticks?
7. **Target version:** first possible after the helper lands — likely **v0.8.28+** (alongside or after PINHF1). **Do not schedule a bake from this doc.**

## 11. Effort and target (estimate only)

| Slice | Scope |
|---|---|
| Stick helper + unit tests + kiosk paste UI | Medium — new overlay bin/unit, verify path reused from livepatch/updater, allow-list table, logging, PINHF1-shaped pin action |
| Signer CLI (offline, USB seed, key guard) | Small–medium — extend or sibling of `sign-livepatch.py`; no new key ceremony |
| Build-kind / twin diff gate + docs | Small |
| Release opt-in GRUB/cmdline | Small if deferred behind a flag |

**Target:** design acceptance → implement on a normal feature branch → bake only when Nink pulls it into a named NEXT (e.g. v0.8.28). This document alone does **not** authorize a bake, sign, publish, tag, or push.

## 12. Non-goals

- Shared or per-image root passwords.
- Broadening `stickllm-test` sudoers or livepatch prefixes.
- StickApp involvement.
- Agents holding or invoking the private seed.
- Automatic remote grants over the network in v1.
