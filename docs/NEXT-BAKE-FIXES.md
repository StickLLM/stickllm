# Next-bake fix list (from stick / lab testing)

Running list of issues found while testing the current flashed image (or bake tooling).  
**Do not** ship mid-list hotfixes into an old version name. Land them on `main`, then cut the **next** version bake.

Owner: whoever finds it adds a row. Clear the row when it is on `main` and noted in the bake changelog.

| ID | Found | Symptom | Suspected / known cause | Status |
|----|-------|---------|-------------------------|--------|
| CRED1-MSYS | 2026-12-08 | CRED1 refuse squash extract after good ISO/img | MSYS `/e` path + `MSYS_NO_PATHCONV=1` | **Closed on main** (merge `7a709fb` / tip includes #20) |
| MAN1/AUD1 | 2026-12-08 | Fresh flash missing manuals, PipeWire, Kokoro, Whisper base.en | Live-only stick changes | **In tree → v0.8.20 bake** |
| KOK1/TALK1/AUD2 | 2026-12-08 | StickLLM Kokoro + conversation + speaker tray + Quantum follow + A–G + pause-cancel + Documents + OO poll | Remaining CHANGES after aborted bake-1 | **In tree → single v0.8.20 bake** (aborted bake-1 does not count) |
| *(Nink stick test)* | | | | *add rows below as testing proceeds* |

## How to add a row

1. Short ID (e.g. `KIOSK-…`, `FILES-…`).  
2. Date (America/Toronto).  
3. What you saw (no passwords).  
4. Known vs guessed.  
5. Leave Status as `open` until fixed on `main`.

See also [BUILD-RUNBOOK.md](BUILD-RUNBOOK.md) failure→fix table for bake-time RCAs already closed.
