# v0.8.18 — NEXT (Nink approved bake 2026-12-06)

Follows published stable **0.8.17** (sha `932f541e…`).

**Gate:** Nink **explicitly approved** building and flashing **0.8.18**. Do **not** publish to R2 or tag without a further OK. StickApp remains read-only.

## Truth

| Where | Notes |
|-------|-------|
| **Release branch** | `cursor/v0.8.18-release-310e` (r2-multipart + DP1 + PO1/PLE1; other open PR tips already ancestors of r2). GitHub PR merge unavailable (no `gh` auth) — consolidated locally. |
| **Layout** | Flash image: **6 GiB** OSA/OSB (~24.75 GiB img). |
| **Flash target** | Lexar USB Disk 1 (~116 GB, UniqueId …4926). Lab stick `10.0.0.165` separate. |

## Must bake (consolidated)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **ESP1** | ESP remount rw (ISS-229) | In tree → bake | |
| **SLOT1** | 6 GiB OS slots (ISS-232) | In tree → bake | |
| **VER2** | Refuse label≠squash (ISS-231) | In tree → bake | `--allow-relabel` lab only |
| **STG1** | Staging cleanup (ISS-238) | In tree → bake | |
| **SU2** | Settings Install beside Check (ISS-230) | In tree → bake | |
| **VS3** | Vault wording + capacity default (ISS-233) | In tree → bake **v0.8.19** (not in flashed 0.8.18) | Scale 8/16/32 by USB ≤32/≤64/>64; see [NEXT-0.8.19.md](NEXT-0.8.19.md) |
| **UPB1** | OS update progress bar (ISS-239) | Tracked on **v0.8.19** | Reported on Lexar Install; fix in tree for next bake — [NEXT-0.8.19.md](NEXT-0.8.19.md) |
| **DL1r** | Large img upload resume | Partial; no publish this bake | SLOT1 shrink helps |
| **DP1** | Devices pairing cleanup (ISS-234) | In tree → bake | |
| **LC2** | Experimental Update no-op (ISS-235) | Open (non-blocking) | |
| **PO1** / **PLE1** | Partial offload + `--ple` (ISS-236) | In tree → bake | |
| **LLAMA1** | Bake llama.cpp **b13026** (ISS-237) | Overlay baked → ISO bake | CUDA+Vulkan+CPU binaries in overlay; SONAME NTFS fix |

## Rules

No R2 publish / git tag without Nink OK. Do not overwrite shipping artefacts.
