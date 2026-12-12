# StickLLM v0.8.28 — release notes (draft)

Text for the GitHub Release and the update announcement ([RELEASE.md](RELEASE.md), Publish). Draft until the bake, the hardware gate and the lab update test pass; the ISO name and checksum go in at ship.

## NVIDIA driver: 620.85.02 + legacy 580 autoselect

v0.8.27 pinned NVIDIA **620.85.02** (R620, CUDA 13.5). That production-branch driver **drops Maxwell, Pascal and Volta GPUs**:

- GeForce GTX 9xx (950–980 Ti) and GTX 10xx (1050–1080 Ti)
- TITAN X / TITAN Xp, TITAN V
- Tesla / Quadro cards of the same generations, including **V100**

**v0.8.28 keeps 620.85.02 as the main path** for Turing and newer (GTX 16xx, RTX 20xx / 30xx / 40xx / 50xx, A100, …) and adds NVIDIA's **legacy 580.119.02** set in the same image. At boot StickLLM reads the GPU's PCI device id (before `nvidia-smi` can run), loads **580** for Maxwell / Pascal / Volta, and **620** for Turing and newer. If the preferred set fails to load, it tries the other baked set; if both fail, the stick continues on CPU / Vulkan (AMD) and records the reason in `/run/stickllm/nvidia-driver.json`. About and the boot status line show which driver loaded.

Lab hardware today is an RTX 3090 and an RX 570: Turing+ and AMD paths can be checked there; Maxwell / Pascal / Volta load is **not** proven on a stick until such a card is available.

The driver-freshness bake gate (item 39) still requires the **main** pin to be NVIDIA's current Linux production branch. Legacy 580 is a recorded exception and does not fail that gate.

## What's new

- **Legacy NVIDIA 580 autoselect (ISS-316 / LEG580, item 41).** Dual bake of 620.85.02 + 580.119.02; PCI autoselect; fallback; About / bootstatus surface the loaded driver.
- **Break-glass signed grant (ISS-318 / BG1).** Nink-only short-lived Ed25519 token (same update pubkey / seed process as livepatch) redeems one allow-listed root action. Lab images bake `etc/stickllm/break-glass-enabled`; release default OFF (opt-in flag or `stickllm.breakglass=1`). F10 unchanged. No secrets in the image.
- **stickllm-hotfix can install the qwengine pin (ISS-317 / PINHF1).** Staging `usr/local/lib/stickllm-qwengine.pin` under `/tmp/stickllm-hotfix/` installs that file only (allow-list, backup, validate, atomic replace). Does not unlock already-flashed v0.8.27.
- **qwengine add-on pin filled** for the published R2 tarballs (ISS-313 follow-through). Bake fails unless each artifact's downloaded sha256 matches the pin.
- **llama.cpp pinned** to commit `9a0a0c97b0614a1ac773eb3f7a5e36392bb3fea5` (`live-build/llama.cpp.pin`). CUDA, Vulkan and CPU builds are rebuilt against CUDA 13.5.1 for driver 620.85.02. The bake manifest records `llama_cpp.commit`.

## Known limits

| Limit | Tracking |
|-------|----------|
| Maxwell / Pascal / Volta autoselect not proven on lab hardware (no such GPU in the lab) | ISS-316 |
| CUDA 13.5 llama.cpp on a 580-loaded legacy card may still fall back to Vulkan/CPU (580 reports CUDA 13.0) | ISS-316 |
| Promote tool ISO path known-degraded and unproven; not for stable | ISS-315 |
