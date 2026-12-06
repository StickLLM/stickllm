# v0.8.18 — NEXT (Nink approved bake 2026-12-06)

Follows published stable **0.8.17** (sha `932f541e…`). Stock 0.8.17 cannot self-update without ESP1 (Errno 30).

**Gate:** Nink **explicitly approved** building and flashing **0.8.18** (this bake only). Do **not** publish to R2 or tag without a further OK. StickApp remains read-only.

## Truth

| Where | Notes |
|-------|-------|
| **Stable 0.8.17** | Published update; stick `10.0.0.165` committed slot A. Clean Install → Errno 30 without remount. |
| **Release branch** | `cursor/v0.8.18-release-310e` (consolidation of r2-multipart + DP1 + PO1/PLE1; other open PR tips already ancestors of r2). |
| **Layout** | Flash image: **6 GiB** OSA/OSB. Existing 10 GiB sticks stay until reflash. |
| **Flash target** | PC Lexar USB Disk 1 (~116 GB, UniqueId …4926) — reserved large-USB test stick. Lab stick `10.0.0.165` is separate. |

## Must bake / ship with 0.8.18 (consolidated)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **ESP1** | Install remounts ESP `rw` when already mounted RO (ISS-229) | In tree → bake | Not in published 0.8.17. |
| **SLOT1** | OS slots 6 GiB each (ISS-232) | In tree → bake | `OS_MIB = 6 * 1024`; img ~24.75 GiB. |
| **VER2** | Refuse label≠squash OS version at sign (ISS-231) | Agreed → implement | Lab `--allow-relabel` only. |
| **STG1** | Staging cleanup after successful Install | Agreed → implement | Prune `updates/staging/` OS tars after install. |
| **SU2** | Settings Check vs About Install clarity (ISS-230) | Agreed → implement | One obvious Install where Check is. |
| **VS3** | Vault recommend wording + capacity-aware default (ISS-233) | Wording in tree; capacity default **deferred** | Scale-with-capacity not in this bake (picker 8/16/32). |
| **DL1r** | Large `.img` upload resume on R2 downloads | Partial; SLOT1 shrink helps | Per-part retries in tree. No R2 publish this bake. |
| **DP1** | Devices & Pairing cleanup (ISS-234) | In tree → bake | QR first; SSH View/Hide; 13px font. |
| **LC2** | Experimental llama Update no-op (ISS-235) | Open (non-blocking) | Install path proven; Update UI still buggy. |
| **PO1** / **PLE1** | Partial GPU offload + auto `--ple`/draft-MTP (ISS-236) | In tree → bake | Lab-tested on RX 570 + b13026 hotfix. |
| **LLAMA1** | Bake llama.cpp **b13026+** Vulkan+CPU (+CUDA) (ISS-237) | Agreed → bake | So `--fit on` / `--ple` work without Experimental hotfix. |

## Lab results (reference)

| Model | Mode | Tokens/sec |
|-------|------|-----------|
| Qwen4-35B-A3B IQ3_S (`--ple`) | Partial GPU | 11.05 |
| Spark | Full GPU | 33.32 |

## Rules

Record newly agreed fixes here, in ISSUES.md, and in CHANGELOG Unreleased in the same turn. Do not overwrite shipping tags or published 0.8.17 artefacts. No R2 publish / git tag without Nink OK.
