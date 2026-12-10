# Next-bake fix list (from stick / lab testing)

Running list of issues found while testing the current flashed image (or bake tooling).  
**Do not** ship mid-list hotfixes into an old version name. Land them on `main`, then cut the **next** version bake.

Owner: whoever finds it adds a row. Clear the row when it is on `main` and noted in the bake changelog.

| ID | Found | Symptom | Suspected / known cause | Status |
|----|-------|---------|-------------------------|--------|
| CRED1-MSYS | 2026-12-08 | CRED1 refuse squash extract after good ISO/img | MSYS `/e` path + `MSYS_NO_PATHCONV=1` | **Closed on main** (merge `7a709fb` / tip includes #20) |
| MAN1/AUD1 | 2026-12-08 | Fresh flash missing manuals, PipeWire, Kokoro, Whisper base.en | Live-only stick changes | **In tree → v0.8.20 bake** |
| KOK1/TALK1/AUD2 | 2026-12-08 | StickLLM Kokoro + conversation + speaker tray + Quantum follow + A–G + pause-cancel + Documents + OO poll | Remaining CHANGES after aborted bake-1 | **In tree → single v0.8.20 bake** (aborted bake-1 does not count) |
| A0L1 | 2026-12-09 | A0 `exec /bin/sh: exec format error` + ~11 min install after power-cut mid-load | 0-byte overlay layers reused; `timeout docker_cli` 127; shared-root wipe; smoke-pending missing; repos scrub wrong shape; bad/empty repos wiped foreign layers | **In v0.8.22 ISO/img** (tip `79623f6`; Lexar flashed+readback 2026-12-09) — stick proof still pending |
| KIOSK1 | 2026-12-09 | First boot white kiosk until F5 | Title always StickLLM; need ui-boot.ready | **In v0.8.22 ISO/img** (ISS-255) — stick proof pending |
| SSHPW1 | 2026-12-09 | SSH password in loopback HTML / argv / clipboard | Inject + OSD argv + clipboard bridge | **In v0.8.22 ISO/img** (ISS-256; stdin OSD; new SSH design deferred) — stick proof pending |
| FBCH1 | 2026-12-09 | filebrowser-quantum CHDIR loop at boot | `WorkingDirectory` + UTF-8 BOM | **In v0.8.22 ISO/img** (ISS-257) — stick proof pending |
| ABMIRROR1 | 2026-12-09 | A/B assemble apt `bookworm-updates` fetch fail after green ISO | Transient deb.debian.org connectex | **Proven:** preflight apt + retry A/B only (`finish-ab-v0822`) — recorded in BUILD-RUNBOOK |
| WIFI1 | 2026-12-09 | Wi-Fi psk plaintext concern | Live NM + LUKS vault only (by design) | **Closed — confirmed** (ISS-258); no code change |
| SSHv52 | 2026-12-09 | Maintenance SSH redesign | SSH-ACCESS-PLAN v5.2 + follow-up (`stickllm-test`, KEX from `-Q kex`, PerSource*) | **In tree → bake** (ISS-260); stick tests pending |
| A0P1 | 2026-12-09 | A0 wipe deleted despite missing/blank layerdb parent with readable repos | Parent check only under fail_safe; early full wipe skipped gate | **In tree → bake** (ISS-259) |
| A0POL1 | 2026-12-09 | A0 status stuck step 6 while /api/health 200 | bash errexit + empty a0-init.log killed poller (ISS-199) | **In tree → bake** (ISS-261) |
| A0WD1 | 2026-12-09 | A0 can hang in init_a0 forever | No watchdog / restart | **In tree → bake** (ISS-262/263) |
| A0OFF1 | 2026-12-09 | Offline / watch-tree risks on A0 init | HF online + caches under /a0/usr | **In tree → bake** (ISS-264) |
| F10J1 | 2026-12-09 | F10 Failed to fetch; journal-previous 0 bytes | Toast + rotation order | **In tree → bake** (ISS-265) |
| A0S5 | 2026-12-09 | Second A0 start after dockerd restart (H3) | Leftover container / unclean halt | **In tree → bake** (ISS-266) |
| SSOSD1 | 2026-12-09 | F10 OSD not shown / not triggered | No control action; OSD behind kiosk | **In tree → bake** (ISS-267) |
| SM1 | 2026-12-10 | Last model never auto-loads | restore_last_model never called | **In tree → bake** (ISS-268) |
| MC1 | 2026-12-10 | Qwen3.5-9B+mmproj forced to 32K | Hybrid KV overestimate + flat buffer + mmproj always charged; no per-model card / `--no-mmproj-offload` | **In tree → bake** (ISS-269) |
| APPATCH1 | 2026-12-10 | Dec 8→v0.8.22 Files/Notepad/Solitaire gaps; no manual↔adapter CI; no livepatch sudo; F10 password OSD | Python/manuals lagged JS; files-legacy confirm; test-mode no narrow sudo; F10 toast-only / hotkey always grant | **In tree → bake v0.8.23** (ISS-270); Nink security sign-off 2026-12-10; acceptance G+H in docs/APP-PATCH-ACCEPTANCE.md |
| A0GATE1 | 2026-12-10 | Bake-1 overlay gate: forbidden `local` in health subshell (false positive) | ISS-261 removed `) 9>&- &` health subshell; ISS-099 gate scanned to EOF | **In tree → bake v0.8.23** (ISS-271); proven pytest+isolated gate this run |
| SUDO9 | 2026-12-10 | v0.8.23: `sudo -n` asks `stickllm-test` for a password; livepatch dir not writable | FIX 7 granted kiosk `stickllm`; `90-` file sorts before `stickllm-ssh` | **In tree → bake v0.8.24** (ISS-272, FIX 9); security review |
| F10LOCK | 2026-12-10 | v0.8.23: each F10 opens another dialog; zenity left open after timeout | No lock; timeout killed `runuser` not its zenity child | **In tree → bake v0.8.24** (ISS-273, FIX 10); security review |
| F10TXT | 2026-12-10 | v0.8.23: F10 prompt says "Vault passcode…"; result screen busy | UI wording | **In tree → bake v0.8.24** (ISS-274, FIX 11) |
| A0PROG1 | 2026-12-10 | v0.8.23: kiosk "Agent Zero status monitor stopped" while A0 installs/starts | Stale-poller check ran on steps 1–5 (no poller yet) | **In tree → bake v0.8.24** (ISS-275, FIX 12) |
| AAGENT1 | 2026-12-10 | v0.8.23: `stickllm-appagent` disabled, nothing on 8795 | On demand by design (chat toggle); selftest expected it at boot | **In tree → bake v0.8.24** (ISS-276, FIX 13: keep on demand; acceptance starts it) |
| TOKS1 | 2026-12-10 | v0.8.23: health caption "about 128 tok/s", measured ~33 | Caption is the planner estimate | **In tree → bake v0.8.24** (ISS-277, FIX 14) |
| MDEF1 | 2026-12-10 | Nit: "Qwen3.5 defaults" button on every model | Hard-coded Qwen numbers | **In tree → bake v0.8.24** (ISS-278): "Model defaults" from GGUF `general.sampling.*`, Qwen3.5 fallback, else nothing |
| CTXSHOW1 | 2026-12-10 | Nit: Config card hides actual loaded ctx; profile 32768 vs UI 65536; `--fit` drop to 8192 silent | No `n_ctx` readback on the card; two defaults | **Agreed → implement** (ISS-279) — recorded only; touches control + profile + launch |
| ADVMERGE1 | 2026-12-10 | Nit: Advanced panel duplicates Model card | Two places for per-model load settings | **Agreed → implement** (ISS-280) — recorded only; large UI merge; setting list in ISS-280 |
| *(Nink stick test)* | | | | *add rows below as testing proceeds* |

## How to add a row

1. Short ID (e.g. `KIOSK-…`, `FILES-…`).  
2. Date (America/Toronto).  
3. What you saw (no passwords).  
4. Known vs guessed.  
5. Leave Status as `open` until fixed on `main`.

See also [BUILD-RUNBOOK.md](BUILD-RUNBOOK.md) failure→fix table for bake-time RCAs already closed.
