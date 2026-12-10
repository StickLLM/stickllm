# Next-bake fix list (from stick / lab testing)

Running list of issues found while testing the current flashed image (or bake tooling).  
**Do not** ship mid-list hotfixes into an old version name. Land them on `main`, then cut the **next** version bake.

Owner: whoever finds it adds a row. Clear the row when it is on `main` and noted in the bake changelog.

| ID | Found | Symptom | Suspected / known cause | Status |
|----|-------|---------|-------------------------|--------|
| CRED1-MSYS | 2026-12-08 | CRED1 refuse squash extract after good ISO/img | MSYS `/e` path + `MSYS_NO_PATHCONV=1` | **Closed on main** (merge `7a709fb` / tip includes #20) |
| MAN1/AUD1 | 2026-12-08 | Fresh flash missing manuals, PipeWire, Kokoro, Whisper base.en | Live-only stick changes | **In tree → v0.8.20 bake** |
| KOK1/TALK1/AUD2 | 2026-12-08 | StickLLM Kokoro + conversation + speaker tray + Quantum follow + A–G + pause-cancel + Documents + OO poll | Remaining CHANGES after aborted bake-1 | **In tree → single v0.8.20 bake** (aborted bake-1 does not count) |
| A0L1 | 2026-12-09 | A0 `exec /bin/sh: exec format error` + ~11 min install after power-cut mid-load | 0-byte overlay layers reused; `timeout docker_cli` 127; shared-root wipe; smoke-pending missing; repos scrub wrong shape; bad/empty repos wiped foreign layers | **In tree → bake v0.8.22** (ISS-254; 2bf77b9: wipe fail-safe L1–L5 + write-status reflash) |
| KIOSK1 | 2026-12-09 | First boot white kiosk until F5 | Title always StickLLM; need ui-boot.ready | **In tree → bake v0.8.22** (ISS-255; `/api/ui-boot` readiness) |
| SSHPW1 | 2026-12-09 | SSH password in loopback HTML / argv / clipboard | Inject + OSD argv + clipboard bridge | **In tree → bake v0.8.22** (ISS-256; OSD filename + screen only; new SSH design deferred) |
| FBCH1 | 2026-12-09 | filebrowser-quantum CHDIR loop at boot | `WorkingDirectory` + UTF-8 BOM | **In tree → bake v0.8.22** (ISS-257; BOM stripped) |
| WIFI1 | 2026-12-09 | Wi-Fi psk plaintext concern | Live NM + LUKS vault only (by design) | **Closed — confirmed** (ISS-258); no code change |
| *(Nink stick test)* | | | | *add rows below as testing proceeds* |

## How to add a row

1. Short ID (e.g. `KIOSK-…`, `FILES-…`).  
2. Date (America/Toronto).  
3. What you saw (no passwords).  
4. Known vs guessed.  
5. Leave Status as `open` until fixed on `main`.

See also [BUILD-RUNBOOK.md](BUILD-RUNBOOK.md) failure→fix table for bake-time RCAs already closed.
