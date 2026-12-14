# A0 chain RCA — lab twin v0.8.29 (2026-12-13)

**Audience:** Nink (open this file).  
**Stick proof:** `D:\stickllm-build\a0-start-output.txt` ends `a0_http=ok` / `START_OK` (~20:26–20:27 America/Toronto) after A0SUP1 entrypoint install.  
**PR:** [#36](https://github.com/StickLLM/stickllm/pull/36). **No rebake** until Nink GO.

---

## Short answers

### (1) Common root cause — one seed-builder defect?

**Mostly one defect class, not one bug covering every ISS.**

| Class | Issues | Defect |
|-------|--------|--------|
| **A — symlink-to-dir drop in `copy_tree_preserving_hardlinks`** | **A0SYM1**, **A0BIN1**, (likely contributes to **A0SUP1** layer `/var/run`) | `os.walk(..., followlinks=False)` puts symlink-to-directory names in `dirs`. Pre-A0SYM1 code only copied `files` → never recreated those symlinks. Docker `overlay2/l/*`, Debian usr-merge `diff/bin→usr/bin`, and image `var/run→run` are all that shape. |
| **B — device nodes via `copy2`** | **A0DEV1** (bake stage), **A0DEV2** (runtime reseed) | Same copy family, different bug: char/block devices (`whiteout`, `backingFsBlockDev`) cannot be `copy2`’d; need `mknod` + `CAP_MKNOD`. |
| **C — A/B layout packaging** | **A0ML1** | `STICKLLM_A0_SEED=0` left MiniLM on ISO9660 medium only; partitioned IMG has no that path and squashfs lacked `agent-zero-minilm`. **Not** a symlink bug. |
| **D — product policy** | **A0SPACE1** | Start still required **8 GiB** free even when A0PRE1 seed is ready (hardlink attach). Concurrent qwengine on DATA tripped it. **Not** a seed-builder bug. |

**Proven single defect for Class A:** host seed volume kept `overlay2/l` = **23** shortlinks while the staged stick seed had **0** (`agent image is not installed`). That is the walk/`dirs` bug in `scripts/lib/a0_data_seed.py` — one function, many symlink-to-dir victims.

**Guessed for `/var/run`:** same Class A drop of `diff/var/run` (or equivalent) in staged layers, **plus** `initialize.sh` `cp -r /per/* /` can clear runtime dirs before supervisord. Entrypoint wrap remains necessary even with a perfect seed.

`a0_seed.sh` itself (load image into overlay2 dockerd) is **not** the primary villain — authentic docker graphs on the bake-host volume still had `l/`. The **stage copy into Data** was.

### (2) Durable fix at BUILD time?

**Yes for Classes A–C.** Runtime/lab repairs got the twin green; the shippable fix is rebuild+restage with the fixed copier + MiniLM squashfs, plus keep the A0SUP1 entrypoint (defense in depth for `/per`).

| ID | Build-time durable | Runtime belt | On PR #36 now | Still missing for ship |
|----|--------------------|--------------|---------------|------------------------|
| A0HL1 | hardlink-preserving copy + unique/path-sum gate | — | Yes | Next bake uses it |
| A0DEV1 | `mknod` in stage + `--cap-add MKNOD` | — | Yes | Next bake |
| A0SYM1 | recreate symlink-to-dir; refuse empty `l/` | rebuild `l/` from layer `link` | Yes | **Restage seed** (lab stick was repaired live) |
| A0DEV2 | — | `_copy_tree_small` mknod | Yes | Next bake of agent.py |
| A0BIN1 | `plan_usrmerge_symlinks` in `assert_seed` | lab `repair_usrmerge_symlinks` | Yes | **Rebuild/restage seed** (GO) |
| A0ML1 | squashfs + Data MiniLM; refuse if missing | break-glass MiniLM scp | Yes (docker-build-live) | **Rebake** so squashfs contains it |
| A0SPACE1 | — | need=1 GiB when `seed_ready()` | Yes | Next bake of agent.py |
| A0EXIT1 | — | dump logs + a0-init | Yes | Next bake |
| A0SUP1 | (optional: gate `var/run` in seed) | entrypoint mkdir + wrap + pidfile=/tmp | Yes | Next bake of entrypoint |
| A0BOOT1 | **start container from staged seed; require :5099 HTTP 200** | — | **Proposed in tree** (opt-in) | Enable on next GO; first green bake |

### (3) Bake-time / boot gate (propose only)

**A0BOOT1 / ISS-346:** after A/B Data seed is staged, run `scripts/lib/a0_bake_boot_gate.sh` against that tree (temp dockerd `--data-root`, bind entrypoint, `docker run`, poll `http://127.0.0.1:5099/` until **200** or fail the bake). Wired behind `A0_BAKE_BOOT_GATE=1` in `build-ab-image.sh` — **not enabled by default until Nink GO**. Does not rebake now.

---

## Per-issue evidence (known vs guessed)

### A0SYM1 / ISS-337 — empty `overlay2/l`

- **Known:** Journal `agent image is not installed`; stick `LCOUNT=0` / empty `a0-seed/overlay2/l` while host volume had 23 shortlinks (`PZY7U5EN…` → `../71bc88…/diff`).
- **Known cause:** `os.walk` parked symlink-to-dir in `dirs`; copy ignored them.
- **Fix proves:** recreate from `dirs` + post-copy `dst_l >= src_l`; lab repair `seed_l=23 created=23`.

### A0DEV2 / ISS-338 — reseed `Errno 6` on `backingFsBlockDev`

- **Known:** After A0SYM1 repair, reseed JSON failed: `Errno 6 No such device or address` on `a0-seed/volumes/backingFsBlockDev` (block `8,48`); left `docker_l=0`.
- **Known cause:** `_copy_tree_small` used `copy2` (same class as bake A0DEV1).
- **Fix proves:** mknod path → lab reseed `ok:true` mounts=23.

### A0BIN1 / ISS-340 — `/bin/sh` missing

- **Known (17:14 diag):** `diff_bin_symlink_to_dir=0`, `paths_bin_sh=0`, `paths_usr_bin_sh=1`; smoke `exec: "/bin/sh": stat /bin/sh: no such file or directory` (rc=125) after reseed mounts=23.
- **Known cause:** Class A — usr-merge `diff/bin→usr/bin` dropped (or never staged); gate previously only counted `overlay2/l`.
- **Fix proves:** live `repair_usrmerge_symlinks` → container starts; `assert_seed` now refuses missing usr-merge.

### A0ML1 / ISS-341 — MiniLM offline exit

- **Known (17:26):** `squashfs_minilm=NO`; `MiniLM bundle missing … agent-zero-minilm; HF offline`; transformers OSError / restart×4.
- **Known cause:** Class C — A/B omitted MiniLM from squashfs.
- **Fix proves:** break-glass MiniLM on Data + HF cache; bake script now copies + `test -f …/model.safetensors`.

### A0SPACE1 / ISS-343 — 8 GiB refuse

- **Known (17:42):** `Not enough free space… (5.9 GB free; need about 8 GB)` / `Mount a drive for Agent Zero` while qwengine ~47 GB filled DATA.
- **Known cause:** Class D — legacy unpack floor on every `docker-dir` call.
- **Fix proves:** unit need=1 GiB when `seed_ready()`; lab free rose after pausing Qwen.

### A0SUP1 / ISS-345 — supervisord `/var/run`

- **Known (20:22 a0-init / journal):**
  ```text
  Error: The directory named as part of the path /var/run/supervisord.pid does not exist
  For help, use /usr/bin/supervisord -h
  ```
  Explains 20:18 `exit=2 oom=false` + empty docker logs. Not OOM (~44 Gi free).
- **Guessed:** Class A drop of image `/var/run` and/or `/per` wipe before supervisord.
- **Fix proves:** start-only installed patched entrypoint (`entrypoint_has_a0sup1=7`) → **`a0_http=ok` / `START_OK`** (~20:27).

### A0EXIT1 / ISS-344 — silent exit

- **Known:** Restart loop stopped with no usable `docker logs` (sock died with unit).
- **Fix proves:** 20:22 capture dumped a0-init with the supervisord lines above.

---

## What “can we fix” means for the next GO

1. **Rebuild / restage A0 data seed** with current `copy_tree_preserving_hardlinks` (A0SYM1+A0BIN1 gates green on host volume → Data).  
2. **Rebake** so ISO/IMG include: MiniLM squashfs (A0ML1), agent.py (A0SPACE1/A0DEV2/A0EXIT1), entrypoint (A0SUP1).  
3. **Enable `A0_BAKE_BOOT_GATE=1`** so bake fails unless staged seed actually serves `:5099` HTTP 200.  
4. Nink approves that bake; no sign/publish/tag unless separately asked.

Lab twin is **already up** via hotfixes; do **not** treat lab START_OK as “in the shipping ISO.”
