# v0.8.17 — NEXT (in tree; not shipped)

Follows lab v0.8.16 bake 6 (img `5aad02bc…9075` on Disk 3; lab-key, not public ship). **Nink approved v0.8.17 bake 2026-12-05** (128GB A/B release image; flash + full test; **do not publish**). StickApp remains read-only.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **v0.8.16 lab bake 6** | Flashed Disk 3 …6940; Nink boot-tested 2026-12-05. Lab-key only. |
| **Branch `cursor/r2-multipart-retry-310e`** | Bake branch for v0.8.17 (includes followups + UPK1/VER1/TRIAL1/CRED1/PW1). |
| **Lab stick `10.0.0.165`** | Committed **slot A / stock 0.8.17** (sha `932f541e…`). Clean-boot lab Install → **ESP1 Errno 30** (stock cannot self-update). Lab URL cleared. Handoff: [ESP1-HOTFIX-0.8.17.md](ESP1-HOTFIX-0.8.17.md). Nink morning-tests 0.8.17; **no** overnight bake/publish. |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **WPX1** | Remove zero-identity `#wp1:` Wi‑Fi pair UI + offer/claim (keep StickLink `#sl1:` + F9 LAN code; keep device ID discovery) (ISS-213) | In tree + lab stick → bake v0.8.17 | Offer/claim return 410 `wp1_removed`. Devices copy points at F9 + StickLink. |
| **FW1** | Files open in Browser window (URL bar + taskbar), same-origin file/docs URLs; `/api/files/read` allows `frame-ancestors 'self'` (ISS-214) | In tree + lab stick → bake v0.8.17 | WinBox + `frame-ancestors 'none'` caused “127.0.0.1 refused to connect”; fixed to `openBrowser` (app=false) + CSP. |
| **WC1** | Welcome / setup default-model centre block no longer dumps RX 580 / “no tool looping” verified prose (ISS-215) | In tree + lab stick → bake v0.8.17 | Verified pill only on setup default-model card. |
| **VP1** | Vault create progress includes keygen; 100% only when fully done (ISS-216) | In tree + lab stick → bake v0.8.17 | `keygen` stage + rebalanced percents; 100 only on `done`. |
| **PH1** | BIP39-style vault recovery phrases (~≥100 bits) + SSH word-phrase proposal/impl (ISS-217) | In tree + lab stick → bake v0.8.17 | BIP39 12-word vault; 10-word SSH phrase (~110 bits); OCR fallback. |
| **PW1** | SSH test-password display: exact hyphens, no spaces, large font (ISS-209) | In tree → bake v0.8.17 | Nink OK with format; agents need photo-readable display. |
| **UPK1** | Bake **prod** update public key only (never `lab-2026-12` in customer ISO/update tar) + About “Current Version” idle (ISS-218) | In tree + lab stick → bake v0.8.17 | Lab stick restored to prod after 0.8.19 OS left lab key; release tar/ISO must not bake lab. |
| **CG1** | Refresh stale catalog pins + release-gate check (ISS-219) | In tree → bake v0.8.17 | HF LFS audit 13/13 OK; `scripts/check-catalog-pins.py` added; release-gate green on prod key. |
| **UPH1L** | Lab update host e2e + ship-update runbook (ISS-220) | In tree + lab stick → bake v0.8.17 | Stable **0.8.17** published (sha `932f541e…`). Stick pointed at stable (lab override removed). **Blocked on Nink UI Install** → trial/commit. |
| **SM1** | Existing-tar version bump rewrites SLOT-MANIFEST (ISS-221) | In tree → bake v0.8.17 | Fixes stick “slot manifest is for a different version” on resign bumps. |
| **UA1** | Update Admin one-page Sign and publish (ISS-222) | In tree → bake v0.8.17 | Stable default; lab under Advanced; R2 part retries included. |
| **UA2** | Update Admin kill stale :8765 before start (ISS-223) | In tree → bake v0.8.17 | Stale in-memory server + new static → plain 404; bat + no SO_REUSEADDR. |
| **UA3** | Override update path updates step 2 banner + confirm source/slot (ISS-228) | In tree → bake v0.8.17 | `/api/inspect-tar`; Advanced input refreshes name/size/slot; confirm shows source path. |
| **ESP1** | Install remounts ESP rw when already mounted RO (ISS-229) | In tree → bake **v0.8.18** (not in published 0.8.17) | Clean-boot proof: stock 0.8.17 Install → Errno 30. One-time remount or ship in 0.8.18; see [ESP1-HOTFIX-0.8.17.md](ESP1-HOTFIX-0.8.17.md). Tracked in [NEXT-0.8.18.md](NEXT-0.8.18.md). |
| **SLOT1** | OS slots 6 GiB (was 10 GiB) (ISS-232) | In tree → bake **v0.8.18** | See [NEXT-0.8.18.md](NEXT-0.8.18.md). Mixed fleet: existing 10 GiB sticks stay; OTA cannot repartition. |
| **SU2** | Settings Check vs About Install clarity (ISS-230) | Agreed → implement next | One obvious Install where Check is / clear labels + state. |
| **SU1** | Settings → System Online check for updates (ISS-224) | In tree + lab stick → bake v0.8.17 | Commit `2e9eb03`; hotfixed on `10.0.0.165` (0.8.16) 2026-12-06. |
| **VER1** | Ship labels should match real OS content (ISS-226) | In tree → bake v0.8.17 | Updater trusts signed manifest + tar/slot hashes; it does **not** require squash `stickllm.json` == manifest version. Bake real **0.8.17** bits when that is the label. |
| **VER2** | Update Admin / ship-update refuse label≠squash OS version (ISS-231) | Agreed → implement (tooling) | Read squash `stickllm.json` before sign; refuse mismatch unless explicit lab `--allow-relabel`. UA3 was display-only; lab 0.8.19 content mismatch was SM1 retarget of 0.8.16-era bits. Stable 0.8.17 confirmed real (`932f541e…` / squash `06f3d931…`). |
| **TRIAL1** | Trial boot model/health so commit is not stuck on llama-down (ISS-226) | In tree → bake v0.8.17 | `os_commit` auto-kicks default Spark load; wait 480s. |
| **CRED1** | Release gate: no hardcoded/default passwords in ISO/tar/squashfs (ISS-225) | In tree → bake v0.8.17 | `scripts/check-release-creds.py` in build.sh pre+post. |

## Later (design only — not this bake)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **VS1** | User-chosen update version (incl. downgrade) (ISS-227) | Agreed → design only (future) | Channel needs a **versions list**, not only one “latest” manifest. Stick installs **one** chosen version into the inactive A/B slot; the other slot stays the fallback. Each version keeps its own **signed** manifest; **min-from** rules still apply (block unsafe jumps). Motivation: a release can break; users must be able to roll back without a re-flash. |
| **VS1 / GRUB** | GRUB/bootloader updates are outside A/B fallback | Design constraint (same ISS-227) | GRUB on **STICKLLM-BT** runs **before** slot logic. A bad GRUB/EFI update can **brick** the stick with no A/B rescue. If ever done: keep a fallback copy, write the new bootloader **beside** the old, verify, switch only after verification; ideally gated behind a tested one-time post-update script. Prefer not to ship GRUB changes in normal OS slot updates. **Reflash is last-resort recovery** for a bricked stick (loses data unless backed up) — so GRUB changes should be rare and heavily tested. |

## Rules

Record every newly agreed fix here, in ISSUES.md and in CHANGELOG Unreleased in the same turn. Do not overwrite v0.8.16 lab artefacts or any shipping tag.
