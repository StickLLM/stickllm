# NEXT — v0.8.24 (lab test bake)

**Status:** On `cursor/app-patches-dec8-gaps-982b` ([PR #26](https://github.com/StickLLM/stickllm/pull/26)); lab bake + Lexar flash on Nink's go (2026-12-10). Not pushed to main; not a release.

Source: v0.8.23 stick tests (`E:\stickllm-manuals\TEST-RESULTS-v0.8.23-2026-12-10.md` + run2/run3).

## Must bake

| ID | Item | Status |
|----|------|--------|
| SUDO9 | FIX 9: test-mode NOPASSWD for `stickllm-test` (not kiosk); livepatch dir in `stickllm-test` home (ISS-272) | In tree → bake v0.8.24 (security review) |
| F10LOCK | FIX 10: one F10 grant dialog at a time; process-group kill; zenity timeout; desktop reload clears (ISS-273) | In tree → bake v0.8.24 (security review) |
| F10TXT | FIX 11: "Enter vault password" prompt; result = password + "Use within 5 minutes" + "SSH stays open 59 minutes" (ISS-274) | In tree → bake v0.8.24 |
| A0PROG1 | FIX 12: install/start progress on kiosk; no "status monitor stopped" while activating (ISS-275) | In tree → bake v0.8.24 |
| AAGENT1 | Item 14 (supersedes FIX 13 / item 8): app agent enabled at boot (ISS-276) | In tree → bake v0.8.24 |
| TOKS1 | FIX 14: health caption "Prompt: ~X tok/s · Generation: ~Y tok/s" from the last real request (ISS-277) | In tree → bake v0.8.24 |
| MDEF1 | Nit: "Model defaults" button fills sampling from the model's GGUF metadata (Qwen3.5 fallback) (ISS-278) | In tree → bake v0.8.24 |
| CTXSHOW1 | Item 12: Config card shows requested + loaded ctx; profile 65536 = UI; `--fit` drop shown (ISS-279) | In tree → bake v0.8.24 |
| ADVMERGE1 | Item 10: Advanced panel merged into the Models page cards; map in APP-PATCH-ACCEPTANCE (ISS-280) | In tree → bake v0.8.24 |
| SUDOX1 | Security review: explicit sudoers unit list, no wildcards; kiosk `stickllm-hotfix` NOPASSWD removed (ISS-281) | In tree → bake v0.8.24 |
| TERMF10 | Item 13: Terminal-mode F10 line-mode TTY read; SSH hint with LAN IP; `stickllm-net-up` (ISS-282) | In tree → bake v0.8.24 |
| SELFTEST1 | Item 15: hidden GRUB self-test boot + baked `tools/selftest` (ISS-283) | In tree → bake v0.8.24 |
| NOSAFE1 | Item 16: Safe mode removed (ISS-284) | In tree → bake v0.8.24 |
| KPARAM1 | Items 17–18: ppfeaturemask / iommu=pt / THP madvise / amd_pstate on Default + Test (ISS-285) | In tree → bake v0.8.24 |
| TTM1 | Item 18: boot-time ttm/GTT sizing on AMD APUs (ISS-286) | In tree → bake v0.8.24 |
| LPATCH2 | Items 2, 19–23: livepatch dir, create-only rollback, no stray backups, validate-first, sha256 + Ed25519 sig, updater non-root error (ISS-287) | In tree → bake v0.8.24 |

## Acceptance

[APP-PATCH-ACCEPTANCE.md](APP-PATCH-ACCEPTANCE.md) items G (re-run), I–O and the v0.8.24 fix list (items 1–23). Self-test: `tools/selftest/run-selftest.py` (+ `--destructive --sign-seed`).

## Truth

| Claim | Reality |
|-------|---------|
| v0.8.23 lab stick | Has FIX 7 sudo for the wrong user; none of the items above |
| v0.8.24 lab bake | Bake 1 of 2 green (`bake-1-of-2-v0824.log`, tip `63038d4`, `BUILD_KIND=lab`, amd-rtx3090, ended 2026-12-10 17:29 America/Toronto). IMG `dffb6628cc7a752e43f50ee9d10d2734f85aeeaf43c8067805026ac8d07237c2`, ISO `d40dc968e13817749355b283eb53b858c006078fce32b3320f22f05a627be0c7` (`checksums/v0.8.24.sha256`) |
| Lexar flash | Disk 1 Lexar USB Flash Drive, USB, 61,865,984,000 bytes, `VID_21C4&PID_0CD1\4832346722474718`; full readback SHA-256 = IMG (17:51 America/Toronto). Stick tests pending (Nink) |
| Shipped in ISO | Only after the v0.8.24 bake + flash + Nink stick pass |
| Untested | A/B slot rollback; KERN-04 on NVIDIA/Intel/RX 570; Terminal-mode network on hardware; destructive PATCH suite needs Nink's signing seed |
