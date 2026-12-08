# StickLLM build runbook (lab bake → flash)

**Purpose:** one step-by-step path for a release bake on the Windows lab host.  
**Audience:** maintainers following this for the next cut (Nink will treat that bake as the runbook test).  
**Do not** invent steps mid-bake. If something fails, stop, write `BAKE-REPORT.md`, apply the 2-bake rule.

Related: [BUILD.md](BUILD.md) (cold clone overview), [FLASH.md](FLASH.md), [DEV-WORKFLOW.md](DEV-WORKFLOW.md), [NEXT-BAKE-FIXES.md](NEXT-BAKE-FIXES.md) (running list from stick testing).

**Provenance legend** (as of 2026-12-08 America/Toronto, v0.8.20 manuals/audio cut):

| Tag | Meaning |
|-----|---------|
| **proven** | Exercised this cycle by a real command/log (gate, isolated proof, or full bake log). |
| **unproven** | Documented from code/intent; not re-verified end-to-end after the latest tip. |

> **CRED1:** [PR #20](https://github.com/StickLLM/stickllm/pull/20) (`cygpath -m`) is on `main`. Voice weights for v0.8.20 must be staged under `$STICKLLM_OUT_DIR/cache/{kokoro,whisper,spacy}` with checksum verify before bake (never blind-fetch in chroot).

Never print Stick SSH / vault passwords. Never flash Disk 0 (NVMe) or Disk 2 (Seagate Backup Hub). Never overwrite a published shipping ISO/tag name.

---

## 0. Preconditions (decide before starting)

| Item | Value / rule | Status |
|------|----------------|--------|
| Worktree | Local disk only (e.g. `C:\Users\peter\stickllm-kiosk-model-wt`). **Never OneDrive.** | **proven** (lab practice) |
| Branch tip | Intended bake tip; for CRED1-on-Windows include PR #20 | #20 **proven** gate-only; full bake with #20 **unproven** |
| Version name | New name only (`STICKLLM_VERSION=0.8.20` for this cut; do not reuse 0.8.19). | **proven** policy |
| Out dir | Absolute Git-Bash path on a large drive, e.g. `/e/stickllm-v0820-out` | **proven** path chosen for this cut |
| Voice cache | `$STICKLLM_OUT_DIR/cache/kokoro` + `whisper/ggml-base.en.bin` + spaCy wheel (sha256 pinned) | **proven** host checksums before bake |
| Bake budget | **Max 2 bakes** per cycle. Bake 2 fail → STOP, no bake 3. | **proven** (HARD rule used) |
| Report path | `$STICKLLM_OUT_DIR/BAKE-REPORT.md` | **proven** |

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
| Disk space | `df -h` on out drive + C: | Prefer ≥50 GB free on build volume; E: used for out | **proven** (space was fine) |
| `MSYS_NO_PATHCONV=1` | Export for bake | Required so Docker `-v` paths stay `/e/...`; then CRED1 **must** `cygpath -m` the ISO | **proven** (diag + bake) |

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
| Debian reachability | From a throwaway container: `docker run --rm debian:trixie bash -lc 'apt-get update -qq'` | **unproven** this cycle as a formal preflight (assumed OK when bake progressed) |
| NVIDIA pin URL | `live-build/nvidia-driver.pin` → `download.nvidia.com` … `575.57.08.run` | Fetch **proven** when cache miss in earlier bakes; prefer cache |
| Quantum pin URL | `live-build/filebrowser-quantum.pin` → GitHub release asset | Same |
| Lab DNS failures | If `apt-get` / curl hang: fix host DNS / Docker DNS before spending a bake | **unproven** as a checklist item (known class of risk) |

Do **not** burn bake #1 debugging mirrors. Preflight in a short container first.

---

## 3. Pins and caches

### 3.1 Kernel pin

- Exact image/headers: `linux-image-6.12.121+deb13` / `linux-headers-6.12.121+deb13` (amd64 package names in chroot lists).
- Runtime expect: single `lib/modules/6.12.121+deb13-amd64`.
- Env override: `STICKLLM_SHIPPED_KVER` default `6.12.121+deb13-amd64`.

**Status:** pin + `cmp` live/vmlinuz gate **proven** in cycle2 bake2 log.

### 3.2 NVIDIA `.run` pin

- File: `live-build/nvidia-driver.pin` → **575.57.08** proprietary, sha256 `2aa701da…c6f2`.
- Blob is **not** in git. Hook `0120-nvidia-run-pin` + `scripts/lib/nvidia-run-pin-install.sh`.
- Prefer host cache: `$STICKLLM_OUT_DIR/cache/NVIDIA-Linux-x86_64-575.57.08.run` (staged by `docker-build-live.sh` when present).

**Status:** install path (SYSSRC/SYSOUT, skip self-`cp`) **proven** isolated + passed cycle2 bake2 NVIDIA gate.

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

```bash
export STICKLLM_VERSION=0.8.20
export STICKLLM_BUILD_KIND=release
export STICKLLM_OUT_DIR=/e/stickllm-v0820-out
export STICKLLM_LAYOUT=ab                 # default: source ISO + StickLLM-vX.Y.Z.img
export MSYS_NO_PATHCONV=1
cd /c/Users/peter/stickllm-kiosk-model-wt   # local worktree

# Voice host cache must already exist (Kokoro + Whisper base.en + spaCy); bake verifies sha256.
mkdir -p "$STICKLLM_OUT_DIR"
LOG="$STICKLLM_OUT_DIR/bake-1.log"
{
  echo "BAKE=1_of_2 START $(date '+%Y-%m-%dT%H:%M:%S%z') tip=$(git rev-parse --short HEAD) America/Toronto"
  ./scripts/build.sh
  echo "BAKE=1_of_2 END rc=$? $(date '+%Y-%m-%dT%H:%M:%S%z')"
} 2>&1 | tee -a "$LOG"
```

**Status:** wrapper pattern **proven**. v0.8.20 full green bake status updated after this cut.

Optional pre-bake (cold machine):

```bash
./scripts/verify-host.sh
./scripts/download-model.sh
./scripts/build-llama-server.sh
```

---

## 5. Gate order (inside `docker-build-live` after `lb build`, then host CRED1)

Order in `scripts/lib/docker-build-live.sh` (chroot still present):

| # | Gate | What it checks | Expected success line / signal | Status |
|---|------|----------------|--------------------------------|--------|
| 1 | Lab secrets | No retired lab token / hardcoded ship creds in chroot | `[stickllm] lab secret check OK (chroot (post-build))` | **proven** cycle2 bake2 |
| 2 | NVIDIA bake | `nvidia-smi`, `nvidia.ko` for shipped kver, driver ≥ 575.51 via `nvidia_bake_gate.py` | `NVIDIA pin present in chroot (bake gate OK: …)` | **proven** cycle2 bake2 |
| 3 | Shipped kernel | Exactly one `6.12.121+deb13-amd64`; `cmp` `boot/vmlinuz-$KVER` ↔ `live/vmlinuz` | `STICKLLM shipped-kernel check: OK (… cmp-equal …)` | **proven** cycle2 bake2 |
| 4 | Quantum binary present | Pin file + executable under install dir | (falls through into desk/files gates) | **proven** cycle2 bake2 |
| 5 | Desk UI | Desk `index.html` is StickLLM desk (not Files); `app.js` → `/apps/files/`; WinBox | `STICKLLM desk-ui check: OK (desk≠Files; …)` | **proven** cycle2 bake2 |
| 6 | Files / Quantum | Binary; **symlink** wants (`test -L`); gateway `/apps/files`→8088 | `STICKLLM files-quantum check: OK (…)` | **proven** cycle2 bake2 |
| 7 | ISO integrity + kernel-on-ISO | `iso-integrity-check.sh`; shipped-kernel with `--iso` | Copy to `/stickllm-out/…` | **proven** as far as cycle2 bake2 (ISO written) |
| 8 | A/B image (host, `build.sh`) | `build-ab-image.sh` → `StickLLM-vX.Y.Z.img` + `SHA256SUMS` | img ~26 GB + checksums printed | **proven** cycle2 bake2 |
| 9 | CRED1 (host) | Overlay + grub + extract squash from ISO via 7z; no ship password hashes | `CRED1: no hardcoded/default ship credentials; SSH generator gated by stickllm.ssh.` | Gate-only with `cygpath` **proven**; **inside** `build.sh` after #20 **unproven** |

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
| Source ISO | `StickLLM-vX.Y.Z-ab-source.iso` | OS-only hybrid used to build A/B | Written **proven** cycle2; green exit **unproven** post-#20 |
| Disk image | `StickLLM-vX.Y.Z.img` | Flash this for A/B sticks | Same |
| Checksums | `vX.Y.Z/SHA256SUMS` + repo `checksums/vX.Y.Z.sha256` | Written before CRED1 today | **proven** files on disk for 0.8.19 |

Accepted cycle2 artifacts (image good; gate was host-path only):

- ISO sha256 `585fb08f04120f79e2ebb12114675b2a671a0a9acc0f5221ddd390bb082b7d3f`
- img sha256 `d9c423032f679171eef9728f14828a40dd85bb5d7a46d461780e47db38159f74`

---

## 7. Flash (only after green bake **or** explicit Nink accept)

Prefer **`.img`** for v0.8.16+ A/B ([FLASH.md](FLASH.md)). Rufus DD or maintainer script.

### Lab Lexar Disk1 identity (example)

| Field | Value |
|-------|--------|
| Disk number | **1** |
| Size | `61865984000` bytes |
| Serial suffix | `4718` |
| Refuse | Disk **0** (NVMe), Disk **2** (Seagate) |
| Elevated | Required |

```text
C:\Python314\python.exe scripts\flash-image-win.py ^
  --image E:\stickllm-v0819-out\v0.8.19\StickLLM-v0.8.19.img ^
  --disk 1 --size-bytes 61865984000 --serial-suffix 4718 ^
  --refuse-disk 0 --refuse-disk 2 --allow-nonblank --i-have-explicit-go ^
  --log E:\stickllm-v0819-out\v0.8.19\flash-disk1.log
```

Expect: `OK flash verified (full SHA-256 read-back of written range)` with `match=True`.

**Status:** Lexar flash + full readback on accepted 0.8.19 img **proven** (2026-12-08). Flash of a *new* tip bake **unproven**.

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
| CRED1 `could not extract live/filesystem.squashfs` | `/e/...` ISO path under `MSYS_NO_PATHCONV=1` → Win32 7z | `cygpath -m` in `build.sh` + harder errors in `check-release-creds.py` (**PR #20**) | Gate A/B proof — **proven**; full bake green exit — **unproven**; merge to main — **pending** |
| Desk index looks like Files | Lab hotfix flat backup overwrote `ui/index.html` | Desk-ui gate; restore desk on stick; don’t flat-backup over desk | Gate **proven**; stick hotfix **proven** on .165 |
| Files 503 / no Quantum | Missing gateway route and/or unit | Hook 0130 + files-quantum gate | Gate **proven** cycle2 bake2 |
| Bake without NVIDIA in squash (historical) | Pin/hook not wired | `nvidia-driver.pin` + 0120 + bake gate | Gate **proven** |
| Flash Access Denied / not elevated | Raw disk needs admin | Elevated `flash-image-win.py` / RunAs | **proven** after elevation |
| No Explorer letter after flash | Normal for this layout | Use `Get-Disk` / size / serial | **proven** (lab rule) |

---

## 11. Checklist (print / tick)

- [ ] Tip includes CRED1 `cygpath` (PR #20 merged or equivalent) — else Windows bake will fail at CRED1  
- [ ] `verify-host.sh` + 7z + Python314 + cygpath  
- [ ] DNS/mirror preflight container  
- [ ] NVIDIA `.run` and Quantum caches present or network OK  
- [ ] `STICKLLM_VERSION` / `STICKLLM_OUT_DIR` / `MSYS_NO_PATHCONV=1`  
- [ ] Bake 1 log START → watch gates 1–9 → END rc=0  
- [ ] `SHA256SUMS` match ISO + img  
- [ ] Flash only with explicit go; identity checks; full readback  
- [ ] Update [NEXT-BAKE-FIXES.md](NEXT-BAKE-FIXES.md) with anything Nink’s stick test finds  
- [ ] Tag / R2 / StickApp **only** when separately requested  

---

## 12. What would make the next bake a fair test of this runbook

1. Merge PR #20 to `main`.  
2. Follow this file top-to-bottom without tribal memory.  
3. Prefer a clean `stickllm-lb-work` volume if testing “from scratch” (**unproven** cold path).  
4. Record gaps back into [NEXT-BAKE-FIXES.md](NEXT-BAKE-FIXES.md) and amend this runbook in a follow-up docs PR.
