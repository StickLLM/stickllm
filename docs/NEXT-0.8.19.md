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

## Decision needed (do not implement until Nink chooses)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **HC1** | Trial commit vs loaded model (ISS-240) | Open — awaiting Nink’s decision | Docs-only options on `main`; **not** a code change until he picks. Options: (1) leave as is, (2) OS/services health only, (3) keep model requirement but show it in the UI. |

## Rules

No R2 publish / git tag / ISO overwrite without Nink OK. Do not treat lab relabel tars as 0.8.19.
