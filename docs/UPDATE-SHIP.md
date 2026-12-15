# Ship an OS update to a stick

There is **one** signing process, the same for every release and both channels: **Update Admin**, run from the canonical `main` worktree. Host: `https://updates.stickllm.com` (Cloudflare R2 bucket `stickllm-updates`).

**Hard rules**

- Never put the Ed25519 seed or R2 secrets in the repo, chat, logs or the ISO. The seed stays on Nink's USB; Update Admin reads it only to sign and never shows, logs or copies it.
- Lab-signed manifests go only to `v1/lab/`. Stable refuses lab keys.
- Only **release** builds (`STICKLLM_BUILD_KIND=release`) go to `v1/stable/`; a lab build is refused for stable.
- Do not publish to `v1/stable/` without Nink's explicit go. Publishing is a separate click after signing and verification pass.
- StickApp is read-only for this flow.

## Trust matrix

| Stick pubkey (`update-pubkey.json`) | Accepts |
|-------------------------------------|---------|
| `lab-2026-12` | Lab-signed manifests |
| `prod-2026-12` | Prod-signed only |

Public keys in tree: `docs/update-pubkey.lab-2026-12.json`, `docs/update-pubkey.prod-2026-12.json`.

## The canonical copy

- Code: `tools/update-admin/` on `main`. The signing core it calls is `scripts/make-update-bundle.py` (build, guards, verify) and `scripts/publish-update.py` (upload).
- Checkout: a local-disk worktree on `main`, used only for signing: `C:\Users\peter\stickllm-main-wt`. Never OneDrive.
- Launch: the Desktop shortcut **StickLLM Update Admin** points at `<main worktree>\tools\update-admin\Update-Admin.bat`. The Desktop holds no copy of the tool.
- `Update-Admin.bat` runs the checkout it lives in and refuses to start if that checkout is not on `main`, has local changes under `scripts/ tools/ overlay/ checksums/`, or is behind GitHub `main` (it prints the `git pull --ff-only` to run). So the page always runs the reviewed code, with these guards. The "behind" check runs `git fetch -q origin main` (read-only network; never pulls); offline it warns and starts.

## Release: sign, verify, publish

Inputs: the bake folder for version X.Y.Z (holds `StickLLM-vX.Y.Z.img` and `StickLLM-vX.Y.Z-ab-source.iso`, e.g. `E:\stickllm-v0820-out\v0.8.25`), `checksums/vX.Y.Z.sha256` committed on `main`, and Nink's USB with `update-signing-seed.bin`. A folder made by `scripts/promote-to-prod.py` from a tested lab twin (ISS-312; [UPDATE-SIGNING-KEY.md section 8](UPDATE-SIGNING-KEY.md#8-promote-a-tested-lab-image-to-the-production-key-no-rebake)) is a bake folder like any other and goes through the same checks below.

1. Double-click **StickLLM Update Admin**. It opens `http://127.0.0.1:8765/`.
2. **1 Key:** insert the USB. The page shows the exact key file path it found and reads nothing until you click **Use this key file**; a new or changed path asks again. Then it shows the key id and fingerprint (never the seed).
3. **2 Bake folder:** the folder above. Stable always signs from a bake folder; an old `.tar` is accepted only for lab tests (Advanced).
4. **3 Version:** X.Y.Z. Channel (Advanced) is `stable` for customers, `lab` for lab sticks. Leave **Min version** empty: it is always `0.8.16` (see min-from rule).
5. **Sign and publish.** The page runs these checks, in order, and stops at the first failure without writing a signed manifest:

