# NEXT — v0.8.23 (lab test bake)

**Status:** In tree → bake (Nink go 2026-12-10). Test build: `STICKLLM_BUILD_KIND=lab` (maintenance SSH / test-mode kept).

## Must bake

| ID | Item | Status |
|----|------|--------|
| APPATCH1 | Dec 8 app-patch gaps FIX1–8 (ISS-270) | In tree → bake |
| MC1 | Per-model config cards + hybrid KV (ISS-269) | In tree → bake |
| A0POL1…A0S5 / SSOSD1 / SM1 | A0 hang failsafe + F10 OSD + startup model (ISS-261–268) | In tree → bake |
| SSHv52 | Maintenance SSH v5.2 (ISS-260) | In tree → bake |
| A0GATE1 | ISS-099 gate false-positive after ISS-261 (ISS-271) | In tree → bake |

## Acceptance

See [APP-PATCH-ACCEPTANCE.md](APP-PATCH-ACCEPTANCE.md) items A–H (incl. G test-mode sudo, H F10 OSD).

## Truth

| Claim | Reality |
|-------|---------|
| FIX7 livepatch sudo | In tree; Nink security sign-off 2026-12-10 |
| FIX8 F10 password OSD | In tree; boot OSD kept; v5.2 grant path when no password file |
| A0GATE1 / ISS-271 | Bake-1 blocked; gate fixed + pytest/smoke proven this run → bake 2 |
| Shipped in ISO | Only after this bake + flash + Nink stick pass |
