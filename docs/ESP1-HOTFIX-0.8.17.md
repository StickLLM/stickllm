# ESP1 hotfix for stock 0.8.17 (Errno 30)

Maintainer handoff. **America/Toronto** notes from 2026-12-06 lab on stick `10.0.0.165`.  
Do **not** bake an ISO or publish to R2 from this doc alone — Nink decides.

Related: **ISS-229 / ESP1**, **ISS-231 / VER2**, [UPDATE-SHIP.md](UPDATE-SHIP.md), [NEXT-0.8.17.md](NEXT-0.8.17.md).

---

## What is broken

Stock **published** StickLLM **0.8.17** (stable update tar `932f541e…`, prod-2026-12) can **download and write the inactive OS slot**, then fails when writing the trial flag:

```text
OSError: [Errno 30] Read-only file system: '/run/stickllm/esp/EFI/stickllm/grubenv.tmp'
```

**Cause:** Boot mounts the ESP **ro** at `/run/stickllm/esp` (`run-stickllm-esp.mount`). Stock `install()` does a plain `mount -o rw <device> <path>` on an **already-mounted** path, which does **not** flip the mount to rw. Slot mkfs/extract can succeed; `grubenv` trial write fails.

**Not fixed in the published 0.8.17 squash.** ESP1 is **in git** (`stickllm_updater.install`: `findmnt` → `mount -o remount,rw`) but that code is **not** in the stable tar Nink published.

---

## Clean-boot test verdict (2026-12-06)

| Step | Result |
|------|--------|
| Commit 0.8.17 trial on slot A | OK — `slot=a`, no `trial_slot` |
| Reboot into clean stock 0.8.17 | OK — no ESP1 on stick; leftover `*.bak-esp1` removed |
| Point at lab (labelled 0.8.19; old payload) | OK — Check shows available |
| UI Download and install (Nink) | Slot write ran; **Errno 30** on grubenv (~00:45 America/Toronto) |
| Skipped “Downloading…” UI | Local staged `…/updates/staging/os-0.8.19.tar` already present (not CDN) |
| After | Still **0.8.17** slot A; lab `update-url` removed; status cleared to failed |

**Verdict: stock 0.8.17 cannot complete self-update.** Users need ESP1 in a **newer** published update (e.g. **0.8.18**) or a one-time manual remount (below).

---

## One-time manual remount (sticks already on stock 0.8.17)

Use only on a stick that already has a **verified staged** update and failed at grubenv, **or** before Install when you know ESP is ro. Prefer shipping 0.8.18 with ESP1 baked into the updater for real users.

As root on the stick (SSH Test/Terminal; never log the password):

```bash
# Confirm RO mount
findmnt -T /run/stickllm/esp -o TARGET,SOURCE,OPTIONS

# One-time: make ESP writable for this boot
mount -o remount,rw /run/stickllm/esp

# Then retry install the normal way (UI About → Updates → Download and install)
# or: stickllm-updater check && stickllm-updater install
```

If Install already wrote the inactive slot but left no trial flag, remount rw then either re-run install (will mkfs the inactive slot again) or manually set trial only if you know the slot contents are correct (maintainer-only; easy to get wrong — prefer re-install after remount).

After a successful trial boot + health + commit, leave ESP as the boot unit remounts it (usually ro again after reboot).

**Runtime remounts do not persist across reboot.** Editing `/usr/local/lib/stickllm_updater.py` on a running squash overlay may also vanish on reboot unless the inactive slot was rewritten — do **not** treat a RAM hotfix as shipped.

---

## How the fix rolls forward (0.8.18 via update)

1. Land ESP1 in the **OS image** that becomes update **0.8.18** (already in tree on branch with remount logic).
2. Nink signs/publishes **0.8.18** to stable (Update Admin / ship-update) — **new version**, not overwrite 0.8.17.
3. Sticks on **stock 0.8.17** still have the **buggy** updater, so the **first** hop 0.8.17→0.8.18 hits the same Errno 30 unless:
   - operator does the **one-time remount** before that Install, **or**
   - a temporary bridge (out of band) remounts ESP for that one install.

Once a stick is **running 0.8.18** (ESP1 in the running updater), further updates remount correctly without manual steps.

**Important:** Publishing a higher version that still contains the **old** updater does not help. The running stick’s updater must remount, or ESP must be rw for that install.

---

## ISS status (as of this handoff)

| Id | Short | Status |
|----|-------|--------|
| **ISS-229** | **ESP1** | In tree → bake **next** (after published 0.8.17). Clean-boot lab: stock **fails** Errno 30. |
| **ISS-231** | **VER2** | Agreed → implement (tooling): refuse sign when squash `stickllm.json` ≠ labelled version unless explicit lab `--allow-relabel`. |
| **ISS-228** | **UA3** | Banner/override display fix; **not** the cause of lab 0.8.19 carrying 0.8.16-era bits (that was SM1 retarget). |
| **ISS-230** | **SU2** | Settings Check vs About Install clarity — next image. |

Stable manifest **held** for now (Nink): Drive/hybrid ISOs through 0.8.15 have **no** updater; only prod-key A/B sticks (lab USB) can see stable 0.8.17. Do **not** change the stable manifest overnight unless Nink says pull.

---

## ISO / `downloads/` caveats

| Fact | Detail |
|------|--------|
| Update Admin ≠ ISO publish | Admin/`ship-update` publish **OS tars** under `v1/stable\|lab/` only. |
| ISO host | Separate: `scripts/publish-downloads.py` → `updates.stickllm.com/downloads/vX.Y.Z/`. |
| R2 `downloads/` (at handoff) | Was empty for 0.8.17; **now** has `v0.8.18/` (see [RESTORE.md](RESTORE.md)). |
| Earlier attempt | **v0.8.16** `publish-downloads.py` **failed** mid-upload (`ConnectionResetError` on ~35 GiB `.img`); log `out/_r2_downloads_publish.log`. Nothing left under `downloads/`. |
| Where users get ISOs (at handoff) | Was **Google Drive**; **superseded** — current ship is R2 `downloads/v0.8.18/` (see [RESTORE.md](RESTORE.md)). |

Do **not** publish downloads or change Drive overnight from this handoff.

---

## Morning test checklist (Nink)

Stick should still be **committed slot A / 0.8.17**, stable URL (no lab `update-url`), stock updater.

1. **Boot / LAN** — confirm kiosk up; note 10-word SSH password if needed; LAN IP (was `10.0.0.165`).
2. **Identity** — About shows **0.8.17**; Settings → System / About Updates present (SU1 in this image).
3. **ESP** — optional: `findmnt -T /run/stickllm/esp` expect **ro**.
4. **Stable Check** — About → Updates → Check. Expect **Current Version** (already on 0.8.17) unless a newer stable was published overnight (**should not** have been).
5. **Do not** Install lab 0.8.19 again unless deliberately retesting ESP1 (will Errno 30 without remount).
6. **Manual remount drill (optional)** — if retesting: remount ESP rw → Install a higher labelled update → confirm trial grubenv writes → **abort trial / do not commit old payload** → return to slot A 0.8.17 + stable URL.
7. **Product smoke** — vault unlock, model/health, StickLink pair if in scope.
8. **Decide with docs** — one-time remount vs bake/sign **0.8.18** with ESP1 for the forward hop; whether to pull stable 0.8.17 manifest.

**Agent constraints overnight / morning unless Nink says otherwise:** no ISO bake, no R2 publish (stable/lab/downloads), no stick or stable-manifest changes.
