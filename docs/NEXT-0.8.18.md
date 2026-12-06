# v0.8.18 — NEXT (not shipped)

Follows published stable **0.8.17** update (sha `932f541e…`). Stock 0.8.17 cannot self-update without ESP1 (Errno 30). No bake/publish until Nink says go.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **Stable 0.8.17** | Published update; stick `10.0.0.165` committed slot A. Install without ESP remount → Errno 30. |
| **Layout** | Next flash image uses **6 GiB** OSA/OSB (`OS_MIB`); prior images were 10 GiB. OTA cannot repartition existing sticks. |
| **Branch** | `cursor/r2-multipart-retry-310e` (layout change in tree). |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **SLOT1** | OS slots 6 GiB each (was 10 GiB) (ISS-232) | In tree → bake v0.8.18 | `stickllm_layout.OS_MIB = 6 * 1024`; img ~24.75 GiB. Mixed fleet: old 10 GiB sticks stay until reflash. |
| **VS3** | Drop hard 8 GiB / Suggested Vault recommend wording (ISS-233) | In tree → bake v0.8.18 | Wizard + Review PDF v3. Behavior: stick DATA still defaults to **8 GiB** regardless of USB capacity (128 GB key → 8 selected); follow-up if Nink wants capacity-aware default. |
| **ESP1** | Install remounts ESP rw when already mounted RO (ISS-229) | In tree → bake v0.8.18 | Not in published 0.8.17 tar. See [ESP1-HOTFIX-0.8.17.md](ESP1-HOTFIX-0.8.17.md). |
| **SU2** | Settings Check vs About Install clarity (ISS-230) | Agreed → implement | One obvious Install where Check is / clear labels. |
| **VER2** | Refuse label≠squash OS version at sign (ISS-231) | Agreed → implement (tooling) | Lab `--allow-relabel` only. |

## Rules

Record every newly agreed fix here, in ISSUES.md and in CHANGELOG Unreleased in the same turn. Do not overwrite shipping tags or published 0.8.17 artefacts.
