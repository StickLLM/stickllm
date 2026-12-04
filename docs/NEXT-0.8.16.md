# v0.8.16 — NEXT (not shipped; plan only)

Follows **v0.8.15 (SHIPPED 2026-12-04)**: `StickLLM-v0.8.15.iso`, tag `v0.8.15` on `f4f7b0e`, SHA-256 `2b355350…ab326b` ([`checksums/v0.8.15.sha256`](../checksums/v0.8.15.sha256)). Design: [plans/v0.8.16-ab-layout-and-updates.md](../plans/v0.8.16-ab-layout-and-updates.md). **No implementation, build or flash until Nink approves the plan.**

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.15.iso`** | SHIPPED (N). Does **not** contain anything below. |
| **`StickLLM-v0.8.11.iso`** | N-1 restore slot. |
| **Branch `cursor/v0.8.12-integration`** | Holds the v0.8.15 history plus docs-only commits since; no v0.8.16 code is in tree yet. |
| **Plan** | [plans/v0.8.16-ab-layout-and-updates.md](../plans/v0.8.16-ab-layout-and-updates.md): A/B layout, check-for-updates, queued fixes, risks, test plan, rollback, decisions D1 to D10. |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **SR1** | Stale `/run/stickllm` resume token no longer shows "phone reconnecting" with no QR after an identity change (ISS-174) | Agreed → implement | Not in the v0.8.15 ISO or any ISO. |
| **AB1** | About's llama.cpp row reads the same source as Experimental (b12617) instead of showing "—" (ISS-176) | Agreed → implement | Fix: `stickllm_experimental.llama_cpp_current_tag()` plus the baked commit. Offline test. |
| **DM1** | **Spark X2.6 4B Q8_0 becomes the default model** (replaces Qwen2.5-7B); first-run setup asks whether to load it (name, size, **Verified** with what was verified, note it can be changed in Settings; Skip / Load it); Verified label in setup, Models, Settings and About, driven by the `verified*` fields in `catalog.toml`; ISO build fails unless the default is verified (ISS-177) | In tree → bake v0.8.16 | Nink's 8 GB RX 580 and 24 GB RTX 3090 tests passed (no Agent Zero looping, tool use and chat OK). Runbook [CHANGE-DEFAULT-MODEL.md](CHANGE-DEFAULT-MODEL.md); evidence [evidence/default-model-spark-x26.md](evidence/default-model-spark-x26.md). Not in any ISO; nothing flashed; lab stick unchanged. **Decided (Nink 2026-12-04):** baked Spark on every card incl. 24 GB+ (larger tier model optional download); default/setup context **64K** (planner still caps: honoured on 8 GB+, capped to 32K on 4/6 GB, CPU-only default stays 32K); **Apache-2.0 attribution shipped** (licence text and source note next to the model and in the UI, `THIRD_PARTY_NOTICES.md`, README, About link; ISO build checks the hash); CPU fallback **runs, very slow, not tested** (known limitation). **Still open for Nink:** `quality_rank` 47, HF sidecar size gap, untested Q4_K_M sibling, archived transcripts, CPU-only lighter model or 16K exception; ISS-177 lists all. Agent Zero loop guards: not decided. After the ISO is built: stick test list in the runbook (Activate, n_ctx, VRAM, PHONE OK x3, tokens/s). |
| **SZ1** | Plan sizing uses verified numbers only; the "~11 GB Agent Zero store" was the uncompressed seed in the squashfs (ISS-178) | Docs corrected; **unmeasured items remain** (A0 compressed size in the squashfs, OS-only size, 2.9 GB seed-vs-Docker gap, first-start docker load time, grow success on every stick model) | Measured 2026-12-04: DATA 0.48 GiB used / 44.56 GiB free; Docker image 8.601 GB; models 4.68 GB. **12 GiB is the flash-time size only**: as flashed Data holds the model plus the compressed A0 seed (3.2 GB) plus overhead, about 7.6 GiB, which fits. First boot grows Data first, then loads A0 (8.6 GB loaded); 64 GB leaves about 18 GiB free. **Acceptance: boot test with enforced grow, verify, then docker load ordering**; hard failure or bounded retry if the grow fails. The one real risk is ordering / grow failure on some sticks and the first-start load time. |
| **MIN1** | Minimum stick size 64 GB; pre-load free-space gate after the verified grow and before `docker load` (threshold 11.4 GiB today = A0 loaded 8.01 GiB x 1.10 + 0.5 + 2 + model copy 0); clear on-screen "stick too small, 32 GB unsupported, 64 GB minimum, X GiB missing" message, nothing loaded or modified (ISS-178, plan section 2, D7 resolved) | Agreed → implement | Acceptance test: gate table offline, VM 36 GiB fail / 64 GiB pass, real 32 GB stick only with Nink's go; no writes to Drives D or F without his say-so. Margin and headroom are proposed, unmeasured. No separate device-size floor (Nink, 2026-12-04). |
| **CTX1** | Selected context loads smaller than chosen on an 8 GB Vulkan card with no message: slider max, Activate pre-check and launch planner disagreed (ISS-179) | In tree + lab stick → bake v0.8.16 | Selected 45056 / launched 32768. Measured KV 20.7 KB/token (planner assumed 73.7 KB): 64K, 96K, 128K all full-fit (7337 MiB peak at 128K), 25-33 tok/s regardless of ctx. Fix: Vulkan-aware `planning_gpu_rows`, SWA KV calibration (`spark2_5`), slider max = planner max, `ctx_requested`/`ctx_applied`/`ctx_note` + toast. Lab stick runtime patch verified via real Activate (n_ctx 65536); diff `docs/hotfix-iss179-ctx.diff`. Not in any ISO. |
| **AB-LAYOUT** | A/B OS slots, shared Data, models and Agent Zero outside the OS image, first-boot Data growth (plan sections 2, 3, 5) | Agreed → plan; design only | Pending Nink's decisions D1 to D7, D10. |
| **UPD1** | Check-for-updates: signed manifest, staged verified download, inactive-slot write, trial boot, commit or rollback (plan section 4) | Agreed → plan; design only | Pending D4, D5. Kiosk-only control; StickLink writes stay blocked. |
| **A0W1** | Read-only Agent Zero container (remainder of ISS-167) | Open — bake in v0.8.16 | v0.8.15 shipped the interim (ISS-170 / ISS-172). |

## Backlog (explicitly NOT v0.8.16 scope)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **MTP1** | Spark X2.6 MTP (multi-token prediction) via a custom llama.cpp build (ISS-180) | Open — backlog, later test; **MTP stays OFF, stock llama.cpp stays** | Custom-build source unconfirmed (Nink to supply). Risks: separate binary, version pinning, About llama.cpp row (ISS-176), planner/KV assumptions. Test plan: tokens/s vs stock on 8 GB and 24 GB, stability soak, Agent Zero loop test. No code, build or download. |

## Carried open (not ISO work, or needs a decision)

| Item | State |
|------|-------|
| ISS-166 WF3 | RAM NM Wi-Fi profile is not scrubbed on lock (by decision); hardware checklist remainder to confirm on the v0.8.15 stick. |
| ISS-160 TR2 | Production backend rebind: confirm deployed before the A/B reflash step relies on it. |
| ISS-161 PX1 | Superseded by flashing v0.8.15; close. |
| ISS-165 RC1 | Lab StickApp only; production StickApp separate (untouched here). |
| Peer flips connected/reconnecting every few minutes when idle | Observation; no fix agreed. |
| Older Open rows in ISSUES (0.8.9-era) | Need a triage pass; statuses are stale. |

## Rules

Record every newly agreed fix here, in ISSUES.md and in CHANGELOG Unreleased in the same turn. v0.8.15 and v0.8.11 are immutable (N and N-1).
