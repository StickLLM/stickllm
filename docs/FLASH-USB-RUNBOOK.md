# Lab flash runbook (Windows Lexar test USB)

**Use this path only.** Do not invent alternate flashers. Consumer docs stay in [FLASH.md](FLASH.md) (Rufus DD). This note is the maintainer lab method that worked for **v0.8.21 → Lexar Disk 1** on 2026-12-09 (America/Toronto); same pattern as v0.8.20 on 2026-12-08. A **same-image reflash** of v0.8.21 also succeeded later that morning (~06:34–06:48).

Do **not** print or store stick SSH passwords here.

## What worked (exact tools)

| Piece | Path / command |
|---|---|
| Image | `E:\stickllm-v0820-out\v0.8.21\StickLLM-v0.8.21.img` |
| Expected SHA-256 | `804cfe711f7376c6d2717e40e12bd2aea56d112f9040ac99da151a6f1fba1c3f` |
| Python | `C:\Python314\python.exe` |
| Flasher (first flash) | `E:\stickllm-v0820-out\safe-flash-lexar-v0821.py` |
| Flasher (reflash) | `E:\stickllm-v0820-out\safe-flash-lexar-v0821-reflash.py` (same CreateFileW path; logs `flash-lexar-v0821-reflash.*`; identity gate is **VID_21C4&PID_0CD1**, not a fixed serial suffix) |
| Elevation wrapper | `_run-flash-v0821.ps1` (first) / `_run-flash-v0821-reflash.ps1` (reflash) → elevated `_*elev.ps1` via `Start-Process … -Verb RunAs` |
| Logs | `flash-v0821-elev.log` / `flash-v0821-reflash-elev.log`, matching `flash-lexar-v0821*.out` |

Prior ship (same Lexar Disk 1 family): v0.8.20 img `99946c52…5c4d` via `safe-flash-lexar-v0820.py` / `_run-flash-v0820.ps1`.

In-repo equivalent for later ships: elevated `scripts/flash-image-win.py` (same CreateFileW / SHA-256 readback rules; requires `--i-have-explicit-go`). Prefer copying a known-good Lexar auth flasher next to the `.img` when repeating this lab stick.

## 1. Confirm the image (before any write)

```powershell
$img = "E:\stickllm-v0820-out\v0.8.21\StickLLM-v0.8.21.img"
$want = "804cfe711f7376c6d2717e40e12bd2aea56d112f9040ac99da151a6f1fba1c3f"
$got = (Get-FileHash $img -Algorithm SHA256).Hash.ToLower()
if ($got -ne $want) { throw "IMG_SHA_MISMATCH $got" }
"IMG_OK $got"
```

Refuse if the file is missing or the hash differs. The baked `.img` lives under `E:\stickllm-v####-out\vX.Y.Z\`, not on the Desktop.

## 2. Confirm the target disk (immediately before write)

```powershell
Get-Disk | Format-Table Number, FriendlyName, BusType, Size, OperationalStatus -AutoSize
$d = Get-Disk -Number 1
$path = [string]$d.Path + " " + [string]$d.UniqueId
"name=$($d.FriendlyName) bus=$($d.BusType) size=$($d.Size) path=$path"
```

**Accept only if all match:**

- Disk **number** = `1` (or the sole Lexar that matches below — never guess when >1)
- FriendlyName contains **Lexar**, BusType = **USB**
- Size ≈ **61.9 GB** (`61865984000` bytes; band ~50–70 GB)
- USB hardware id **`21c4:0cd1`** (PnP `USB\VID_21C4&PID_0CD1\…`) — **this is the durable identity**
- Disk path/UniqueId serial matches the USB instance serial (after the last `\`)
- No *other* Lexar / `21c4:0cd1` disk present

**Serial note (2026-12-09 reflash):** first v0.8.21 flash saw USB serial `…4718` (`4832346722474718`). Same VID/PID reflash later the same day saw `…6940` (`5070426651376940`). Do **not** hard-refuse solely because the suffix is not `4718`; refuse if VID/PID is wrong or serials disagree between disk path and USB PnP.

**Refuse** if Disk 0 (NVMe), Seagate hub, Samsung, wrong VID/PID, wrong size, or ambiguity. No letter in Explorer does **not** mean the stick is missing.

## 3. Elevate and flash

Must be elevated. On this lab PC, `ConsentPromptBehaviorAdmin=0` so `-Verb RunAs` elevates without a prompt when launched from an interactive session.

```powershell
# From a normal PowerShell (not already admin) — same-image reflash:
powershell -NoProfile -ExecutionPolicy Bypass -File E:\stickllm-v0820-out\_run-flash-v0821-reflash.ps1
# First flash used _run-flash-v0821.ps1 / safe-flash-lexar-v0821.py (same img).
```

That RunAs wrapper re-checks hash + Disk 1 Lexar / `VID_21C4&PID_0CD1` / size, then runs:

```powershell
& C:\Python314\python.exe E:\stickllm-v0820-out\safe-flash-lexar-v0821-reflash.py `
  E:\stickllm-v0820-out\v0.8.21\StickLLM-v0.8.21.img 1
```

