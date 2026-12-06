# v0.8.18 — NEXT (Nink review before any bake)

Follows published stable **0.8.17** (sha `932f541e…`). Stock 0.8.17 cannot self-update without ESP1 (Errno 30).

**Gate:** Nink reviews **all** items below before any build / ISO / publish. No bake until he says go.

## Truth

| Where | Notes |
|-------|-------|
| **Stable 0.8.17** | Published update; stick `10.0.0.165` committed slot A. Clean Install → Errno 30 without remount. |
| **Branch** | `cursor/r2-multipart-retry-310e` |
| **Layout** | Next **flash** image: **6 GiB** OSA/OSB. Existing 10 GiB sticks stay until reflash (OTA cannot repartition). |
| **Review PDF** | [StickLLM-USB-Upgrade-Review-v3.pdf](StickLLM-USB-Upgrade-Review-v3.pdf) (vault wording; 6 GiB slots). |

## Must bake / ship with 0.8.18 (consolidated review list)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **ESP1** | Install remounts ESP `rw` when already mounted RO (ISS-229) | In tree → bake | Not in published 0.8.17 tar. Handoff: [ESP1-HOTFIX-0.8.17.md](ESP1-HOTFIX-0.8.17.md). 0.8.17→0.8.18 still needs one-time remount on the **running** stick before Install. |
| **SLOT1** | OS slots 6 GiB each (was 10 GiB) (ISS-232) | In tree → bake | `OS_MIB = 6 * 1024`; flash img ~24.75 GiB. Mixed fleet: old 10 GiB sticks unchanged by OTA. |
| **VER2** | Update Admin / ship-update refuse label≠squash OS version (ISS-231) | Agreed → implement | Compare squash `stickllm.json` to signed version; lab `--allow-relabel` only. |
| **STG1** | Staging cleanup after successful Install | Agreed → implement | Remove / prune `updates/staging/` OS tars after install succeeds so DATA is not left holding multiple ~2.2 GiB payloads (seen: `os-0.8.17.tar` + `os-0.8.19.tar`). |
| **SU2** | Settings Check vs About Install clarity (ISS-230) | Agreed → implement | One obvious Install where Check is / clear labels so Settings and About do not diverge. |
| **VS3** | Vault recommend wording + **capacity-aware default** (ISS-233) | Wording **in tree**; default size **Agreed → implement** | Copy: “Recommended Vault size to leave space for Models and Data” (PDF v3 + wizard). **Nink 2026-12-06:** default must **scale with USB capacity** (not fixed `VAULT_STICK_DEFAULT_GIB=8`). Source change **deferred** (picker is only 8/16/32 today; larger sticks need a defined scale + tests — not a one-line flip). |
| **DL1r** | 0.8.16 ISO / large `.img` upload resume on R2 downloads | Partial in tree → finish | `r2_s3.py` has per-part retries (ConnectionReset/timeouts). Failed ~35 GiB `publish-downloads` upload left `downloads/` empty. Need reliable **resume** (or smaller SLOT1 img + finish publish) for large artefacts; do not publish until Nink OK. |
| **DP1** | Devices & Pairing cleanup (ISS-234) | In tree → bake; lab-hotfixed | StickLink QR card first; LAN/Wi‑Fi pair card last. SSH password hidden until **View** (toggle Hide); Settings font back to normal **13px** (undo PW1 22px enlarge). Kiosk UI only. |

## Rules

Record newly agreed fixes here, in ISSUES.md, and in CHANGELOG Unreleased in the same turn. Do not overwrite shipping tags or published 0.8.17 artefacts. **No bake / ISO / R2 publish until Nink reviews this list.**
