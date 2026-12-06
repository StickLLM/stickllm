# Changing the default (baked) model: runbook

Use this every time the model that ships on the ISO and loads at first setup changes. It was written for the 0.8.16 switch from Qwen2.5-7B Instruct Q4_K_M to **Spark X2.6 4B Q8_0** (`spark-x26-4b-q8`) and is checked against that change. The default is **manifest-driven**: `config/models/catalog.toml` is the one place that names it (`base_model_id`), and the control service, kiosk and build read it from there. The steps below are everything that still has to move with it.

**Update-the-doc rule.** If you change a default model and find a place this list did not cover, or a step was wrong, fix this document in the same commit. A change is not done until the checklist matches what you actually touched. After every change run the discovery grep at the end and add anything new it finds.

Current default: `spark-x26-4b-q8`, file `Spark-X2.6-4B-Q8_0.gguf`, `XHToken/Spark-X2.6-4B-GGUF`, Apache-2.0, 4,375,021,824 B, in tree for v0.8.16 (not in any ISO yet). Previous default: `qwen25-7b-q4km` (two split files, 4,683,073,632 B), shipped through v0.8.15.

## 0. Verification gate (a model may only become the default if it is verified)

A model is eligible to be the default **only after verification is recorded in the manifest**. This is enforced, not advisory:

1. The `[[model]]` row for `base_model_id` in `config/models/catalog.toml` must have `verified = true` plus `verified_date` (YYYY-MM-DD), `verified_tester`, `verified_hardware` (list), `verified_checks` (list) and `verified_evidence` (where the evidence lives).
2. `scripts/lib/docker-build-live.sh` runs a gate (embedded Python, heredoc `PYV`) and **fails the ISO build** if the default row lacks any of those or `verified` is not `true`. `tests/test_default_model_verified.py` tests that gate, including that pointing `base_model_id` at an unverified model fails.
3. The UI shows the Verified label from that record, nothing is hard coded: first-run setup (name, size, Verified, date, hardware, tester, checks), the model catalog rows and detail, Settings > Model load settings > Default model, and Settings > About > Default model. Remove or set `verified = false` and the label disappears and the setup prompt says "Not verified in the manifest".

**Minimum verification checklist** (all must be done on the exact file/quant being shipped, same SHA-256):

| # | Check | Pass criterion |
|---|---|---|
| V1 | Smallest advertised GPU (8 GB) | Loads with the planner's full offload at the default context; no OOM or fallback |
| V2 | Largest common tier you claim (currently 24 GB RTX 3090) | Loads, answers |
| V3 | Agent Zero loop test: new Work chat, "Reply with PHONE OK", three fresh chats | `response` item each time, no tool loop (at most one tool call), turn ends |
| V4 | Tool use | Agent Zero tool call (browser/search) completes and the answer uses the result |
| V5 | Plain chat | Direct chat answers coherently, stops cleanly (stop tokens/template correct) |
| V6 | Speed recorded | tokens/s generation and prompt, time to first token on the 8 GB card |
| V7 | License and hosting recorded | License id, repo, SHA-256, size |
| V8 | llama.cpp compatibility recorded | Needs a custom llama.cpp build? Minimum upstream build for this arch? Decision written down (see section 2, "llama.cpp") |

**Where the evidence lives:** `docs/evidence/<default-model-id>.md` (current: [evidence/default-model-spark-x26.md](evidence/default-model-spark-x26.md)), named in `verified_evidence`, plus the ISS entry (ISS-177 / ISS-179 for Spark). Put raw run transcripts and numbers there, and list what was **not** verified. The tester and date in the manifest must match the evidence file. Do not set `verified = true` on someone else's behalf or from memory.

## 1. Decisions to get before touching files

- Model, quant and **exact file**; one file or split parts (the build expects one baked default file; a split model needs the loops restored in `build.sh` and `docker-build-live.sh`).
- License and who hosts the file (single-source Hugging Face dependency? mirror?).
- Does it need a **custom llama.cpp build**, or a minimum upstream build? (MTP/custom builds are out of scope unless decided: ISS-180.)
- Behaviour on larger cards: is the new default also the setup choice on 12/16/24/32 GB hosts, or does setup recommend the tier model (the probe recommends the highest-`quality_rank` pinned model that fits)? Currently: setup offers the baked default on every card; larger tier models stay optional "recommended" downloads. **Needs Nink's confirmation.**
- Image-size effect (baked bytes change the ISO and flash-time Data fit).
- Verification (section 0) done, with evidence file.

