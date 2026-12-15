# Release cut checklist

Maintainer-only. Never overwrite a published tag, R2 download object, or checksum file with different contents. Rolling window: [RESTORE.md](RESTORE.md). Bake loop: [DEV-WORKFLOW.md](DEV-WORKFLOW.md) · [BUILD.md](BUILD.md).

Current **N** = **v0.8.29** · **N-1** = **v0.8.18** · bake list [NEXT-0.8.29.md](NEXT-0.8.29.md) · consumer flash **`.img.xz`** (64 GB+) — [FLASH.md](FLASH.md) / [UPGRADE.md](UPGRADE.md).

## Before bake

- [ ] Must-bake rows in `docs/NEXT-<next>.md` are **In tree → bake** (or honestly deferred).
- [ ] `ISSUES.md` open items for this ship have Fix lines; no “agreed” fix only in chat.
- [ ] `CHANGELOG.md` `## Unreleased (→ vX.Y.Z)` lists those ISS ids.
- [ ] Worktree on local disk (not OneDrive). `main` (or release branch) contains the tree you will tag.
- [ ] Version string in tree (`stickllm.json` / About) matches the new `STICKLLM_VERSION`.

## Bake

```bash
./scripts/verify-host.sh
./scripts/download-model.sh
./scripts/build-llama-server.sh   # only if binaries missing / forced
STICKLLM_VERSION=X.Y.Z ./scripts/build.sh
# → out/vX.Y.Z/StickLLM-vX.Y.Z.iso (+ SHA256SUMS; integrity-checked in-build)
```

- [ ] ISO path is **new**: `out/vX.Y.Z/StickLLM-vX.Y.Z.iso` — never reuse an existing shipping name.
- [ ] Record SHA-256 into `checksums/vX.Y.Z.sha256` (new file).
- [ ] Spot-check size / integrity (do not flash truncated hybrids).

### Or: promote the tested lab twin (ISS-312 / PROMO1)

