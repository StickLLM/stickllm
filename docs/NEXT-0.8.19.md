# v0.8.19 — NEXT

Follows **shipped** public **v0.8.18** (tag on `71d8480`; R2 `downloads/v0.8.18/`).  
Source for VS3/UPB1 is already on **`main`** (merged with PR #9 tip). Do **not** bake/publish without Nink OK.

## Truth

| Where | Notes |
|-------|-------|
| **Prior ship** | v0.8.18 ISO/img on R2; **does not** include VS3/UPB1. |
| **Lab “0.8.19” relabel** | Test only (allow-relabel of 0.8.18 bits) — **not** a product version. |
| **This file** | Next bake list only. |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **FB1** | Sticky firstboot fail lies on About (ISS-244 / FB1) | Agreed → implement → bake v0.8.19 | 128 GB stick: DATA already full + A0 running, but `grow.json` `failed`/retries=3 republishes “Storage could not be expanded; Agent Zero not installed.” Clear/re-verify when already full; harden last-partition check. |
| **ULOC1** | Single Check-for-updates location (ISS-242) | Agreed → implement → bake v0.8.19 | Recommend **About → Updates** as the only Check/Install/progress home; Settings → System becomes a link to About. Both `#checkUpd` / `#updCheck` share `updStart` today. |
| **USTAT1** | Check result shows `vX.Y.Z, up to date` (ISS-243) | Agreed → implement → bake v0.8.19 | Replace bare “Current Version” placeholder in `updPaint` with running version + up to date. |
| **UPB1** | OS update progress bar (ISS-239) | In tree → bake v0.8.19 | On `main` after #9; missing from shipped 0.8.18 image |
| **VS3** | Capacity-aware vault default (ISS-233) | In tree → bake v0.8.19 | On `main` after #9; missing from shipped 0.8.18 image |
| **ML1** | Exclude ngram/PLE from model picker + auto-restore (ISS-241) | In tree → bake v0.8.19 | Filename/`ngram/` path + metadata |
| **ML2** | `--ple` on all load stages; incomplete split OK with ngram (ISS-241) | In tree → bake v0.8.19 | Family-prefix match; Qwen4 IQ3_S recipe |
| **ML3** | Health/model.env + argv_preview show real `--model` path (ISS-241) | In tree → bake v0.8.19 | |
| **ML4** | Data location vs model sources + free-space warn (ISS-241) | In tree → bake v0.8.19 | Downloads never follow a USB model source |
| **ML5a** | Strata CUDA pack download + driver plain-words + boot rebuild (ISS-241) | In tree → bake v0.8.19 | `strata-q4-lite` + `strata-engine`; min 575.51; boot writes `/run/stickllm/strata-driver-check.json`; model download + `Strata-data` scratch follow ML4 data location (~22 GB free check) |
| **ML5c** | NVIDIA driver pin ≥575.51 for Strata cuda12 (ISS-241) | In tree → bake v0.8.19 | `live-build/nvidia-driver.pin` → **575.57.08** proprietary `.run` via hook `0120-nvidia-run-pin` (not committed as a blob). Lab hot-upgrade verified on 3090. |
| **ML6** | Partial offload ladder plain words (ISS-241 / PO1) | In tree → bake v0.8.19 | fit → ctx → q8_0 → CPU; 3090 stays full when fit |
| **ML7** | Advanced override allowlist + reset + auto-drop (ISS-241) | In tree → bake v0.8.19 | |
| **ML8** | PLE badge + click-to-download (no silent auto) | In tree on PR #14 → bake v0.8.19 | Catalog `[[ple]]`; vision-style UI; load gate when flagged+missing |
| **ML8b** | PLE click also downloads MTP draft layer | In tree on PR #14 → bake v0.8.19 | Strata Compact: PLE + `MTP.strata` (~0.4 GB) same ML4 dest, Drafting→MTP; llama.cpp GSQ unchanged |
| **FBQ1** | FileBrowser Quantum at `/apps/files` | In tree on PR #14 → bake v0.8.19 | Pair-auth + ML4 sources; **Quantum binary still lab-hot on DATA** (not in ISO yet — decide bake path) |
| **STOR1** | Data location inventory + Files delete Yes/No | In tree on PR #14 → bake v0.8.19 | |

## Decision needed (do not implement until Nink chooses)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **HC1** | Trial commit vs loaded model (ISS-240) | **Decided for v0.8.19: (1) leave as is** | Model still required for `/health` 200; TRIAL1 Spark kick stays. Options (2)/(3) deferred. |
| **FBQ-pin** | FileBrowser Quantum binary in squash | In tree → bake v0.8.19 | `live-build/filebrowser-quantum.pin` + hook `0130`; sha256 `d63373fd…`; seed to DATA |

## Declined

| # | Item | Notes |
|---|------|-------|
| **ML5b** | alesha-pro/Strata fork swap | **DECLINED** (Nink 2026-12-07). Stay on **Niko1221/Strata** official packs. See [STRATA-ALESHA-VS-NIKO.md](STRATA-ALESHA-VS-NIKO.md). |

## Rules

No R2 publish / git tag / ISO overwrite without Nink OK. Do not treat lab relabel tars as 0.8.19.