Watch `E:\stickllm-v0820-out\flash-lexar-v0821-reflash.out` for write progress. Observed on this Lexar: first flash ~26 MB/s write / ~121 MB/s readback; reflash ~42 MB/s write / ~146 MB/s readback (see Findings below).

## 4. Full readback verify (required)

The flasher keeps the exclusive handle, rewinds, reads the written region, byte-compares to the `.img`, and logs:

```text
READBACK_SHA256_DISK=<hex>
READBACK_SHA256_IMG=<hex>
OK readback sha256 match
OK flash + full readback
```

Success for v0.8.21: both digests equal `804cfe71…1c3f`, process exit `0` (flash window ~01:34–01:56 America/Toronto 2026-12-09). Any `READBACK MISMATCH` / SHA mismatch = **failed flash**; do not boot that stick.

## 5. Eject / hand-off

1. Confirm `FLASH_EXIT=0` and the SHA lines above.
2. Lexar removable media **cannot** `Set-Disk -IsOffline` (returns *Not Supported*) — ignore that noise if write+verify already OK.
3. Prefer **physical unplug** after verify, or Windows “Eject” if a volume letter appears. No drive letter after flash is normal for this layout; trust Get-Disk, not Explorer.

## When a step fails

| Symptom | Action |
|---|---|
| `IMG_SHA_MISMATCH` / missing file | Stop. Re-copy/rebuild the named `.img`; never flash a wrong digest. |
| Target refuse (VID/PID/serial/size/name) | Stop. Re-enumerate `Get-Disk` + PnP `VID_21C4&PID_0CD1`; do not guess another disk number. Serial suffix alone is not durable (see Findings). |
| `ELEVATED=False` / RunAs exit ≠ 0 | Use the `_run-flash-*-elev.ps1` + `-Verb RunAs` pattern; do not write from a filtered token. |
| `Access Denied` on raw write | Expected for naive `FileStream`; use the Python CreateFileW flasher elevated. |
| `IndentationError` / flasher won’t start | Fix the script; `python -m py_compile` before RunAs. |
| Mid-write `WriteFile` / share errors | Kill racing flashers/Explorer grabs; single exclusive flash only (`*.lock`). |
| Readback SHA ≠ img | Treat stick as bad; reflash after identity re-confirm. Do not ship. |

## Dead ends (do not retry)

- **Image on the Desktop** — baked artifacts are under `E:\stickllm-v####-out\…`, not Desktop; Desktop lookups fail as “missing image.”
- **`sudo.exe`** — disabled on this machine (`Sudo is disabled…`); cannot elevate that way.
- **Scheduled task as SYSTEM** — `Register-ScheduledTask` returns Access Denied unless already elevated (chicken-and-egg).
- **Naive elevated PowerShell `FileStream` raw write** — Access Denied even when admin; use CreateFileW flasher.
- **`Set-Disk -IsOffline` on Lexar** — *Not Supported* for removable media; not required after a successful verify.
- **`Set-Disk -IsOffline` on Samsung sticks** — lab rule: avoid; wrong tool for that hardware.
- Skipping full SHA-256 readback — forbidden (ISS-193); layout-only checks have missed corruption before.

