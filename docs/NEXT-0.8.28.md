# NEXT — v0.8.28

**Status:** Open. Post–v0.8.27 bake work. Nothing below is in a shipping ISO yet.

## Must bake

| ID | Item | Status |
|----|------|--------|
| LEG580 | Legacy NVIDIA 580.119.02 dual-bake + PCI autoselect for Maxwell/Pascal/Volta; main path stays 620.85.02; freshness exception for LEGACY_* (ISS-316, item 41) | In tree → bake v0.8.28 (`cursor/release-0.8.28`; `tests/test_nvidia_legacy_580_select.py`) |
| PINHF1 | `stickllm-hotfix` installs only `stickllm-qwengine.pin` (backup, validate, atomic replace, sha256, rollback); livepatch unchanged (ISS-317). Needed so a filled pin can be lab-hotfixed without improvising after the tool itself is in the image | In tree → bake v0.8.28 (local `cursor/qwengine-addon-pins-982b`; `tests/test_hotfix_qwengine_pin.py`). **Does not unlock already-flashed v0.8.27** |
| QW1-pin | Filled qwengine add-on pin `bytes`/`sha256` for sm_86/89/120a matching R2 objects (ISS-313 follow-through) | In tree → bake v0.8.28 (same branch; pin at `723c331`). R2 objects already public |
| BG1 | Break-glass signed grant (ISS-318): Nink-only short-lived Ed25519 token → allow-listed root action (`install_allowlisted_file` pin only, `stickllm-hotfix`, boxed root shell). Lab flag `etc/stickllm/break-glass-enabled`; release default off. Same update pubkey / canonical as livepatch. F10 unchanged | In tree → bake v0.8.28 (`tests/test_break_glass.py`) |

## Truth table

| Item | Proven | Needs Nink / a stick |
|------|--------|----------------------|
| LEG580 | Pin LEGACY_* parse; freshness still passes for 620; PCI fixture tables (GTX 970/1080/V100 → 580, 3090/4090 → 620); fallback order; status JSON; hook/install dual-stash wiring | Bake that ships both module stashes; boot on RTX 3090 (must stay on 620); Maxwell/Pascal/Volta hardware (lab does not have one) for real 580 load |
| PINHF1 | Unit tests (Git Bash harness): good pin install + backup + rollback line; refuse other `.pin` names, bad sha256, non-updates URL, missing artifact section; livepatch source still excludes the pin path | Image that contains the new `stickllm-hotfix`, then stage pin under `/tmp/stickllm-hotfix/usr/local/lib/` and run as root |
| QW1-pin | R2 HEAD+GET sha256 verified 2026-12-11; pin file hashes match | Rebake/update that ships the filled pin (or PINHF1 on an image that already has the new hotfix) |
| BG1 | Unit tests: expiry, replay, wrong stick_id/version/build_kind, bad sig, non-allow-listed action/path, release disabled without flag, lab enabled with flag, good pin install with temp roots; signer key guard | Image with helper; Nink signs with USB seed; redeem on lab stick |