| # | Check | Stops when |
|---|---|---|
| 1 | ISO and IMG match `checksums/vX.Y.Z.sha256` | the bake files are not the ones recorded |
| 2 | **Slot guard:** `live/{vmlinuz,initrd.img,filesystem.squashfs}` are extracted from the ISO into `<bake>/update-slot`, and every file hash plus the version must equal `SLOT-MANIFEST` on the IMG's `STICKLLM-OSA` partition | the update would differ from the flashed image |
| 3 | Version label equals `opt/stickllm/ui/stickllm.json` in the squashfs (VER2) | wrong version number |
| 4 | Stable only: `etc/stickllm/build-kind` is `release` | a lab build aimed at customers |
| 5 | **Key guard:** the seed's public key equals `usr/local/share/stickllm/update-pubkey.json` baked in the image | wrong USB / wrong key (sticks would reject the update) |
| 6 | Sign: `StickLLM-os-X.Y.Z.tar` + `manifest.json` in `out\update-X.Y.Z-<channel>\` | — |
| 7 | **Verify after signing**, the way a stick does it: signature checks with the image's key; version, URL and min-from are right; tar size and sha256 match the payload; offered to a 0.8.16 stick and not again to an X.Y.Z stick; the tar passes the stick's SLOT-MANIFEST read-back and equals OS-A of the IMG; a tampered manifest is rejected; the other known key does not accept it | any FAIL: "do not publish" |
| 8 | Publish dry-run (nothing uploaded) | name already on the host, wrong key for the channel |

6. The confirm box lists every PASS line, the key, the source and the min-from. **Cancel** uploads nothing; the signed folder stays in `out\` for review. **Yes, publish** uploads tar then manifest (only after Nink's go for stable), then reads the public manifest back.

The checks (2, 5, 7) live in `scripts/make-update-bundle.py` (`prepare_slot_from_bake`, `require_seed_matches_image`, `verify_bundle`), so the advanced `/api/sign` path and the CLI get the key guard too. Tests: `tests/test_update_signing_guards.py`.

### Min-from rule

`min_version_to_update_from` is always **0.8.16**, the first A/B image (data format 1). It is never the currently published version: the host offers only the newest manifest, so a stick two releases behind would otherwise be told to "update to N first", which it can never download. Raise it only when a release changes the data format, and then by an agreed fix (ISSUES + NEXT).

### Key hand-over update

A hand-over update (UPDATE-SIGNING-KEY.md section 5) is signed with the **old** key while the image carries the new one. The key guard allows exactly that only when the old key's public file is passed as `handover_pubkey`; the page has no field for it, so a hand-over needs an agreed change first.

## Lab vs stable

| Channel | Manifest | Who checks it | Publish rule |
|---------|----------|---------------|--------------|
| `stable` | `v1/stable/manifest.json` | every shipped stick (no `update-url` override) | release builds only, prod key, Nink's explicit go |
| `lab` | `v1/lab/manifest.json` | only sticks with the lab `update-url` override | lab or release builds; never shown to customers |

Both channels are signed with the same Update Admin flow; only the channel (Advanced) differs. The image's key decides who can verify it: images from v0.8.18 on carry `prod-2026-12`, so lab and stable updates for them are both signed with the prod seed.

## Lab test stick

**10.0.0.165** is the designated lab test stick (Nink, 2026-12-10). It keeps the lab override `/mnt/stickllm-data/stickllm/update-url` = `https://updates.stickllm.com/v1/lab/manifest.json` on purpose, so it is offered every lab publish. On 0.8.25 that file is root-owned and cannot be changed in the field (test-mode sudo is a fixed list, the kiosk Terminal has no sudo); a lab/prod picker is planned (ISS-300 / CHAN1).

**SSH login depends on the version the stick runs** (kiosk shows the version):

| Stick version | User | Password |
|---------------|------|----------|
| v0.8.22 and older (e.g. 0.8.18) | `stickllm` | random 10-word phrase made at every boot, shown on the kiosk / F10 |
| v0.8.23 and newer (SSH v5.2, ISS-260; e.g. 0.8.25) | `stickllm-test` | none at boot; **F10** (after the vault passcode) shows a 5-word password valid for one login within 5 minutes, or for repeat logins until the deadline if **Keep SSH open** is ticked (1 h default, 12 h cap). Test-mode boots only. |

An update reboot ends the old password; ask Nink for a fresh one. Never `stick` or `root`. On 0.8.25 `stickllm-test` may run only `stickllm-livepatch` and `stickllm-updater check|install|commit|status` as root.

**Test an update** (Nink drives it from the kiosk: About → Updates → Check → Download and install → restart; the boot health check commits). Read-only watch over SSH:

```text
stickllm-updater status      # downloading → installing → trial (slot b, reboot_required) → after reboot: idle, committed
stickllm-updater check       # available before; nothing newer after
```