---

## Findings (append; do not delete)

### 2026-12-14 — v0.8.29 `.img.xz` via Rufus DD (Lexar Disk 2) — PASS

Consumer/lab path for the release twin compressed image (not the Lexar CreateFileW script):

| | |
|---|---|
| Image | `D:\stickllm-build\outs\v0.8.29\publish-img-xz\StickLLM-v0.8.29.img.xz` |
| xz / raw | `e8206041…` / `fc337f0b…` (28 724 690 944 B) |
| Tool | Rufus **4.16** DD Image → READY ~16:35 |
| Disk | Lexar USB Disk **2**, size `61865984000`, GPT after write |
| Layout check | ESP 512 MiB + 2×6 GiB + 256 MiB + 14 GiB Data; `AllocatedSize` == raw IMG |
| Boot | v0.8.29; Agent Zero opened; StickLink register/transfer account — **PASS** |

Use this for **consumer** flash docs ([FLASH.md](FLASH.md), [UPGRADE.md](UPGRADE.md)). Keep CreateFileW + full SHA readback for maintainer Lexar identity-gated flashes below.

### 2026-12-09 — v0.8.21 same-image reflash (Lexar `21c4:0cd1`)

**Context:** Nink reported slow boots and possible wear/fault. Reflash only (no bake) of the same img `804cfe71…1c3f`.

**Identity change (known):** USB serial moved from `4832346722474718` (…`4718`) on the first flash to `5070426651376940` (…`6940`) on reflash, still `USB\VID_21C4&PID_0CD1\…`. Hardcoding suffix `4718` in the elev/Python gate would have wrongly refused the authorized stick. **Durable gate = VID/PID + Lexar + size + path serial matches USB serial.**

**Flash I/O health (known from logs):** reflash was **faster** than the first flash, with **zero** WriteFile/readback errors or retries:

| Pass | Window (America/Toronto) | Write MB/s min/avg/max | Readback MB/s min/avg/max | Exit |
|---|---|---|---|---|
| First | ~01:35–01:56 | 13.7 / 26.4 / 27.4 | 120.7 / 121.1 / 121.7 | 0 |
| Reflash | ~06:34–06:48 | 38.2 / 42.3 / 62.3 | 145.5 / 145.9 / 146.3 | 0 |

Quoted reflash verify:

```text
READBACK_SHA256_DISK=804cfe711f7376c6d2717e40e12bd2aea56d112f9040ac99da151a6f1fba1c3f
READBACK_SHA256_IMG=804cfe711f7376c6d2717e40e12bd2aea56d112f9040ac99da151a6f1fba1c3f
OK readback sha256 match
OK flash + full readback
FLASH_EXIT=0
```

**Unhealthy?** **No on the raw flash path** — speeds improved and verify matched. Slow boot after a good verify is **not explained by write/readback media failure** on this pass (guess: boot-path software, USB host negotiation, or a different failure mode than sequential CreateFileW I/O). Keep investigating boot separately; do not treat this reflash log as proof the stick is worn.

Logs: `E:\stickllm-v0820-out\flash-lexar-v0821-reflash.out`, `flash-v0821-reflash-elev.log`; first-flash archive `firstflash-flash-lexar-v0821.out`.

### 2026-12-09 — post-reflash stick bugs (software; not flash media)

After healthy reflash verify (`804cfe71…1c3f`), Grok/Nink boot check on `10.0.0.165` found: A0 install smoke `exec /bin/sh: exec format error` (0-byte layers after mid-load power-cut), ~11 min `stickllm-agent-install`, white kiosk until F5, SSH password in loopback HTML inject, filebrowser-quantum CHDIR loop, Wi-Fi psk vault+NM only (OK). **Not** a flash/readback failure — fixes are source-only on PR #25 for **v0.8.22** bake (ISS-254–258). Do not reflash the same img expecting these to clear.

