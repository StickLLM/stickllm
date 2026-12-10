# NEXT — v0.8.24 (lab test bake)

**Status:** Local commits only on `cursor/app-patches-dec8-gaps-982b` (2026-12-10). No push, bake, flash, upload or signing until Nink's go; the 2-bake rule applies to the bake.

Source: v0.8.23 stick tests (`E:\stickllm-manuals\TEST-RESULTS-v0.8.23-2026-12-10.md` + run2/run3).

## Must bake

| ID | Item | Status |
|----|------|--------|
| SUDO9 | FIX 9: test-mode NOPASSWD for `stickllm-test` (not kiosk); livepatch dir in `stickllm-test` home (ISS-272) | In tree → bake v0.8.24 (security review) |
| F10LOCK | FIX 10: one F10 grant dialog at a time; process-group kill; zenity timeout; desktop reload clears (ISS-273) | In tree → bake v0.8.24 (security review) |
| F10TXT | FIX 11: "Enter vault password" prompt; result = password + "Use within 5 minutes" + "SSH stays open 59 minutes" (ISS-274) | In tree → bake v0.8.24 |
| A0PROG1 | FIX 12: install/start progress on kiosk; no "status monitor stopped" while activating (ISS-275) | In tree → bake v0.8.24 |
| AAGENT1 | FIX 13: app agent stays on demand; acceptance D/M + SVC-08/09 start it first (ISS-276) | In tree → bake v0.8.24 |
| TOKS1 | FIX 14: health caption "Prompt: ~X tok/s · Generation: ~Y tok/s" from the last real request (ISS-277) | In tree → bake v0.8.24 |
| MDEF1 | Nit: "Model defaults" button fills sampling from the model's GGUF metadata (Qwen3.5 fallback) (ISS-278) | In tree → bake v0.8.24 |
| CTXSHOW1 | Nit: Config card shows requested + loaded ctx; reconcile profile 32768 vs UI 65536; surface `--fit` drop (ISS-279) | Agreed → implement |
| ADVMERGE1 | Nit: merge Advanced panel into the Model card, list where each setting moved (ISS-280) | Agreed → implement |

## Acceptance

[APP-PATCH-ACCEPTANCE.md](APP-PATCH-ACCEPTANCE.md) items G (re-run) and I–N.

## Truth

| Claim | Reality |
|-------|---------|
| v0.8.23 lab stick | Has FIX 7 sudo for the wrong user; none of the items above |
| Shipped in ISO | Only after the v0.8.24 bake + flash + Nink stick pass |
