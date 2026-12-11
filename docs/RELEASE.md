# Release: tag rule and post-ship records

**Follow [RELEASE-PROCESS.md](RELEASE-PROCESS.md)** — the one end-to-end release process (scope, GO-1 bake, lab twin + release bakes, diff gate, flash, lab test, GO-2 stable, GO-3 tag, GO-4 R2, docs, rollback). This file holds the detail for two of its steps: the tag rule (step 13) and the docs/tracking after ship (step 15).

Maintainer-only. Never overwrite a published tag, R2 download object, or checksum file with different contents. Rolling window: [RESTORE.md](RESTORE.md).

Current **N** = **v0.8.18** · **N-1** = **v0.8.15** (R2 holds only v0.8.18; `latest.json` lists 0.8.15 as previous without files) · the next cut is the newest `docs/NEXT-*.md` that is not SHIPPED.

## Tag (RELEASE-PROCESS step 13, GO-3)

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
- [ ] GitHub Release for `vX.Y.Z` (notes + R2 download link; GitHub 2 GB asset limit).
- [ ] R2 ISO upload: only at GO-4, with the before/after `downloads/` listing, ISO-only publish folder, explicit `--previous`, and no unapproved pruning — [RELEASE-PROCESS.md step 14](RELEASE-PROCESS.md#14-go-4-r2-iso-upload-with-n-1-retention--agent-only-after-go-2-and-go-4).

## Docs / tracking after ship (RELEASE-PROCESS step 15)

- [ ] Mark `docs/NEXT-X.Y.Z.md` **SHIPPED** (ISO name + full checksum); point new work at `docs/NEXT-<X.Y.Z+1>.md`.
- [ ] Move shipped ISS ids to **Closed — shipped in vX.Y.Z ISO** in `ISSUES.md`.
- [ ] Move CHANGELOG Unreleased bullets under `## X.Y.Z`.
- [ ] Bump front-door stamps: README, FEATURES, FLASH, RESTORE, BOOT, docs/README, preserve-shipping / stickllm-context rules → **N** = new, **N-1** = previous N.
- [ ] Create empty `docs/NEXT-<next>.md` for the following bake.

## Rolling window

Keep recoverable **N** and **N-1** only. Older R2/local ISOs may be removed after N advances; never reuse their names for different bits. See [RESTORE.md](RESTORE.md).

## Lab hotfix ≠ shipped

A fix copied onto one running stick is **not** in the named ISO until a new bake contains it. Say so in NEXT Truth table. Do not tell anyone a fix is “in this build” unless the flashed ISO checksum matches.