### 2026-12-09 — review of 7bafbb8 (source follow-up; still no bake/flash)

Grok review of PR tip `7bafbb8`: A0 marker cleared by wipe; smoke used `timeout docker_cli` (exit 127 on every good image); smoke timeout could wipe healthy graph; wipe renamed whole shared docker root; OSD put password in argv + not chmod 755 + dual launchers; unconditional F5; Quantum unit UTF-8 BOM; clipboard still copied SSH password. Follow-up commit on PR #25 addresses these (behavioural tests in `tests/test_v0821_review_behaviour.py`). New SSH access design deferred to SSH-ACCESS-PLAN v5.2 / separate prompt.

### 2026-12-09 — review of 51d6f65 (source follow-up; still no bake/flash)

Items 4–6 (Quantum BOM / smoke `docker_bin` / clipboard) already passed. Remaining: OSD still wrote `/run/stickllm/ssh-osd.msg` (hard rule: no credential in any file → stdin only); `cmd_start` wiped while install held the lock; smoke timeout left in-progress marker so next start wiped; A0 wipe did not remove poisoned layerdb/overlay2 and scrubbed flat repos keys (real shape is `{"Repositories":…}`); window title always `StickLLM` so blank pages never F5; `a0_wipe_graph` used `ensure_dockerd` in `||` (exits). Follow-up on PR #25: stdin OSD, smoke-pending, install-lock guard, real layer wipe + Repositories scrub, `/api/ui-boot` → `ui-boot.ready`, dockerd halt before offline wipe. **Stick proof for item 4 (before bake):** mid-`docker load`, `kill -9` dockerd; confirm 0-byte `/bin/sh` under overlay2; run wipe path; confirm poisoned cache-ids gone (or full graph wipe if A0-only); reload+smoke without ONLYOFFICE loss when shared.

### 2026-12-09 — v0.8.22 flash (Lexar `21c4:0cd1`, tip `79623f6`)

**Image:** `E:\stickllm-v0820-out\v0.8.22\StickLLM-v0.8.22.img`  
**Expected SHA-256:** `e907eb424add48a366574eaabeb3c948675371b75540b0893eb41c6003d2a353`  
**Target:** Disk 1 Lexar USB, `USB\VID_21C4&PID_0CD1\4832346722474718`, size `61865984000`  
**Flasher:** elevated `_run-flash-v0822.ps1` → `safe-flash-lexar-v0822.py` (CreateFileW + full readback)  
**Window (America/Toronto):** ~20:27–20:48  

Quoted verify:

```text
READBACK_SHA256_DISK=e907eb424add48a366574eaabeb3c948675371b75540b0893eb41c6003d2a353
READBACK_SHA256_IMG=e907eb424add48a366574eaabeb3c948675371b75540b0893eb41c6003d2a353
OK readback sha256 match
OK flash + full readback
FLASH_EXIT=0
```

Logs: `E:\stickllm-v0820-out\flash-lexar-v0822.out`, `flash-v0822-elev.log`. Prefer physical unplug after verify; no Explorer letter is normal.

---

## Standing rule (LAST)

**Whenever a bake or flash hits a problem, this runbook must be updated before the work is called done.**

Record in this file (and in [BUILD-RUNBOOK.md](BUILD-RUNBOOK.md) when the problem was on the bake path):

1. **Exact log lines** (quote the failing/warning text; do not paraphrase away the signal).  
2. **Root cause** (known vs guessed — mark guessed until proven).  
3. **Proven solution** (the fix that worked, with enough command/path detail to repeat).

Chat notes, Slack, or a one-off report alone do **not** satisfy this rule. Put the problem in the failure table / dead-ends list / Findings so the next flash starts from written knowledge. Same standing rule is the last rule in `docs/BUILD-RUNBOOK.md`.
