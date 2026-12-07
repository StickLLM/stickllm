# Strata fork choice: Niko1221 vs alesha-pro

**Status:** **DECLINED** — stay on bundled **Niko1221/Strata** (official compatible ISOs/packs).  
**Decision:** Nink, 2026-12-07. Do **not** switch to alesha-pro/Strata or any limited fork.  
**Lab:** RTX 3090 / driver **575.57.08** (hot-upgraded from 550.163) / official HF `strata-engine/Qwen4-35B-A3B-Strata` Compact.

## Shipping pin

- Repo: **Niko1221/Strata** (`STRATA_REPO` in `stickllm_experimental.py`).
- Download AppImage + `strata-q4-lite-*-linux-x86_64-cuda-cuda12.tar.gz` (+ checksum).
- Driver: bake/hot pin **≥ 575.51** (lab verified **575.57.08**, CUDA 12.9). Plain-words warning if below.
- Models: official Strata builds (e.g. Compact `.strata` from Hugging Face), not a fork swap.

## Why alesha-pro was evaluated (historical)

- Public fork claimed Qwen4 GSQ / 3090 tok/s gains vs stock.
- Lab once saw ~155 tok/s on a GSQ IQ3_S + ngram path with that fork vs ~69 tok/s llama.cpp.
- **Product choice:** keep upstream Niko1221 packs/ISOs; do not pin alesha-pro.

## Option B / C (also not the ship path)

- Local llama.cpp GGUF + `--ple` remains available under the llama.cpp engine.
- Strata stays on official compatible packs for Strata-format weights.

**No bake in the decision PR** — bake list is `docs/NEXT-0.8.19.md` (NVIDIA pin + ML1–ML7).
