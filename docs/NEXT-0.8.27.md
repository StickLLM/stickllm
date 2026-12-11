# NEXT — v0.8.27

**Status:** Open. Scope (Nink, 2026-12-11): fix-list items 33, 36, 37, 38, 39, 40, each on its own branch off `dc03864`, integrated later. Nothing below is in an ISO yet; no bake without Nink's go.

## Must bake

| ID | Item | Status |
|----|------|--------|
| QW1 | qwengine as an optional experimental engine (ISS-309, item 40): pinned add-on (commit `c1a62a3`, per-arch tarball + sha256), offered only on sm_86/89/120a with ≥ 24 GB VRAM, driver ≥ 580, RAM ≥ 30 GiB; card picked by PCI bus order; user-chosen base or abliterated weights (~47 GB); automatic fallback to llama.cpp; `stickllm-qwengine selftest`. llama.cpp stays default | In tree → bake v0.8.27 (branch `cursor/fix-item-40-qwengine-optional`; `tests/test_qwengine_engine.py`, `tests/qwengine_ui.test.js`). Add-on tarball still to build + pin (Download blocked until then); needs item 39 |

## Truth table

| Item | Proven | Needs Nink / a stick |
|------|--------|----------------------|
| QW1 | Unit/integration tests on Windows: gate reasons, PCI bus order env (CMP 01:00.0 + 3090 21:00.0 → `CUDA_VISIBLE_DEVICES=1`), pinned download plan and refusals, safe extract, resumable sha-checked model download, serve argv/env, supervisor phases, fallback restores llama.cpp + `model.env`, serve CLI exit 78 end-to-end, self-test pass/fail/restore, control set default / download / unload, gateway model name, UI helpers in node | **Not proven on a stick or a real GPU.** Needs a built + published add-on, driver 580 (item 39), then `stickllm-qwengine selftest` and a kill-the-server fallback check on the AI box (`docs/QWENGINE.md`) |
