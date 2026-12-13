# StickLLM build runbook (lab bake → flash)

**Purpose:** one step-by-step path for a release bake on the Windows lab host.  
**Audience:** maintainers following this for the next cut (Nink will treat that bake as the runbook test).  
**Do not** invent steps mid-bake. If something fails, stop, write `BAKE-REPORT.md`, apply the 2-bake rule.

Related: [BUILD.md](BUILD.md) (cold clone overview), [FLASH.md](FLASH.md), [DEV-WORKFLOW.md](DEV-WORKFLOW.md), [NEXT-BAKE-FIXES.md](NEXT-BAKE-FIXES.md) (running list from stick testing).

**Provenance legend** (updated 2026-12-10 America/Toronto after v0.8.20 / v0.8.22 / v0.8.23 lab bakes):

| Tag | Meaning |
|-----|---------|
| **proven** | Exercised this cycle by a real command/log (gate, isolated proof, or full bake log). |
| **unproven** | Documented from code/intent; not re-verified end-to-end after the latest tip. |

> **CRED1:** [PR #20](https://github.com/StickLLM/stickllm/pull/20) (`cygpath -m`) is on `main` and **ran inside** the green v0.8.20 bake (`BAKE=BUDGET_1_of_2 END rc=0`). Voice weights must be staged under `$STICKLLM_OUT_DIR/cache/{kokoro,whisper,spacy}` (plus Kitten/Whisper speech assets under `models/speech`) with checksum verify before bake (never blind-fetch in chroot).
>
> **Next bake succeeds in 1 try only if** §2b preflight is green **before** starting `./scripts/build.sh`. v0.8.23 bake 1 burned a full attempt on ISS-271 (ISS-099 gate false-positive) that a 30-second preflight would have caught.

Never print Stick SSH / vault passwords. Never flash Disk 0 (NVMe) or Disk 2 (Seagate Backup Hub). Never overwrite a published shipping ISO/tag name.

### Lab disks (Windows host)

| Disk | Role | Rule |
|------|------|------|
| **C:** (NVMe) | **Build disk** — worktree, Docker Desktop WSL2 `ext4.vhdx`, live-build volume `stickllm-lb-work`, A0 seed volume `stickllm-a0-seed-work`, worktree `models/` | Bakes run here. Require **≥ 50 GB free on C:** before starting `./scripts/build.sh` (the `verify-host.sh` “free KiB in cwd fs” line is this volume). **Also keep ≥ 20 GiB spare** after Docker’s own VHDX growth so assemble/hardlink stage cannot fill the NVMe mid-bake. |
| **D:** (internal HDD, AI-Models) | **Cold build inputs + outs** — `D:\stickllm-build\` (A0 seed squashfs/bundle, `outs\vX.Y.Z`, host pin caches). Fine for `STICKLLM_OUT_DIR`. | **Do not** put Docker data-root or `stickllm-lb-work` on D:. D: is HDD-class: a wipe/`docker volume rm` of a large work volume on a D:-backed VHDX can crawl for hours (~0.8 MB/s observed 2026-12-13). Prefer **fresh Docker data on C:** over waiting on a doomed HDD volume delete. |
| **E:** (USB 5400 RPM HDD, Seagate Backup Hub) | **Cold storage only** — alternate `STICKLLM_OUT_DIR`, archives | Do **not** put Docker data-root, `stickllm-lb-work`, bake cwd, or active ComfyUI/HF/Whisper/worktree models on E:. Bench 2026-12-08: seq write ≈ **124 MB/s** (HDD-class); not SSD-class for builds. |

**Docker data path (proven 2026-12-13 America/Toronto):** keep Desktop WSL data at `%LOCALAPPDATA%\Docker\wsl\` on **C:** (real dirs — no junction to D:). After a relocate/unregister, confirm `docker-desktop-data` BasePath is under that folder and a trivial `docker run --rm debian:bookworm true` works before baking.

**WSL integration (proven 2026-12-13):** in Docker Desktop → Settings → Resources → WSL integration, leave integration **off** for host distros we do not need (`Ubuntu`, `Strata-Ubuntu-E`, …). Set `%APPDATA%\Docker\settings.json` `enableIntegrationWithDefaultWslDistro` to `false` and keep `integratedWslDistros` empty. Do **not** unregister those distros just to silence the “WSL integration … unexpectedly stopped” dialog. Only `docker-desktop` / `docker-desktop-data` need to run for a bake.

Between bakes on C:: `docker builder prune` / `docker image prune`, remove idle `stickllm-lb-work` **only when** it lives on C: NVMe (or accept a multi-hour HDD crawl), then **elevated** `diskpart` compact (or `Optimize-VHD`) of `C:\Users\peter\AppData\Local\Docker\wsl\data\ext4.vhdx` so host free space returns. Proven 2026-12-08: VHDX **138.7 GB → 2.4 GB** after prune+compact; C: free **5 GB → ~174 GB**. Proven 2026-12-13: abandoned HDD-backed wipe; fresh C: Docker data (~1.5 GiB) + delete old D: VHDX after Nink OK.

### A0 Data seed (A0PRE1 / A0HL1) — host layout

| Item | Path / rule |
|------|-------------|
| Published squashfs + bundle | `D:\stickllm-build\a0-data-seed\v2.15\` (`a0-data-seed-*.squashfs`, `MANIFEST.json`, `bundle/`). Pin in `overlay/usr/local/share/stickllm/agent-zero.pin` (`data_seed_sha256` / `bytes` / `url`). |
| Rebuild / extract | Prefer **reuse** that squashfs. Expand into Docker volume `stickllm-a0-seed-work` at `build/work/seed-tree` (ext4 hardlinks). Do **not** extract seed from an old Docker VHDX when the D: artifacts exist. |
| Bake mount | `A0_DATA_SEED_VOLUME=stickllm-a0-seed-work` (default in-volume path `/a0-seed-vol/build/work/seed-tree`). Host NTFS binds lose hardlinks — use the volume. |
| Stage code | `scripts/lib/a0_data_seed.py` → `copy_tree_preserving_hardlinks` + post-copy unique/path-sum gate (ISS-335 / A0HL1). **Never** `shutil.copytree` for overlay2 trees. Recreate overlay whiteouts / `volumes/backingFsBlockDev` with `os.mknod` (ISS-336 / A0DEV1); `build.sh` A/B `docker run` needs `--cap-add MKNOD`. |
| Size gate | Unique-inode budget ≤ **15 GiB** (`A0_FLASH_ALLOC_BYTES`); Data partition `DATA_FLASH_MIB=14 GiB` with ≥1 GiB headroom for seed+Spark. Bad copy expands ~8.6 GiB unique → ~55–59 GiB and fails the gate. |
| Proof | `scripts/prove-a0-seed-hardlinks.sh` (or `prove_a0_seed_hardlinks.py` in Debian) before a counting bake when A0HL1 changed. |

### Space by stage (v0.8.29 ballpark)

| Stage | Where | Ballpark |
|-------|--------|----------|
| Docker Desktop VHDX (fresh) | C: `%LOCALAPPDATA%\Docker\wsl\` | ~1.5 GiB empty; grows with `stickllm-lb-work` |
| Live-build work volume | C: volume `stickllm-lb-work` | Tens of GiB during bake; keep **≥20 GiB C: spare** |
| A0 seed volume (expanded) | C: volume `stickllm-a0-seed-work` | **~8.6 GiB unique** (hardlinks); path-sum larger |
| Staged `stickllm/a0-seed` in assemble | inside work → IMG Data | Must stay ~unique size; copytree blow-up is fatal |
| Data partition in IMG | IMG | **14 GiB** flash (`DATA_FLASH_MIB`) |
| Host pin cache (NVIDIA, whisper, …) | `$STICKLLM_OUT_DIR/cache` on D: or E: | Reuse across twins; do not put on C: Docker VHDX |
| ISO + IMG outs | `$STICKLLM_OUT_DIR/vX.Y.Z` | ISO ~6–7 GiB; IMG ~26.75 GiB with A0PRE1 Data |

### Exact twin-bake order (after GO-1)

1. Update this runbook / release docs with any new host lessons; **commit and push the bake tip** so the stamped commit includes the manual.
2. Confirm engine/add-on R2 artifacts exist and match pin sha256 (`scripts/lib/addon_publish_gate.py`; A0 seed object under `downloads/a0-data-seed/…`).
3. Seed `$STICKLLM_OUT_DIR/cache` from N-1 when cold; ensure `stickllm-a0-seed-work` holds `build/work/seed-tree`.
4. Run `./scripts/preflight-bake.sh` + A0HL1 hardlink proof; **fail fast** on red.
5. Pin stamps once (`STICKLLM_BUILD_COMMIT`, `STICKLLM_BUILD_TIME`, `STICKLLM_DOCKER_NETWORK`); bake **`--kind lab`** first.
6. Verify lab ISO/IMG checksums, size gates, `check-build-kind.py --expect lab`.
7. Move lab aside (`vX.Y.Z` → `vX.Y.Z-lab-twin`); bake **`--kind release`** from the **same commit/stamps**.
8. Lab↔release diff gate ([RELEASE-PROCESS.md](RELEASE-PROCESS.md) step 7); then flash the **lab twin** only when asked.
9. On any counting-bake failure: exact log lines → minimal fix + proof → bake 2 only with proof; else STOP and write `$STICKLLM_OUT_DIR/BAKE-REPORT.md`. **No third bake.**

---

## 0. Preconditions (decide before starting)

| Item | Value / rule | Status |
|------|----------------|--------|
| Worktree | Local disk only (e.g. `C:\Users\peter\stickllm-kiosk-model-wt`). **Never OneDrive.** | **proven** (lab practice; tip `6872c3d`) |
| Branch tip | Intended bake tip on `main` including CRED1 `cygpath` (PR #20) | **proven** full green bake with #20 |
| Version name | New name only (never reuse a published `vX.Y.Z`). Bump `scripts/build.sh` default + `overlay/opt/stickllm/ui/stickllm.json` + CHANGELOG/NEXT/ISSUES **before** bake. | **proven** (v0.8.20–0.8.23) |
| Build kind | Required flag: `./scripts/build.sh --kind lab` (+ `STICKLLM_ALLOW_LAB_KEY=1`) for the lab test stick, `--kind release` for customer-bound images. No default; env `STICKLLM_BUILD_KIND` alone is refused (ISS-302 / KIND1: v0.8.25 came out lab because the kind was never forwarded). The bake fails unless the squashfs `etc/stickllm/build-kind` matches. | flag + gate in tree v0.8.26 |
| Docker network | `STICKLLM_DOCKER_NETWORK` = `host` (default) or `bridge`, for both bake containers; anything else exit 2 before docker (ISS-307 / NET1). Pick the mode that passes the bulk-download proof (`net-proof.sh`-style: the printed bake `docker run` argv minus the work volume, running `apt-get install --download-only` of the desktop set) **before** a counting bake. v0.8.26: host failed 4/4, bridge 2/3 on this host; Windows curl 1225/1225, so the drop is inside Docker Desktop. | option in tree v0.8.26 |
| Out dir | Absolute Git-Bash path on a large drive, e.g. `/e/stickllm-v0820-out` (reuse warm `cache/` across versions) | **proven** |
| Voice cache | `$STICKLLM_OUT_DIR/cache/{kokoro,whisper,spacy}` (+ `models/speech` Kitten/Whisper blobs) | **proven** (`OK voice seed`, speech SHA256 lines) |
| Bake budget | **Max 2 counting bakes** per cycle. Aborted/killed bakes marked `ABORTED_DOES_NOT_COUNT=1` do **not** count. Bake 2 fail → STOP, no bake 3. | **proven** (v0.8.20: aborted `bake-1.log`, counting `bake-budget-1.log`) |
| Report path | `$STICKLLM_OUT_DIR/BAKE-REPORT.md` on failure / stop; always keep START/END in the bake log | **proven** (log lines); green bake may omit report file |

---

## 1. Host prerequisites

Run from **Git Bash** (not PowerShell) for the bake itself.

| Check | How | Expect | Status |
|-------|-----|--------|--------|
| Docker Desktop (Linux containers) + daemon | `docker info` | Server running | **proven** via `scripts/verify-host.sh` path |
| Git Bash | `bash --version` | Available | **proven** |
| `cygpath` | `command -v cygpath` | Present (Git for Windows) | **proven** (CRED1 fix uses it) |
| 7-Zip | `ls "/c/Program Files/7-Zip/7z.exe"` | Exists (CRED1 ISO extract) | **proven** |
| Python 3.14 (native Windows) | `/c/Python314/python.exe -V` | Runs (CRED1 + flash helper) | **proven** |
| Disk space | `df -Pk .` (cwd = C:) | **Hard rule: ≥ 50 GB free on C:** before bake. Soft `Host OK` below that is insufficient — stop and prune/compact Docker VHDX first | **proven** need: v0.8.20 warned at ~38 GB free then C: later hit ~0; reclaim via prune+compact **proven** 2026-12-08 |
| `MSYS_NO_PATHCONV=1` | Export for bake | Required so Docker `-v` paths stay `/e/...`; then CRED1 **must** `cygpath -m` the ISO | **proven** (full bake CRED1 passed) |

```bash
./scripts/verify-host.sh
# Also confirm manually:
command -v cygpath
ls "/c/Program Files/7-Zip/7z.exe"
/c/Python314/python.exe -V
```

`verify-host.sh` does **not** yet check 7z / Python314 / cygpath — do those by hand (**unproven** as automated host gate).

---

## 2. DNS / mirror sanity (before long bake)

| Check | Command / note | Status |
|-------|----------------|--------|
| Debian **trixie** (live-build) | `docker run --rm debian:trixie bash -lc 'apt-get update -qq && echo APT_MIRROR_OK_TRIXIE'` | **proven** needed; include in §2b |
| Debian **bookworm** (A/B assemble) | `docker run --rm debian:bookworm bash -lc 'apt-get update -qq && echo APT_MIRROR_OK'` | **proven** v0.8.22 — A/B failed here after green ISO; isolated `APT_MIRROR_OK` then finish A/B only |
| NVIDIA pin URL | `live-build/nvidia-driver.pin` → `download.nvidia.com` … `620.85.02.run` | Fetch proven for 575.57.08 on cache miss; 620.85.02 **unproven** in a bake; prefer `$STICKLLM_OUT_DIR/cache` |
| NVIDIA driver lookup (item 39) | `build.sh` asks NVIDIA's driver lookup (`gfwsl.geforce.com` … `AjaxDriverService.php`, the API behind nvidia.com/drivers/unix) for the latest Linux production branch | **proven** from this host 2026-12-11 (620.85.02); unreachable → bake refused unless `--allow-old-driver "<reason>"` |
| Quantum pin URL | `live-build/filebrowser-quantum.pin` → GitHub release asset | Same |
| Lab DNS failures | If `apt-get` / curl hang: fix host DNS / Docker DNS before spending a bake | checklist item |

Do **not** burn a full counting bake debugging mirrors. Preflight in a short container first. If ISO already green and only A/B `apt-get` failed → prove `APT_MIRROR_OK` then finish A/B+CRED1 from the existing ISO (not a second full bake).

---

## 2b. Pre-bake preflight (mandatory — before the 45+ minute bake)

Run these from **Git Bash** on the bake tip. **Do not start `./scripts/build.sh` until every line below is green.** This is how the next bake succeeds in **one** counting attempt.

### Version bump (new cut only)

1. Set `STICKLLM_VERSION` env for the bake **and** keep in sync: `scripts/build.sh` default `VERSION=…`, `overlay/opt/stickllm/ui/stickllm.json` `"version"`, CHANGELOG Unreleased, `docs/NEXT-0.8.xx.md`, `docs/NEXT-BAKE-FIXES.md`, ISSUES status.  
2. Confirm the version is **not** on the refuse list in `scripts/build.sh` (shipping names exit 1).  
3. Choose **build kind** (see §0): lab test stick vs customer `release`.

### Host + disk

```bash
./scripts/verify-host.sh
command -v cygpath && ls "/c/Program Files/7-Zip/7z.exe" && /c/Python314/python.exe -V
# C: free ≥ 50 GB (df -Pk .); else prune Docker + compact ext4.vhdx first
```

### Mirrors (isolated; seconds, not a bake)

```bash
docker run --rm debian:trixie bash -lc 'apt-get update -qq && echo APT_MIRROR_OK_TRIXIE'
docker run --rm debian:bookworm bash -lc 'apt-get update -qq && echo APT_MIRROR_OK'
```

### Overlay / Agent Zero / app-patch gates (the ISS-271 lesson)

v0.8.23 bake 1 failed **before** `lb build` with:

```text
ERROR: overlay pre-bake gate failed:
  - stickllm-agent: forbidden `local` in health subshell: …
```

**Cause (known):** ISS-261 removed the background health subshell ending at `) 9>&- &`; the ISS-099 gate still split on that marker and scanned to EOF (ISS-271 / A0GATE1). Fix is in tree (`docker-build-live.sh` + `smoke-iso-verify.sh` + `tests/test_overlay_integrity_099.py`): only forbid `local` when the close marker still follows `start_step health 6`.

**Prove on the host tip (no Docker bake):**

```bash
# ISS-099 / Agent Zero overlay contract (must be 7 passed)
/c/Python314/python.exe -m pytest tests/test_overlay_integrity_099.py -q --tb=short

