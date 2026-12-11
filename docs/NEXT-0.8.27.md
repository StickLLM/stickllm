# NEXT — v0.8.27

**Status:** Open. Scope (Nink, 2026-12-11): fix-list items 33, 36, 37, 38, 39, 40, each on its own branch off `dc03864`, integrated later. Nothing below is in an ISO yet; no bake without Nink's go.

## Must bake

| ID | Item | Status |
|----|------|--------|
| WARM1 | Model-load bar stuck at 92% after autoload (ISS-308, item 38): warmup runs as its own unit (startup oneshot no longer kills it), polls `/health` up to 180 s then `ready` / `error` + reason; loaded = `/health` 200 + model in `/v1/models` regardless of warmup; warmup error shown, never a frozen bar | In tree → bake v0.8.27 (branch `cursor/fix-item38-model-warmup`; `tests/test_item38_model_warmup.py`) |

## Truth table

| Item | Proven | Needs Nink / a stick |
|------|--------|----------------------|
| WARM1 | Unit/integration tests on Windows: refused-then-200 → ready (real HTTP), never healthy → error with reason at a short timeout, transient-unit spawn, gateway `model_loaded` with warmup stuck `waiting`, dead/overdue warmup → error, UI state logic in node | **Not proven on a stick.** Needs an image: autoload at boot ready in UI within 60 s of llama `model loaded`, and a manual Models load (`scripts/selftest-model-warmup.py boot` / `manual`, RELEASE.md hardware gate) |
