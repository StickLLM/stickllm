# v0.8.19 — NEXT

Follows flashed lab **0.8.18** (Lexar). Do **not** bake/publish without Nink OK.

## Truth

| Where | Notes |
|-------|-------|
| **Prior** | v0.8.18 flash + lab update test (see ISS-229 ESP1 path). |
| **This file** | Post-0.8.18 agreed work only. |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **UPB1** | OS update progress bar (ISS-239) | In tree → bake | Smooth download to 100%; bar during install/write |
| **VS3** | Capacity-aware vault default (ISS-233) | In tree → bake | Landed on 0.8.18 branch; **not** in flashed 0.8.18 ISO |

## Decision needed (do not implement until Nink chooses)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **HC1** | Trial commit vs loaded model (ISS-240) | Open — awaiting Nink’s decision | Today: `os_commit` needs `/health` 200 (~8 min wait); gateway 503 without `llama_ok`; GRUB burns `tries_left` each trial boot → fallback to A when exhausted. Options: (1) leave as is, (2) OS/services health only, (3) keep model requirement but show it in the UI. |

## Rules

No R2 publish / git tag / ISO overwrite without Nink OK.
