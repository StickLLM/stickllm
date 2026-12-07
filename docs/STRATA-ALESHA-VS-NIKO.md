# Strata fork choice: Niko1221 vs alesha-pro (decision for Nink)

**Status:** Evaluation only — **do not ship a swap** without Nink’s decision.  
**Date:** 2026-12-07 · Lab: RTX 3090 / driver 550.163 / Qwen4-35B-A3B GSQ IQ3_S + ngram.

## What broke on the bundled Niko1221/Strata

- StickLLM Experimental downloads the AppImage + checksum, but until this tree’s fix it **missed** the CUDA engine pack because release assets renamed from `strata-engine-*` to `strata-q4-lite-*-cuda-cuda12.tar.gz`.
- After the pack lands, Set default still needs driver ≥ **575.51** (cuda12) / **580.65** (cuda13). Lab 550.163 is below that — plain-words warning is now in-tree.
- With a local Qwen4 GSQ IQ3_S + IQ4_NL ngram table, bundled Strata rejected the file (“unsupported model variant” / looking for part 2). That is a **variant/support** gap, not just download plumbing.

## alesha-pro/Strata

- Public fork: [alesha-pro/Strata](https://github.com/alesha-pro/Strata) — “Optimized CUDA sm_86 Strata fork for Qwen4-35B-A3B on 1x/2x RTX 3090”.
- Claims: GSQ-RCO IQ2/IQ3 kernels, high tok/s on 3090-class cards, large context recipes.
- Lab observation (Nink): ~**155 tok/s** decode up to ~250K ctx on one 3090 with Qwen4 GSQ IQ3_S + IQ4_NL ngram, vs ~**69 tok/s** on llama.cpp b13026 for a comparable path.
- Shipping alesha-pro means: pin a release/commit, re-verify AppImage + engine pack names/checksums, re-test Set default + Models Load, and decide license/support posture vs upstream Niko1221.

## Option B — keep Niko1221, allow local GGUF + PLE

- Teach Strata Load to accept a local GGUF path plus an explicit `--ple` / ngram path (same pairing StickLLM already does for llama.cpp).
- Avoids a fork swap; needs Strata host API support (or a StickLLM bridge that passes the pair).
- Still requires a working CUDA engine pack + adequate NVIDIA driver.

## Recommendation for Nink

| Choice | When |
|--------|------|
| **A. Ship alesha-pro/Strata** | Qwen4 GSQ on 3090 is a primary product path and 155 tok/s matters more than staying on upstream. |
| **B. Keep Niko1221 + local GGUF/PLE** | Prefer upstream releases; accept engineering to pass local weights + ngram. |
| **C. Stay llama.cpp for Qwen4** | Already works with `--ple` / `--fit` on b13026 (~112 tok/s gen in Nink’s hand check with q8_0 KV). Strata remains for Ornith/Inkling catalog models. |

**No bake / no default-engine swap in this change.** Code in this PR only fixes pack download, driver plain-words, and boot rebuild of components from the data location under the **current** Niko1221 pin.