# Manual refs + APP-PATCH-MANIFEST (FIX 5) — same gate bake runs pre-lb
/c/Python314/python.exe scripts/lib/check_manual_refs.py \
  --root . \
  --appagent overlay/usr/local/lib/stickllm_appagent \
  --apps ui/apps \
  --manifest docs/APP-PATCH-MANIFEST.json
# expect: RESULT: PASS  (and bake log later: manual refs + APP-PATCH-MANIFEST gate: OK)

# bash -n on agent (BOM/CRLF shebang is covered by the pytest above)
bash -n overlay/usr/local/bin/stickllm-agent && echo BASH_N_OK

# Release/lab key gate (matches build.sh start; build.sh sets STICKLLM_BUILD_KIND from --kind)
STICKLLM_BUILD_KIND=lab STICKLLM_ALLOW_LAB_KEY=1 /c/Python314/python.exe scripts/check-release-key.py
# or for customer images: STICKLLM_BUILD_KIND=release /c/Python314/python.exe scripts/check-release-key.py

# ISS-302 / KIND1: build.sh refuses a missing/invalid --kind (exit 2, before docker) and shows the kind it forwards
./scripts/build.sh; echo "rc=$?"                       # expect: rc=2, "no --kind given"
STICKLLM_BUILD_KIND=release ./scripts/build.sh; echo "rc=$?"   # expect: rc=2 (env alone does not count)
./scripts/build.sh --kind release --print-docker-run | grep -o 'STICKLLM_BUILD_KIND=release'

