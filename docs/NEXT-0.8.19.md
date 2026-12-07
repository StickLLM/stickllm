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
| **UPB1** | OS update progress bar (ISS-239) | In tree → bake v0.8.19 | On `main` after #9; missing from shipped 0.8.18 image |
| **VS3** | Capacity-aware vault default (ISS-233) | In tree → bake v0.8.19 | On `main` after #9; missing from shipped 0.8.18 image |
| **ML1** | Exclude ngram/PLE from model picker + auto-restore (ISS-241) | In tree → bake v0.8.19 | Filename/`ngram/` path + metadata |
| **ML2** | `--ple` on all load stages; incomplete split OK with ngram (ISS-241) | In tree → bake v0.8.19 | Family-prefix match; Qwen4 IQ3_S recipe |
| **ML3** | Health/model.env + argv_preview show real `--model` path (ISS-241) | In tree → bake v0.8.19 | |
| **ML4** | Data location vs model sources + free-space warn (ISS-241) | In tree → bake v0.8.19 | Downloads never follow a USB model source |
| **ML5a** | Strata CUDA pack download + driver plain-words + boot rebuild (ISS-241) | In tree → bake v0.8.19 | `strata-q4-lite` + `strata-engine`; min 575.51 |
| **ML6** | Partial offload ladder plain words (ISS-241 / PO1) | In tree → bake v0.8.19 | fit → ctx → q8_0 → CPU; 3090 stays full when fit |
| **ML7** | Advanced override allowlist + reset + auto-drop (ISS-241) | In tree → bake v0.8.19 | |

## Decision needed (do not implement until Nink chooses)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **HC1** | Trial commit vs loaded model (ISS-240) | Open — awaiting Nink’s decision | Docs-only options on `main`; **not** a code change until he picks. Options: (1) leave as is, (2) OS/services health only, (3) keep model requirement but show it in the UI. |
| **ML5b** | Strata: ship alesha-pro/Strata vs keep Niko1221 + local GGUF/PLE (ISS-241) | Open — awaiting Nink’s decision | Eval only: [docs/STRATA-ALESHA-VS-NIKO.md](STRATA-ALESHA-VS-NIKO.md). Do **not** swap the pin without OK. |

## Rules

No R2 publish / git tag / ISO overwrite without Nink OK. Do not treat lab relabel tars as 0.8.19.
