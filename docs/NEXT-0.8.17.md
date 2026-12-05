# v0.8.17 — NEXT (in tree; not shipped)

Follows lab v0.8.16 bake 6 (img `5aad02bc…9075` on Disk 3; lab-key, not public ship). **No ISO/build until Nink says build.** StickApp remains read-only.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **v0.8.16 lab bake 6** | Flashed Disk 3 …6940; Nink boot-tested 2026-12-05. Lab-key only. |
| **Branch `cursor/v0.8.17-followups-2433`** | Holds the rows below. Nothing here is in a shipping ISO. |
| **Lab stick `10.0.0.165`** | Live hotfixes for WPX1 + FW1 + UPH1L (lab update e2e, slot B committed) applied 2026-12-05 (America/Toronto); reboot may drop unsquashed overlays unless reapplied / baked. |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **WPX1** | Remove zero-identity `#wp1:` Wi‑Fi pair UI + offer/claim (keep StickLink `#sl1:` + F9 LAN code; keep device ID discovery) (ISS-213) | In tree + lab stick → bake v0.8.17 | Offer/claim return 410 `wp1_removed`. Devices copy points at F9 + StickLink. |
| **FW1** | Files open in Browser window (URL bar + taskbar), same-origin file/docs URLs; `/api/files/read` allows `frame-ancestors 'self'` (ISS-214) | In tree + lab stick → bake v0.8.17 | WinBox + `frame-ancestors 'none'` caused “127.0.0.1 refused to connect”; fixed to `openBrowser` (app=false) + CSP. |
| **WC1** | Welcome / setup default-model centre block no longer dumps RX 580 / “no tool looping” verified prose (ISS-215) | In tree + lab stick → bake v0.8.17 | Verified pill only on setup default-model card. |
| **VP1** | Vault create progress includes keygen; 100% only when fully done (ISS-216) | In tree + lab stick → bake v0.8.17 | `keygen` stage + rebalanced percents; 100 only on `done`. |
| **PH1** | BIP39-style vault recovery phrases (~≥100 bits) + SSH word-phrase proposal/impl (ISS-217) | In tree + lab stick → bake v0.8.17 | BIP39 12-word vault; 10-word SSH phrase (~110 bits); OCR fallback. |
| **UPK1** | Bake production update public key + About Updates idle says “Current Version” when no server / already latest (ISS-218) | In tree + lab stick → bake v0.8.17 | Overlay carries `prod-2026-12`; updater idle/current → “Current Version”. |
| **CG1** | Refresh stale catalog pins + release-gate check (ISS-219) | In tree → bake v0.8.17 | HF LFS audit 13/13 OK; `scripts/check-catalog-pins.py` added; release-gate green on prod key. |
| **UPH1L** | Lab update host e2e + ship-update runbook (ISS-220) | In tree + lab stick → bake v0.8.17 | `v1/lab/` exercised; stick committed slot B; `scripts/ship-update.py` + `docs/UPDATE-SHIP.md`; stable still needs Nink prod sign. |
| **SM1** | Existing-tar version bump rewrites SLOT-MANIFEST (ISS-221) | In tree → bake v0.8.17 | Fixes stick “slot manifest is for a different version” on resign bumps. |
| **UA1** | Update Admin one-page Sign and publish (ISS-222) | In tree → bake v0.8.17 | Stable default; lab under Advanced; R2 part retries included. |
| **UA2** | Update Admin kill stale :8765 before start (ISS-223) | In tree → bake v0.8.17 | Stale in-memory server + new static → plain 404; bat + no SO_REUSEADDR. |
| **SU1** | Settings → System Online check for updates (ISS-224) | In tree → bake v0.8.17 | Was permanent Coming-soon stub; wire to real updater. |

## Rules

Record every newly agreed fix here, in ISSUES.md and in CHANGELOG Unreleased in the same turn. Do not overwrite v0.8.16 lab artefacts or any shipping tag.
