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
| **PO1** | Partial GPU offload + load retry ladder + mode in status (ISS-234) | In tree → bake | Probe ``-h`` for ``--fit``: yes → ``--fit on``; no → planner ``-ngl``. Retry ladder + status modes. Auto ``--ple`` + draft-MTP when ``ngram/*.gguf`` sits beside the model (Spark unchanged). Lab RX 570 Vulkan **b13026 hotfix**: Qwen4 IQ3_S **partial GPU ~11.05 tok/s**; Spark **full GPU ~33.3 tok/s** (no regression). USB single ``…-00001-of-00002.gguf`` is valid with ``--ple`` on b13026+ (not a missing part2). |
| **LLAMA1** | Bump **baked** ISO llama.cpp to **b13026+** (Vulkan+CUDA+CPU) | Agreed → needs Nink bake approval | Do **not** bake yet. Lab stick only: experimental `llama-engine.env` → b13026 Ubuntu Vulkan+CPU (PC-downloaded). Revert: delete `llama-engine.env` + `llama-cpp-version.json`. Bake must ship b13026+ under `/opt/stickllm` so Qwen4/PLE works without Experimental Update. |
| **LC2** | Experimental llama.cpp **Update** button did not update (ISS-235) | Agreed → diagnose + fix | Nink pressed Update; no newer build landed on baked b12617. **Lab finding:** Update path *can* install (manual PC download of `llama-b13026-bin-ubuntu-vulkan-x64.tar.gz` + CPU into `engines/llama.cpp/b13026` + `write_llama_engine_env` works). So LC2 is likely GitHub check / false `up_to_date` / UI toast — not “Vulkan assets missing”. Fix must not silently no-op. |

## Rules

Record newly agreed fixes here, in ISSUES.md, and in CHANGELOG Unreleased in the same turn. Do not overwrite shipping tags or published 0.8.17 artefacts. **No bake / ISO / R2 publish until Nink reviews this list.**
