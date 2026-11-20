# StickLLM v0.7.5 — StickLink rate-limit + Method C bake

**Current StickLink ship.** New name only — does not overwrite `v0.7.0`–`v0.7.4`, `v0.4.2`, or earlier checksums/ISOs.

## In this image

- Cloudflare Worker `PAIR_LOCK_MS` = **10 minutes** (commit in-repo; already deployed to CF).
- Kiosk / Devices QR: **Too many new codes** / **Try again in** / human **N Minutes N seconds** countdown.
- Method C peer remint / keepalive / QR state machine + lab grant helper in overlay.
- NVIDIA KMS kiosk retry for 3090 HDMI.
- About / `stickllm.json` → **0.7.5**.

## Artifacts

| | |
|---|---|
| ISO | `out/v0.7.5/StickLLM-v0.7.5.iso` |
| SHA-256 | `f166caa465b708c9d681a52bec99cd318248db390d532cdf9ad08ff79b96848e` |
| Checksum | `checksums/v0.7.5.sha256` |
| Drive upload | same Google Drive StickLLM-releases folder; **new filename only** |

## Flash

Rufus DD or maintainer Lexar flasher — [FLASH.md](../FLASH.md). Confirm disk number (Lexar ≠ Samsung).
