# StickLLM v0.8.27 — release notes (draft)

Text for the GitHub Release and the update announcement ([RELEASE.md](RELEASE.md), Publish). Draft until the bake, the hardware gate and the lab update test pass; the ISO name and checksum go in at ship. 0.8.26 was never baked: its changes ship here too.

## Read this first: older NVIDIA cards lose GPU acceleration

v0.8.27 moves to NVIDIA driver **620.85.02** (CUDA 13.5). That driver **drops Maxwell, Pascal and Volta GPUs**:

- GeForce GTX 9xx (950–980 Ti) and GTX 10xx (1050–1080 Ti)
- TITAN X / TITAN Xp, TITAN V
- Tesla / Quadro cards of the same generations, including **V100**

On those computers v0.8.27 loads **no NVIDIA driver**. StickLLM still starts, but models run on another GPU through Vulkan if the computer has one, otherwise on the CPU (much slower), and the screen uses the basic display driver. This has not been tested on such a card. If you rely on one of these GPUs, **stay on your current version**. Support through NVIDIA's legacy 580 driver is planned for a later release (fix-list item 41, ISS-316).

GTX 16xx, RTX 20xx and newer cards (Turing and later) are supported. AMD (Vulkan) and CPU-only computers are not affected.

## What's new

- **Model-load bar no longer sticks at 92%** after the model loads at boot. If the warmup fails you see "warmup failed" with the reason, never a frozen bar. (ISS-308)
- **NVIDIA driver 620.85.02 + CUDA 13.5** for current cards (see above). (ISS-309)
- **Driver-freshness gate:** a bake refuses an out-of-date NVIDIA driver unless the reason is recorded; the self-test checks the running driver and CUDA runtime against what was baked. (ISS-310)
- **One passcode and one recovery phrase for every vault**, including extra vaults; recover, change passcode or make a new phrase for all vaults at once, all or nothing. (ISS-311)
- **No vault key in plain text on the USB data partition.** New vaults no longer write `vault.key` or `recovery.sha256` to STICKLLM-DATA, and Grow vault asks for your passcode. **Existing sticks keep the old files until you choose to remove them:** Settings → Vault → **Secure my vaults** (shown after unlocking) checks first, then removes them from every vault, all or nothing. This is opt-in; nothing changes on an existing stick until you press it. (ISS-314)
- **qwengine, optional experimental engine** for NVIDIA cards with 24 GB or more (RTX 3090 / 4090 / 50-series class). Off by default; llama.cpp stays the default engine; any failure switches back to llama.cpp. The add-on download stays disabled until the add-on is published. (ISS-313)
- From the unbaked 0.8.26 line: update channel picker (Production / Lab), first-boot black-screen fix, F10 SSH dialog fix, explicit lab / release build kind.

## Maintainer tooling (no change to the image)

- **Promote a tested lab image to the production key** (`scripts/promote-to-prod.py`, ISS-312). **Known-degraded and unproven:** its ISO repack path loses ISO structure (Joliet, session start, GPT GUIDs, EFI offset), so a new gate refuses every promoted ISO today. Do **not** use promote for a stable release; ship v0.8.27 from a normal `--kind release` bake. Fix (ISO rebuild from the bake's recorded `mkisofs` command, then a boot test) is a follow-up. (ISS-315)

## Known limits

| Limit | Tracking |
|-------|----------|
| Maxwell / Pascal / Volta NVIDIA GPUs (GTX 9xx / 10xx, TITAN V, V100) get no NVIDIA driver | ISS-316 / item 41, later release |
| Promote tool ISO path known-degraded and unproven; not for stable | ISS-315 |
| Vault key hardening on existing sticks is opt-in (Secure my vaults); new vaults are clean by default | ISS-314 |
| qwengine add-on not published; Download disabled | ISS-313 |
