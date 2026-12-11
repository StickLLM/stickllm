# NEXT — v0.8.26

**Status:** Open. v0.8.25 is a lab bake on `main` (tag `v0.8.25`); nothing below is in an ISO yet.

## Must bake

| ID | Item | Status |
|----|------|--------|
| SIGN1 | One update-signing process: Update Admin on `main` with slot guard (ISO = IMG OS-A), key guard (seed = image key), release-only stable, min-from 0.8.16, post-sign verify, seed-path confirmation before any read; launcher pinned to a clean current `main` (ISS-297) | In tree → bake v0.8.26 (maintainer tool + docs; no image change) |
| UA4 | Update Admin step 2: live read-only bake-folder check (`/api/check-bake`, file existence only): "Found: <IMG>, <ISO>" or exactly what is missing; stale out/-tar error dropped (ISS-297; `tests/test_update_admin_bake_check.py`) | In tree → bake v0.8.26 (maintainer tool; no image change) |
| SEEDWIPE1 | Seed copies wiped consistently: one `bytearray` from `read_seed()` passed through signing and zeroed once; `/api/sign` no longer keeps plain `bytes` (ISS-298) | Agreed → implement |
| SHIPPROG1 | Update Admin **Sign and publish** shows live status/progress per step: sign (+ post-sign verify), upload tar (bytes sent / total), upload manifest, so the operator can see it is not hung; each step ends with done/failed. Requested by Nink during the v0.8.25 lab publish. | Agreed → implement |
| TAG1 | Release tag rule (ISS-301): tag only after the lab update test + Nink's OK, on the image's stamped `commit` (`BUILD_COMMIT`), after `git ls-remote --tags origin vX.Y.Z` is empty; never move/delete a pushed tag. Proposed guard `scripts/tag-release.py` (refuses if the tag exists locally/on origin, stamp commit not on `origin/main`, stamp version ≠ X.Y.Z, or no update-test record; prints commands, tags only with `--yes`) | Docs rule in tree; script proposed — needs Nink's go |
| PROC1 | One end-to-end release process (ISS-303): `docs/RELEASE-PROCESS.md` numbered checklist with owners, pass criteria, forbidden actions, go points (bake / stable / tag / R2), release vs lab table, R2 before/after listing; other docs point to it; recipes use `--kind`. v0.8.26 follows it with a filled checklist | Docs in tree (docs only, no image change) |
| CHAN1 | Kiosk **update channel picker** (lab / prod) without sudo or a shell: shows the current channel and URL; writes/clears `Data/stickllm/update-url` via a privileged helper with a fixed two-URL allow-list (no widened `stickllm-test` sudo); lab only on test-mode boots and/or with confirmation so prod users cannot land on lab. Alternative: `stickllm-updater set-url --default` / `--channel lab\|stable` as a fixed test-mode sudo command (ISS-300) | Agreed → implement |

## Truth table

| Item | Proven | Needs Nink |
|------|--------|------------|
| SIGN1 | Unit tests (`tests/test_update_signing_guards.py`); slot guard run on the real v0.8.25 bake without a seed (ISO + IMG match checksums; slot = OS-A; image key `prod-2026-12`; build kind `lab`); launcher refuses a non-`main` branch and a dirty `main` | Done 2026-12-10: path confirmed, PR #28 merged (`3773484`), `C:\Users\peter\stickllm-main-wt` + Desktop shortcut. First real signing done: v0.8.25 → lab by Nink (verified read-only; lab stick 10.0.0.165 updated 0.8.18 → 0.8.25, committed slot b; stable untouched) |

## Ideas (not agreed; Nink said not now, 2026-12-10)

| ID | Item | Status |
|----|------|--------|
| BAKECHK1 | Update Admin: read-only **Check bake folder** button (no seed): shows version, image key id, build kind, IMG/ISO sha256 vs `checksums/`, slot = OS-A; drops the stale "No StickLLM-os-*.tar found under out/" line when a bake folder is set. Today key id and IMG hash are checked only inside Sign and publish. | Idea — not scheduled |

## Known pre-existing test failures (not caused by SIGN1)

Fail identically on `main` `c8c421b` (before PR #28) and `3773484` (after), Windows Python 3.14. Fix or re-baseline in this release.

| Test | Note |
|------|------|
| `tests/test_ab_build_pieces.py::test_build_scripts_pass_layout_through` | In the v0.8.25 baseline |
| `tests/test_publish_update.py::test_lab_publish_uploads_tar_before_manifest` | VER2 cannot read the fake squash |
| `tests/test_publish_update.py::test_lab_signed_manifest_can_never_go_to_stable` | same |
| `tests/test_publish_update.py::test_stable_needs_production_key_and_explicit_confirm` | same |
| `tests/test_publish_update.py::test_wrong_key_wrong_url_or_tampered_tar_is_refused` | same |
| `tests/test_publish_update.py::test_existing_tar_is_never_overwritten_and_manifest_not_touched` | same |
| `tests/test_v060_bundle.py::test_installer_loads_the_bundle_before_any_pull` | In the v0.8.25 baseline |
| `tests/test_v060_bundle.py::test_a5_ui_status_line` | `UnicodeDecodeError` reading a file with the Windows default encoding |

## Deferred from v0.8.25 hardware run

FIX-LIST items 33–35 (not started; Nink said do not fix them yet).