## 2. Audit checklist (every place the default is referenced)

Tick each in the commit message or the ISS entry. "How" is what changed for the Qwen2.5-7B to Spark switch.

### Manifest and catalog
- [ ] `config/models/catalog.toml`: `base_model_id`, `base_model_target_id`; new `[[model]]` row (`id`, `name`, `tier`, `quality_rank`, `approx_size_gb` in GiB-ish like the other rows, `min_vram_gb`, `hf_repo`, `hf_files`, `sha256`, `vision`, `license`, `verified*`, `notes`); old default's notes (no longer baked, why); `[[tier]]` entries lists (`vram_8gb` etc.); make sure `quality_rank` places it correctly (probe picks the highest rank that fits). Every key must be on its own line (a glued `id = ...name = ...` once broke the parse; test `test_every_catalog_row_parses_cleanly`).
- [ ] `config/profiles/amd-rtx3090.toml` `[model]` block and `overlay/etc/stickllm/profile.toml` (id, filename, repo, size, sha).
- [ ] `overlay/etc/stickllm/default-model.env`: `STICKLLM_MODEL`, `STICKLLM_MODEL_ID`, `STICKLLM_MODEL_NAME`.
- [ ] `overlay/usr/local/share/stickllm/verified.json`: add the file's SHA-256 (drives the trust label); keep old entries so a downloaded old model still shows verified.

### Build chain and download
- [ ] `scripts/build.sh`: `BASE_GGUF_*`, `BASE_SHA_*`, `BASE_HF_REPO`, fetch loop, sha check (single vs split).
- [ ] `scripts/lib/docker-build-live.sh`: `AA_GGUF_*`/`AA_SHA_*`, the refusal of old baked files, the verified-default gate, `grep base_model_id`.
- [ ] `live-build/hooks/normal/0100-stickllm-setup.hook.chroot`: asserts the baked file and `default-model.env` contents.
- [ ] `scripts/download-model.sh` and `stickllm-download-model`: legacy bake set (check whether still used), `max(pinned, key=quality_rank)` selection.
- [ ] `scripts/lib/bake-speech.sh` and other comments naming the old model.
- [ ] `models/README.md` (what the build host fetches; models are gitignored).

### Control service and runtime
- [ ] `overlay/usr/local/bin/stickllm-control`: `BAKED_BASE`, `BAKED_BASE_ID`; Delete protection (path under `/opt/stickllm/models/` and the id); `catalog_files` covers the baked names; `parse_catalog()` parses new manifest keys (`license`, `verified*`); `enrich_models()` sets `is_default`; error texts. Legacy `BAKED_3B/4B/7B` constants and `qwen25-7b-q5km` special cases are dead code from older ships: leave unless you are cleaning up.
- [ ] `stickllm-model-probe`: hard-coded fallback `best`; tier pick logic; `stickllm-bootstatus` model file listing and the cold-load wait text.
- [ ] Agent Zero / app agent: `stickllm-appagent`, `stickllm-appagent-llm` (+ `.service`), `stickllm_appagent/core.py` NoModel message, Agent Zero provider config (it points at the local llama-server, not at a model name; confirm no model name is pinned in the A0 settings the control writes).
- [ ] Legacy scripts still naming old paths: `stickllm-status`, `stickllm-local-chat` (Qwen2.5 Q5/3B fallbacks, not the default path).

