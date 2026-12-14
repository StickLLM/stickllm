# qwengine (optional, experimental engine)

Fix-list item 40 · ISS-313 / QW1 · bake target v0.8.27 (engine) / v0.8.28 (filled pin + PINHF1 hotfix) · **not in any shipping ISO yet**

qwengine ([satellitedown/qwengine](https://github.com/satellitedown/qwengine), Apache-2.0) is a native CUDA 13 engine for Qwen4-35B-A3B NVFP4 with an OpenAI-compatible server. StickLLM offers it as an **opt-in add-on** in Settings → Experimental, next to ninfer and strata. llama.cpp stays the shipped default and is the automatic fallback.

## What is pinned

Everything is in `overlay/usr/local/lib/stickllm-qwengine.pin`. Nothing is fetched by branch name or "latest".

| Piece | Pin |
|---|---|
| Engine source | commit `c1a62a3a3608133bd67b91aabde4379273b08288`, archive 1192084 bytes, sha256 `f6c65309…aaed0ef` |
| CUDA runtime | 13.4.92 (NVIDIA pip wheels listed in upstream `runtime-manifest.json`), driver ≥ 580 (v0.8.27 pins 620.85.02: ISS-309 / DRV1, item 37) |
| Add-on tarball (per arch) | `https://updates.stickllm.com/downloads/addons/qwengine/c1a62a3/qwengine-c1a62a3-<arch>-cuda13.4.92-linux-x86_64.tar.gz`. **Published on R2 2026-12-11** (Nink go): sm_86 `325bf990…4e0e` (450820849 B), sm_89 `cc3933d5…a736` (450712117 B), sm_120a `a73f703f…8e3e` (451958877 B). Pin `bytes`/`sha256` filled in local commit `185556f` (`cursor/qwengine-addon-pins-982b`); Download still needs that pin in the image (rebake, update, or PINHF1 hotfix — see below) |
| Base weights | `Integral-Inference/Qwen4-35B-A3B-NVFP4` @ `763c554c…`, Apache-2.0, per-file size + sha256 |
| Abliterated weights | `satellitedown/Qwen4-35B-A3B-NVFP4-Abliterated` @ `e0eb70d3…`, per-file size + sha256 |
| DFlash2 drafter | `incoai/Qwen4-35B-A3B-DFlash2` @ `c5a91526…`, stored under `<model>/dflash2/` |

## Who is offered it

`stickllm_qwengine.gate()` decides; the reason is shown on the greyed-out row when blocked. In order:

1. Linux x86_64.
2. An NVIDIA GPU visible to `nvidia-smi`.
3. Driver major ≥ 580 (CUDA 13).
4. Host RAM ≥ 30 GiB (the 19.1 GiB PLE table lives in host RAM on 24–32 GB cards).
5. A card with compute capability 8.6 (sm_86), 8.9 (sm_89) or 12.0 (sm_120a) and ≥ 24000 MiB VRAM.

Cards are ordered by PCI bus id and the engine is pinned to the chosen one with `CUDA_DEVICE_ORDER=PCI_BUS_ID` and `CUDA_VISIBLE_DEVICES=<index in bus order>`. On the AI box (CMP 170HX at `01:00.0`, 3090 at `21:00.0`) that gives `CUDA_VISIBLE_DEVICES=1`. The chosen bus id is saved in `active-engine.json` (`card_bus`) so a later boot uses the same card.

## Flow on a stick

1. **Download** (Experimental → qwengine → Download). `stickllm-experimental-engine --engine qwengine` fetches the pinned tarball for the card's arch, checks bytes + sha256, extracts it safely (no `..`, no absolute paths, no links out) into `/var/lib/stickllm/experimental/qwengine/c1a62a3-<arch>/root`, and requires `bin/qwengine-serve`.
2. **Model** (Model: base / Model: abliterated). Opt-in, typed confirmation, ~47 GB. `stickllm-qwengine model-download` (v0.8.29+: ISS-324) fetches each pinned file via the regular `stickllm-download-model` path at the pinned revision into the models folder (per-file free-space check; no aggregate 46 GB preflight). Exclusive lockfile (ISS-323) prevents a second Download start. Oversized legacy `.part` files are dropped before retry.
3. **Set default**. Control checks gate, add-on, model; writes the active engine; parks `model.env` as `model.env.gguf-prev`; stops `stickllm-llama`; starts `stickllm-exp-engine` → `stickllm-experimental-serve` → `stickllm-qwengine serve`.
4. **Serve**. The supervisor runs `qwengine-serve` as `stickllm-llama` (groups video/render) on `127.0.0.1:8080` (same port the gateway already uses for llama.cpp). Profile: 24 GB card → `--ctx 65536 --kv k8v8 --prefill-chunk 2048`; ≥ 32 GB → `--ctx 262144 --prefill-chunk 4096`. `--dflash-dir` when the drafter is present.

## Fallback to llama.cpp

Any failure (gate no longer passes, add-on or model missing, process exits, `/health` not `ok` within 900 s, `/v1/models` missing the model, a crash while running) triggers `fall_back_to_llama()`:

- writes `/var/lib/stickllm/experimental/engine-fallback.json` (reason, phase, time);
- sets the active engine back to `llama.cpp` and restores `model.env` from `model.env.gguf-prev`;
- `systemctl --no-block start stickllm-llama`;
- exits 78, which the unit treats as a clean stop (no restart loop).

The UI shows "qwengine stopped (…); StickLLM switched back to llama.cpp" with Dismiss. It is not retried on the next boot; the user retries with Set default.

## Self-test (stick + supported NVIDIA GPU only)

```bash
sudo stickllm-qwengine gate                # offered: true, card, env
sudo stickllm-qwengine verify-model --full # every pinned file present + sha256
sudo stickllm-qwengine selftest            # writes /run/stickllm/qwengine-selftest.json
```

`selftest` steps: set qwengine as default through control → `/health` ok → `/v1/models` lists `qwen4-35b-a3b` → one short `/v1/chat/completions` reply → **always** restore llama.cpp as default → llama `/health` ok. Pass = every step `ok`. `stickllm-qwengine fallback-status` shows the last fallback.

Hardware gate (manual, after the self-test): kill `qwengine-serve` while it runs; within a minute the UI shows the fallback banner and chat works on llama.cpp.

## Building the add-on tarball (maintainer, Linux box with the target GPU)

Do not run the upstream `setup.sh` on a StickLLM build host; build in a throwaway Linux machine or VM.

```bash
curl -L -o qwengine-c1a62a3.tar.gz https://github.com/satellitedown/qwengine/archive/c1a62a3a3608133bd67b91aabde4379273b08288.tar.gz
echo "f6c653094d36427f1f331572b41a7f35b6f3b127d69adb7256ac76737aaed0ef  qwengine-c1a62a3.tar.gz" | sha256sum -c
tar xf qwengine-c1a62a3.tar.gz && cd qwengine-c1a62a3a*
# private CUDA 13.4.92 toolchain from the wheels in runtime-manifest.json, then:
cmake --preset release-sm86 -DCMAKE_CUDA_COMPILER=<toolchain>/bin/nvcc   # sm_89 / sm_120a: matching preset
cmake --build --preset release-sm86 -j
```

Tarball layout (top level `root/` is optional): `bin/qwengine-serve`, `lib/` with the CUDA 13.4 runtime libs it links (cudart, cublas, cublasLt). Then upload under the pinned URL, put `bytes` and `sha256` in `[artifact.<arch>]` in a reviewed commit, and bake. Until the filled pin is in the image, Download stays blocked even if the R2 objects exist.

**Maintainer build record (2026-12-11):** three tarballs built from `c1a62a3` with CUDA 13.4.92, uploaded to the pinned R2 keys, public HEAD+GET sha256 verified. Artifacts and commands: `E:\stickllm-v0827-out\qwengine-addon\` (`BUILD-REPORT.md`, `UPLOAD-COMMANDS.md`).

## Lab hotfix: fill the pin without a rebake (ISS-317 / PINHF1)

`stickllm-hotfix` (from **v0.8.28 onward**) can install **only** `stickllm-qwengine.pin` from the usual staging tree. Livepatch is **not** widened.

```bash
# On the PC: copy the filled pin from the tree
scp overlay/usr/local/lib/stickllm-qwengine.pin stickllm-test@<stick>:/tmp/
# On the stick (as root — stickllm-test has no NOPASSWD for hotfix):
mkdir -p /tmp/stickllm-hotfix/usr/local/lib
cp /tmp/stickllm-qwengine.pin /tmp/stickllm-hotfix/usr/local/lib/
sudo stickllm-hotfix
# Expect: backed up → installed … sha256=… and a rollback: cp -a … line
grep -E '^(bytes|sha256) =' /usr/local/lib/stickllm-qwengine.pin
```

- Allow-list: `stickllm-qwengine.pin` only; other `stickllm-*.pin` names, symlinks, and bad content (parse errors, bad sha256/bytes, non-`updates.stickllm.com` URLs) are refused before any write.
- Backup: `/var/lib/stickllm/hotfix-pin-bak/<UTC>/stickllm-qwengine.pin`. Rollback is the printed `cp -a` (or cold boot restores the squashfs copy if there was no prior overlay pin).
- **Important:** this path is **baked into the image**. It does **not** unlock an already-flashed **v0.8.27** stick (that image's `stickllm-hotfix` has no pin install). Need a rebake/update that includes PINHF1 first, then the pin can be hotfixed — or ship the filled pin in the same bake.

**Lab option C (2026-12-11):** Nink approved a one-off root copy onto `10.0.0.165` (0.8.27 lab, `d6a205f`). **Blocked:** `stickllm-test` sudoers allow only listed NOPASSWD commands; password `sudo` for `cp` / `install` / `stickllm-hotfix` is refused. Pin left empty. See `E:\stickllm-v0827-out\BAKE-REPORT.md`.

## Size impact

- Base image: only the scripts and pin (a few tens of KB). No CUDA 13 runtime in the ISO.
- Add-on: one tarball per arch (size known after the first build).
- Model: ~46.1 GB weights + 0.8 GB drafter in the models folder.

## Not proven without a stick and a real GPU

- `nvidia-smi` compute_cap / PCI bus id output on the AI box, and CUDA's PCI_BUS_ID index matching the CMP + 3090 layout.
- `qwengine-serve` running as `stickllm-llama` with read access to the models folder (vault included).
- The gateway / Agent Zero model id accepted by qwengine.
- Loading 47 GB from USB inside the 900 s start timeout.
- The `Conflicts=` / `--no-block` stop-and-start order during fallback.
- End-to-end Download → serve on a stick with the filled pin in the image (R2 tarballs are published; PINHF1 / rebake still required for flashed 0.8.27), and the gate passing on the baked 620.85.02 driver (ISS-309 / DRV1, item 37).
