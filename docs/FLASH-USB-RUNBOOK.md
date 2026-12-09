# Lab flash runbook (Windows Lexar test USB)

**Use this path only.** Do not invent alternate flashers. Consumer docs stay in [FLASH.md](FLASH.md) (Rufus DD). This note is the maintainer lab method that worked for **v0.8.21 → Lexar Disk 1** on 2026-12-09 (America/Toronto); same pattern as v0.8.20 on 2026-12-08.

Do **not** print or store stick SSH passwords here.

## What worked (exact tools)

| Piece | Path / command |
|---|---|
| Image | `E:\stickllm-v0820-out\v0.8.21\StickLLM-v0.8.21.img` |
| Expected SHA-256 | `804cfe711f7376c6d2717e40e12bd2aea56d112f9040ac99da151a6f1fba1c3f` |
| Python | `C:\Python314\python.exe` |
| Flasher | `E:\stickllm-v0820-out\safe-flash-lexar-v0821.py` (Clear-Disk + `CreateFileW` exclusive + `WriteFile` + full readback; copy of the Lexar-auth v0820 flasher with log paths retargeted) |
| Elevation wrapper | `E:\stickllm-v0820-out\_flash-v0821-elev.ps1` launched via `Start-Process … -Verb RunAs` from `_run-flash-v0821.ps1` |
| Logs | `flash-v0821-elev.log`, `flash-lexar-v0821.out`, `flash-lexar-v0821.err`, exit files next to the flasher |

Prior ship (same Lexar Disk 1): v0.8.20 img `99946c52…5c4d` via `safe-flash-lexar-v0820.py` / `_run-flash-v0820.ps1`.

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

- Disk **number** = `1`
- FriendlyName contains **Lexar**, BusType = **USB**
- Size ≈ **61.9 GB** (`61865984000` bytes; band ~50–70 GB)
- Path / UniqueId contains serial suffix **`4718`** (full id ends `…22474718`)
- USB hardware id **`21c4:0cd1`** (VID_21C4&PID_0CD1) when enumerated via PnP
- No *other* disk is Lexar or contains `4718`

**Refuse** if Disk 0 (NVMe), Seagate hub, Samsung, wrong serial, wrong size, or ambiguity. No letter in Explorer does **not** mean the stick is missing.

## 3. Elevate and flash

Must be elevated. On this lab PC, `ConsentPromptBehaviorAdmin=0` so `-Verb RunAs` elevates without a prompt when launched from an interactive session.

```powershell
# From a normal PowerShell (not already admin):
powershell -NoProfile -ExecutionPolicy Bypass -File E:\stickllm-v0820-out\_run-flash-v0821.ps1
```

That RunAs wrapper re-checks hash + Disk 1 Lexar/`4718`/size, then runs:

```powershell
& C:\Python314\python.exe E:\stickllm-v0820-out\safe-flash-lexar-v0821.py `
  E:\stickllm-v0820-out\v0.8.21\StickLLM-v0.8.21.img 1
```

Watch `E:\stickllm-v0820-out\flash-lexar-v0821.out` for write progress (~25–27 MB/s write; ~120 MB/s readback on this Lexar).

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
| Target refuse (serial/size/name) | Stop. Re-enumerate `Get-Disk`; do not guess another disk number. |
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

## Standing rule (LAST)

**Whenever a bake or flash hits a problem, this runbook must be updated before the work is called done.**

Record in this file (and in [BUILD-RUNBOOK.md](BUILD-RUNBOOK.md) when the problem was on the bake path):

1. **Exact log lines** (quote the failing/warning text; do not paraphrase away the signal).  
2. **Root cause** (known vs guessed — mark guessed until proven).  
3. **Proven solution** (the fix that worked, with enough command/path detail to repeat).

Chat notes, Slack, or a one-off report alone do **not** satisfy this rule. Put the problem in the failure table / dead-ends list so the next flash starts from written knowledge. Same standing rule is the last rule in `docs/BUILD-RUNBOOK.md`.
