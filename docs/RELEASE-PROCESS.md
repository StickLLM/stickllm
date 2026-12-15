# Release process (canonical, end to end)

**This is the one release process.** Every StickLLM release follows these steps in order, from scope freeze to rollback. Other docs give detail for single steps and link here; where they disagree, this file wins and the other doc gets fixed.

**Standard release shape (Nink, 2026-12-11).** Every release bakes **two images from the same commit**: a **lab twin** (`--kind lab`) and a **release image** (`--kind release`).

1. Bake the lab twin first, then the release image (step 6).
2. Both pass the lab/release diff gate (step 7) before anything is flashed.
3. The lab twin is flashed and tested first (steps 10–11).
4. The **release image** is the only one Nink signs for production, in Update Admin (step 12). The lab twin is never signed for stable and never published.

- Detail docs: bake mechanics [BUILD-RUNBOOK.md](BUILD-RUNBOOK.md) · signing and update test [UPDATE-SHIP.md](UPDATE-SHIP.md) · tag rule and post-ship doc bumps [RELEASE.md](RELEASE.md) · flashing [FLASH.md](FLASH.md) · N/N-1 restore [RESTORE.md](RESTORE.md).
- For every release, copy the [checklist template](#checklist-template) to `<bake out dir>\RELEASE-X.Y.Z-CHECKLIST.md` and fill in the evidence for each step: a log line, hash, command output or Nink's quoted go. A step without evidence is not done.
- Owners: **Agent** is the coding agent doing the bake. **Nink** is the maintainer, the only person who approves, signs and publishes.
- **Go points.** The agent stops and waits at four steps. Each go is recorded verbatim in the checklist:
  - **GO-1:** bake.
  - **GO-2:** sign and publish to stable.
  - **GO-3:** tag.
  - **GO-4:** R2 ISO upload.
- **Stop points.** Until Nink says so for that specific action, the agent does **not** sign, publish, upload, tag or push (no branch push, no PR). The bakes run from a local commit. The agent stops at:
  - the bake report (step 9);
  - before signing (step 12);
  - before tagging (step 13);
  - before any upload (step 14);
  - before any push.

  A go for one action is not a go for the next.

> `scripts/build.sh --kind` and `scripts/check-build-kind.py` arrive with ISS-302 / KIND1 (the v0.8.26 fixes PR). Until that PR is on `main`, `build.sh` on `main` has no `--kind` and every image it bakes is **lab** (0.8.25 was baked that way).

## Release kind vs lab kind

| | `--kind release` | `--kind lab` |
|---|---|---|
| Who gets it | customers: stable channel, public ISO on R2 | lab sticks only (the Lexar lab stick, 10.0.0.165) |
| `etc/stickllm/build-kind` | `release` | `lab` |
| `etc/stickllm/release-no-maintenance-ssh` | present: maintenance SSH units, test-mode sudoers and the F10 SSH grant are all off | absent: test-mode boots get SSH as `stickllm-test` (F10 grant) |
| py-spy (hook `0140-a0-hang-tools`) | not installed | installed |
| Update key | prod (`prod-2026-12`) only (`check-release-key.py`) | prod, or the lab key with `STICKLLM_ALLOW_LAB_KEY=1` ("NOT FOR CUSTOMERS") |
| Update Admin `stable` | allowed | **refused** ("only release builds go to stable") |
| Update Admin `lab` | allowed (this is how the release is lab-tested) | allowed |
| R2 `downloads/` (public ISO) | yes, after GO-2 and GO-4 | **never** |
| `checksums/vX.Y.Z.sha256` | yes, the release hashes | no (the twin's `SHA256SUMS` stays in its own out folder) |

**The kind is chosen once, on the command line, for every bake:** `./scripts/build.sh --kind lab|release`. There is no default. `STICKLLM_BUILD_KIND` / `BUILD_KIND` in the environment are ignored. The bake prints the kind at the start and end, and fails unless the squashfs it built carries that kind.

## Forbidden in every step

- Never sign, publish, upload to R2, tag or push without Nink's go for that action (GO-2, GO-4, GO-3, push go).
- There is one signing process: **Update Admin** on the `main` worktree with Nink's prod USB key. No wrappers, CLIs or one-off scripts sign a release (`make-update-bundle.py` / `publish-update.py` / `ship-update.py` on the command line are test and lab pieces only).
- Never move, delete or re-push a pushed tag. Never overwrite a published checksum, ISO name, R2 object or update tar.
- A lab ISO is never public. Never print, log or store the signing seed, the R2 token or a stick password. Never work on OneDrive.
- Never call a fix "fixed" unless its test passed in this release's run. A lab hotfix on one stick is not in the release until a bake contains it.

## Steps

### 1. Scope freeze — Agent
- **Do:** list exactly what this release contains: the `Must bake` rows in `docs/NEXT-X.Y.Z.md`, each with an `ISS-NNN` in `ISSUES.md` and a bullet under `## Unreleased (→ vX.Y.Z)` in `CHANGELOG.md` (rule: `.cursor/rules/record-agreed-fixes.mdc`).
- **Pass:** every row is `In tree → bake vX.Y.Z` or honestly deferred. The checklist lists the scope.
- **Forbidden:** fixes agreed only in chat, and scope added after GO-1 without a new go.

### 2. GO-1: bake approval — Nink
- **Do:** Nink approves the frozen scope and the two bakes.
- **Pass:** his words are quoted in the checklist with date and time (America/Toronto).
- **Forbidden:** baking without GO-1. A green test run is not a go.

### 3. Prove every fix in isolation — Agent
- **Do:** for each scope row, a minimal test that fails without the fix and passes with it: pytest, a dry run (for example `./scripts/build.sh --kind release --print-docker-run`), a real `docker run` of the changed block, or an Update Admin guard test. Then run the full suite (WSL `pytest`) and compare against the known baseline failures in NEXT.
- **Do (chroot hooks):** if this cut changes a `live-build/hooks/normal/*.hook.chroot` (or a script only that hook runs), prove it with an isolated Docker harness **before** GO-1 — see [BUILD-RUNBOOK.md §2b](BUILD-RUNBOOK.md#2b-pre-bake-preflight-mandatory--before-the-45-minute-bake) “Chroot hooks that changed this cut”. Example: LEG580 → `scripts/lib/nvidia-leg580-isolated-proof.sh` must print `PASS`.
- **Pass:** each row has a named test that passed in this run, and the full suite shows no new failures.
- **Forbidden:** using a bake as the test for a fix.

### 4. Version bump and PR — Agent
- **Do:** set version X.Y.Z in `scripts/build.sh` (default), `overlay/opt/stickllm/ui/stickllm.json`, NEXT, CHANGELOG and ISSUES, and commit. Push the branch and open the fixes PR **only when Nink says so** (quote the go). The bake may run from the local commit. The stamped commit must be pushed before the tag (step 13).
- **Pass:** `git status` is clean. Record the full bake commit sha. From here on, nobody edits the bake worktree.
- **Forbidden:**
  - baking from uncommitted changes;
  - pushing or opening a PR without Nink's go;
  - squashing or rebasing the bake commit when the PR merges. Use a merge commit only, so the stamped commit stays reachable from `main` for the tag.

### 5. Preflight — Agent
- **Do:** run [BUILD-RUNBOOK.md §2b](BUILD-RUNBOOK.md#2b-pre-bake-preflight-mandatory--before-the-45-minute-bake): host, disk (≥ 50 GB free on C:, and ≥ 20 GiB spare after Docker VHDX growth), mirrors, overlay gates and the key gate for **both** kinds. Also confirm Docker WSL data is on **C:** (no D: junction), WSL integration is off for unused host distros, and the A0 seed volume is ready — see [BUILD-RUNBOOK.md Lab disks / A0 Data seed](BUILD-RUNBOOK.md#lab-disks-windows-host).
- **Do (A0HL1):** when the tip stages an expanded A0 Data seed, run the hardlink proof (`scripts/prove-a0-seed-hardlinks.sh`) and ensure assemble uses `copy_tree_preserving_hardlinks` (preflight checks this). A `copytree` expansion (~55–59 GiB) fails the unique-size gate and wastes the bake.
- **Do:** prove the bake container can download in bulk (ISS-307 / NET1). Run the bake's own `docker run` arguments (`./scripts/build.sh --kind lab --print-docker-run`, minus the `stickllm-lb-work` volume) with `debian:trixie` and an `apt-get install --download-only` of the desktop package set. Use `STICKLLM_DOCKER_NETWORK` = `host` (default) or `bridge`, whichever passes; use the same value for both bakes and record it. `apt-get update` alone is not enough: the v0.8.26 failures only appeared after hundreds of downloads.
- **Pass:** every line is green, and the bulk download exits 0 with no `Failed to fetch`.
- **Forbidden:** starting a bake with a red line.

### 6. Bakes: lab twin, then release, from the same commit — Agent
- **Budget:** 2 full bakes per release, and the twin plus the release use both, so there is **no spare**.
- **Host layout:** follow the [BUILD-RUNBOOK exact twin-bake order](BUILD-RUNBOOK.md#exact-twin-bake-order-after-go-1) (manual on tip → preflight/hardlink gate → lab → verify → release). Keep Docker + work volumes on **C:**; outs/cache may live on D:/E:. Set `A0_DATA_SEED_VOLUME=stickllm-a0-seed-work` when baking with A0PRE1.
- **Seed the new out dir from the previous release's cache (mandatory).** A fresh `STICKLLM_OUT_DIR` (e.g. `E:\stickllm-v0828-out`) does **not** inherit `cache/` from N-1. Before the first bake of a new version:
  ```bash
  # Example: 0.8.28 out seeded from 0.8.27 cache (whisper, kokoro-onnx, agent-zero, …)
  mkdir -p "$STICKLLM_OUT_DIR/cache"
  # Windows: robocopy E:\stickllm-v0N-1-out\cache E:\stickllm-v0N-out\cache /E
  # Linux:   rsync -a /e/stickllm-v0N-1-out/cache/ /e/stickllm-v0N-out/cache/
  ```
  Seed every sha-pinned host input the bake reads from `/stickllm-out/cache/` (speech/whisper `ggml-base.en.bin`, Kokoro ONNX, MiniLM, spaCy, Agent Zero bundle, etc.). Do **not** copy versioned bake outputs (`vX.Y.Z/`, ISOs) into the new version folder. Skipping this is what made the v0.8.28 lab bake fail on a missing `ggml-base.en.bin` that already lived under `E:\stickllm-v0827-out\cache\whisper\`.
- **Same stamps / no needless rebuilds:** pin the stamps once and use them for both bakes, so `stickllm.json` is identical. Keep `overlay/opt/stickllm/lib/cuda-runtime.env` (and the llama bins it describes) intact so the release bake logs `llama-server already built` instead of recompiling. Do **not** set `STICKLLM_FORCE_LLAMA_BUILD=1` unless the pin, CUDA runtime, or binary hash actually changed. Lab and release share the Docker volume `stickllm-lb-work` (`/work`); do not `docker volume rm` it between the twin and the release.
- **Same stamps:** pin the stamps once and use them for both bakes, so `stickllm.json` is identical:
  ```bash
  export STICKLLM_VERSION=X.Y.Z STICKLLM_OUT_DIR=/e/stickllm-v0820-out
  export STICKLLM_BUILD_COMMIT=$(git rev-parse --short HEAD) STICKLLM_BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  # export STICKLLM_DOCKER_NETWORK=bridge   # only if step 5's bulk download needs it; same for both bakes
  ./scripts/build.sh --kind lab     2>&1 | tee "$STICKLLM_OUT_DIR/bake-1-of-2-vX.Y.Z-lab.log"
  # then move the twin aside, so the release does not overwrite it:
  mv "$STICKLLM_OUT_DIR/vX.Y.Z" "$STICKLLM_OUT_DIR/vX.Y.Z-lab-twin"
  git checkout -- checksums/vX.Y.Z.sha256 2>/dev/null || rm -f checksums/vX.Y.Z.sha256
  ./scripts/build.sh --kind release 2>&1 | tee "$STICKLLM_OUT_DIR/bake-2-of-2-vX.Y.Z-release.log"
  ```
- **Order:** lab twin first, release last, from the same commit and the same pinned stamps. Both write `vX.Y.Z/` (and `checksums/vX.Y.Z.sha256` when the out dir is the repo's `out`), so after the release bake that folder holds the release. The twin is the image flashed and tested first (steps 10–11). The release image is the one Nink signs for production (step 12).
- **Pass:** each log shows `=== BUILD_KIND=<kind> … (start) ===`, `CRED1 … ok`, `BUILD_KIND_CHECK PASS` and `=== BUILD_KIND=<kind> … (end; marker verified in the squashfs) ===`, and exits 0.
- **If a bake fails:** quote the exact log lines that show the root cause.
  - A clear network or mirror error may be retried **once**.
  - Anything else: **stop** and write `<out dir>\BAKE-REPORT.md` with the result, ISO path and checksum, root causes with log lines, the changes and the test proving each, and the recommended next step. Do not start a third bake.
- **Forbidden:**
  - `build.sh` without `--kind`;
  - setting the kind through the environment;
  - reusing a published version name;
  - writing into another version's `out/` folder;
  - starting a new version's bake with an empty `cache/` when the previous out dir still has the sha-pinned inputs.

### 7. Diff gate: release vs lab twin — Agent (before any flash)
- **Do:**
  - **Squashfs, file level:** a manifest of both squashfs trees: metadata via `unsquashfs -lls`, plus a sha256 per file over the extracted trees in WSL. Diff the two manifests.
  - **ISO and IMG level:** compare `vmlinuz` and `initrd.img` byte for byte, and every other file on both ISOs. For each IMG, check that its OS-A `SLOT-MANIFEST` equals `live/*` of its own ISO.
  - Write the result to a diff report in the out dir.
- **Pass:** inside the squashfs, the only differences are what the kind controls:
  - the build marker `etc/stickllm/build-kind`;
  - `etc/stickllm/release-no-maintenance-ssh`;
  - the test-mode SSH and test sudoers pieces;
  - lab empty `etc/stickllm/break-glass-enabled` (release omits it);
  - the lab-only py-spy files (hook `0140-a0-hang-tools`, with its pip cache).

  **Runtime (not squashfs bytes, but lab vs release behaviour):** on `stickllm.ssh` lab boots, `stickllm-ssh-bootstrap` writes `/etc/sudoers.d/stickllm-testmode` with NOPASSWD for `stickllm-break-glass` (ISS-322 / BG2) in addition to the fixed systemctl/livepatch/updater list. Release boots never install that file. The bootstrap script itself is identical in both images — only enablement differs. Diff reports should name this when comparing live sticks.

  Outside the squashfs, per-bake build timestamps may also differ. Each must be named and explained in the report, for example:
  - initrd mtimes;
  - `pkgcache.bin`;
  - the `efi.img` tar mtime;
  - `.disk/info`;
  - the splash "Built:" line.

  Anything else fails the gate.
- **If the gate fails:** **STOP.** Do not flash, sign or publish. Write the differing paths and what is known about them into `<out dir>\BAKE-REPORT.md`, and report to Nink.
- **Forbidden:** waving a difference through as "noise", or flashing either image before this gate passes.

### 8. Verify artifacts and slots — Agent
- **Do:**
  - `SHA256SUMS` matches the ISO and IMG in each folder.
  - `checksums/vX.Y.Z.sha256` equals the **release** `SHA256SUMS`.
  - `scripts/check-build-kind.py --iso <iso> --expect release|lab` passes for each.
  - The IMG's OS-A `SLOT-MANIFEST` equals `live/*` of its ISO (Update Admin re-checks this when signing).
  - The squashfs `stickllm.json` has the right version and commit.
- **Pass:** all of the above hold. Record the hashes of the ISO, IMG, squashfs and `SHA256SUMS` for both bakes.
- **Forbidden:** committing the twin's hashes as `checksums/vX.Y.Z.sha256`.

### 9. STOP: report — Agent → Nink
- **Do:** send the hashes, the diff result, PR links and this checklist. Nothing is signed.
- **Pass:** the report has been sent.
- **Forbidden:** signing or publishing anything.

### 10. Flash the lab twin — Agent (with readback)
- **Only after** the diff gate (step 7) and artifact checks (step 8) passed. The twin is always tested before the release image goes anywhere.
- **Do:** flash the **lab twin** IMG to the **lab Lexar** stick (`VID_21C4&PID_0CD1`). Confirm the stick by disk number, size and bus with `Get-Disk` (no drive letter does not mean the stick is missing). Use Rufus DD or the maintainer safe-flash script with full readback ([FLASH.md](FLASH.md), [BUILD-RUNBOOK.md §7](BUILD-RUNBOOK.md)). Release images go to customer-style test sticks only when Nink asks.
- **Pass:** the readback hash equals the IMG hash, and the disk identity is recorded.
- **Forbidden:**
  - flashing a disk you have not identified;
  - flashing a release image to the lab Lexar unasked;
  - `Set-Disk -IsOffline` on removable sticks.

### 11. Lab test — Nink (agent watches read-only)
- **Do:**
  - **11a:** boot the twin on the Lexar and check on screen.
  - **11b:** Nink signs the **release** bake to the **lab** channel in Update Admin. The lab test stick (10.0.0.165, lab `update-url` override) updates: check → install → trial → committed ([UPDATE-SHIP.md](UPDATE-SHIP.md#lab-test-stick)). Then he checks the release on screen.
  - A release image has no maintenance SSH, so after 11b the agent watches only through what the kiosk shows and Nink reports.
- **Pass:** Nink confirms both 11a and 11b. Record the `stickllm-updater status` lines while SSH is still available.
- **Forbidden:** publishing the release to stable before this passes.

### 12. GO-2: sign and publish to stable — Nink
- **Do:** Nink approves stable, then signs and publishes it himself in **Update Admin** (`main` worktree, Desktop shortcut, prod USB key, channel `stable`, bake folder `<out>\vX.Y.Z`). The page shows the build kind and refuses stable unless it is `release`, at prepare and again at publish.
- **Pass:** all guard and verify lines PASS. Then the agent verifies read-only:
  - `scripts\ship-update.py verify --channel stable --expect-version X.Y.Z`;
  - the manifest signature checks with `prod-2026-12`;
  - the tar sha256 and size equal the signed bundle;
  - the slot equals OS-A of the IMG;
  - lab is unchanged.
- **Forbidden:** agents signing, wrappers, the lab key on stable, signing the lab twin for stable or production, `PUBLISH-STABLE` typed by anyone but Nink.

### 13. GO-3: tag + GitHub Release — Nink approves, Agent tags, then Release page
- **Do:** follow the tag rule in [RELEASE.md](RELEASE.md#release-tag-rule-iss-301--tag1).
  - Tag only after step 11 passed and Nink approved.
  - Tag the commit **stamped in the image** (`stickllm.json` `commit`).
  - First check the tag does not exist, locally and on `origin`.
  - Then `git tag -a vX.Y.Z <stamp>` and `git push origin refs/tags/vX.Y.Z`.
- **Pass:** `git ls-remote --tags origin vX.Y.Z` shows the stamp commit.
- **Forbidden:** `--tags`, `-f`, moving or deleting a pushed tag, tagging a merge or docs commit.
- **GitHub Release (after the tag is on `origin`):**
  - GitHub **New release → Choose a tag** only lists tags that already exist on the remote. If `vX.Y.Z` is missing from the picker, the tag was never pushed — do **not** invent a tag in the UI on the wrong commit; push GO-3 first, then refresh.
  - Create the Release for tag `vX.Y.Z`: title `StickLLM vX.Y.Z`; body from `docs/RELEASE-NOTES-X.Y.Z.md` (download URL + sha256 + known limits).
  - **Do not attach** the IMG/ISO/`.img.xz` as GitHub assets (2 GB limit; public file is on R2). Link R2 only.
  - Example (v0.8.29): Nink opened New release and saw no `0.8.29` until Agent pushed `v0.8.29` on bake `69495084` (2026-12-14 America/Toronto).

### 14. GO-4: R2 ISO upload with N-1 retention — Agent, only after GO-2 and GO-4
- **14a. Before upload (read-only; also run it any time the R2 state is in doubt):**
  - List R2 `downloads/` and record in the checklist every object with its size, `latest.json` (current and previous) and the version folders.
  - Verify nothing there is from a lab, unsigned or unapproved build. Every ISO's sha256 must equal a shipped `checksums/vX.Y.Z.sha256`, and its version must be a published ship (N or N-1).
  - If something does not belong, **report it to Nink and stop**. Delete only with Nink's explicit say-so, never on your own.
  - Also confirm the target folder `downloads/vX.Y.Z/` does not exist yet.
- **14b. Upload:** only after the release is published to stable (step 12) **and** GO-4.
  - Make a publish folder with the release ISO and an ISO-only `SHA256SUMS`.
  - Dry-run first, then run without `--dry-run`:
    ```text
    C:\Python314\python.exe scripts\publish-downloads.py --version X.Y.Z --previous <N> --source-dir <publish folder> --token-file C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt --dry-run
    ```
  - `publish-downloads.py` enforces three rules itself (ISS-304 / DL2; tests in `tests/test_publish_downloads_guards.py`):
    - **`--previous` is required** and has no default. A missing or empty value, or a value equal to the new version, is refused before any network use. Pass the current N (`--previous 0.8.18` for 0.8.26).
    - **ISO and checksum files only.** If the folder's `SHA256SUMS` names an IMG (`*.img`, `*.img.xz`, …) or any other non-ISO file, the run fails non-zero before any upload.
    - **Nothing is deleted without `--prune`.** Without it, the script only logs any objects outside N and N-1 and keeps them. With `--prune`, it lists the exact keys and deletes them only after the operator types `DELETE` at an interactive prompt. With no terminal, or any other answer, nothing is deleted. N, N-1 and `latest.json` are never candidates.
  - Use `--prune` only with Nink's explicit say-so for the exact keys shown in 14a.
- **14c. After upload:** list `downloads/` again.
  - The new object sizes and sha256 match the signed release `SHA256SUMS` / `checksums/vX.Y.Z.sha256`.
  - `latest.json` `current` = X.Y.Z with the right sizes and hashes, and `previous` = the old N with its files listed.
  - The old N folder is still there (N-1 retained).
  - A HEAD of each public URL returns 200 with the right size.
- **Forbidden:**
  - uploading a lab or twin ISO;
  - uploading before GO-2 and GO-4;
  - overwriting an existing object;
  - deleting anything without Nink's say-so;
  - printing the token.

### 15. Docs, CHANGELOG, ISSUES — Agent
- **Do:** follow the "Docs / tracking after ship" list in [RELEASE.md](RELEASE.md):
  - NEXT → **SHIPPED** with the ISO name and full checksum;
  - ISS ids → `Closed — shipped in vX.Y.Z ISO`;
  - CHANGELOG `## X.Y.Z`;
  - front-door N/N-1 stamps, the rules, and an empty `NEXT-<next>.md`.

  Docs-only PR.
- **Pass:** the PR is merged by Nink.
- **Forbidden:** marking anything shipped that is not in the release ISO checksum.

### 16. Rollback (when a shipped release is bad) — Nink decides, Agent executes the agreed part
- **Sticks:** the A/B updater keeps the previous slot, and a failed trial boot falls back on its own. A committed bad update is fixed **forward**: a new version X.Y.Z+1, through this whole process. Published update tars and manifests are never overwritten. A stable manifest pointing back at an older version is refused by sticks, because only higher versions are offered.
- **Downloads:** N-1 stays on R2 for exactly this case ([RESTORE.md](RESTORE.md)). Re-pointing `latest.json` back to N-1 needs Nink's go and is recorded in ISSUES.
- **Tags and checksums:** never moved or deleted. Record the facts in NEXT and ISSUES and open a new ISS.

## Checklist template

Copy into `<bake out dir>\RELEASE-X.Y.Z-CHECKLIST.md`. Each line gets evidence (a log line, hash, output or quote) and a time in America/Toronto.

```text
1  Scope freeze ................ NEXT rows / ISS ids / CHANGELOG:
2  GO-1 bake (Nink quote) ...... 
3  Isolated proofs ............. per row: test name + PASS; full suite vs baseline:
4  Version + commit ............ bake commit (full sha); push/PR go (Nink quote) or "not pushed":
5  Preflight §2b ............... 
6  Bake 1 lab twin ............. log, start/end kind lines, BUILD_KIND_CHECK, exit:
   Bake 2 release .............. log, start/end kind lines, BUILD_KIND_CHECK, exit:
7  Diff gate ................... squashfs manifest diff (allowed list only); ISO/IMG diff (timestamps explained); report path:
8  Artifacts ................... ISO / IMG / squashfs / SHA256SUMS hashes (both); checksums file = release:
9  STOP report sent ............ 
10 Flash lab twin .............. disk identity, readback hash:
11 Lab test .................... 11a twin on screen / 11b release via lab channel (status lines):
12 GO-2 + stable publish ....... Nink quote; read-only verify lines:
13 GO-3 + tag + GitHub Release . Nink quote; stamp commit; ls-remote; then New release (tag must already exist):
14 GO-4 + R2 ................... 14a list before / 14b dry-run + upload / 14c list after, latest.json, N-1:
15 Docs PR ..................... 
16 Rollback notes (if any) ..... 
```
