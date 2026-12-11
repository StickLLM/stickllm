# NEXT — v0.8.26

**Status:** Open. v0.8.25 is a lab bake on `main` (tag `v0.8.25`); nothing below is in an ISO yet. GO-1 (Nink): bake a release and a lab twin of v0.8.26 from the same commit; stop before signing.

**Bake attempts (2026-12-11, commit `b3152df`):** lab twin bake 1 and its one network retry both failed rc=123 in `lb build` package download (`E: Failed to fetch http://deb.debian.org/… [IP: 140.248.162.132 80]`). The release bake was not started; there is no v0.8.26 image. Isolated repro: Docker `--network host` bulk downloads fail on the bake host 3/3 (two mirrors), bridge network passes 2/2. Report: `E:\stickllm-v0819-out\BAKE-REPORT.md`. Next: Nink's go on a bridge-network option for the bake container and a new 2-bake budget.

## Must bake

| ID | Item | Status |
|----|------|--------|
| SIGN1 | One update-signing process: Update Admin on `main` with slot guard (ISO = IMG OS-A), key guard (seed = image key), release-only stable, min-from 0.8.16, post-sign verify, seed-path confirmation before any read; launcher pinned to a clean current `main` (ISS-297) | In tree → bake v0.8.26 (maintainer tool + docs; no image change) |
| UA4 | Update Admin step 2: live read-only bake-folder check (`/api/check-bake`, file existence only): "Found: <IMG>, <ISO>" or exactly what is missing; stale out/-tar error dropped (ISS-297; `tests/test_update_admin_bake_check.py`) | In tree → bake v0.8.26 (maintainer tool; no image change) |
| SEEDWIPE1 | Seed copies wiped consistently: one `bytearray` from `read_seed()` passed through signing and zeroed once; `/api/sign` no longer keeps plain `bytes` (ISS-298) | Agreed → implement |
| SHIPPROG1 | Update Admin **Sign and publish** shows live status/progress per step: sign (+ post-sign verify), upload tar (bytes sent / total), upload manifest, so the operator can see it is not hung; each step ends with done/failed. Requested by Nink during the v0.8.25 lab publish. | In tree → bake v0.8.26 (maintainer tool; `tests/test_update_admin_kind_progress.py`) |
| KIND1 | `build.sh --kind lab\|release` mandatory (no default, env alone refused), forwarded into the build container, printed at start/end, post-bake squashfs `etc/stickllm/build-kind` check fails the bake on mismatch; Update Admin shows the kind and refuses stable unless `release` on every path (ISS-302) | In tree → bake v0.8.26 (`tests/test_build_kind_flag.py`, `tests/test_update_admin_kind_progress.py`) |
| DL2 | `publish-downloads.py`: `--previous` required, ISO + checksum files only (IMG refused before any upload), prune only with `--prune` + listed keys + typed `DELETE` (ISS-304) | In tree → bake v0.8.26 (maintainer script; `tests/test_publish_downloads_guards.py`) |
| F10T1 | F10 SSH dialog: three lines, no blank line; title `stickllm-test@<LAN IP> SSH password` / "no LAN IP yet" (ISS-305, item 35) | In tree → bake v0.8.26 (`tests/test_f10_dialog_text.py`) |
| NET1 | `STICKLLM_DOCKER_NETWORK=host\|bridge` for the bake containers (default host; invalid refused before docker); start line prints `docker_network=` (ISS-307) | In tree → bake v0.8.26 (`tests/test_build_docker_network.py`) |
| BOOT34 | First-boot black screen: ui-boot after a real paint, Agent Zero load after paint at idle IO, dockerd idle IO class, `--disable-gpu` if no paint 20 s after the window, dark loading page (ISS-306, item 34) | In tree → bake v0.8.26 (`tests/test_v0826_first_boot_paint.py`) |
| TAG1 | Release tag rule (ISS-301): tag only after the lab update test + Nink's OK, on the image's stamped `commit` (`BUILD_COMMIT`), after `git ls-remote --tags origin vX.Y.Z` is empty; never move/delete a pushed tag. Proposed guard `scripts/tag-release.py` (refuses if the tag exists locally/on origin, stamp commit not on `origin/main`, stamp version ≠ X.Y.Z, or no update-test record; prints commands, tags only with `--yes`) | Docs rule in tree; script proposed — needs Nink's go |
| CHAN1 | Kiosk **update channel picker** (lab / prod) without sudo or a shell: shows the current channel and URL; writes/clears `Data/stickllm/update-url` via a privileged helper with a fixed two-URL allow-list (no widened `stickllm-test` sudo); lab only on test-mode boots and/or with confirmation so prod users cannot land on lab. Alternative: `stickllm-updater set-url --default` / `--channel lab\|stable` as a fixed test-mode sudo command (ISS-300). Implemented as the alternative: Settings → Updates picker → `stickllm-updater-channel@lab/stable.service` → `set-url --channel`; lab refused on release builds unless `stickllm.ssh` | In tree → bake v0.8.26 (`tests/test_chan1_update_channel.py`) |
| VKEY1 | One passcode and one recovery phrase for every vault (ISS-308, item 33): phrase slot on every vault, phrase key stored inside the main vault, add-only migration after unlock (v0.8.25 main vault: type the phrase once), all-or-nothing recover / passcode change / new phrase with rollback, unplugged vaults finished on attach, `--dry-run`, `verify-keys` (VAULT-04/05/06) | In tree → bake v0.8.26 (branch `cursor/fix-item-33-vault-single-passcode`; `tests/test_vault_one_recovery_phrase.py`, `tests/test_vault_recovery_real_luks.py`, `tests/test_vault_recovery_ui_selftest.py`) |

## Truth table

| Item | Proven | Needs Nink |
|------|--------|------------|
| VKEY1 | Unit tests (fake cryptsetup) and real cryptsetup 2.7.0 on throwaway LUKS2 image files in WSL: migration adds one slot and keeps the passcode slot; wrong passcode and dry-run leave the header byte-identical; interrupted add resumes without a second slot; rekey, recover, new phrase and rollback on real headers. Not proven: device-mapper open/mount, the kiosk panel, argon2id timing, a real v0.8.25 upgrade | VAULT-04/05/06 on a stick with a throwaway extra vault |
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