Shipped sticks (default channel `stable`, no `update-url` override) check stable.

## After the update test: tag + GitHub Release

Tag `vX.Y.Z` only after the lab update test above passed **and** Nink approved, on the commit stamped in the image (`commit` in `opt/stickllm/ui/stickllm.json`, i.e. `BUILD_COMMIT`), after `git ls-remote --tags origin vX.Y.Z` shows it does not exist. Never move or delete a pushed tag. Full rule: [RELEASE.md](RELEASE.md#release-tag-rule-iss-301--tag1).

**GitHub Release:** create it **after** that tag is pushed. The New release tag picker only shows tags already on GitHub — if `vX.Y.Z` is missing, push GO-3 first (do not invent a tag in the UI). Paste `docs/RELEASE-NOTES-X.Y.Z.md`; link R2; do not attach the `.img.xz` / ISO. Process: [RELEASE-PROCESS.md](RELEASE-PROCESS.md) §13.

## Stick helpers

| File | Purpose |
|------|---------|
| `/mnt/stickllm-data/stickllm/update-url` | Full manifest URL override (survives updates) |
| `/usr/local/share/stickllm/update-pubkey.json` | Trusted public key |
| `/run/stickllm/update.json` | Live updater status |

**Commit health note:** `stickllm-updater` treats `/health` HTTP 200 as UI/gateway OK. On this product `/health` stays **503 until a model is loaded**, so trial commit waits (or needs `model_activate` then `stickllm-updater commit`). Services can be "active" while `/health` is still 503.

**ESP1 (stock 0.8.17):** published stable Install can fail with Errno 30 on ESP `grubenv.tmp` (ESP mounted ro). Fix in tree for the **next** update; handoff + one-time remount + morning checklist: [ESP1-HOTFIX-0.8.17.md](ESP1-HOTFIX-0.8.17.md).

## Check what is public (read-only)

```text
C:\Python314\python.exe scripts\ship-update.py verify --channel stable --expect-version X.Y.Z
```

`scripts/ship-update.py create` / `make-update-bundle.py` / `publish-update.py` on the command line are the low-level pieces Update Admin uses (tests, lab relabels). They are not the release process.

## History

Lab 0.8.17 (ISS-220) was signed with the lab seed through `ship-update.py` / `make-update-bundle.py`; stable 0.8.17 was prod-signed and published by Nink in Update Admin (launched from the OneDrive Desktop bat, running `C:\Users\peter\stickllm-v0812-int-wt`). Since ISS-297 (PR #28) Update Admin on `main` with the guards above is the only process.

**First run, v0.8.25 → lab (2026-12-10, America/Toronto):** Nink signed in Update Admin on `main` (`f45f3e5`) from `E:\stickllm-v0820-out\v0.8.25` (IMG `bde3e6cd…`, image built from `7ff7e50`, tag `v0.8.25`), key `prod-2026-12`, min-from 0.8.16; all guard and verify checks passed; published to `v1/lab/` (tar `3bbd00b6…`, 2983710720 bytes). Independent read-only check: signature verifies with `prod-2026-12`, published manifest = signed one, tar hash/size match, tar slot = OS-A of the IMG, stable untouched (0.8.17). Lab test stick 10.0.0.165: 0.8.18 (slot a) → check offered 0.8.25 → install → trial slot b → committed b at 22:45 (`prod-2026-12` still trusted). Test **passed**.

**Lab channel, 0.8.24 → 0.8.29 (2026-12-14, America/Toronto):** Stick `10.0.0.165` pointed at lab via LABURL1; OTA install → reboot; vault kept. Agent Zero showed step 6 ~1 min then OK (ISS-356 / A0OTA6 — expected readiness wait, not Data reinstall). Check → Current Version; model load + reboot stayed on **0.8.29**. Test **passed**.

**Stable channel, 0.8.25 → 0.8.29 (2026-12-14, America/Toronto):** Nink production stick on default stable. First Check showed Current Version because the vault was corrupt (no WiFi → update host unreachable; UPK1 idle copy). After vault/WiFi restored: Check offered 0.8.29 → download/install → reboot; stayed on **0.8.29**. Test **passed**.