### llama.cpp (engine and planner)
- [ ] **Custom build or minimum build:** read the model card. Spark X2.6 needs native `spark2_5` support, upstream `b10828` or later; the baked CUDA `llama-server` is `b12617`, so stock is enough. The Vulkan and CPU binaries print `build 1` (commits `afe77e1`, `f477f79`): Vulkan verified loading it on the lab stick; **the CPU fallback was not tested**. If a model needs a custom build (for example Spark's MTP build, ISS-180): **record the decision here and in the ISS entry** (stock vs custom, binary name, pinning, About row). Default decision for Spark X2.6: stock llama.cpp, MTP off.
- [ ] Planner profile: does the arch need an entry in `gguf_arch_dims` (sliding window or hybrid)? `SWA_FULL_LAYER_DIVISOR` for Spark (`spark2_5`: 3). Measure KV per token on the stick (VRAM at two contexts, `docs/hotfix-iss179-ctx.diff`, ISS-179) and compare with the planner; recalibrate before shipping.
- [ ] KV type and context defaults (`q8_0`, slider max = planner max, 64K+ fits on 8 GB for Spark); `-ngl`/offload plan; context presets. **Default context is 64K** (`LLAMA_CTX_DEFAULT` in `stickllm-control`, `DEFAULT_CTX` / Balanced preset / `#ctx` slider value in both `app.js` and `index.html` twins); **CPU-only default is the 32K floor** (`LLAMA_CTX_DEFAULT_CPU`, `defaultCtx()`). Re-run the planner at 4, 6, 8, 12 and 24 GB and CPU for the new model (`tests/test_default_ctx_license_dm1.py`): it must cap, never refuse above the floor and never pick an unusable CPU default.
- [ ] Chat template and stop tokens: the GGUF carries the template (Spark: `enable_thinking`, `reasoning_effort` high/low; default sampling temp 1.0, top_p 0.95, top_k off). Confirm llama-server `--jinja` handling and that stop tokens end a turn (V5). Thinking effort changes output length; Agent Zero tool-call parsing must tolerate it (V3, V4).

### Tiers and hardware
- [ ] Tier table in `catalog.toml` and `docs/MODELS.md`, `docs/HARDWARE.md`: 8 GB default; 12/16/24/32/dual-24 recommends stay unless a decision says otherwise. Note the VRAM/context estimate for the new default.
- [ ] Probe behaviour on the biggest card still recommends the tier model; the wizard offers the baked default regardless (decision in section 1).

### First boot and kiosk UI
- [ ] First-run setup step `STEP_MODEL` in `overlay/opt/stickllm/ui/app.js` (and the `ui/` twin): asks "Load the default model?", shows name, size, Verified record (from the manifest), a note that it can be changed in Settings or Models, **Skip** or **Load it**, then calls `model_activate`. Fallback constants `STARTER_MODEL_ID` / `STARTER_MODEL_NAME` (only used before the catalog loads).
- [ ] Model catalog rows and detail (`verifiedPill`), Settings default-model row (`advDefaultModel`), About row (`aboutModel`) in `overlay/opt/stickllm/ui/index.html`; App agent text in `index.html`; toast text in `app.js`.
- [ ] `overlay/opt/stickllm/ui/` and `ui/` are twins: keep `ui/index.html` identical and mirror the JS changes (`ui/app.js` has drifted from the overlay copy; verify with the tests). `ui/mockup*` folders are historical, do not edit.
- [ ] About tab llama.cpp version row (ISS-176) if the engine or its pin changes.

### Web search and tools
- [ ] Web search/tool settings do not name the model; confirm nothing in `stickllm-control` search settings or Agent Zero tool config pins a model id.

### Size, storage and fit
- [ ] Baked bytes change the ISO and as-flashed Data total: update `plans/v0.8.16-ab-layout-and-updates.md` section 2 inputs (Spark 4.07 GiB vs Qwen 4.36 GiB: as-flashed Data about 7.3 GiB vs 7.6 GiB, still inside the 12 GiB flash-time size; the post-grow 64 GB minimum and the 11.4 GiB pre-load gate are unchanged because the model copy term is 0).
- [ ] Model download size is not the ISO size: the baked file is part of the ISO (Spark 4.375 GB replaces 4.68 GB, the ISO is about 0.3 GB smaller); optional downloads land in Data and need free space (pinned sizes in the catalog).
- [ ] `docs/MODELS.md` image table, `docs/HARDWARE.md`, `README.md`, `FEATURES.md`, `docs/MAINTAINER.md`, `docs/BUILD.md`.

### Docs, issues, release notes
- [ ] ISSUES.md (ISS id, status vocabulary), `docs/NEXT-<next>.md` Must-bake row, CHANGELOG Unreleased bullet (see `record-agreed-fixes.mdc`).
- [ ] `docs/CHANGE-DEFAULT-MODEL.md` (this file): current default line, anything you learned.
- [ ] Evidence file under `docs/evidence/`.

### Tests
- [ ] `tests/test_model_4b_catalog.py` (default row, hashes, probe tiers, installed/protected/running, HF search mapping).
- [ ] `tests/test_default_model_verified.py` (verified record, build gate, `is_default`, build-chain consistency, wizard text and Verified labels, runbook exists).
- [ ] `tests/test_appagent.py`, `tests/test_v056_models.py`, `tests/test_v067_version.py`, `tests/test_v068_version.py` (names of the default).
- [ ] `tests/test_ctx_honour_iss179.py` if the planner profile for the arch changed.

### License and attribution
- [ ] `license` in the manifest row; confirm the model card license text (Apache-2.0 for Spark X2.6) and read the repo's `LICENSE` and any `NOTICE` file.
- [ ] **Apache-2.0 (or other attribution licence) steps, with the concrete locations:** (1) copy the upstream `LICENSE` verbatim to `licenses/<model>-LICENSE.txt` and record its SHA-256; (2) write `licenses/<model>-SOURCE.txt` (repo link, copyright holder exactly as the licence states it, licence, **changes: none** or the changes made, GGUF SHA-256); (3) add a section to `THIRD_PARTY_NOTICES.md` (shipped in the ISO as `/opt/stickllm/ui/THIRD_PARTY_NOTICES.md`, served at `/THIRD_PARTY_NOTICES.md`; About links to it) and update the `README.md` licence paragraph; (4) `scripts/lib/docker-build-live.sh` verifies the licence hash and installs both files next to the model (`/opt/stickllm/models/appagent/`) and into `/opt/stickllm/ui/licenses/`; (5) update `licenses/README.md`; (6) `tests/test_default_ctx_license_dm1.py`. State only what the model card and licence say; do not invent claims. If the licence needs a NOTICE file, ship it too.
- [ ] Note the hosting source and that there is a single-repo dependency (no mirror).
- [ ] Do not bake or redistribute a model whose license forbids it; record the check.

## 3. Verification list

**Offline (every change):**
1. `bash -n` on `scripts/build.sh`, `scripts/lib/docker-build-live.sh`, the hook, `stickllm-bootstatus`, `stickllm-appagent-llm`.
2. `python -m py_compile` on `stickllm-control`; `node --check` on `app.js` (overlay and `ui/`).
3. `pytest` the files in the Tests section; compare the failing set with a baseline (a clean `git worktree` of HEAD): on Windows many tests need a `fcntl` stub and `PYTHONUTF8=1`.
4. Run the build gate against the catalog (the test does this).
5. Discovery grep (below) returns nothing unexpected.

**Stick (after an ISO is built; never flash without Nink's approval):**
1. Flash, boot, run first setup: the prompt names the model, size and the Verified record; Skip leaves the model unloaded; Load it loads it.
2. **Activate** through the kiosk (not a manual `llama-server`): `ctx_requested` equals `ctx_applied` when it fits; `model.env` `STICKLLM_CTX_SIZE` matches.
3. `/props` `n_ctx` equals the requested context; process args show the expected `-ngl`, `--ctx-size`, `--cache-type-k`.
4. VRAM used (idle and after a long prompt) from the vram query; compare with the planner estimate.
5. Agent loop test V3 (PHONE OK x3, fresh chats), tool test V4, chat test V5.
6. tokens/s on a short and a long prompt (V6).
7. Settings > Default model and About > Default model show the name and Verified; the Models catalog row shows Verified; the model cannot be deleted from the UI.
8. Reboot: the default still loads when chosen; the baked file's SHA-256 equals the manifest.
9. Update the evidence file with the results; adjust `verified*` if anything fails.

**Discovery grep** (run from the repo root, review every hit):

```bash
rg -n -i "<old-model-id>|<old-file-stem>|<old model name>" overlay scripts config live-build ui docs README.md FEATURES.md models tests
```

Hits in historical docs (`docs/NEXT-0.8.x.md`, CHANGELOG of shipped versions, `ui/mockup*`) are expected and are not edited.

## 4. History

| Date | Change | Notes |
|---|---|---|
| 2026-12-04 | Qwen2.5-7B Q4_K_M to Spark X2.6 4B Q8_0 (v0.8.16, ISS-177 / DM1) | Verified by Nink on 8 GB RX 580 and 24 GB RTX 3090; MTP custom llama.cpp deliberately off (ISS-180); decisions 2026-12-04: baked Spark on all cards, default context 64K (CPU 32K), Apache-2.0 attribution shipped, CPU fallback runs very slowly (not tested); remaining open items in ISS-177 |
