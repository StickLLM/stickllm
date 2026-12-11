# NEXT — v0.8.27

**Status:** Open. Scope (Nink, 2026-12-11): fix-list items 33, 36, 37, 38, 39, 40, each on its own branch off `dc03864`, integrated later. Nothing below is in an ISO yet; no bake without Nink's go.

## Must bake

| ID | Item | Status |
|----|------|--------|
| DRV1 | NVIDIA 620.85.02 (R620 production branch) + CUDA 13.5.1 runtime; llama.cpp CUDA build in the pinned `nvidia/cuda:13.5.1-devel` image by digest, CUDA stamp forces rebuild of stale CUDA 12 libs (ISS-309, item 37) | In tree → bake v0.8.27 (branch `cursor/fix-items-37-39-nvidia-driver`; `tests/test_nvidia_driver_pin.py`, `tests/test_nvidia_driver_freshness.py`) |
| DRVGATE1 | Driver-freshness gate (ISS-310, item 39): `build.sh` fails before any work if the pin is behind NVIDIA's latest Linux production branch or the lookup fails, unless `--allow-old-driver "<reason>"` (recorded in `etc/stickllm/build-manifest.json`); post-bake stamp check → `bake-report.json` with driver/CUDA next to the IMG hash; Update Admin shows the driver and refuses stable when behind without a reason; self-test HW-10/HW-11 | In tree → bake v0.8.27 (branch `cursor/fix-items-37-39-nvidia-driver`; `tests/test_nvidia_driver_freshness.py`, `tests/test_nvidia_stamp_check.py`, `tests/test_update_admin_driver_gate.py`, `tests/test_selftest_nvidia_judges.py`) |

## Truth table

| Item | Proven | Needs Nink / a stick |
|------|--------|----------------------|
| DRV1 | NVIDIA's driver lookup lists 620.85.02 as the latest Linux production branch (2026-12-11, live from this host); pin SHA256 = NVIDIA's published `.run.sha256sum`; CUDA 13.5 ↔ R620 from NVIDIA's CUDA 13.5 release notes; `nvidia/cuda:13.5.1-devel-ubuntu22.04` digest from Docker Hub; llama skip/rebuild logic run in Git Bash with docker faked | **Not proven in a bake:** proprietary 620.85.02 modules building against kernel 6.12.121, the CUDA 13.5 llama.cpp build (`readelf` → `libcudart.so.13`). **Not proven on a stick:** RTX 3090 loads 620.85.02 with `nvidia-drm modeset=1 fbdev=0`, llama runs on CUDA0, Strata picks its cuda13 pack (driver ≥ 580.65); RX 570 still on Vulkan. Pascal-or-older NVIDIA boxes lose the NVIDIA driver (Nink to accept or pin 580.xx with `--allow-old-driver`) |
| DRVGATE1 | Live lookup (PASS current), unreachable lookup (FAIL, clear message), fixture/override, behind/ahead/reason, pin consistency; `build.sh --check-driver-only` and a failing gate run end to end in Git Bash (stops before any work); stamp check verdict + report, real 7-Zip extract/list on a stand-in archive; Update Admin refusals on prepare / `/api/sign` / `/api/publish`, banner; HW-10/HW-11 commands run against a fake root + judges | **Not proven in a bake:** manifest written in the build container, chroot `--expect`, stamp check on a real squashfs + `bake-report.json`. **Not proven on a stick:** self-test HW-10 PASS on the RTX 3090 and SKIP on the RX 570, HW-11 PASS on both (`run-selftest.py --only HW-10,HW-11`, RELEASE.md hardware gate). Update Admin not deployed |