When the lab-key bake of X.Y.Z already passed the hardware test, `scripts/promote-to-prod.py` makes the production bake folder from those exact bytes instead of a second bake: only the update key (and, for `--target-kind release`, the build-kind label and release marker) change, proven file by file in `PROMOTE-PROOF.json`. Runbook: [UPDATE-SIGNING-KEY.md section 8](UPDATE-SIGNING-KEY.md#8-promote-a-tested-lab-image-to-the-production-key-no-rebake). Its `SHA256SUMS` becomes the new `checksums/vX.Y.Z.sha256`; the hardware smoke below still runs on the promoted IMG.

## Hardware gate

- [ ] Flash a lab stick (Rufus DD or maintainer safe-flash + **full readback**) — [FLASH.md](FLASH.md).
- [ ] Smoke: boot menu, kiosk, baked model or NInfer path, vault unlock, Agent Zero if in scope.
- [ ] Model ready after load (ISS-308 / WARM1, item 38), on the stick (copy `scripts/selftest-model-warmup.py` over; read-only):
  1. Settings → Startup model: Load at startup = Yes. Reboot, unlock the vault, then run `python3 selftest-model-warmup.py boot` → **PASS** (or WARN with a visible warmup error): footer shows the model name with no load bar within 60 s of llama `model loaded`; `llama-warmup.json` is `ready` (never stuck at `waiting`).
  2. Models → Load another model, run `python3 selftest-model-warmup.py manual` right before clicking → same result.
- [ ] NVIDIA driver (item 39): `bake-report.json` shows the driver + CUDA next to the IMG hash, `freshness` current (or a recorded `--allow-old-driver` reason); self-test HW-10 PASS on the RTX 3090 and HW-11 PASS on every box (HW-10 SKIP on the RX 570 is expected).
- [ ] Only after confirm: publish.

## Publish (immutable once done)

- [ ] Tag per the **release tag rule** below (never before the lab update test passes and Nink approves).

## Release tag rule (ISS-301 / TAG1)

A version tag is created **once**, by hand, and only when all of these hold:

1. The **lab update test passed** for X.Y.Z (lab stick updated to X.Y.Z and committed; see [UPDATE-SHIP.md](UPDATE-SHIP.md#lab-test-stick)) **and Nink approved** the tag. Merging PRs or a green bake is not a reason to tag.
2. The tag goes on the commit **stamped in the image**: `commit` in `opt/stickllm/ui/stickllm.json` of the baked squashfs (`BUILD_COMMIT` from `scripts/build.sh`), never on a later merge or docs commit. Read it read-only:
   ```powershell
   C:\Python314\python.exe -c "import importlib.util as u;s=u.spec_from_file_location('m','scripts/make-update-bundle.py');m=u.module_from_spec(s);s.loader.exec_module(m);print(m.read_squash_json(r'<bake>\update-slot\live\filesystem.squashfs','opt/stickllm/ui/stickllm.json')['commit'])"
   ```
   That commit must already be on GitHub (reachable from `main`).
3. Verify the tag does not exist, locally and on GitHub: `git rev-parse -q --verify refs/tags/vX.Y.Z` prints nothing and `git ls-remote --tags origin vX.Y.Z` prints nothing. If either prints a line, **stop**.
4. Create and push only that tag: `git tag -a vX.Y.Z <stamp commit> -m "..."` then `git push origin refs/tags/vX.Y.Z` (never `--tags`, never `-f`).
5. **Never move, delete or re-push a tag once pushed.** If a tag turns out wrong, leave it and record the facts in NEXT/ISSUES (example: `v0.8.25` sits on merge `c8c421b`, while the image is stamped `7ff7e50`; the only difference is `checksums/v0.8.25.sha256` + 2 docs files; kept as is, Nink 2026-12-10).
6. **GitHub Release only after step 4.** New release → Choose a tag lists **remote** tags only. If `vX.Y.Z` is not in the picker, push the annotated tag first and refresh — do not create a different tag from the UI. Paste notes from `docs/RELEASE-NOTES-X.Y.Z.md` when it exists (e.g. [RELEASE-NOTES-0.8.29.md](RELEASE-NOTES-0.8.29.md)); link the R2 download (`.img.xz` / ISO); **do not attach** multi‑GB binaries (GitHub asset limit). Same rule: [RELEASE-PROCESS.md](RELEASE-PROCESS.md) §13.
- [ ] GitHub Release for `vX.Y.Z` (after tag is on `origin`; notes + R2 link; no binary attachments).
- [ ] Publish via `scripts/publish-downloads.py` to `downloads/vX.Y.Z/` + `downloads/latest.json`; verify against `checksums/vX.Y.Z.sha256` (consumer flash is usually `StickLLM-vX.Y.Z.img.xz`).
- [ ] Do **not** replace an existing `downloads/vN/…` object with a different digest.

## Docs / tracking after ship

- [ ] Mark `docs/NEXT-X.Y.Z.md` **SHIPPED** (ISO name + full checksum); point new work at `docs/NEXT-<X.Y.Z+1>.md`.
- [ ] Move shipped ISS ids to **Closed — shipped in vX.Y.Z ISO** in `ISSUES.md`.
- [ ] Move CHANGELOG Unreleased bullets under `## X.Y.Z`.
- [ ] Bump front-door stamps: README, FEATURES, FLASH, RESTORE, BOOT, docs/README, preserve-shipping / stickllm-context rules → **N** = new, **N-1** = previous N.
- [ ] Create empty `docs/NEXT-<next>.md` for the following bake.

## Rolling window

Keep recoverable **N** and **N-1** only. Older R2/local ISOs may be removed after N advances; never reuse their names for different bits. See [RESTORE.md](RESTORE.md).

## Lab hotfix ≠ shipped

A fix copied onto one running stick is **not** in the named ISO until a new bake contains it. Say so in NEXT Truth table. Do not tell anyone a fix is “in this build” unless the flashed ISO checksum matches.
