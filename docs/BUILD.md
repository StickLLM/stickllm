# Building the ISO

**Lab release bake (gates, caches, CRED1, 2-bake rule, flash):** follow [BUILD-RUNBOOK.md](BUILD-RUNBOOK.md).  
Fixes found while testing a flashed stick before the next cut: [NEXT-BAKE-FIXES.md](NEXT-BAKE-FIXES.md).

## Cold start (from a fresh clone)

```text
1. Clone this repo
2. Install Docker Desktop (Linux containers) + Bash (Git Bash on Windows)
3. Free ~40 GB disk (models + llama builds + live-build work)
4. No prebuilt llama binaries or CUDA libs are in git — you must build them
5. Run the one-shot commands below
6. Output (v0.3.7+): out/vX.Y.Z/StickLLM-vX.Y.Z.iso
   Current public ship example: out/v0.8.18/ (A/B `.img` + source ISO; see [RESTORE.md](RESTORE.md))
```

```bash
./scripts/verify-host.sh
./scripts/download-model.sh      # GGUF cache under models/ (gitignored)
./scripts/build-llama-server.sh  # CUDA + Vulkan + CPU llama-server in Docker
STICKLLM_VERSION=0.8.18 ./scripts/build.sh   # Debian live-build → StickLLM-v0.8.18.*
```

Or: `./scripts/build.sh --kind lab|release` (v0.8.26+ trees: `--kind` is mandatory, no default; calls the above as needed; set `STICKLLM_VERSION` for the cut you want). Dev loop: [DEV-WORKFLOW.md](DEV-WORKFLOW.md). Exact ISO-matching source for the published ship: `git checkout v0.8.18`.

Override version: `STICKLLM_VERSION=0.8.26 ./scripts/build.sh --kind lab` → `out/v0.8.19/…` (never overwrite an existing shipping name).

Builds run `scripts/lib/iso-integrity-check.sh` inside Docker so truncated hybrids fail before publish. On Windows hosts, `xorriso` is usually absent — re-check with Docker if you need a second pass:

```bash
docker run --rm -v "$PWD/scripts/lib/iso-integrity-check.sh:/check.sh:ro" \
  -v "$PWD/out/v0.8.18:/iso:ro" debian:bookworm \
  bash -c 'apt-get update -qq && apt-get install -y -qq xorriso >/dev/null && bash /check.sh /iso/StickLLM-v0.8.18.iso'
```
That check needs `xorriso`; on Windows/Git Bash (no host xorriso) it uses Docker
automatically — same Docker dependency as the build itself.

## 0.6.0 build notes

- Same commands, same host: Windows with Git Bash + Docker Desktop (Linux
  containers), never on OneDrive. `build.sh` defaults to 0.6.0.
- The ISO now carries the pinned Agent Zero image (about 3.2 GB more; use a
  16 GB stick or larger). Plan for about 50 GB free on the build machine.
- The first build needs network to fetch the Agent Zero blobs from Docker Hub
  (registry API, sha256-checked; no `docker pull`). They are cached in
  `out/cache/agent-zero`, so later builds reuse them offline.
- `STICKLLM_A0_BUNDLE=0 ./scripts/build.sh` builds without the bundle (the
  stick then downloads Agent Zero on Install, as in 0.5.x).
- The build fails if the ISO lacks `/stickllm/agent-zero/bundle.json` when the
  bundle is on.
- `firmware-amd-graphics` is installed explicitly; the build warns if the
  Polaris (RX 570) firmware is missing.

## ISO filename convention

| Era | Pattern | Example |
|-----|---------|---------|
| **v0.3.7+** (new ships) | `StickLLM-vX.Y.Z.iso` | `StickLLM-v0.3.7.iso` |
| Through **v0.3.6** (historical) | `stickllm-amd-rtx3090-v….hybrid.iso` | `stickllm-amd-rtx3090-v0.3.6.hybrid.iso` |

Default for current amd64 ships: **exactly** `StickLLM-vX.Y.Z.iso` — no `.hybrid`, no GPU/profile/arch segment. Add an arch/variant suffix only when shipping a distinct platform later (e.g. `StickLLM-vX.Y.Z-arm64.iso`). Do **not** rename or rewrite already-shipped artifacts (v0.3.6 and earlier stay under their old names/checksums).

## Host requirements

- **Docker** (required for live-build / llama compile)
- Bash (Git Bash on Windows, or Linux/macOS)
- **~40 GB** free disk
- Network (Debian packages, CUDA devel image, GGUF download)

WSL2 Ubuntu is optional. On Windows the preferred path is **Git Bash + Docker Desktop**.

## What the ISO contains

- Debian Bookworm live (UEFI hybrid)
- Proprietary NVIDIA driver stack for RTX 3090
- `/opt/stickllm/bin/llama-server` (CUDA) + `llama-server-vulkan` + `llama-server-cpu`
- Mesa Vulkan drivers / loader for AMD/Intel
- Bundled default model: Spark X2.6 4B Q8_0 from v0.8.16 (Qwen2.5-7B Q4_K_M through v0.8.15; 3B + 7B class through v0.3.8). Build refuses a default whose manifest row is not `verified`; see [CHANGE-DEFAULT-MODEL.md](CHANGE-DEFAULT-MODEL.md)
- Chat UI on `:80`, llama on loopback `:8080`
- Default boot: **ephemeral** (`nopersistence`)

## Timing (rough)

| Step | Time |
|---|---|
| Model download | 5–30 min (bandwidth) |
| llama-server CUDA compile | 15–40 min |
| live-build ISO | 30–90 min |
| Output ISO size | ~6–8 GB class |

## Windows note

If Ubuntu WSL is broken, do not repair it just for StickLLM — use Git Bash:

`"C:\Program Files\Git\bin\bash.exe" -lc "./scripts/build.sh --kind lab"`

`live-build` **must** run on a Docker named volume (`stickllm-lb-work`), not on a
OneDrive/NTFS bind mount. `scripts/build.sh` already does this. Building on the
Windows filesystem fails during debootstrap with
`Tried to extract package, but file already exists`.
