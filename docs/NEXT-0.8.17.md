# v0.8.17 — NEXT (in tree; not shipped)

Follows lab v0.8.16 bake 6 (img `5aad02bc…9075` on Disk 3; lab-key, not public ship). **No ISO/build until Nink says build.** StickApp remains read-only.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **v0.8.16 lab bake 6** | Flashed Disk 3 …6940; Nink boot-tested 2026-12-05. Lab-key only. |
| **Branch `cursor/v0.8.17-followups-2433`** | Holds the rows below. Nothing here is in a shipping ISO. |
| **Lab stick `10.0.0.165`** | Live hotfixes for WPX1 + FW1 applied 2026-12-05 (America/Toronto); reboot may drop unsquashed overlays unless reapplied / baked. |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **WPX1** | Remove zero-identity `#wp1:` Wi‑Fi pair UI + offer/claim (keep StickLink `#sl1:` + F9 LAN code; keep device ID discovery) (ISS-213) | In tree + lab stick → bake v0.8.17 | Offer/claim return 410 `wp1_removed`. Devices copy points at F9 + StickLink. |
| **FW1** | Files double-click opens in a desk window (taskbar / title bar), not a naked fullscreen tab (ISS-214) | In tree + lab stick → bake v0.8.17 | `files.js` → `openStickApp` / `stickDesk.openBrowser`; `stickDesk.openAppWithUrl` for OnlyOffice desk docs. |
| **WC1** | Welcome / setup default-model centre block no longer dumps RX 580 / “no tool looping” verified prose (ISS-215) | Agreed → implement | Keep Verified pill; drop long hardware/checks centre copy. |
| **VP1** | Vault create progress includes keygen; 100% only when fully done (ISS-216) | Agreed → implement | Rebalance `stage_pct` so keys/keygen is visible; never pin 100% before `done`. |
| **PH1** | BIP39-style vault recovery phrases (~≥100 bits) + SSH word-phrase proposal/impl (ISS-217) | Agreed → implement | Replace / extend current phrase generator; document SSH word-phrase. |
| **UPK1** | Bake production update public key + About Updates idle says “Current Version” when no server / already latest (ISS-218) | Agreed → implement | Copy staged `docs/update-pubkey.prod-2026-12.json` into overlay; release-gate already present. |
| **CG1** | Refresh stale catalog pins + release-gate check (ISS-219) | Agreed → implement | Audit `catalog.toml` hashes/sizes; keep `check-release-key.py` green. |

## Rules

Record every newly agreed fix here, in ISSUES.md and in CHANGELOG Unreleased in the same turn. Do not overwrite v0.8.16 lab artefacts or any shipping tag.
