# Licence texts for bundled model weights

Verbatim licence files for model weights StickLLM bakes into the ISO. The index of all third-party components is [../THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

| File | What | Source |
|---|---|---|
| `Spark-X2.6-4B-GGUF-LICENSE.txt` | Apache-2.0 text, "Copyright 2026 XHToken", for the baked default model | `LICENSE` in https://huggingface.co/XHToken/Spark-X2.6-4B-GGUF (11,338 B, SHA-256 `525c465ab952779d2d360a9ff36f7f49ae018a23d80302ff839a850a77784c36`, fetched 2026-12-04). Do not edit. |
| `Spark-X2.6-4B-GGUF-SOURCE.txt` | Source repo, copyright holder, licence and "unmodified" statement | Written by StickLLM from the model card and `LICENSE`. |

`scripts/lib/docker-build-live.sh` checks the licence hash and installs both files next to the model (`/opt/stickllm/models/appagent/`) and into the UI (`/opt/stickllm/ui/licenses/`). Changing the default model: add its licence here and update the build check ([../docs/CHANGE-DEFAULT-MODEL.md](../docs/CHANGE-DEFAULT-MODEL.md)).
