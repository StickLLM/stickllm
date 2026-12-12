# NEXT — v0.8.28

**Status:** Open. Post–v0.8.27 bake work. Nothing below is in a shipping ISO yet.

## Must bake

| ID | Item | Status |
|----|------|--------|
| LEG580 | Legacy NVIDIA 580.119.02 dual-bake + PCI autoselect for Maxwell/Pascal/Volta; main path stays 620.85.02; freshness exception for LEGACY_* (ISS-316, item 41). Bake-1 fix: drop bogus `--library-path-prefix`; dual-restore main+legacy userspace after nvidia-installer uninstall churn | In tree → bake v0.8.28 (`cursor/release-0.8.28`; isolated `nvidia-leg580-isolated-proof.sh` PASS 2026-12-12; `tests/test_nvidia_legacy_580_select.py`) |
| PINHF1 | `stickllm-hotfix` installs only `stickllm-qwengine.pin` (backup, validate, atomic replace, sha256, rollback); livepatch unchanged (ISS-317). Needed so a filled pin can be lab-hotfixed without improvising after the tool itself is in the image | In tree → bake v0.8.28 (local `cursor/qwengine-addon-pins-982b`; `tests/test_hotfix_qwengine_pin.py`). **Does not unlock already-flashed v0.8.27** |
| QW1-pin | Filled qwengine add-on pin `bytes`/`sha256` for sm_86/89/120a matching R2 objects (ISS-313 follow-through) | In tree → bake v0.8.28 (same branch; pin at `723c331`). R2 objects already public |
| BG1 | Break-glass signed grant (ISS-318): Nink-only short-lived Ed25519 token → allow-listed root action (`install_allowlisted_file` pin only, `stickllm-hotfix`, boxed root shell). Lab flag `etc/stickllm/break-glass-enabled`; release default off. Same update pubkey / canonical as livepatch. F10 unchanged | In tree → bake v0.8.28 (`tests/test_break_glass.py`) |
| BG2 | Lab test-mode sudoers NOPASSWD for `stickllm-break-glass` only so SSH can `sudo -n … redeem` (ISS-322). No hotfix/ALL; release unchanged; grant remains the privilege boundary | In tree → bake v0.8.28 (`tests/test_break_glass.py`, `tests/test_testmode_livepatch_sudo.py`). **Not on already-flashed 0.8.28 without rebake** |
| ADDON1 | ENFORCED bake gate: every engine/add-on pin artifact must download and match published sha256; empty sha256 fails (`scripts/lib/addon_publish_gate.py`) | In tree → bake v0.8.28 (`tests/test_addon_publish_gate.py`; R2 re-verify 2026-12-11 night) |
| LLAMA1 | Pin llama.cpp to `9a0a0c97b0614a1ac773eb3f7a5e36392bb3fea5` (`live-build/llama.cpp.pin`); CUDA/Vulkan/CPU rebuild against CUDA 13.5.1; stamp + build-manifest carry commit | In tree → bake v0.8.28 |
| A0SLOW1 | Slow A0 start must not end as `a0_state=error` / stalled health 94% (ISS-321, item 38 A0): readiness default 600 s; mid-watchdog deadlines stay starting; startup-model soft/hard wait + ignore recoverable error | In tree → bake v0.8.28 (`tests/test_a0_readiness_poller.py`, `tests/test_startup_model.py`) |

## Truth table

| Item | Proven | Needs Nink / a stick |
|------|--------|----------------------|
| LEG580 | Pin/select unit tests; isolated Docker proof PASS (argv guard, reproduce bad flag, 620+580 userspace dual-restore, autoselect) | Bake that ships both module stashes; boot on RTX 3090 (must stay on 620); Maxwell/Pascal/Volta hardware (lab does not have one) for real 580 load |
| PINHF1 | Unit tests (Git Bash harness): good pin install + backup + rollback line; refuse other `.pin` names, bad sha256, non-updates URL, missing artifact section; livepatch source still excludes the pin path | Image that contains the new `stickllm-hotfix`, then stage pin under `/tmp/stickllm-hotfix/usr/local/lib/` and run as root |
| QW1-pin | R2 GET sha256 verified 2026-12-11 night (sm_86/89/120a all PASS); pin file hashes match | Rebake/update that ships the filled pin (or PINHF1 on an image that already has the new hotfix) |
| BG1 | Unit tests: expiry, replay, wrong stick_id/version/build_kind, bad sig, non-allow-listed action/path, release disabled without flag, lab enabled with flag, good pin install with temp roots; signer key guard | Image with helper; Nink signs with USB seed; redeem on lab stick |
| BG2 | Unit: rendered lab sudoers contain break-glass; hotfix/ALL absent; `_sudo_decision` NOPASSWD for `redeem …`; release bootstrap still removes testmode file | Rebake lab twin; `sudo -n stickllm-break-glass redeem` on `.165` with a fresh grant |
| ADDON1 | Fixture HTTP server: empty sha / wrong sha / 404 / bytes mismatch fail; match passes; wired in `build.sh` before Method C | Live bake must pass the gate against real R2 |
| LLAMA1 | Pin file + clone-by-commit in `docker-build-llama.sh`; `build-llama-server.sh` refuses empty tag | Rebuild binaries before bake; bake manifest shows `llama_cpp.commit` |
| A0SLOW1 | Unit: mid-watchdog deadline stays starting; final clears phase; startup-model waits through recoverable error → running | Stick: slow first A0 answer must reach running without false error at 94% |