# Item 39 / DRVGATE1: pinned NVIDIA driver vs NVIDIA's latest Linux production branch (seconds;
# stops before any build work). Behind or lookup unreachable → rc=1 with the reason.
./scripts/build.sh --kind lab --check-driver-only; echo "rc=$?"   # expect: NVIDIA_DRIVER_GATE PASS, rc=0
# If NVIDIA has a newer production branch: bump live-build/nvidia-driver.pin (VERSION, URL, SHA256 from
# NVIDIA's .run.sha256sum, DRIVER_BRANCH, CUDA_* per the CUDA release notes' driver-branch table).
# Shipping an older driver on purpose: ./scripts/build.sh --kind … --allow-old-driver "<why>" (recorded in
# etc/stickllm/build-manifest.json; Update Admin refuses stable without it).
```

Optional isolated CRED1 (when a prior ISO exists for this version):

```bash
export MSYS_NO_PATHCONV=1
/c/Python314/python.exe scripts/check-release-creds.py \
  --overlay overlay --grub boot/grub-ab.cfg \
  --iso "$(cygpath -m "$STICKLLM_OUT_DIR/v${STICKLLM_VERSION}/StickLLM-v${STICKLLM_VERSION}-ab-source.iso")"
```

### Chroot hooks that changed this cut (mandatory isolated proof — not a bake)

**Lesson (v0.8.28 bake-1):** LEG580 (`0120-nvidia-run-pin`) was only unit-tested. The first counting bake failed inside the chroot on `nvidia-installer: unrecognized option: "--library-path-prefix"`. RELEASE-PROCESS step 3 forbids using a bake as the test for a fix — run a real `docker run` of the changed hook/install block first.

When this cut changes a live-build `*.hook.chroot` (or the shared script it calls), prove it in isolation before GO-1 / counting bake:

```bash
# LEG580 / NVIDIA dual install (ISS-316): uses cached .run blobs from stickllm-lb-work
# or $STICKLLM_OUT_DIR/cache. Expect: PHASE*OK … === LEG580 isolated proof PASS ===
docker run --rm --privileged \
  -v stickllm-lb-work:/work \
  -v "$(pwd)":/stickllm:ro \
  -v "$STICKLLM_OUT_DIR/leg580-proof":/proof \
  debian:trixie \
  bash /stickllm/scripts/lib/nvidia-leg580-isolated-proof.sh

