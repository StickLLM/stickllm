# StickLLM v0.8.29 — release notes

Text for the GitHub Release and the website download blurb. Bake commit **`69495084`**. Consumer flash file is on R2 (not a GitHub asset).

## Download (flash)

| | |
|---|---|
| **File** | https://updates.stickllm.com/downloads/v0.8.29/StickLLM-v0.8.29.img.xz |
| **SHA256 (xz)** | `e820604162e64212251a9f850448a3da4ec781bc21e8a47275e9baac9292b543` |
| **Size** | 10,018,862,456 bytes (~9.33 GiB) |
| **SHA256SUMS** | https://updates.stickllm.com/downloads/v0.8.29/SHA256SUMS |
| **Listing** | https://updates.stickllm.com/downloads/latest.json |
| **Raw IMG** | `fc337f0bb9c4c58736fde4fbb8ab8f816fe78248fd76940005c551080abe4470` ([checksums/v0.8.29.sha256](../checksums/v0.8.29.sha256)) |
| **ISO** | `d468ebb7320d3397d42744d6e6206a5e72fad12c0d24ac9791520ae7ac3dc163` |

**USB: 64 GB or larger.** Rufus **DD Image** / balenaEtcher / `xzcat | dd` — open the `.xz` directly. See [FLASH.md](FLASH.md) · [UPGRADE.md](UPGRADE.md).

## Prefer: in-place update

A/B sticks on **v0.8.16+**: About → Updates on **stable** (min-from `0.8.16`). Keeps vault and StickLink.

## Highlights

- **Pre-expanded Agent Zero on Data (A0PRE1 / ISS-330).** Skips long first-boot `docker load`; ~26.75 GiB raw A/B image.
- **Consumer download `.img.xz` (UPLOADZ1).** Dual digests in `SHA256SUMS` / `latest.json` `flash_digests`; raw `.img` not published.
- **qwengine + A0 wire fixes** (Models dest, Load/Reload, Config/Monitor, `top_k` clamp, A0 relay sanitize — lab-confirmed).
- **NVIDIA select / boot splash** cleanup; dual **620 + legacy 580** from the 0.8.28 line.
- **Break-glass** lab maintenance path (Update Admin + stick redeem).

## Validation (2026-12-14 America/Toronto)

| Test | Result |
|------|--------|
| Lab OTA 0.8.24 → 0.8.29 (`10.0.0.165`, vault kept) | PASS |
| Prod OTA 0.8.25 → 0.8.29 (stable) | PASS |
| New stick: Rufus `.img.xz` → Lexar 64 GB → A0 → StickLink transfer | PASS |

## Known limits

| Limit | Tracking |
|-------|----------|
| After OTA install, UI may still show old version + Install until reboot | ISS-355 / UPREB1 |
| ~1 min A0 “step 6” after first post-OTA boot (wait for `:5099`) | ISS-356 / A0OTA6 |
| Maxwell / Pascal / Volta NVIDIA autoselect unproven on lab hardware | ISS-316 |
| Some post-bake lab hotfixes still “bake next” | [NEXT-0.8.29.md](NEXT-0.8.29.md) |

## Meta

- Update key: `prod-2026-12`
- Rolling window: **N** = v0.8.29 · **N-1** = v0.8.18
- Tag GO-3: annotated `v0.8.29` on `69495084` (pushed 2026-12-14 America/Toronto so it appears in GitHub New release → Choose a tag). Never move a pushed tag. GitHub Release: paste this file; link R2; no binary attachments.
