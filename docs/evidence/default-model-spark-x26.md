# Verification evidence: Spark X2.6 4B Q8_0 as the default model

Referenced by `verified_evidence` in `config/models/catalog.toml` (row `spark-x26-4b-q8`). The manifest is the source of truth for the Verified label shown in setup, Models, Settings and About; this file is where the underlying evidence lives. Procedure: [../CHANGE-DEFAULT-MODEL.md](../CHANGE-DEFAULT-MODEL.md).

## Model identity

| Field | Value |
|---|---|
| Catalog id | `spark-x26-4b-q8` |
| Repo / file | `XHToken/Spark-X2.6-4B-GGUF` / `Spark-X2.6-4B-Q8_0.gguf` |
| SHA-256 | `145c2aa606820663f26ad530b8fc141ed885e2e9ca29f9be7c3bfe8931d58b81` |
| Size | 4,375,021,824 B on disk (4.07 GiB). The Hugging Face sidecar lists 4,375,497,932 B; unexplained 476,108 B difference, SHA-256 matches the full file. |
| License | Apache-2.0 (model card) |
| Architecture | `spark2_5`, sliding window 512, tokenizer `gpt2`/`spark2_5`; chat template supports `enable_thinking` and `reasoning_effort` (high/low) |
| llama.cpp needed | native `spark2_5` support, upstream `b10828` or later (model card). Stock llama.cpp, no custom build (MTP left off, ISS-180). |

## Verification record (matches the manifest)

| Field | Value |
|---|---|
| Verified | true |
| Date | 2026-12-04 |
| Tester | Nink |
| Hardware | 8 GB AMD RX 580 (Vulkan); 24 GB NVIDIA RTX 3090 (CUDA) |
| Checks | Agent Zero: no tool looping; Tool use OK; Chat OK |

## Evidence

1. **Agent Zero loop test (the reason for the change).** The old default, Qwen2.5-7B Instruct Q4_K_M, looped on browser tool calls in Agent Zero (14+ calls, about 93% of context, no `response` item); see ISS-177. Nink tested Spark X2.6 on the RTX 3090 (pass) and on the 8 GB RX 580 stick 10.0.0.165 (pass) and reported on 2026-12-04 that testing passed: no Agent Zero looping, tool use and chat OK. **The raw run transcripts (PHONE OK Work test, three fresh chats) were not captured in the repo.** Attach them here when the v0.8.16 ISO is flashed (stick test in the runbook).
2. **8 GB card measurements** (agent-run, lab stick 10.0.0.165, v0.8.15, RX 580 8 GB Vulkan, q8_0 KV, `-ngl 37` full offload; ISS-179): loads at 64K, 96K and 128K all succeeded with no OOM or fallback. Peak VRAM after a 14,410-token prompt: 6048 MiB (64K), 6692 MiB (96K), 7337 MiB (128K) of 8192 MiB. Speed: 32 to 33 tok/s generation on a short prompt, about 51 tok/s prompt; with a 14.4K-token prompt prompt-eval about 263 tok/s and generation 25.2 to 25.3 tok/s at every context size. KV cost about 20.7 KB/token at q8_0; weights 4172 MiB. Selected-vs-loaded context checked through the real Activate path (n_ctx 65536 in `/props`).
3. **Planner calibration:** `spark2_5` registered as sliding-window in the planner (`SWA_FULL_LAYER_DIVISOR`), 24.6 KB/token planned vs 20.7 KB/token measured. Tests: `tests/test_ctx_honour_iss179.py`.

## Context default and small cards (offline, 2026-12-04)

Spark Q8_0 + q8_0 KV through `plan_gpu_fit` (`tests/test_default_ctx_license_dm1.py`): a 64K request is honoured with full offload on 8, 12 and 24 GB cards; on 6 GB it is capped to 32K with 30 of 37 layers on GPU; on 4 GB it is capped to 32K with 12 of 37 layers on GPU; with no GPU the plan is CPU. No card is refused at the 32K floor. These are planner outputs, not stick runs (only the 8 GB card was measured, ISS-179).

## Licence and attribution

Apache-2.0 (model card and `LICENSE`, "Copyright 2026 XHToken", no NOTICE file). Shipped unmodified, same SHA-256 as upstream. Licence text and source note: `licenses/`; notices: `THIRD_PARTY_NOTICES.md` (ISS-177).

## Not verified (state honestly)

- Q4_K_M sibling (`91cb2811...`, 3,543,441,312 B): never downloaded, never tested; not in the catalog.
- 12 GB and 16 GB cards, dual-GPU, AMD ROCm, Intel Vulkan: no run with this model.
- The shipped CUDA `llama-server` is build 12617 (>= b10828). The shipped Vulkan and CPU binaries print `build 1` (commit `afe77e1` / `f477f79`); the Vulkan one loaded this model on the lab stick, the CPU fallback binary was **not** tested with `spark2_5`.
- **CPU fallback (known limitation, Nink 2026-12-04):** runs, very slow; no test needed. The CPU-only default context is the 32K floor, not 64K (ISS-177).
- Not verified on a flashed v0.8.16 ISO: nothing has been built or flashed.
- Context above 128K, and long Agent Zero sessions beyond Nink's tests.
