# StickLLM model assets (build host)

These files are fetched by `scripts/build.sh` and baked into the ISO. They are
gitignored; do not commit GGUF weights.

## Baked default (0.8.16+)

| File | Role |
|------|------|
| `appagent/Spark-X2.6-4B-Q8_0.gguf` | Base chat / app-agent model (single file, 4,375,021,824 B) |

Catalog id: `spark-x26-4b-q8` (`XHToken/Spark-X2.6-4B-GGUF`, Apache-2.0). Approx **4.1 GiB**
on the stick; Verified record in `config/models/catalog.toml`. To change the default
again follow `docs/CHANGE-DEFAULT-MODEL.md`. Through v0.8.15 the baked default was
Qwen2.5-7B Instruct Q4_K_M (`qwen25-7b-q4km`, two split files); it is now an optional
catalog download.

Qwen3.5-4B is no longer baked; it remains an optional catalog download only
(not Open default). Larger VRAM tier recommends (12 / 16 / 24 / 32 / dual-24 GB)
are download-only pins in `config/models/catalog.toml` — see `docs/MODELS.md`.