# Also: argv unit guard (no Docker)
/c/Python314/python.exe -m pytest tests/test_nvidia_legacy_580_select.py tests/test_nvidia_driver_pin.py -q --tb=short
```

Other hooks: same pattern — a minimal container that runs only that hook (or its shared install script) with staged pins/blobs, not `./scripts/build.sh`.

**Pass criteria:** all commands exit 0; pytest all green; mirrors print `APT_MIRROR_OK*`; key check matches intended build kind; **and** any changed chroot-hook isolated proof prints PASS. Only then start the counting bake in §4.

**Status:** preflight pattern **proven** 2026-12-10 (ISS-271 isolated gate + pytest 7 passed → bake 2 green). Mirror pair **proven** v0.8.22 recovery.

## 2c. v0.8.24 deltas (what changed in the image and how to check it)

| Area | What the bake now does | Check |
|---|---|---|
| Version | `v0.8.24` in `scripts/build.sh` default, `overlay/opt/stickllm/ui/stickllm.json`, CHANGELOG / NEXT / ISSUES. Lab test stick: `STICKLLM_BUILD_KIND=lab`, profile `amd-rtx3090`. 2-bake rule unchanged (§8). | `grep -n 0.8.24 scripts/build.sh overlay/opt/stickllm/ui/stickllm.json` |
| Self-test baked | `docker-build-live.sh` installs `tools/selftest/{run-selftest.py,yamlite.py,patch_suite.sh}` and `docs/NEW-STICK-SELFTEST.yaml` (CRLF stripped) to `/usr/local/share/stickllm/selftest/`; `stickllm-selftest-boot.service` is enabled (runs only with `stickllm.selftest`). | On the stick: `ls /usr/local/share/stickllm/selftest/` |
| Hidden GRUB self-test | `boot/grub-ab.cfg` and `boot/grub.cfg` define `function selftest` (no menu line). At the GRUB menu: `c`, type `selftest`, Enter. ISO isolinux has a `menu hide` label `selftest`. Runs the non-destructive self-test once, shows PASS/FAIL on tty9, saves the report on the Data partition, reboots to the menu. GRUB is not A/B-updatable, so this needs a bake. Upstream GRUB 2.06 has no `hiddenentry`, so there is no hold-a-key entry. | MODE-SELFTEST-01 in the test runbook |
| Safe mode removed | Menu is 1 Server / Local, 2 Terminal, 3 Test - SSH Enabled (grub.cfg, grub-ab.cfg, isolinux). No `amd_iommu=off` anywhere. | `tests/test_v0824_grub_kernel.py` |
| Kernel parameters | Default (1) and Test (3) get `$stickllm_tune` = `amdgpu.ppfeaturemask=0xfff7ffff iommu=pt transparent_hugepage=madvise amd_pstate=active`; `pcie_aspm=off` stays once (in `$stickllm_common`). Never `mitigations=off`. | KERN-01 / KERN-02 |
| Boot-time ttm (AMD APU only) | `/etc/modprobe.d/stickllm-ttm.conf` install hooks call `stickllm-ttm-opts` for `ttm` and `amdgpu`: `pages_limit` = `page_pool_size` = (MemTotal − 8 GiB from 32 GiB RAM up, else − 4 GiB) / 4 KiB; `amdgpu.gttsize` only on kernels < 6.10. Nothing under 12 GiB RAM, on Intel, or on a discrete-only Radeon. Plain-load fallback if the helper fails; `stickllm.nottm` opts out. `/etc/initramfs-tools/hooks/stickllm-ttm` copies the helpers into the initrd. `docker-build-live.sh` now chmods `/usr/local/sbin/*` and initramfs hooks 755. | On the stick: `cat /sys/module/ttm/parameters/pages_limit`; `dmesg \| grep stickllm-ttm` |
| Test-mode sudo | `stickllm-ssh-bootstrap` (stickllm.ssh boots only) writes `/etc/sudoers.d/stickllm-testmode`: NOPASSWD for `stickllm-test` on an explicit list, no wildcards: `/usr/bin/systemctl restart <unit>` / `status <unit>` for stickllm-appagent, -appagent-llm, -control, -ui, -llama, -kiosk, -agent, -files, -filebrowser-quantum, -kokoro, -whisper, -docs; `/usr/local/sbin/stickllm-livepatch`; `/usr/local/bin/stickllm-updater check`, `install`, `commit`, `status`. The kiosk user's baked `/etc/sudoers.d/stickllm` no longer has `stickllm-hotfix` (it installs units/sudoers = root); `scripts/vm.ps1` vmtest `sudo -n stickllm-hotfix` now needs a password. | SUDO-01..09 |
| Livepatch | Archives only from `/home/stickllm-test/livepatch/`, only with `--sha256 <hex>` and `<archive>.sig` (Ed25519, baked update public key). Sign on the PC: `scripts/sign-livepatch.py --seed-file <seed outside the repo> <archive>`. | PATCH-01..13 |
| Terminal mode | `stickllm-net-up.service` (stickllm.ssh without stickllm.chat) brings up wired + live Wi-Fi; F10 on tty1 reads the vault password on the console TTY. | MODE-GT-01..04 |

**Running the self-test from the PC (dealcheck):**

```bash
# Read-only checks over an existing SSH master (never prompts for a password):
python3 tools/selftest/run-selftest.py --host <kiosk ip> --control-path '~/.ssh/cm-kiosk-%r@%h' \
  --known-hosts ~/.ssh/known_hosts_kiosk_v0824 --json report.json
# Plus SUDO-02 and PATCH-01..13 (applies and rolls back harmless test patches; archives are
# signed here with the update key seed, which is never copied to the stick or printed):
python3 tools/selftest/run-selftest.py --host <kiosk ip> --control-path '~/.ssh/cm-kiosk-%r@%h' \
  --known-hosts ~/.ssh/known_hosts_kiosk_v0824 --destructive --sign-seed <seed file> --json report-destructive.json
# On the stick itself (what the hidden GRUB entry runs): sudo python3 /usr/local/share/stickllm/selftest/run-selftest.py --local
```

---

## 3. Pins and caches

### 3.1 Kernel pin

- Exact image/headers: `linux-image-6.12.121+deb13` / `linux-headers-6.12.121+deb13` (amd64 package names in chroot lists).
- Runtime expect: single `lib/modules/6.12.121+deb13-amd64`.
- Env override: `STICKLLM_SHIPPED_KVER` default `6.12.121+deb13-amd64`.

**Status:** pin + `cmp` live/vmlinuz gate **proven** in cycle2 bake2 log.

### 3.2 NVIDIA `.run` pin

- File: `live-build/nvidia-driver.pin` → **620.85.02** proprietary (R620 production branch, 2026-12-01), sha256 `7e4d8a1e…e534` (NVIDIA's `.run.sha256sum`). Same file pins the CUDA runtime: **13.5.1** (`nvidia/cuda:13.5.1-devel-ubuntu22.04` by digest) for `scripts/build-llama-server.sh`.
- Blob is **not** in git. Hook `0120-nvidia-run-pin` + `scripts/lib/nvidia-run-pin-install.sh`.
- Prefer host cache: `$STICKLLM_OUT_DIR/cache/NVIDIA-Linux-x86_64-620.85.02.run` (staged by `docker-build-live.sh` when present).
- Item 39 (DRVGATE1): `build.sh` refuses a pin behind NVIDIA's latest Linux production branch before any work (`--allow-old-driver "<reason>"` to override; reason lands in `etc/stickllm/build-manifest.json`). After the bake `scripts/check-nvidia-stamp.py` checks driver + CUDA in the squashfs and writes `out/vX.Y.Z/bake-report.json` (driver/CUDA next to the IMG/ISO SHA-256).
- R620 proprietary modules: Turing / Ampere / Ada / Hopper. Maxwell / Pascal / Volta (GTX 9xx/10xx, TITAN V) are on NVIDIA's legacy 580.xx branch and get **no** NVIDIA driver from this pin (Vulkan/CPU only, if at all).

**Status:** install path (SYSSRC/SYSOUT, skip self-`cp`) **proven** isolated + passed cycle2 bake2 NVIDIA gate with 575.57.08. 620.85.02 against kernel 6.12.121 and the CUDA 13.5 llama.cpp build: **unproven** (no bake yet).

### 3.3 FileBrowser Quantum pin

- File: `live-build/filebrowser-quantum.pin` → v2.1.0-stable, sha256 `d63373fd…687a`.
- Install dir in squash: `/usr/local/lib/stickllm/filebrowser-quantum/filebrowser`.
- Hook `0130` enables unit + `ln -sfn` wants.

**Status:** binary+unit+gateway gate **proven** cycle2 bake2 (after `-L` wants fix).

### 3.4 Other caches (build.sh / cold start)

| Cache | Path / script | Status |
|-------|---------------|--------|
| Default GGUF | `./scripts/download-model.sh` → `models/` | **unproven** this cycle (assumed warm) |
| llama-server binaries | `./scripts/build-llama-server.sh` | **unproven** this cycle (assumed warm) |
| Agent Zero bundle | `out/cache/agent-zero` (or out-dir equivalent) | **unproven** this cycle |

---

## 4. Environment and one-shot bake command

Example (adapt version/out; keep structure):

**Run §2b preflight first.** Then (adapt version/out; keep structure):

```bash
export STICKLLM_VERSION=0.8.27            # new name only; must match stickllm.json + build.sh default
# ISS-302 / KIND1: the kind is the --kind flag on build.sh (required; env alone is refused).
KIND=lab                                  # lab test stick (maintenance SSH / test-mode)
export STICKLLM_ALLOW_LAB_KEY=1           # lab only
# KIND=release                            # customer-bound image (no lab key; unset STICKLLM_ALLOW_LAB_KEY)
# export STICKLLM_DOCKER_NETWORK=bridge   # ISS-307: only if the bulk-download proof fails on host; same value for both twins
export STICKLLM_OUT_DIR=/e/stickllm-v0820-out   # reuse warm cache/ across versions
export STICKLLM_LAYOUT=ab                 # default: source ISO + StickLLM-vX.Y.Z.img
export MSYS_NO_PATHCONV=1
cd /c/Users/peter/stickllm-v056-wt         # local worktree (never OneDrive)

# Voice host cache must already exist (Kokoro + Whisper + spaCy under $STICKLLM_OUT_DIR/cache;
# Kitten/Whisper speech blobs under models/speech). Bake verifies sha256.
mkdir -p "$STICKLLM_OUT_DIR"
LOG="$STICKLLM_OUT_DIR/bake-1-of-2-v0823.log"
# If an earlier attempt was aborted and marked ABORTED_DOES_NOT_COUNT=1, use a distinct
# log name (e.g. bake-budget-1.log) and BAKE=BUDGET_1_of_2 so the counting bake is obvious.
{
  echo "BAKE=1_of_2 START $(date '+%Y-%m-%dT%H:%M:%S%z') tip=$(git rev-parse --short HEAD) America/Toronto"
  ./scripts/build.sh --kind "$KIND"     # prints BUILD_KIND at start and end; fails if the squashfs kind differs
  echo "BAKE=1_of_2 END rc=$? $(date '+%Y-%m-%dT%H:%M:%S%z')"
} 2>&1 | tee -a "$LOG"
```

**Status:** wrapper pattern **proven**. v0.8.20: `bake-budget-1.log` tip `6872c3d`. v0.8.23 lab: `bake-2-of-2-v0823.log` tip `3953456` → `BAKE=2_of_2 END rc=0` (bake 1 was ISS-271; would have been bake 1 if §2b had been mandatory).

Cold machine extras (after §2b):

```bash
./scripts/download-model.sh
./scripts/build-llama-server.sh
```

### A/B-only finish after green ISO (mirror timeout — not a full bake)

If `docker-build-live: OK` / ISO written, then A/B dies on `Failed to fetch … bookworm-updates/InRelease`:

1. Re-run isolated `APT_MIRROR_OK` (§2).  
2. Finish A/B+CRED1 from the **existing** ISO (e.g. `finish-ab-v0822-run.sh` pattern) — **does not** spend bake #2.  
3. **proven** v0.8.22 2026-12-09.

---

## 5. Gate order (inside `docker-build-live` after `lb build`, then host CRED1)

Order observed in v0.8.20 `bake-budget-1.log` (also earlier pre-`lb` checks in the same script):

| # | Gate | What it checks | Expected success line / signal | Status |
|---|------|----------------|--------------------------------|--------|
| 0a0 | Manual refs + APP-PATCH-MANIFEST | Dec 8 manuals/adapters/manifest (FIX 5) | `[stickllm] manual refs + APP-PATCH-MANIFEST gate: OK` | **proven** v0.8.23 |
| 0a | Overlay BOM/CRLF + Agent Zero | Overlay syntax / BOM / A0 gate before `lb` (ISS-099; after ISS-261 do **not** scan past missing `) 9>&- &` — ISS-271) | `[stickllm] overlay BOM/CRLF/syntax + Agent Zero gate: OK` | **proven** v0.8.20; false-positive fixed ISS-271 **proven** v0.8.23 bake 2 |
| 0b | Lab secrets (pre-build) | Secrets scan on `includes.chroot` | `[stickllm] lab secret check OK (includes.chroot (pre-build))` | **proven** v0.8.20 |
| 0c | Speech + voice seed | Whisper/Kitten bake; Kokoro HF + spaCy from `$STICKLLM_OUT_DIR/cache` | `OK Kokoro ONNX…`; `OK voice seed (Kokoro + spaCy)…` | **proven** v0.8.20 |
| 1 | Lab secrets (post-build) | No retired lab token / hardcoded ship creds in chroot | `[stickllm] lab secret check OK (chroot (post-build))` | **proven** v0.8.20 |
| 2 | NVIDIA bake | `nvidia-smi`, `nvidia.ko` for shipped kver, driver ≥ 575.51 and exactly the pin (`--expect`: pin.env, `libcuda.so.<ver>`, modinfo) via `nvidia_bake_gate.py` | `[stickllm] NVIDIA pin present in chroot (bake gate OK: nvidia-smi + nvidia.ko + driver >= 575.51)` | **proven** v0.8.20 (without `--expect`); `--expect` **unproven** in a bake |
| 10 | NVIDIA stamp (host, `build.sh`, item 39) | squashfs pin.env + build-manifest + `opt/stickllm/lib/cuda-runtime.env` + `libcuda.so.<ver>` / `libcudart.so.13.*` match the pin | `NVIDIA_STAMP_CHECK PASS …` and `bake-report.json` | **unproven** (new in v0.8.27) |
| 3 | Shipped kernel | Exactly one `6.12.121+deb13-amd64`; `cmp` `boot/vmlinuz-$KVER` ↔ `live/vmlinuz` | `STICKLLM shipped-kernel check: OK (… cmp-equal …)` | **proven** v0.8.20 |
| 4 | Quantum binary present | Pin file + executable under install dir | `[stickllm] FileBrowser Quantum binary present in chroot (unit+gateway+desk-ui OK)` | **proven** v0.8.20 |
| 5 | Desk UI | Desk `index.html` is StickLLM desk (not Files); `app.js` → `/apps/files/`; WinBox | `STICKLLM desk-ui check: OK (desk≠Files; …)` | **proven** v0.8.20 |
| 6 | Files / Quantum | Binary; **symlink** wants (`test -L`); gateway `/apps/files`→8088 | `STICKLLM files-quantum check: OK (…)` | **proven** v0.8.20 |
| 7 | ISO integrity + kernel-on-ISO | `iso-integrity-check.sh`; shipped-kernel with `--iso` | `PASS iso-integrity: …` then `docker-build-live: OK` | **proven** v0.8.20 |
| 8 | A/B image (host, `build.sh`) | `build-ab-image.sh` → `StickLLM-vX.Y.Z.img` + `SHA256SUMS` | img ~26.58 GB + checksums printed | **proven** v0.8.20 |
| 9 | CRED1 (host) | Overlay + grub + extract squash from ISO via 7z; no ship password hashes | `CRED1: no hardcoded/default ship credentials; SSH generator gated by stickllm.ssh.` | **proven** inside `build.sh` on Windows (v0.8.20) |

**Expected non-fatal noise during NVIDIA pin install in chroot** (do not treat as bake failure if gate #2 still OK):

- `Failed to enable unit: Unit nvidia-persistenced.service does not exist`
- `WARNING: You do not appear to have an NVIDIA GPU supported by the 620.85.02…` (575.57.08 in older bakes)
- `WARNING: You specified the '--no-kernel-modules' command line option…`
- `WARNING: Unable to find a suitable destination to install 32-bit compatibility libraries…`

**Expected speech recovery:** if host `whisper-server` is missing, bake may log `gmake: *** No rule to make target 'server'.  Stop.` then rebuild `whisper-server` and continue (`bake-speech: installed whisper-server from …`).

### CRED1 Windows detail (critical)

With `MSYS_NO_PATHCONV=1`, `OUT_HOST` is `/e/...`. Native `python.exe` + 7z cannot open that path. After PR #20, `build.sh` does:

```bash
CRED_ISO="${OUT_HOST}/${VERSION_DIR}/${ISO_NAME}"
if command -v cygpath >/dev/null 2>&1; then CRED_ISO="$(cygpath -m "$CRED_ISO")"; fi
```

Manual proof (no bake):

```bash
export MSYS_NO_PATHCONV=1
export TMPDIR=/e/stickllm-v0819-out/_cred1-tmp TEMP=$TMPDIR TMP=$TMPDIR
ISO=/e/stickllm-v0819-out/v0.8.19/StickLLM-v0.8.19-ab-source.iso
/c/Python314/python.exe scripts/check-release-creds.py \
  --overlay overlay --grub boot/grub-ab.cfg --iso "$(cygpath -m "$ISO")"
# expect CRED1 ok, rc=0
```

Raw `/e/...` without cygpath → `REFUSED` rc=1 (**proven**).

---

## 6. Copy-out and checksums

After a green `build.sh`:

| Artifact | Name | Notes | Status |
|----------|------|-------|--------|
| Source ISO | `StickLLM-vX.Y.Z-ab-source.iso` | OS-only hybrid used to build A/B | **proven** v0.8.20 green exit |
| Disk image | `StickLLM-vX.Y.Z.img` | Flash this for A/B sticks | **proven** v0.8.20 |
| Checksums | `vX.Y.Z/SHA256SUMS` + repo `checksums/vX.Y.Z.sha256` | Printed in bake log after img write | **proven** v0.8.20 |

Accepted **v0.8.20** artifacts (`bake-budget-1.log`, tip `6872c3d`):

- ISO sha256 `9ed8248ca6510616ddbe1fdef8296fdeae0e44b62fb6af15b4206afbbad8547c`
- img sha256 `99946c525ce49d9179bad5d38eedbaa1c6710857e827c0668e015d526c2c5c4d`

---

## 7. Flash (only after green bake **or** explicit Nink accept)

Prefer **`.img`** for v0.8.16+ A/B ([FLASH.md](FLASH.md)). Rufus DD or maintainer script.

### Lab Lexar Disk1 identity (example)

| Field | Value |
|-------|--------|
| Disk number | **1** |
| Size | `61865984000` bytes |
| USB id | **`VID_21C4&PID_0CD1`** (durable). Serial suffix may change (`…4718` then `…6940`) — do not hard-refuse on suffix alone |
| Refuse | Disk **0** (NVMe), Disk **2** (Seagate), non-Lexar, wrong VID/PID |
| Elevated | Required |

In-repo tool:

```text
C:\Python314\python.exe scripts\flash-image-win.py ^
  --image E:\stickllm-v0820-out\v0.8.20\StickLLM-v0.8.20.img ^
  --disk 1 --size-bytes 61865984000 --serial-suffix 4718 ^
  --refuse-disk 0 --refuse-disk 2 --allow-nonblank --i-have-explicit-go ^
  --log E:\stickllm-v0820-out\v0.8.20\flash-disk1.log
```

**Lab method that flashed v0.8.20** (same identity checks + full SHA-256 readback): elevated `E:\stickllm-v0820-out\safe-flash-lexar-v0820.py` via `Start-Process -Verb RunAs` — see `docs/FLASH-USB-RUNBOOK.md` (and lab copy `E:\stickllm-v0820-out\FLASH-USB-RUNBOOK.md`). Expect matching `READBACK_SHA256_DISK` / `READBACK_SHA256_IMG` and exit 0. Lexar may refuse `Set-Disk -IsOffline` (*Not Supported*); unplug after verify.

**Status:** Lexar Disk1 flash + full readback of v0.8.20 img **proven** (2026-12-08 America/Toronto).

No drive letter after flash is normal on Windows isohybrid/GPT sticks — confirm with `Get-Disk`, not Explorer.

---

## 8. Two-bake rule and `BAKE-REPORT.md`

1. Plan at most **two** full `./scripts/build.sh` runs per cycle.  
2. After each bake (pass or fail), append START/END lines to the log.  
3. On any failure: isolate → known vs guessed → fix → **prove without a full bake when possible** → only then spend the next bake.  
4. If bake 2 fails: **STOP**. Write/update `$STICKLLM_OUT_DIR/BAKE-REPORT.md`. No bake 3. No flash unless Nink explicitly accepts artifacts (as with cycle2 CRED1 path bug).  
5. Report must include tip SHA, failing lines, known root cause, proof status, artifact hashes if any.

**Status:** rule **proven** (cycle1 + cycle2 stops). Template: `E:\stickllm-v0819-out\BAKE-REPORT.md`.

---

## 9. Optional post-bake smoke (not a substitute for gates)

`scripts/lib/smoke-iso-verify.sh` re-runs NVIDIA / kernel / desk / Quantum checks against a finished ISO/squash.

**Status:** exists in tree; **unproven** as a mandatory step this cycle (chroot gates already covered the same checks during bake2).

---

## 10. Failure → fix table (RCAs)

| Failure (symptom) | Root cause | Fix (in tree / PR) | Proven how? |
|-------------------|------------|--------------------|-------------|
| `cp: … are the same file` in NVIDIA pin | Hook sets `STICKLLM_NVIDIA_RUN` to workdir path; install script always `cp`’d | Skip self-`cp` when `-ef` (`e1156ce`, `nvidia-run-pin-install.sh`) | Isolated layout proof + cycle2 bake2 NVIDIA OK — **proven** |
| `file: command not found` / live vmlinuz unparsed | Gate used `file`/`strings` absent in image | `cmp` boot vmlinuz ↔ live/vmlinuz (`3da6a5e`) | cycle2 bake2 — **proven** |
| Quantum wants `test -e` fail on absolute symlink | Absolute wants don’t resolve outside real `/` | `test -L` + `ln -sfn` (`62871e5`) | cycle2 bake2 — **proven** |
| CRED1 `could not extract live/filesystem.squashfs` | `/e/...` ISO path under `MSYS_NO_PATHCONV=1` → Win32 7z | `cygpath -m` in `build.sh` + harder errors in `check-release-creds.py` (**PR #20**, on `main`) | Full bake green exit v0.8.20 — **proven** |
| Desk index looks like Files | Lab hotfix flat backup overwrote `ui/index.html` | Desk-ui gate; restore desk on stick; don’t flat-backup over desk | Gate **proven**; stick hotfix **proven** on .165 |
| Files 503 / no Quantum | Missing gateway route and/or unit | Hook 0130 + files-quantum gate | Gate **proven** cycle2 bake2 |
| Bake without NVIDIA in squash (historical) | Pin/hook not wired | `nvidia-driver.pin` + 0120 + bake gate | Gate **proven** |
| Flash Access Denied / not elevated | Raw disk needs admin | Elevated `flash-image-win.py` / RunAs | **proven** after elevation |
| No Explorer letter after flash | Normal for this layout | Use `Get-Disk` / size / serial | **proven** (lab rule) |
| A0 `exec /bin/sh: exec format error` after power-cut mid-load | 0-byte overlay layers reused; smoke stalled in `ovl_sync_fs` | Incomplete-load marker + wipe; `sync`/dirty_bytes; `timeout 600` smoke + smoke-pending (no wipe on timeout); bake `test -s /bin/sh` (ISS-254/A0L1) | Isolated unit tests — **unit-proven**; stick needs next bake |
| White kiosk until F5 | Chromium before usable page; no reload/log | `wait_gateway_ready` + delayed F5 + Chromium log (ISS-255/KIOSK1) | Source + unittest — **proven** in tree |
| SSH password in loopback HTML | Inject embedded passwd | `ssh_password: null` + `stickllm-ssh-osd` (ISS-256/SSHPW1) | Stick still shows old inject; source fixed — bake required |
| filebrowser-quantum CHDIR ×N at boot | `WorkingDirectory` before DATA dir | No WorkingDirectory; mkdir ExecStartPre (ISS-257/FBCH1) | Unit text + unittest — **proven** in tree |
| A0 smoke always fails (`timeout docker_cli`) | `timeout` cannot run a bash function → exit 127 → wipe loop | `timeout 600 env DOCKER_HOST=… "$(docker_bin)" run …`; timeout retries without wipe (ISS-254 follow-up) | Behavioural harness — **proven** |
| Smoke timeout wiped healthy graph | 120s bound vs 7–8 min `ovl_sync_fs` | 600s + 3× retry on exit 124; no wipe on timeout | Behavioural — **proven** |
| Wipe renamed whole `stickllm-docker` | Shared with ONLYOFFICE/add-ons; `.broken` kept ~8 GB | Offline `wipe_a0_image`: full engine wipe only when A0-only; else positive A0 chains + fail-safe (no volumes/plugins; `reflash_required` via status); delete `.broken.*`; keep load marker | Behavioural — **unit-proven, stick-unproven** |
| `overlay_bash_state` false OK | Any-layer good bash hid 0-byte base layer | Fail if ANY layer has 0-byte sh/bash/libc/ld | Behavioural — **proven** |
| Unconditional F5 broke setup wizard | Title always StickLLM; blank-only F5 never fired | `POST /api/ui-boot` → `ui-boot.ready`; reload once if marker missing (not title-based) | Behavioural — **unit-proven, stick-unproven** |
| SSH OSD password in argv; dual launchers; 644 mode | zenity `--text="$MSG"`; xfce-open + unit; not in chmod list | Stdin stream to zenity/yad/`xmessage -file -` (no msg file/argv/env); service-only; hook `chmod 755` | Behavioural — **unit-proven, stick-unproven** |
| SSH clipboard copy | control `terminal_ssh_password_clipboard` | Refuse 403; UI screen-only (no new SSH design yet) | Behavioural — **proven** |
| Quantum unit UTF-8 BOM | EF BB BF before `[Unit]` | Strip BOM | Behavioural — **proven** |
| A/B assemble `Failed to fetch … bookworm-updates/InRelease` + `not signed` after green ISO | Transient host→deb.debian.org TCP timeout (`connectex` / 403) during `build-ab-image.sh` `apt-get update` in `debian:bookworm` | Preflight `docker run --rm debian:bookworm bash -lc 'apt-get update -qq'`; retry A/B+CRED1 from existing ISO (do not burn full bake 2 for mirror-only) | **proven** v0.8.22 2026-12-09: bake-1 ISO OK; `prove-apt-mirror-v0822.txt` `APT_MIRROR_OK`; `finish-ab-v0822.log` `FINISH_AB END rc=0` |
| Overlay pre-bake: `forbidden local in health subshell` after ISS-261 | ISS-099 gate split on missing `) 9>&- &` and scanned to EOF (false positive on later function `local`s) | Only check `local` when close marker still follows `start_step health 6` (ISS-271 / A0GATE1); **preflight pytest** before bake | **proven** v0.8.23: bake 1 `BAKE_EXIT=1`; isolated gate + `pytest test_overlay_integrity_099` 7 passed → bake 2 OK |
| `lb build` chroot install: `Err:… xfdesktop4-data … 403 connecting to deb.debian.org:80 … connectex` then `E: Unable to fetch some archives` | Transient host→Fastly TCP timeout; Docker Desktop reports it as HTTP 403, which apt does not retry (live-build already passes `-o Acquire::Retries=5`). §2b mirrors were green minutes earlier | None in tree (network). Prove the exact `.deb` fetches before spending bake 2 | **proven** v0.8.25: bake 1 `rc=123`; `prove-apt-mirror-v0825.txt` `FETCH_OK=5/5` + `XFCE_SET_DOWNLOAD_OK` + both `APT_MIRROR_OK*` → bake 2 `rc=0` |

### 2026-12-09 — v0.8.22 counting bake (tip `79623f6`, America/Toronto)

- **Worktree:** `C:\Users\peter\stickllm-v056-wt` branch `cursor/v0821-review-51d6f65-982b` / PR #25 tip `79623f6`.
- **Env:** `STICKLLM_VERSION=0.8.22` `STICKLLM_OUT_DIR=/e/stickllm-v0820-out` `MSYS_NO_PATHCONV=1` (warm voice cache on E:).
- **Bake 1 log:** `E:\stickllm-v0820-out\bake-1-of-2-v0822.log` — `docker-build-live: OK`; ISO written; then A/B mirror fail (quoted above). Appended `BAKE=1_of_2 END rc=1`.
- **Finish A/B (not a second full bake):** after isolated `APT_MIRROR_OK`, `finish-ab-v0822-run.sh` → img + CRED1 OK.
- **Accepted artifacts** (`v0.8.22/SHA256SUMS` + `checksums/v0.8.22.sha256`):
  - ISO `E:\stickllm-v0820-out\v0.8.22\StickLLM-v0.8.22-ab-source.iso` — `89bcc16d3e295cae13ff434ba20344a0ccf0581295b3595c22a30daa61fd7508`
  - IMG `E:\stickllm-v0820-out\v0.8.22\StickLLM-v0.8.22.img` — `e907eb424add48a366574eaabeb3c948675371b75540b0893eb41c6003d2a353`
- **Bake 2:** not used (mirror-only recovery). Budget remaining if a later full rebuild is needed: 1.

### 2026-12-10 — v0.8.23 lab counting bake (tip `3953456` / checksums `7c81b1b`, America/Toronto)

- **Worktree:** `C:\Users\peter\stickllm-v056-wt` branch `cursor/app-patches-dec8-gaps-982b` / PR #26.
- **Env:** `STICKLLM_VERSION=0.8.23` `STICKLLM_BUILD_KIND=lab` `STICKLLM_ALLOW_LAB_KEY=1` `STICKLLM_OUT_DIR=/e/stickllm-v0820-out` `MSYS_NO_PATHCONV=1`.
- **Bake 1:** failed overlay ISS-099 gate (ISS-271 false positive). Exact lines in §10 table. **Would have been caught by §2b.**
- **Proof:** isolated gate + `pytest tests/test_overlay_integrity_099.py` (7 passed) + smoke awk; commit `3953456`.
- **Bake 2:** `bake-2-of-2-v0823.log` → `BAKE=2_of_2 END rc=0`. Artifacts:
  - ISO `bd50ca71891e995d01752a4456489983164c9d6e3df82b1cc163124502858945`
  - IMG `a265f69940a523065043eaedb0f14647df56f2045fdaa1b87a3cba73a8c87b7d`
- **Flash:** Lexar Disk 1 `VID_21C4&PID_0CD1` (`…6940`); full readback match; `FLASH_EXIT=0`.
- **Lesson:** mandatory §2b preflight so the next cut’s counting bake is attempt #1.

### 2026-12-10 — v0.8.25 lab counting bake (tip `7ff7e50`, America/Toronto)

- **Worktree:** `C:\Users\peter\stickllm-v056-wt` branch `cursor/v0825-vaults-boot-982b`. Profile amd-rtx3090, `STICKLLM_LAYOUT=ab`.
- **§2b preflight:** all green (`out/preflight-v0825.sh`, `PREFLIGHT_RESULT=GREEN`).
- **Bake 1:** `bake-1-of-2-v0825.log` → chroot fetch of `xfdesktop4-data` timed out (row in §10) → `BAKE=1_of_2 END rc=123`.
- **Proof:** `prove-apt-mirror-v0825.txt` — the same `.deb` fetched 5/5, XFCE set download OK, trixie + bookworm `APT_MIRROR_OK*`. No code change.
- **Bake 2:** `bake-2-of-2-v0825.log` → `BAKE=2_of_2 END rc=0` (20:33 America/Toronto). Artifacts:
  - ISO `32720ade3b6c1da1673606fc0741dfa3a43eb245f18881bd2c415c57454b8bb0`
  - IMG `bde3e6cd022480f2ecdc898939ae837f8d1dc6278a9de316af5742f13b949cb5`

---

## 11. Checklist (print / tick)

- [ ] Tip includes CRED1 `cygpath` (PR #20) — else Windows bake fails at CRED1  
- [ ] **Version bump** synced (`build.sh` default, `stickllm.json`, CHANGELOG/NEXT/ISSUES); name not on refuse list  
- [ ] **Build kind** chosen: `lab`+`ALLOW_LAB_KEY=1` (test stick) **or** `release` (customer)  
- [ ] **§2b preflight ALL green** (host, trixie+bookworm `APT_MIRROR_OK*`, pytest ISS-099, `check_manual_refs`, `bash -n` agent, `check-release-key`)  
- [ ] **Changed chroot hooks proven in isolation** (e.g. LEG580 `nvidia-leg580-isolated-proof.sh` PASS) — never first-prove inside a counting bake  
- [ ] **Out cache seeded** from previous release `$STICKLLM_OUT_DIR/cache` (whisper/kokoro/…; see RELEASE-PROCESS step 6)  
- [ ] `verify-host.sh` + 7z + Python314 + cygpath; **≥ 50 GB free on C:**; E: holds OUT only  
- [ ] NVIDIA `.run` and Quantum caches present or network OK  
- [ ] `STICKLLM_OUT_DIR` on E: / `MSYS_NO_PATHCONV=1`  
- [ ] Bake 1 log START → watch gates 0a0–9 → END rc=0  
- [ ] If A/B mirror-only fail after green ISO: `APT_MIRROR_OK` then finish A/B (not full bake 2)  
- [ ] `SHA256SUMS` match ISO + img; commit `checksums/vX.Y.Z.sha256`  
- [ ] Flash only with explicit go; Lexar `VID_21C4&PID_0CD1`; full readback  
- [ ] Update [NEXT-BAKE-FIXES.md](NEXT-BAKE-FIXES.md) with stick findings  
- [ ] Tag / R2 / StickApp **only** when separately requested  
- [ ] **No tag after a bake or a merge.** Tag only per the release tag rule ([RELEASE.md](RELEASE.md#release-tag-rule-iss-301--tag1)): lab update test passed + Nink approved; on the image's stamped `commit` (`stickllm.json` / `BUILD_COMMIT`); `git ls-remote --tags origin vX.Y.Z` empty first; never move or delete a pushed tag  

---

## 12. What would make the next bake a fair test of this runbook

1. Follow this file top-to-bottom; **never skip §2b**.  
2. Prefer a clean `stickllm-lb-work` volume if testing “from scratch” (**unproven** cold path).  
3. Keep counting-bake log names distinct when an aborted attempt left `bake-1.log`.  
4. Record gaps back into [NEXT-BAKE-FIXES.md](NEXT-BAKE-FIXES.md) and amend this runbook the same day.  
5. Flash only with `docs/FLASH-USB-RUNBOOK.md` / Lexar VID/PID gate + full SHA-256 readback.

---

## 12b. Review of 51d6f65 / 59f0301 (A0 wipe / OSD / kiosk — source only)

Status legend for this section: **unit-proven, stick-unproven** until the stick proof below is run on a flashed bake.

| Problem | Root cause | Fix | Status |
|---------|------------|-----|--------|
| OSD wrote password into `/run/stickllm/ssh-osd.msg` | `--filename=` message file | Stream stdin to zenity/yad/`xmessage -file -`; no MSG_FILE | unit-proven, stick-unproven |
| Start wiped during install | unlock→`start` while install lock held | `install_running` before interrupt wipe | unit-proven, stick-unproven |
| Smoke timeout → next start wiped | in-progress marker survived sync | `mark-smoke-pending` after load+sync; pending ⇒ smoke only (**note:** smoke-pending install still reloads the bundle before smoking) | unit-proven, stick-unproven |
| Mid-load 0-byte layers survived `docker rmi` | config absent; flat repos scrub; full wipe deleted volumes; bad repos skipped foreign layers; missing/0-byte non-A0 `parent` deleted shared A0 base | Full wipe of engine dirs only (not volumes/plugins); fail-safe L1–L5 (transitive ancestors; missing/empty/unreadable non-A0 parent → delete no A0 + `reflash_required:layer_parent_unreadable`); `reflash_required` via write-status; `Repositories` shape | unit-proven, stick-unproven |
| White screen never F5 | title always StickLLM | `POST /api/ui-boot` → `ui-boot.ready`; reload once if missing | unit-proven, stick-unproven |
| `a0_wipe_graph` aborted start | `ensure_dockerd` exits inside `\|\|` | release holders + `dockerd halt`; never ensure in `\|\|` | unit-proven, stick-unproven |
| Chat replies cut mid-line at 1024 tokens | `CHAT_TOKENS=1024` + clamps at 4096 | Default 4096; UI/gateway clamp 8192; `finish_reason=length` → Continue notice | unit-proven, stick-unproven |

### Stick proof plan (item 4 / A0 wipe — before any bake ships this)

1. On the test stick during A0 install (`docker load` / `stickllm-agent install`): `kill -9` dockerd (and in a second pass, a hard power pull mid-load).
2. Reboot to Terminal / Test mode. Confirm `a0-load.inprogress` (or smoke-pending) on DATA.
3. Run install; capture `wipe_a0_image` JSON (`layers_removed` / `full_wipe` / errors).
4. Confirm no 0-byte files under `…/stickllm-docker/overlay2/*/diff/bin/{sh,bash}`; smoke passes.
5. Repeat with an ONLYOFFICE image present in the same docker root; confirm Docs layers/tags survive and A0 reloads cleanly.

---

## 13. Standing rule (LAST)

**Whenever a bake or flash hits a problem, this runbook must be updated before the work is called done.**

Record in this file (and in [FLASH-USB-RUNBOOK.md](FLASH-USB-RUNBOOK.md) when the problem was on the flash path):

1. **Exact log lines** (quote the failing/warning text; do not paraphrase away the signal).  
2. **Root cause** (known vs guessed — mark guessed until proven).  
3. **Proven solution** (the fix that worked, with enough command/path detail to repeat).

Chat notes, Slack, or a one-off `BAKE-REPORT.md` alone do **not** satisfy this rule. Put the problem in the failure table / expected-noise section / dead-ends list so the next bake or flash starts from written knowledge. Same standing rule is the last rule in `docs/FLASH-USB-RUNBOOK.md`.

Also record disk/layout lessons here (example: E: is cold-only; Docker VHDX must be compacted after prune or C: does not free space).
