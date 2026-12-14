# StickLLM Issues Log

Lightweight product/bug log (same spirit as [FEATURES.md](FEATURES.md)). Not a GitHub Issues mirror.

**Current ship:** **v0.8.29** (N) · N-1 **v0.8.18** · bake list [docs/NEXT-0.8.29.md](docs/NEXT-0.8.29.md).

**How to add an entry**
1. Pick the next `ISS-NNN` ID.
2. Put new open items at the top of **Open**.
3. Fill: ID, date, mode (Local / Term / Server / all), status, summary, notes/repro.
4. When fixed, move to **Closed** (or set status Closed) with a one-line resolution.

---

## Open

### ISS-302 — Desktop Update Admin: Break-glass + Stick update channel (UABG1 + LABURL1)

| | |
|---|---|
| **Date** | 2026-12-14 |
| **Mode** | Maintainer tool (Update Admin on main worktree) |
| **Status** | In tree → no ISO bake (host tool) — merged to main |
| **Short id** | UABG1 / LABURL1 |
| **Problem** | Desktop Admin (`stickllm-main-wt`) had no Break-glass panel and no way to flip a stick's `update-url` to lab; operators used CLI/PS1 only. |
| **Fix** | Port UABG1 Break-glass (same `read_seed` + `stickllm_break_glass` / `sign-break-glass.py` process) and a **Stick update channel** panel that runs `scripts/lab/stick-set-lab-update-url.ps1` with UI-typed F10 password (`-PasswordFile`, wiped; never logged). ≤0.8.24 PasswordSudo; ≥0.8.25 BreakGlass grant. Tests: `tests/test_update_admin_break_glass.py`. |
| **Launch** | Desktop → Update Admin (on `main`). |


### ISS-356 — A0 “step 6” ~1 min after OTA with vault kept (A0OTA6)

| | |
|---|---|
| **Date** | 2026-12-14 |
| **Mode** | Agent Zero / A/B lab OTA |
| **Status** | Open — observe / decide (not agreed fix) |
| **Short id** | A0OTA6 |
| **Found by** | Nink on lab stick `10.0.0.165` after **0.8.24 → 0.8.29** lab update (vault kept) |
| **Observation** | First boot after the update, Agent Zero showed **step 6** setup for ~**1 minute**, then loaded fine. Nink earlier wanted A0 already set up on Data so no setup runs after update. |
| **Code check** | Step 6 is `phase=health` — *“waiting for Agent Zero to answer”* — armed only **after** `docker run` succeeds (`stickllm-agent`, ISS-088). It is **not** first-boot unpack/`docker load` (steps 1–2). A0PRE1 pre-seeds Data so those install steps are skipped; it does **not** remove the cold-start HTTP readiness wait. A/B OTA keeps Data/vault; OS slot flips and A0 must `docker run` + answer on `:5099` again. |
| **Verdict** | **Expected** after an A/B update (~1 min readiness), not a failed pre-seed. Only reopen as a product fix if Nink wants quieter UX (e.g. “Starting…” without step 6) or a faster warm path. |
| **Related** | A0PRE1 / ISS-330; ISS-088; lab OTA pass on same stick (ISS-354 Lab). |

### ISS-355 — Updates must say Reboot to update after install (UPREB1)

| | |
|---|---|
| **Date** | 2026-12-14 |
| **Mode** | Kiosk About → Updates / A/B OTA |
| **Status** | Open — Agreed → implement → bake next |
| **Short id** | UPREB1 |
| **Found by** | Nink on lab stick `10.0.0.165` after lab OTA to **0.8.29** |
| **Problem** | After the update was written to the inactive slot, About still showed **0.8.24** and Updates still offered **Install**. Nothing on screen clearly said a reboot was required to switch over. |
| **Cause (cross-check)** | Successful `install()` ends in **`state=trial`**, **`reboot_required=true`**, `version=<new>` with message *“Update X is installed. Restart to finish…”* (`stickllm_updater.py`). The running OS (and About version from `stickllm.json`) stays on the old slot until reboot — that part is correct. UI gaps: (1) `updPaint` only weakly falls back to “Restart to finish the update.” and does not force a clear **Reboot to update** + waiting version; (2) **Install stays visible for `available`/`staged`** — a post-install **Check** while still on the old version re-`evaluate`s as available (new > running) and can **overwrite** the trial/reboot status, re-showing Install; (3) no **Reboot now** control on Updates (gateway already allows `/api/system/power` `action=reboot`). `staged` alone is *not* reboot-needed (tar ready); reboot-needed is **`trial` + `reboot_required`** (slot written). |
| **Fix (planned)** | When reboot is needed: show **Reboot to update**, name the waiting version, **hide Install**, add **Reboot now** (same power API). Do not let Check replace a pending trial/reboot_required with `available`. Align Settings → System paint. Related: USTAT1 / ULOC1 / UPB1. Short id **UPREB1**. |

### ISS-354 — Lab update-url helper for older sticks (LABURL1)

| | |
|---|---|
| **Date** | 2026-12-14 |
| **Mode** | Lab / Update Admin ops |
| **Status** | In tree → no ISO bake (host script) |
| **Short id** | LABURL1 |
| **Problem** | Older sticks on stable cannot see lab publishes (e.g. 0.8.24 → lab 0.8.29) without reflash; About on 0.8.24 has no channel picker (CHAN1 later). Break-glass grants are not in Desktop/main Update Admin. |
| **Fix** | `scripts/lab/stick-set-lab-update-url.ps1` (+ `D:\stickllm-build\` copy): Show / SetLab / SetProd for `/mnt/stickllm-data/stickllm/update-url` → lab manifest. Auto: PasswordSudo (F10) for ≤0.8.24; BreakGlass grant for ≥0.8.25. `-SelfTest` mock ssh. Durable note: coordinator `workflows/lab-update-test-older-stick.md`. |
| **Bugs fixed (same day)** | (1) password must not share `bash -s` stdin; (2) no empty PS argv for `-p ''`; (3) never `sudo -n` with `-S`. |
| **Lab** | Nink SetLab on 10.0.0.165 (0.8.24) → updating. **PASS (2026-12-14 America/Toronto):** 0.8.24 → **0.8.29** lab channel; vault kept; A0 step 6 ~1 min then OK (ISS-356); Check → Current Version; model load + reboot stayed on 0.8.29. |
| **Stable** | Nink production stick **PASS (2026-12-14 America/Toronto):** **0.8.25 → 0.8.29** via stable channel; stayed on **0.8.29**. First Check showed Current Version only because vault was corrupt (no WiFi); after vault/WiFi restored, Check offered 0.8.29 and OTA completed. |

### ISS-353 — A0 under qwengine BadRequestError (A0TOPK1) — CONFIRMED LIVE

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Agent Zero / qwengine |
| **Status** | In tree + lab stick → bake next (no rebake) — **CONFIRMED LIVE** Nink 10:15pm ET “WORKED !!!” |
| **Short id** | A0TOPK1 |
| **Problem** | Nink 9:47–10:10pm ET: A0 BadRequest under qwengine; Direct Chat fine/fast. |
| **Capture 10:10pm** | A0 hits relay `172.30.0.1:8080`. Wire keys: `chat_template_kwargs, enable_thinking, messages, model, n, parallel_tool_calls, reasoning_effort, stream, top_k`. Rejected: **`reasoning_effort: false` (bool)**. 400: `{"message":"reasoning_effort must be a string or null","param":"reasoning_effort","type":"invalid_request_error"}`. |
| **Cause** | LiteLLM maps preset `"off"` → bool `false`; A0 bypasses gateway. Also need int `top_k`≤20 + full accept-set sanitize. |
| **Fix (in tree + lab)** | Bridge relay logs raw body then sanitizes: drop non-string `reasoning_effort`, int-clamp `top_k`, `n=1`, `parallel_tool_calls`, tool_choice/strict/name/repetition_penalty/…; stop seeding `reasoning_effort` in kwargs/presets. Tip `39f9c990` installed via `a0-qwen-a0-capture.ps1`. |
| **Lab proof** | Nink 10:15pm ET: A0 chat works on qwengine lab twin after tip install. Scripts: `a0-qwen-diag.ps1`, `a0-qwen-topk-override.ps1` (`OVERRIDE_OK`), `a0-qwen-a0-capture.ps1`, `a0-qwen-a0-pull.ps1`. **Chat naming/utility:** not confirmed this turn — do not claim. |
| **Tests** | `test_iss353_a0_topk_qwengine.py`, `test_iss353_a0_relay_sanitize.py` (replays 10:10 body). |

### ISS-352 — qwengine Reload leaves footer stuck at “loading 1%” (QWLOAD1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Models / qwengine |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | QWLOAD1 |
| **Problem** | Nink 9:45pm ET: changed context on Qwen card, Load via Models — engine reloaded at new ctx, but bottom status bar stayed **“loading 1%”** (“we have seen this before”). |
| **Earlier fix (quote)** | **ISS-308 / WARM1** — load bar stuck ~92% after autoload because UI keyed “loaded” off warmup; tip commits `3e0a5e95`…`3226d350` (CHANGELOG: model counts as loaded when `/health` 200 + `/v1/models`). Related UI: `7fe7b915` (stuck 92% → indeterminate pulse). **ISS-211 / LF1** (`b2eba676`) cleared sticky “Load failed”. None covered qwengine Reload. |
| **Cause** | `loadFinishedOk` has Strata/NInfer completion branches; **qwengine missing**. Catalog id is `base`/`abliterated` while `connect.model_id` is pin `qwen4-35b-a3b`, so the poll never called `finishLoadSuccess`. Footer stayed at `beginModelLoadUi`’s fake **1%**. Also qwengine was outside `expMode`, so llama-down looked like a crash / no progress. |
| **Fix (in tree)** | `qwengineLoadActive` + NInfer-parity `loadFinishedOk` (settle + `llama_ok` clears bar); include qwengine in `expMode`; Config Test Load calls `loadQwengineModel`. |
| **Tests** | `tests/test_iss352_qwengine_load_bar.js` (+ `qwengine_ui.test.js` asserts). **Live footer clear: no proof this turn.** |

### ISS-351 — System Monitor under qwengine shows no ctx / tok/s (MONQWTOK1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | System Monitor / qwengine |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | MONQWTOK1 |
| **Problem** | Nink 9:40pm ET: after MONQW1 name fix, Monitor still shows model but **no context size and no tok/s** under qwengine. |
| **Cause** | Monitor `llama_live` reads llama.cpp `/metrics` + `/props` (and Strata JSON `/metrics`). qwengine exposes `/health` only — no Prometheus rates and no `n_ctx`. MONQW1 only fixed the name via `model.env` / unit recognition. |
| **Fix (in tree)** | Fallback: `n_ctx` from `model.env` / active-engine; tok/s from gateway-written `/run/stickllm/last-engine-timings.json`. Gateway records OpenAI `timings` when present, else derives gen tok/s from `usage.completion_tokens` / wall elapsed (`source=gateway_usage`). |
| **Tests** | `tests/test_iss350_qwengine_monitor_config.py` (ctx + last_gen_tok_s fallback; gateway source contract). **Live Monitor UI: no proof this turn.** |

### ISS-350 — Qwen Config/Advanced blank instead of current effective values (QWCFG1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Models Config / Advanced / qwengine |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | QWCFG1 |
| **Problem** | Nink 9:40pm ET: Qwen model card appeared, but he will not change settings because the card does **not show live/current values** (ctx, temp, top_p, top_k, rep, max tokens, thinking, KV). |
| **Cause** | Config fills only saved `load_settings` (often empty). `ctx_status` used llama `/props` for loaded ctx (missing on qwengine). Sample defaults were GGUF/Qwen3.5-only — Qwen4/qwengine names got none. Advanced stayed on stale localStorage / llama defaults (top_k 40). |
| **Fix (in tree)** | `load_settings_get` returns `effective` + `effective_sources` (saved › live ctx › defaults). Qwen4/qwengine sample defaults; `ctx_status` falls back to `model.env`. UI fills blanks from effective and syncs Advanced; KV labelled engine (`k8v8`). |
| **Tests** | `test_iss350_qwengine_monitor_config.py` + `qwengine_ui.test.js` effective asserts. **Live Config screenshot: no proof this turn.** |

### ISS-349 — qwengine sticky Load/Reload fell through to GGUF activate (QWMOD1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Models / qwengine |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | QWMOD1 (sticky activate) |
| **Problem** | Nink 21:38 ET: “note a model card did appear to change configs for the qwenengine models after it loaded” (appear/not unclear). List `data-load` already called `loadQwengineModel`; sticky **Load model / Reload with these settings** (`#activate`) only branched Strata/NInfer — qwengine fell through to GGUF `model_activate`. |
| **Fix (in tree)** | `#activate` → `loadQwengineModel` when `activeEngine === qwengine`. Config Save also syncs `settings.ctx` into Advanced `#ctx` so Reload uses the Config context. |
| **Tests** | `tests/qwengine_ui.test.js` sticky-route + ctx-sync asserts |

### ISS-348 — Agent Zero broken under qwengine while Direct Chat works (A0QW1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Agent Zero / qwengine |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | A0QW1 |
| **Problem** | Nink 21:03 ET: qwengine loaded; **Direct Chat works**, **Agent Zero does not**. Diag 21:37 ET (`a0-qwen-diag-output.txt`). |
| **Cause (diag-confirmed)** | (1) **A0 container missing** (`container_id=NONE`) while `stickllm-agent` reports active — A0 cannot answer. Journal still has A0SUP1 supervisord `/var/run` failures from 20:22. (2) **Stick control lacks sync-model on qwengine** (`activate_has_sync_model= False`, `set_default_qw_has_sync_model= False`) — A0QW1 product gap vs NInfer. (3) **Thinking-only empty `content`**: A0-shaped call `chat1_content_len= 0` / `chat1_has_reasoning=1`; log `completion=16 reasoning=16`. Direct Chat remaps via gateway; A0 reads `content` only. |
| **Also in diag (not primary)** | `top_k=40` → 400 `top_k must be in [0,20]` (A0 bypasses gateway clamp; A0 presets omit top_k). Tools stub **OK** (`chat3_content_preview= 'Hi there!'`). Ctx **OK** (65536). Stale GGUF name → 404 (class proven; settings unread because container down). |
| **Fix (in tree)** | Spawn `sync-model` after qwengine Load/Set-default; under qwengine disable thinking on A0 chat+util kwargs/presets; lab hotfix `a0-qwen-hotfix.ps1` (start A0 + sync + prove). |
| **Tests** | activate/set-default sync-model Popen; agent merge/preset thinking-off when engine=qwengine |

### ISS-347 — Qwen weights must use Models page (not Experimental Download) (QWDEST1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Models download / Experimental |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | QWDEST1 |
| **Problem** | Nink (20:31–20:36 ET): Experimental Model Install is Confirm-only (“I cant choose where it goes”); ~47 GB filled STICKLLM-DATA and starved Agent Zero. He had already asked (2026-12-12 direction / items 51+53) that Qwen weights use the **Models page** like every other model — not a separate Experimental download. |
| **Cause** | QW1 left Experimental `Model: base/abliterated` buttons. QWLIST1/QWDL1 partially wired Models rows + per-file helper but left Experimental Confirm-only. A first QWDEST1 pass auto-picked a host SSD (assumed it exists) — rejected. |
| **Fix (in tree)** | Items **51 + 53 IN**: download only via Models page after Change… (explicit `dest`); `list_models_download_targets` enumerates whatever is mounted/mountable (DATA/USB/SATA/none — never invents a host SSD); A0 reserve on DATA; refuse clearly if nothing fits / no dest. Experimental Model buttons redirect to Models. Set default without weights so Models can list Download rows. Item 53 data-driven: each pin `[model.*]` declares `engines = qwengine` (or comma list); `catalog_rows` / UI show only rows that declare the active engine — adding a later compatible model is one pin entry, no code/name-list change. Same per-engine Models listing as Strata/NInfer/llama: `status` fills `qwengine_catalog` when active; UI `applyActiveEngineCatalog` swaps `lastCatalog` (refresh + download poll — poll no longer clobbers with GGUF). Lab-only: `scripts/lab/qw-models-root-ssd.ps1`. |
| **Tests** | `test_qwdest1_list_targets_*` (only DATA, DATA+USB, SATA, no extra, nothing fits); `test_control_model_download_location_and_free_space`; `test_catalog_engines_field_data_driven_second_entry`; `test_control_set_default_without_model_lists_models_page`; `tests/qwengine_ui.test.js` (`applyActiveEngineCatalog`) |

### ISS-346 — Bake must prove A0 starts from staged seed (:5099) (A0BOOT1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Bake / A/B assemble |
| **Status** | In tree → bake next (opt-in `A0_BAKE_BOOT_GATE=1`; no bake now) |
| **Short id** | A0BOOT1 |
| **Problem** | Lab twin shipped with a “valid” A0PRE1 seed that still could not start A0 (empty `overlay2/l`, missing usr-merge `/bin`, missing MiniLM, missing `/var/run`). Static gates caught some of this after the fact; nothing required a live `:5099` HTTP 200 from the staged seed before the image left the bake host. |
| **Fix (in tree, propose)** | `scripts/lib/a0_bake_boot_gate.sh`: copy seed with hardlink preservations, start temp dockerd on that data-root, run container with product entrypoint, require `http://127.0.0.1:5099/` **200**. Wired in `build-ab-image.sh` behind `A0_BAKE_BOOT_GATE=1` (default off until Nink GO). RCA: [docs/A0-CHAIN-RCA-0.8.29.md](docs/A0-CHAIN-RCA-0.8.29.md). **Do not bake now.** |

### ISS-345 — A0 container exit=2: supervisord /var/run missing (A0SUP1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Agent Zero start / container entrypoint |
| **Status** | In tree + lab stick → bake next (no rebake) |
| **Short id** | A0SUP1 |
| **Problem** | Lab 20:18–20:22: after MiniLM/space/A0BIN1 OK, container exits **2** in a restart loop. `a0-init` / dump: `Error: The directory named as part of the path /var/run/supervisord.pid does not exist` then `For help, use /usr/bin/supervisord -h`. Not OOM. |
| **Cause** | `initialize.sh` starts supervisord with `pidfile=/var/run/supervisord.pid` but `/var/run` is missing inside the container (often after `/per` overlay copy on A0PRE1 graph; same symlink-to-dir class as A0SYM1/A0BIN1 may also drop image `var/run`). |
| **Fix (in tree)** | `stickllm-agent-entrypoint`: `mkdir -p /run /var/run` (+ under `/per` so copy recreates), `pidfile=/tmp/supervisord.pid`, wrap `/usr/bin/supervisord` (and `/per`) so mkdir runs immediately before the real binary. Lab `a0-start-only.ps1` installs the patched entrypoint. |
| **Lab** | 20:27 America/Toronto: `entrypoint_has_a0sup1=7`, `a0_http=ok`, `START_OK`. |

### ISS-344 — A0 restart loop exits without saving container logs (A0EXIT1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Agent Zero start / lab diagnose |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | A0EXIT1 |
| **Problem** | Lab 17:51: after A0BIN1+A0ML1+free space OK, container starts (`plugins: stickllm_apps`) then `container exited; restarting in place` ×4 and stops. Post-mortem `docker logs` fails (`Cannot connect to the Docker daemon`) because dockerd/sock die with the unit — **no exit reason captured**. |
| **Cause** | Restart loop in `stickllm-agent` only printed host restart lines; did not dump `docker logs`/`inspect` to the journal before giving up. Lab repair/start scripts also sampled logs only *after* the wait loop. |
| **Fix (in tree)** | On loop stop (and corrupt-graph break): dump inspect + last **200** log lines to stderr/journal (`a0_dump_container_exit`). Lab `a0-start-only.ps1`: mid-wait `docker ps -a` / inspect / logs / dockerd journal / dmesg OOM / RAM+engine procs; keep dockerd for final capture. |
| **Lab** | Nink runs `D:\stickllm-build\a0-start-only.ps1` → `a0-start-output.txt` with the real traceback. |

### ISS-343 — A0 free-space refuse while qwengine download fills DATA (A0SPACE1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Agent Zero start / DATA free space |
| **Status** | In tree → bake next (no rebake) |
| **Short id** | A0SPACE1 |
| **Problem** | Lab 17:42: after MiniLM repair, agent logged `Not enough free space… (5.9 GB free; need about 8 GB)` / `Mount a drive for Agent Zero`; `:5099` down. Nink was re-downloading qwengine (~47 GB) onto **the same** STICKLLM-DATA (`models-dir` → `/mnt/stickllm-data/models`). |
| **Cause** | Start always calls `docker-dir` → `docker_root_or_explain` (not the “needs install” path). Hardcoded **8 GiB** was leftover from ISO-bundle unpack; A0PRE1 `ensure_seeded` only hardlinks/binds. Bash then prints generic `Mount a drive for Agent Zero` whenever `docker-dir` fails — same line as a true missing-drive case. Concurrent qwengine download on DATA dropped free to 5.9 GiB and tripped the floor. |
| **Fix (in tree)** | Delete `.broken.*` before measuring; when `seed_ready()` need = **1 GiB** headroom (else 8 GiB). Error text mentions pausing large downloads / Models › Change… to host SSD. Lab: `a0-start-only.ps1` (no model deletes). |
| **Later (product)** | Done as ISS-347 / QWDEST1 (Models-page download + A0 reserve on DATA; no auto drive). |

### ISS-342 — qwengine Set-default: model already downloaded, “not found” (QWLOC1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Experimental qwengine / Models data location |
| **Status** | In tree → bake next (low priority; no rebake) |
| **Short id** | QWLOC1 |
| **Problem** | Nink (lab stick, 17:34 ET): Qwen engine weights already downloaded; **Set default** failed with model-not-found / `qwengine model not downloaded`, so he re-downloaded. |
| **Cause** | Experimental → Model download often ran **without** Models › Change…, so `_qwengine_models_root` followed `vault_download_models_dir()` free-space ranking and **never sticky-pinned** that folder. Set-default / Load then looked only at the current pick — which can change after disk free-space shifts (host SSD vs DATA) — while weights stayed under the prior path. Same class of data-location mismatch as mount/seed path bugs; not a missing pin or incomplete DFlash2 layout. |
| **Fix (in tree)** | Always `set_preferred_models_dir` when a qwengine model download starts; Set-default / Load / status scan sticky + host SSD + DATA + last download progress dest via `_qwengine_resolve_installed` / `_qwengine_model_search_roots` and re-pin when recovered. Error includes `looked_in`. Tests: recover-from-other-root + download pins preferred. |
| **Notes** | Separate from A0 repair run. No rebake / sign / publish / tag. |

### ISS-341 — A0 exits: MiniLM not seeded offline (A0ML1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Agent Zero start / HF offline |
| **Status** | In tree → lab hotfix; bake next (no GO) |
| **Short id** | A0ML1 |
| **Problem** | After A0BIN1, container starts then exit-loops. Journal: transformers `OSError` can't reach huggingface.co / no cache; `MiniLM download failed…`; restart ×4; `:5099` never up. |
| **Cause** | A0PRE1 A/B (`STICKLLM_A0_SEED=0`) left MiniLM only on ISO9660 `/stickllm/agent-zero/minilm`; partitioned IMG has no that medium, and squashfs never got `agent-zero-minilm`. Lab 17:26: `squashfs_minilm=NO`, `MiniLM bundle missing…`. Empty cache + `HF_HUB_OFFLINE=1` → main container embed load fails → restart×4. |
| **Fix (live)** | Break-glass packs bake-cache MiniLM (sha256 `53aa5117…`), stages to stick, installs `/mnt/stickllm-data/stickllm/agent-zero/minilm` + seeds `ADDON/cache/hf`. |
| **Lab note (17:34–17:37 ET)** | (1) PowerShell `tar \| ssh` re-encodes binary → `tar: Skipping to next header`. Fixed: local `.tar` + `scp` + remote extract + sha256 abort. (2) Multi-line verify as ssh `-c` arg → `syntax error near unexpected token (` (CRLF/quoting). Fixed: LF-only stdin via `ssh … bash -s` (`Invoke-RemoteBashS`); same for redeem/final verify. Never pass multi-line remote scripts as one ssh argument. |
| **Fix (next bake)** | Always copy MiniLM into squashfs; stage onto Data in `build-ab-image.sh`; refuse bake if missing. |

### ISS-340 — A0 smoke: /bin/sh missing after successful reseed (A0BIN1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | A0 seed layer diffs / smoke |
| **Status** | In tree + lab hotfix ready → bake next (no GO; live seed repair first) |
| **Short id** | A0BIN1 |
| **Problem** | Lab 17:09: reseed `ok:true` mounts=23, `docker_l=23`, image ref `stickllm/agent-zero:v2.15`, then smoke `exec: "/bin/sh": stat /bin/sh: no such file or directory` (rc=125). |
| **Cause (confirmed 17:14 diag)** | Seed: `diff_bin_symlink_to_dir=0`, `paths_bin_sh=0`, `paths_usr_bin_sh=1`, `paths_usr_bin_bash=1`; only layer `64d21368…` has `usr/bin/sh→dash` + bash — **no** `diff/bin`. Same class as A0SYM1 (symlink-to-dir drop); bake gate only counted `overlay2/l`. |
| **Live fix** | Break-glass repair: create missing `bin`/`sbin`/`lib`/`lib64` → `usr/…` on seed layer(s) with shell, wipe `stickllm-docker`, restart agent. |
| **Proper fix** | Rebuild A0 data seed with current `copy_tree_preserving_hardlinks` + `assert_seed` A0BIN1 gate (`plan_usrmerge_symlinks`). **Needs new GO / rebake** (budget used). |

### ISS-339 — Update Admin needs Break-glass grant UI (UABG1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Mode** | Local / PC tooling |
| **Status** | In tree → no ISO bake (Update Admin host tool; PR #36) |
| **Summary** | Nink asked to mint break-glass grants from Update Admin (same app that signs updates), not only via CLI/PS1. |
| **Problem** | Break-glass signing lived only in `scripts/sign-break-glass.py` + lab PS1. Update Admin already holds the USB seed confirm/`read_seed` path for updates; operators had to leave that flow for grants. |
| **Fix** | Update Admin **Break-glass** panel + `/api/break-glass/sign`: stick-id, version, build-kind, action, TTL → signed `grant.json` via the same confirmed USB seed (no new signing wrapper; seed never stored/printed). Shows scp/redeem steps + lab one-shot PS1. Appends `%LOCALAPPDATA%\StickLLM\break-glass-grants.log` (stick-id, action, ttl, time, key_id only). Shared `normalize_root_shell_args` with the CLI. Tests: `tests/test_update_admin_break_glass.py`. |

### ISS-338 — Runtime reseed/ensure copies Docker device nodes with copy2 (A0DEV2)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Status** | In tree → bake next (lab stick still needs fresh break-glass after A0SYM1) |
| **Short id** | A0DEV2 |
| **Mode** | stickllm-agent ensure_seeded / reseed_corrupt_graph |
| **Problem** | After A0SYM1 repaired `a0-seed/overlay2/l` (23 links), agent started, `ensure-seeded` mounted 23 layers, then smoke failed and reseed quarantined `stickllm-docker`. Reseed then failed: `Errno 6 No such device or address` copying `a0-seed/volumes/backingFsBlockDev` (block device `8,48`). Left `stickllm-docker` without `overlay2/` (`docker_l=0`); A0 inactive; `:5099` down. |
| **Cause (known)** | `_copy_tree_small` used `shutil.copytree`/`copy2`, which cannot recreate block/char devices (same class as bake A0DEV1). |
| **Fix** | `_copy_special_file` + `_copy_tree_small` recreate chr/blk via `os.mknod`, FIFOs via `mkfifo`, symlinks via `symlink`. Lab one-shot repair installs patched `stickllm_agent.py` before restart. |
| **Lab** | 16:48 ET: reseed JSON Errno 6 on `backingFsBlockDev`. 16:53 ET one-shot: redeem OK; **reseed JSON `ok:true` mounts=23** (A0DEV2 patch present); then quiet **Deactivated** — post-reseed `run_ref`/smoke failed with `exit 0` and no journal line (stderr captured). Diag 17:06: no `nodev`; seed_l=23; patch markers on; stickllm-test PermissionError reading docker root. |
| **Follow-on (in tree)** | Surface JSON error in `a0_reseed_corrupt`; wipe `volumes` on in-place reseed; redo half-copied `volumes/`; always wipe `stickllm-docker` in lab repair; abort if A0DEV2 markers missing; **`a0_post_reseed_ready`** (re-ensure after dockerd, wait for image ref, log smoke failures). |
| **Tests** | extend hardlink/device stage coverage where mknod available |

### ISS-337 — A0 seed stage drops overlay2/l symlink-to-dir shortlinks (A0SYM1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Status** | In tree + lab seed repaired → bake next (A0 still down until ISS-338 stick pass) |
| **Short id** | A0SYM1 |
| **Mode** | A/B assemble / Data seed / stick boot |
| **Problem** | Lab twin v0.8.29 shipped the preinstalled A0 seed (`PREINSTALLED.json` `skips_docker_load=true`, seed **8.6G**, **479** devices, **71636** hardlinks) but Agent Zero never started. Journal: `agent image is not installed`. Stick `a0-seed/overlay2/l` and `stickllm-docker/overlay2/l` were **empty** (0 entries) while the host seed volume still has **23** shortlinks (e.g. `PZY7U5ENRZ72SERNWROP7NLKY6` → `../71bc88…/diff`). |
| **Cause (known)** | `copy_tree_preserving_hardlinks` walked with `os.walk` and only processed `files`. Docker `overlay2/l/*` entries are **symlink-to-directory**; `os.walk` classifies them as `dirs`, and with `followlinks=False` they are never recursed into and never recreated → empty `l/`. Hardlinks + mknod whiteouts were fine (not A0HL1 / A0DEV1). ISS-075 dangling-link detection also missed **empty** `l/` (only checked existing dangling targets). |
| **Fix** | (1) Recreate symlink-to-dir entries from `dirs` in `copy_tree_preserving_hardlinks` and strip them so walk does not enter targets. (2) Post-copy gate: refuse when `dst overlay2/l` symlink count &lt; source. (3) Runtime: `overlay_link_farm_broken` treats empty `l/` as corrupt; `repair_overlay2_link_farm` rebuilds shortlinks from each layer’s `link` file inside `ensure_seeded`. |
| **Lab** | 2026-12-13 ~16:46 ET break-glass repair rebuilt **seed_l=23 created=23** (and briefly docker_l=23). Agent then hit ISS-338 reseed failure; seed_l remains 23, docker_l=0, A0 not running. Helper: `scripts/lab/a0-break-glass-repair.ps1` / `D:\stickllm-build\a0-break-glass-repair.ps1`. |
| **Tests** | `tests/test_a0_seed_hardlink_stage.py` (symlink-to-dir + empty-l gate) |

### ISS-336 — A0 seed hardlink copy EPERM on Docker whiteouts / backingFsBlockDev (A0DEV1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Status** | In tree → bake v0.8.29 |
| **Short id** | A0DEV1 |
| **Mode** | A/B assemble / Data seed |
| **Problem** | v0.8.29 lab bake 1/2 (tip `17d07cee`) built the ISO, then A/B staging failed: `PermissionError: [Errno 1] Operation not permitted: '.../volumes/backingFsBlockDev'`. Overlay2 whiteouts are char devices `0,0`; Docker also stores `volumes/backingFsBlockDev` as a block device. `copy_tree_preserving_hardlinks` treated them as regular files and `shutil.copy2` EPERMed (ro volume or no mknod). |
| **Fix** | Recreate char/block with `os.mknod`, FIFOs with `os.mkfifo`; skip sockets. `build.sh` A/B `docker run` adds `--cap-add MKNOD`. |
| **Open** | Lab bake 2/2 from tip `2e75bf18` PASS + Lexar Disk2 flash+readback OK. Release twin needs a **new GO** (budget exhausted). |
| **Tests** | `tests/test_a0_seed_hardlink_stage.py` (whiteout/mknod); Docker proof vs seed volume |

### ISS-335 — A0PRE1 stage used shutil.copytree and expanded overlay2 hardlinks (A0HL1)

| | |
|---|---|
| **Date** | 2026-12-13 |
| **Status** | In tree → bake v0.8.29 (do **not** bake until Nink says; GO4 lab bake 1/2 stopped) |
| **Short id** | A0HL1 |
| **Mode** | A/B assemble / Data seed |
| **Problem** | `a0_data_seed.stage` copied the expanded A0 seed with `shutil.copytree` (default `copy2`). Overlay2 seeds share layer blobs via hardlinks (~**8.6 GiB** unique). `copytree` rewrote each name as a new file (~**55–59 GiB** staged). That cannot fit **14 GiB** Data; VHDX ballooned for hours. GO4 lab evidence: source `du -xsh` **8.6G**; console stuck after `[ab-image] A0PRE1 staging…`; code line was `shutil.copytree(seed_dir, dest_seed)`. |
| **Fix** | `copy_tree_preserving_hardlinks` (inode→first-path `os.link` map); `assert_seed_copy_not_expanded` post-copy gate (unique + path-sum vs source / 15 GiB budget); `build-ab-image.sh` A0HL1 re-check + Data unique vs path_sum log. Isolated proof: `tests/test_a0_seed_hardlink_stage.py` + `scripts/prove-a0-seed-hardlinks.sh` (mke2fs -d). |
| **Open** | Nink must OK the next bake; GO4 bake 1/2 consumed by stopped lab; no bake 2 until ordered. |
| **Tests** | `tests/test_a0_seed_hardlink_stage.py`; optional Linux `scripts/prove-a0-seed-hardlinks.sh` |

### ISS-334 — Bake host preflight missing cache / NVIDIA / A0 inputs (PREFLIGHT1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 |
| **Short id** | PREFLIGHT1 |
| **Mode** | Bake host |
| **Problem** | v0.8.29 bake attempts failed mid-run on missing Spark (junction), Kokoro ONNX, and incomplete host cache. Failures burned the 2-bake budget. |
| **Fix** | `scripts/preflight-bake.sh` checks every cache input, Spark via Docker bind-mount (no junctions), A0 seed squashfs + `stickllm-a0-seed-work` volume, NVIDIA `.run` sha256 vs pin, free space, and driver/add-on/A0 gates. Prints the missing path and last-found hint. `build.sh` calls it first and refuses to start the container unless green. |
| **Tests** | `tests/test_preflight_bake.py` |

### ISS-332 — qwengine: Models Download missing uninstalled NVFP4 rows (QWLIST1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 |
| **Short id** | QWLIST1 |
| **Mode** | Models / Experimental |
| **Problem** | With qwengine default, Models Browse only showed installed weight cards (QWMOD1). Uninstalled base/abliterated had no Download row; download stayed Settings → Experimental. DFlash2 must not appear as its own card. |
| **Fix** | `catalog_rows` lists every pin weight variant (`installed` true/false); never emits drafter/DFlash2 as a row. Models Download / `#dlModel` call `qwengine_model_download` with Models › Change… `dest`; control does QWDL1-style next-file + `DOWNLOAD_SPARE_BYTES` free-space check, then `stickllm-qwengine model-download`. |
| **Tests** | `tests/test_qwengine_engine.py` (listing, hidden drafter, location + free-space), `tests/qwengine_ui.test.js` |

### ISS-333 — Engine Delete leaves models and .part files (QWENDEL1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 |
| **Short id** | QWENDEL1 |
| **Mode** | Settings → Experimental |
| **Problem** | Experimental engine Delete removed only `/var/lib/stickllm/experimental/engines/<engine>/`. qwengine weight dirs and incomplete `.part` files stayed under the models folder. |
| **Fix** | `experimental_engine_delete` preview returns reclaim sizes (engine + models + `.part`); confirm dialog shows GB freed. On `DELETE_ENGINE`, delete `models/<engine>/` (qwengine via `delete_models_tree`) then the engine install. |
| **Tests** | `tests/test_qwengine_engine.py`, `tests/test_engine_delete_update.py`, `tests/qwengine_ui.test.js` |

### ISS-330 — Ship Agent Zero pre-installed on Data; no first-boot docker load (A0PRE1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (expanded seed on Data; 15 GiB budget; 14 GiB Data flash; no compressed bundle when seed present; 32 GB min stick) |
| **Short id** | A0PRE1 |
| **Mode** | First boot / A/B image |
| **Problem** | A/B ships A0 as a compressed DATA bundle and `docker load`s on first boot (`STICKLLM_A0_SEED=0`). On USB 2 that unpack is ~20 minutes and surfaces false errors; power-cut mid-load corrupts layers (ISS-254). Nink: pre-install A0 in the stick image; compress the upload instead. |
| **History** | 0.6.3 seeded into squashfs (`60e536d`/`b15d7db`/`34001d8`); v0.8.16 A/B turned seed off so OS slots stay OS-only and flash Data stays 12 GiB with a ~3.2 GB bundle (`76e3efc`). Brief design pass put A0 in OS slots — **rejected** by Nink. Seed squashfs built + published 2026-12-12 (`277fcf79…`, image id `6eca4f31…`). Mid-bake-run: `build.sh` A/B docker run did not pass `$A0_DATA_SEED` into the assemble container (NTFS also cannot hold overlay2); fixed with `A0_DATA_SEED_VOLUME` / `A0_DATA_SEED_DOCKER_PATH`. GO2 lab bake failed staging expanded tree under old 5 GiB budget (tree ~8.6–14 GiB). Option 2 (Nink): when expanded seed is present, **do not** stage the compressed `stickllm/agent-zero` tar.parts; `DATA_FLASH_MIB=14 GiB` (seed+model + ≥1 GiB headroom). |
| **Fix (Agreed)** | A0 on **Data** only; keep `STICKLLM_A0_SEED=0`. Stage the **fully expanded** bindable seed (unique-inode ≤**15 GiB** + manifest hash) from the pinned squashfs; write `PREINSTALLED.json` with `skips_docker_load`; **omit** compressed bundle when seed is staged. Boot uses `stickllm/a0-seed` directly (no first-boot unpack/`docker load`). `DATA_FLASH_MIB=14 GiB`; IMG ~26.75 GiB; min stick **32 GB**; bake/preflight refuse staged Data payload above Data−1 GiB. Field: `a0_data_package.py` stage/verify/switch/rollback. Pair with UPLOADZ1 / `.img.xz`. |
| **Open** | Stick proof after lab twin flash. |
| **Tests** | `tests/test_a0pre1_data_sizing.py`, `tests/test_a0pre1_data_seed_and_package.py`, `tests/test_a0_data_seed_gate.py` (pass+fail), `tests/test_a0_data_package_sign.py`, `tests/test_a0_data_seed_ab_wire.py` |

### ISS-331 — R2 upload should ship compressed A/B IMG (.img.zst) with dual sha256 (UPLOADZ1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (publish tooling; no image bake required to use) |
| **Short id** | UPLOADZ1 |
| **Mode** | Release / downloads |
| **Problem** | A/B flashable `.img` is ~26.75 GiB after A0PRE1 (14 GiB Data). Public download must stay manageable. Today `publish-downloads.py` refuses any IMG (ISS-304 / DL2) while FLASH/RESTORE still say prefer `.img` on R2. Agreed consumer upload form: `.img.xz` (Rufus/Etcher); tooling may still use zstd internally until wired. |
| **Fix** | `scripts/compress-image-for-upload.py` + `scripts/lib/image_upload_compress.py`: zstd-compress the raw `.img`; publish-folder `SHA256SUMS` lists **both** decompressed flash digest and `.img.zst` digest; `publish-downloads.py` uploads `.img.zst` (and ISO) but never a raw `.img`; `latest.json` carries `flash_digests`. PC decompresses before Rufus/`dd`/flash-image-win. |
| **Tests** | `tests/test_uploadz1_image_compress.py` |


### ISS-329 — Boot screen shows unit names / raw NVIDIA reasons / checkmark on failure (BOOTCLEAN1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (branch `cursor/release-0.8.28`) |
| **Short id** | BOOTCLEAN1 |
| **Mode** | Local / desktop splash |
| **Problem** | Loading splash painted systemd unit names (`! Problem: …service`), raw NVIDIA `reason` strings (Errno / paths), and a checkmark next to “NVIDIA driver not loaded (…)”. |
| **Cause** | `stickllm-bootstatus` forwarded `systemctl --failed` unit ids and `nvidia-driver.json` reason verbatim; `draw_plain` always prefixed the NVIDIA line with ✓. |
| **Fix** | Map failed units through `plain_failed_unit` (plain sentences only). NVIDIA line uses `ok|` / `err|` tags: success keeps ✓ + version; real load failure shows `! Graphics driver could not start` (no reason); `no_nvidia_pci` stays silent. Tests: `tests/test_bootstatus_clean_errors.py`. |

### ISS-328 — False “NVIDIA driver not loaded” from ETXTBSY overwrite (NVSEL1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (branch `cursor/release-0.8.28`) |
| **Short id** | NVSEL1 |
| **Mode** | Local / NVIDIA boot |
| **Problem** | Boot splash / status can say NVIDIA driver not loaded even when the module is (or would be) fine — false failure after LEG580 select. |
| **Cause** | `stickllm-nvidia-select` `install_modules_from_stash` always `shutil.copy2` into `/lib/modules/$KVER/updates/dkms/*.ko`. If udev/modprobe already mapped those inodes, copy hits ETXTBSY → `*_activate_failed` → `branch: none`. Unit was `Before=modules-load` only, not before udev. |
| **Fix** | Skip when stash and active bytes match; otherwise sibling temp + `os.replace` (unlink+rename if replace still ETXTBSY). `Before=` also lists `systemd-udevd.service`. Helpers in `stickllm_nvidia_select.py`. Tests: `tests/test_nvidia_select_nvsel1.py`. **Not verified on a stick this pass.** |

### ISS-327 — qwengine: Models list has no entry / no settings (QWMOD1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (branch `cursor/release-0.8.28`) |
| **Short id** | QWMOD1 |
| **Mode** | Models / Experimental |
| **Problem** | With qwengine Set-default, Models shows no card for the loaded Qwen4 NVFP4 weights, so Context / Advanced / Config (thinking) cannot be changed like other engines. |
| **Cause** | Status only filled `ninfer_catalog` / `strata_catalog` / GGUF `catalog`. When `active_engine=qwengine`, UI fell through to the GGUF catalog (empty for NVFP4). Serve used pin VRAM profile `--ctx` only; no Models Load path. |
| **Fix** | `stickllm_qwengine.catalog_rows` + status `qwengine_catalog`; UI uses that catalog with engine-agnostic Preset/Context/Advanced/Config. Load/Reload → `experimental_qwengine_model_activate` writes `max_context` + `model.env` CTX and restarts serve with `--ctx` (capped by VRAM profile). Sampling still via Advanced (top_k max 20); Thinking via Config → `localStorage stickllm.qwengine.thinking`. Tests: `tests/test_qwengine_engine.py`, `tests/qwengine_ui.test.js`. |
| **0.8.28 workaround** | Context not changeable in UI. Sampling: Models → Advanced (temp/top_p/top_k≤20) still applies to Direct Chat if the Advanced panel is reachable with a selected GGUF row — otherwise use Chat chrome if present; Thinking not exposed in Direct Chat. Prefer hotfix/bake for real Models entry. |

### ISS-326 — Direct Chat fails under qwengine: UI top_k=40 rejected (QWTOPK1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (branch `cursor/release-0.8.28`) |
| **Short id** | QWTOPK1 |
| **Mode** | Direct Chat / Experimental |
| **Problem** | With qwengine loaded, Direct Chat shows `Error: Model error: … invalid_request_error` for `top_k`. Stick loopback: `{"message":"top_k must be in [0,20]","param":"top_k","type":"invalid_request_error"}` when UI sends default `top_k=40`. |
| **Cause** | Gateway forwarded Models → Advanced `top_k` with llama.cpp range [0,200]. qwengine’s OpenAI server only accepts [0,20]. |
| **Fix** | `_chat_sampling_knobs()` clamps `top_k` to 20 when active engine is qwengine; still passes through for llama.cpp / NInfer / Strata. Tests: `tests/test_tune_052.py`. |

### ISS-325 — System Monitor shows wrong model name when qwengine is loaded (MONQW1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (branch `cursor/release-0.8.28`) |
| **Short id** | MONQW1 |
| **Mode** | System Monitor / Experimental |
| **Problem** | After qwengine loads weights into RAM, the Monitor Model card still shows a leftover llama.cpp GGUF name (or blank), not the qwengine weights. |
| **Cause** | `_experimental_set_default_qwengine` parked GGUF `model.env` → `model.env.gguf-prev` but never wrote a new `model.env` (unlike NInfer/Strata). `model_block()` then fell back to `llama-runtime.env`’s old GGUF path basename. Separately, `stickllm_system._normalize_engine` did not recognize `qwengine` (treated as llama.cpp) and `_ENGINE_UNITS` had no qwengine → wrong unit. |
| **Expected name** | Pin label e.g. `Qwen4-35B-A3B NVFP4 Abliterated v3 (qwengine upstream default)` once Set-default writes `model.env`; or folder `Qwen4-35B-A3B-NVFP4-Abliterated` from `active-engine.json` `model_dir` when env was parked. |
| **Shown (pre-fix)** | Previous GGUF basename from `llama-runtime.env` (e.g. whatever llama last loaded), with engine misreported as `llama.cpp`. Exact live string needs stick SSH to quote; code path is unambiguous. |
| **Fix** | Write `STICKLLM_MODEL` / `STICKLLM_MODEL_NAME` / `STICKLLM_ENGINE=qwengine` on Set-default. Recognize qwengine in `_normalize_engine` + `_ENGINE_UNITS` (`stickllm-exp-engine.service`). `model_block` / fast snapshot: for non-llama engines prefer `active-engine.json` identity; never invent a name from leftover `llama-runtime.env`. Tests: `tests/test_monitor_cleanup_059.py`, `tests/test_qwengine_engine.py`. |

### ISS-324 — qwengine aggregate free-space check + private downloader (not regular catalog flow) (QWDL1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (branch `cursor/release-0.8.28`) |
| **Short id** | QWDL1 |
| **Mode** | Experimental / Models |
| **Problem** | Stock `stickllm-qwengine model-download` refused with “need 46 GB free” (`Σ bytes − have + 2 GiB`) before any shard. Stick DATA (~44G) can never pass; host with ~41G free also failed while a corrupt oversized `.part` sat on disk. Private `download_file` path diverged from catalog `stickllm-download-model` (no safetensors allow-list / revision / relative paths). |
| **Fix** | Per-file downloads via `stickllm-download-model` (allow `*.safetensors|*.json|*.jinja`, `HF_REVISION`, keep relative paths). Per-file free check = that file + 512 MiB. Drop leftover oversized legacy `.part` before each file; keep `download_file` oversize unlink for any remaining private path. Nink direction: install engine → filter compatible models → regular download. Tests: `tests/test_qwengine_engine.py`. |

### ISS-323 — qwengine model-download can double-start (kiosk + API); no lockfile (QWLOCK1)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (branch `cursor/release-0.8.28`) |
| **Short id** | QWLOCK1 |
| **Mode** | Experimental |
| **Problem** | Control gate `experimental_engine_running()` returned false when only a qwengine model-download was live (early return when experimental-engine pgrep missed; shebang argv0 is `python3`). Kiosk Download + control API both started helpers writing the same `.part` → size mismatch corruption. |
| **Fix** | Exclusive flock on `/run/stickllm/qwengine-model-download.lock` in `stickllm-qwengine model-download`. Gate walks `/proc` for argv containing `stickllm-qwengine` + `model-download` even when experimental-engine is idle. Tests: source asserts in `tests/test_qwengine_engine.py`. |

### ISS-322 — Lab break-glass redeem needs root; stickllm-test cannot sudo the helper (BG2)

| | |
|---|---|
| **Date** | 2026-12-12 |
| **Status** | In tree → bake v0.8.29 (also on `cursor/release-0.8.28`; **not in flashed 0.8.28 lab ISO**) |
| **Short id** | BG2 |
| **Mode** | lab SSH (`stickllm.ssh`); release unchanged |
| **Problem** | v0.8.28 baked break-glass (ISS-318) as CLI-only. Helper requires root; test-mode sudoers omitted it; kiosk Terminal has no sudo. Signed grants could be staged as `stickllm-test` but not redeemed → chicken-and-egg on already-flashed lab sticks. |
| **Fix** | Add `/usr/local/sbin/stickllm-break-glass` (bare path, any args) to lab-only `STICKLLM_TESTMODE` NOPASSWD in `stickllm-ssh-bootstrap`. Still no `stickllm-hotfix`, no `ALL`, no wildcards. Privilege stays the signed grant (nonce/TTL/stick_id/allow-list). Release boots never write `/etc/sudoers.d/stickllm-testmode`. Docs: `BREAK-GLASS-GRANT.md` redeem via `sudo -n`; `RELEASE-PROCESS.md` diff gate notes lab runtime sudoers include the helper. Tests: `tests/test_break_glass.py` + `tests/test_testmode_livepatch_sudo.py`. **Cannot land on an already-flashed 0.8.28 stick without a bake/update** (editing sudoers needs root; break-glass redeem is the gap). |

### ISS-321 — Slow Agent Zero start ends in a0_state=error / stalled health 94% (item 38 A0)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.28 (branch `cursor/release-0.8.28`) |
| **Short id** | A0SLOW1 |
| **Mode** | Local / kiosk |
| **Problem** | On a slow A0 first answer (USB IO, cold container), the readiness poller sits in phase=health (UI band 94–99%, poll `attempt` N) then writes `state=error` at the old 360 s default deadline. Mid-watchdog attempt deadlines also published `error`, so `run_startup_model_once` (hard 420 s wait) recorded `a0_state=error` and the UI looked stalled at 94% then failed — even when hang watchdog would still retry. |
| **Fix** | Default readiness deadline 600 s (env override kept). Mid-watchdog deadlines (`attempt < attempts`) stay `state=starting` with a retry message (only the final attempt writes `error`, and clears `phase`/`progress`). Startup-model wait: soft 660 s / hard 900 s, extends while poller heartbeats, ignores recoverable mid-watchdog error. Tests: `tests/test_a0_readiness_poller.py` (mid/final deadline + default ≥600), `tests/test_startup_model.py` (wait through mid-error → running). |

### ISS-320 — Bake must refuse unpublished / empty-sha engine add-on pins (item 40 gate)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.28 (branch `cursor/release-0.8.28`) |
| **Short id** | ADDON1 |
| **Mode** | bake |
| **Problem** | A filled pin in git with empty `sha256` (or a pin that does not match the published R2 object) can still bake, so Download stays blocked or installs the wrong blob. |
| **Fix** | `scripts/lib/addon_publish_gate.py` runs from `scripts/build.sh` before any build work: every `[artifact.*]` must have a 64-hex sha256 and https URL; the downloaded body sha256 (and optional `bytes`) must match. Empty sha256 = FAIL. Fixture tests with a local HTTP server: `tests/test_addon_publish_gate.py`. |

### ISS-319 — llama.cpp was unpinned across CUDA/Vulkan/CPU variants (item 6b)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.28 (branch `cursor/release-0.8.28`) |
| **Short id** | LLAMA1 |
| **Mode** | bake |
| **Problem** | v0.8.27 baked llama.cpp from moving `master`: CUDA landed on `9a0a0c9`, Vulkan/CPU on `3118aea`. No pin file; stamp only recorded `llama_cpp_tag=master`. |
| **Fix** | `live-build/llama.cpp.pin` COMMIT=`9a0a0c97b0614a1ac773eb3f7a5e36392bb3fea5`. `build-llama-server.sh` reads the pin (env override allowed); `docker-build-llama.sh` clones by commit SHA for CUDA/Vulkan/CPU; stamp writes `llama_cpp_commit`; bake `build-manifest.json` records `llama_cpp`. Release notes name the pin. |

### ISS-318 — Break-glass signed grant for Nink-only maintenance (pin / hotfix / boxed root)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.28 (branch `cursor/release-0.8.28`) |
| **Short id** | BG1 |
| **Mode** | lab (default on via flag / `stickllm.ssh`); release default off |
| **Problem** | No shared root password by design; `stickllm-test` sudoers omit `stickllm-hotfix`; release has no maintenance SSH. After R2 published qwengine add-ons, a filled pin could not be installed on a live lab stick without a rebake or widening sudoers/livepatch. |
| **Fix** | Signed short-lived per-stick grant (`stickllm-break-glass-v1`) verified with baked `update-pubkey.json` (`stickllm_ed25519` + `stickllm_updater.canonical`, same as livepatch). Helper `stickllm-break-glass` (root); library `stickllm_break_glass.py`; signer `scripts/sign-break-glass.py --seed-file` (never prints seed). Actions: `install_allowlisted_file` → only `/usr/local/lib/stickllm-qwengine.pin` (PINHF1 validate + backup); `run_named_maintenance` → only `stickllm-hotfix` with `SRC=/tmp/stickllm-hotfix`; `root_shell_boxed` ≤ remaining TTL, max 900 s. stick_id = `/etc/machine-id` (About + CLI). Lab bake writes empty `etc/stickllm/break-glass-enabled`; release does not (opt-in flag or `stickllm.breakglass=1`). Nonce store `/var/lib/stickllm/break-glass/used/`; log `/var/log/stickllm-break-glass.log`. F10 unchanged. Tests: `tests/test_break_glass.py`. Design: `docs/design/BREAK-GLASS-GRANT.md`. |

### ISS-316 — Driver 620.85.02 drops Maxwell / Pascal / Volta NVIDIA GPUs; no legacy 580 path (item 41)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.28 (branch `cursor/release-0.8.28`). Isolated Docker proof PASS 2026-12-12; Maxwell/Pascal/Volta load not proven (lab has RTX 3090 + RX 570) |
| **Short id** | LEG580 |
| **Mode** | all (NVIDIA Maxwell / Pascal / Volta) |
| **Problem** | v0.8.27 pins NVIDIA 620.85.02 (R620, ISS-309 / DRV1). R620 has no support for Maxwell, Pascal or Volta GPUs (GTX 9xx, GTX 10xx, TITAN X/Xp, TITAN V, Tesla V100); NVIDIA keeps them on the legacy 580.xx branch. On those boxes v0.8.27 loads no NVIDIA driver (the installer also disables nouveau): llama.cpp uses Vulkan on another GPU if there is one, otherwise the CPU, and the screen runs on the basic framebuffer. Not tested on such a card. Earlier images (575.57.08) worked on them. **Bake-1 (2026-12-12):** `0120-nvidia-run-pin` failed — `nvidia-installer: unrecognized option: "--library-path-prefix"` on 580.119.02 (flag also invalid on 620; never a real NVIDIA option). Follow-on: each `nvidia-installer` run uninstalls the other set’s userspace. |
| **Fix** | Bake both sets from `live-build/nvidia-driver.pin`: main `VERSION=620.85.02` (active default under `updates/dkms`) and `LEGACY_*=580.119.02` modules under `/lib/modules/<kver>/stickllm-nvidia/<ver>/` plus prefixed userspace `/usr/lib/stickllm/nvidia/580.119.02/`. Boot `stickllm-nvidia-select` maps PCI device id → legacy (Maxwell/Pascal/Volta) or main (Turing+), loads preferred, falls back to the other, else CPU/Vulkan; status `/run/stickllm/nvidia-driver.json`. About + bootstatus surface the loaded driver. Freshness (ISS-310) still judges VERSION only; LEGACY_* is a recorded exception. Release notes: `docs/RELEASE-NOTES-0.8.28.md`. **Bake-1 fix:** shared argv builder `nvidia_userspace_installer_args.sh` (no `--library-path-prefix`; `--opengl-libdir=lib` / `--utility-libdir=lib`; `--no-systemd`); hook snapshots legacy prefix, restores main userspace, restores legacy snapshot. Tests: `tests/test_nvidia_legacy_580_select.py` + isolated `scripts/lib/nvidia-leg580-isolated-proof.sh`. |

### ISS-315 — Promote's ISO repack silently degrades the ISO structure; first real run needed gate fixes (item 36 follow-up)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | Open: gates in tree → bake v0.8.27 (maintainer tool + docs; no image change; branch `cursor/promote-run-0.8.27`). ISO rebuild fix not done; promote must not be used for stable |
| **Short id** | PROMO2 |
| **Mode** | maintainer tooling (`scripts/promote-to-prod.py`) |
| **Problem** | First real container run of ISS-312 (v0.8.26 lab twin, trial harness because that twin already trusts `prod-2026-12`; the v0.8.25 lab-key bake no longer exists). Squashfs and IMG OS-A were correct, but: (1) the `unsquashfs -lln` gate refused 39 directories whose listed size grew 12 bytes (added inode shifts directory tables); (2) the ISO gate refused `isolinux/boot.cat` and `isolinux/isolinux.bin`, which xorriso replay always rewrites (LBA fields only); (3) the xorriso replay repack dropped Joliet, moved the session start LBA 0 → 48, randomized the GPT GUIDs and moved the EFI partition LBA 820 → 752, and no gate saw it. Boot of a promoted image unproven. |
| **Fix** | (1) listing gate ignores directory sizes (strict manifest still covers dirs); (2) boot files allowed to change only in their LBA fields, byte-checked from `proof/iso-boot/` copies; (3) fail-safe ISO structure gate on xorriso's El Torito / system-area / TOC reports (refuses Joliet loss, session move, partition-offset / GPT GUID change, EFI LBA move, unreadable report), so replay output is always REFUSED. `docs/UPDATE-SIGNING-KEY.md` section 8 marks the ISO path known-degraded and UNPROVEN, not for stable. **Follow-up:** rebuild the ISO from the bake's recorded `.disk/mkisofs` command with `SOURCE_DATE_EPOCH` + restored hard links + kept mtimes (partial trial matched size and MBR/GPT), then a boot test of a promoted image, and a real lab-key input. Tests: `tests/test_promote_to_prod.py` (73). |

### ISS-314 — vault.key and recovery.sha256 on STICKLLM-DATA open vaults without the passcode

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.27 (branch `cursor/fix-vault-secure-vkey2` off `cursor/release-0.8.27` 92693d2). Header logic proven on real LUKS2 image files in WSL; nothing proven on a stick |
| **Short id** | VKEY2 |
| **Mode** | all |
| **Problem** | `stickllm-vault setup` wrote `vault.key` (64 random bytes) and `vault-meta/recovery.sha256` (`sha256(phrase + newline)`) in plain text on STICKLLM-DATA. `vault.key` is a full key slot on the main vault and the USB settings partition; `recovery.sha256` is the settings partition's phrase slot. Copying DATA opened them without the passcode or phrase. Main-vault Grow (control `vault_grow`, UI) sent no passcode and relied on `vault.key` for `cryptsetup resize`; the migrate fresh-format fallback added a `vault.key` slot; setup briefly wrote the phrase slot key to `vault-meta/.rec.key.$$` on DATA. No unlock or boot flow used `vault.key`. |
| **Fix** | New vaults never create key material on DATA: setup makes no `vault.key` / `recovery.sha256` and adds the phrase slot through a pipe; a new USB settings volume takes the vault phrase key from inside the unlocked main vault (legacy digest only when a pre-0.8.27 main vault never stored it; never `vault.key`); Grow takes the passcode (control passes it on stdin, UI field); migrate fresh-format adds no key-file slot; New recovery phrase writes no digest. Existing sticks change only on request: `stickllm-vaults secure-keys` (`--dry-run` first; real run needs `SECURE-KEYS` and a matching check from the last hour), control `vault_secure_keys`, Settings → Vault → **Secure my vaults** (shown only while unlocked with the old files present). It confirms the passcode and the phrase open every vault and the settings partition, kills only the slots the plain files open, re-checks, then shreds the two files; any failure before that puts every killed slot back. Self-test VAULT-07/08/09. Tests: `tests/test_vault_secure_keys.py`, `tests/test_vault_secure_keys_real_luks.py`, `tests/test_vault_secure_keys_wiring.py`. Doc: `docs/VAULT.md` (Secure my vaults). |

### ISS-317 — stickllm-hotfix can install stickllm-qwengine.pin (lab pin fill without rebake)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.28 (local branch `cursor/qwengine-addon-pins-982b`; not pushed). **Does not unlock already-flashed v0.8.27** — `stickllm-hotfix` is baked into the image |
| **Short id** | PINHF1 |
| **Problem** | After R2 published the qwengine add-on tarballs and the pin was filled in git, the live lab stick still had empty `bytes`/`sha256` in `/usr/local/lib/stickllm-qwengine.pin`. `stickllm-hotfix` only installed `stickllm_*.py` under `usr/local/lib`, and livepatch's allow-list excludes that path, so there was no documented one-shot way to put the filled pin on a stick without a rebake. |
| **Fix** | `stickllm-hotfix` installs `usr/local/lib/stickllm-*.pin` with a strict allow-list of **only** `stickllm-qwengine.pin`: refuse other names/symlinks, strip BOM/CRLF, validate `[engine]` + `artifact.sm_{86,89,120a}` (sha256/bytes/url shape), backup under `/var/lib/stickllm/hotfix-pin-bak/<UTC>/`, atomic replace, post-install sha256 match, print rollback `cp -a`. Livepatch unchanged. Tests: `tests/test_hotfix_qwengine_pin.py`. Docs: `docs/QWENGINE.md`, `docs/DEV-WORKFLOW.md`. |

### ISS-313 — qwengine as an optional experimental engine (item 40)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.27 (engine code). Add-on tarballs **published on R2 2026-12-11** and pin `bytes`/`sha256` filled in local `185556f` / `723c331` (`cursor/qwengine-addon-pins-982b`, not pushed). Flashed 0.8.27 still has empty pin → Download blocked until rebake/update (or PINHF1 hotfix tool in a later image). On-stick self-test not run |
| **Short id** | QW1 |
| **Mode** | all (NVIDIA sm_86 / sm_89 / sm_120a, ≥ 24 GB VRAM, driver ≥ 580) |
| **Problem** | qwengine (CUDA 13, Qwen4-35B-A3B NVFP4, OpenAI server; ~21.3 GB VRAM at 128K k8v4 on a 3090) should be selectable in the existing Experimental engine picker without growing the base image, and without leaving the user with no engine when it fails. |
| **Fix** | Pins in `overlay/usr/local/lib/stickllm-qwengine.pin` (commit `c1a62a3`, source sha256, per-arch add-on URL + sha256, base and abliterated weights + DFlash2 drafter at exact HF revisions with per-file sha256). `stickllm_qwengine.py`: gate (x86_64, driver ≥ 580, RAM ≥ 30 GiB, sm_86/89/120a with ≥ 24000 MiB), cards in PCI bus order with `CUDA_DEVICE_ORDER=PCI_BUS_ID` + `CUDA_VISIBLE_DEVICES`, add-on install, resumable verified model download, serve plan on loopback :8080, supervisor, fallback to llama.cpp (record, restore `model.env`, start llama, exit 78), self-test. CLI `stickllm-qwengine`. Wired into `stickllm_experimental.py`, `stickllm-experimental-engine`, `stickllm-experimental-serve`, `stickllm-control` (set default / download / model download / fallback clear / unload), gateway, UI Experimental tab (Model buttons, fallback banner). Tests: `tests/test_qwengine_engine.py`, `tests/qwengine_ui.test.js`. Doc: `docs/QWENGINE.md`. Related: ISS-317 / PINHF1 (hotfix installs the pin). |

### ISS-312 — A hardware-tested lab image needs a full rebake to ship with the production key (item 36)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.27 (maintainer tool + docs; no image change; merged into `cursor/release-0.8.27`). Container stage and a real promotion not yet run |
| **Short id** | PROMO1 |
| **Problem** | v0.8.25 was baked and hardware-tested with the lab key `lab-2026-12`, then had to be fully rebaked with `prod-2026-12` to ship, so the shipped bytes were not the tested bytes (FIX-LIST item 36, Nink 2026-12-10). |
| **Fix** | `scripts/promote-to-prod.py` (+ `scripts/lib/promote_image_tool.py`, `scripts/lib/promote-tools.Dockerfile`): input = the tested lab ISO + IMG and their recorded sha256, and the public prod `update-pubkey.json` (public fields only, fingerprint = recorded, = staged docs file). An offline container (`--network none`) replaces only `update-pubkey.json` (for `--target-kind release` also `build-kind` → `release` + the release marker, exactly what `build.sh --kind release` writes), repacks the squashfs with the lab squashfs's superblock options, maps it into a copy of the ISO and rewrites OS-A of a copy of the IMG (same offset/size/label/UUID). Gates refuse on any other difference: squashfs file manifests (content, mode, owner, mtime, xattrs) + `unsquashfs -lln`, ISO file list, OS-A file list, superblock options, IMG bytes outside OS-A, slot guard, host re-read with `check-release-key.py` / `check-build-kind.py`, version stamp unchanged, trust self-test with public material only. Writes a bake folder for Update Admin + `SHA256SUMS` + `PROMOTE-PROOF.json`. Never signs, uploads or tags; refuses an existing output folder or an existing `checksums/vX.Y.Z.sha256`. Runbook: `docs/UPDATE-SIGNING-KEY.md` section 8; `docs/RELEASE.md`, `docs/UPDATE-SHIP.md` point at it. Tests: `tests/test_promote_to_prod.py` (60). |

### ISS-311 — Extra vaults have no recovery phrase; the phrase opens only the main vault (item 33)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.27 (branch `cursor/fix-item-33-vault-single-passcode`, merged into `cursor/release-0.8.27`). Header logic proven on real LUKS2 image files; nothing proven on a stick |
| **Short id** | VKEY1 |
| **Problem** | v0.8.25 (item 24) gives extra vaults only a passcode slot. The recovery phrase is a slot on the main vault (key `sha256(phrase)`) and nowhere else, so it cannot open the others or reset their passcode. The system cannot add it later either: `vault-meta/recovery.sha256` is `sha256(phrase + newline)`, a different value, and the real slot key is never stored. |
| **Fix** | `stickllm-vaults`: every vault carries a passcode slot and a phrase slot. `stickllm-vault setup` keeps the phrase slot key inside the main vault (`.stickllm-keys/recovery.json`, root 0600); new vaults get that slot at creation (no new phrase). Migration: after each explicit unlock, a vault that opens with the passcode and lacks the phrase slot gets it added (add only; never removes, changes or formats; interrupted add resumes without a second slot). v0.8.25 main vaults never stored the key, so the user types the phrase once (Settings → Recovery phrase → Add phrase to all vaults, `enroll-recovery`). `recover` (phrase + new passcode), `rekey` and `reset-phrase` change every vault together or none (added slots killed on failure); an unplugged vault is flagged and finished on next attach (re-keyed through the stored phrase key; a flagged vault never counts a wrong passcode or wipes). `--dry-run` on all of them; `verify-keys` for self-test VAULT-04/05. Tests: `tests/test_vault_one_recovery_phrase.py`, `tests/test_vault_recovery_real_luks.py` (real cryptsetup on throwaway image files), `tests/test_vault_recovery_ui_selftest.py`. |

### ISS-310 — Nothing stops a bake shipping an old NVIDIA driver (item 39)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.27 (branch `cursor/fix-items-37-39-nvidia-driver`). Not proven in a bake or on a stick |
| **Short id** | DRVGATE1 |
| **Problem** | The NVIDIA pin was set by hand once (575.57.08, v0.8.19) and nothing compared it with NVIDIA's releases, so images kept shipping an old driver. The image did not record which driver/CUDA it carried in a form Update Admin or the self-test could check. |
| **Fix** | `scripts/lib/nvidia_driver_freshness.py` reads NVIDIA's latest Linux x86_64 Production Branch from NVIDIA's driver lookup (the JSON behind nvidia.com/drivers/unix; IsRecommended, not beta, not New Feature Branch). `scripts/build.sh` runs it before any work and exits 1 when the pin is behind, or when the lookup cannot be done, unless `--allow-old-driver "<reason>"`; pin consistency (R-branch = driver major, CUDA 13.x, image tag) is always enforced; `--check-driver-only` for preflight. Offline: `STICKLLM_NVIDIA_PB_FIXTURE` / `STICKLLM_NVIDIA_PB_URL`. The record (driver, CUDA, latest PB, source, reason) ships as `etc/stickllm/build-manifest.json`. Chroot gate `--expect` checks the exact driver (pin.env, `libcuda.so.<ver>`, modinfo). After the bake `scripts/check-nvidia-stamp.py` reads driver/CUDA from the squashfs and writes `out/vX.Y.Z/bake-report.json` with the IMG/ISO SHA-256. Update Admin shows the driver and refuses stable (prepare, `/api/sign`, `/api/publish`) when behind without a reason, or when the image has no record (`nvidia-driver.json` bound to the tar sha). Self-test HW-10 (nvidia-smi driver + CUDA = manifest; SKIP without NVIDIA GPU) and HW-11 (shipped libcudart = manifest CUDA). Tests: `tests/test_nvidia_driver_freshness.py`, `tests/test_nvidia_stamp_check.py`, `tests/test_update_admin_driver_gate.py`, `tests/test_selftest_nvidia_judges.py`, `tests/test_nvidia_driver_pin.py`. |

### ISS-309 — NVIDIA driver 575.57.08 / CUDA 12.4 llama build is far behind NVIDIA's production branch (item 37)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.27 (branch `cursor/fix-items-37-39-nvidia-driver`). Not proven in a bake or on a stick |
| **Short id** | DRV1 |
| **Problem** | Images ship the 575.57.08 `.run` (pinned v0.8.19) while NVIDIA's Linux production branch is R620 (620.85.02, 2026-12-01). llama.cpp's CUDA build and its shipped `libcudart`/`libcublas` came from `nvidia/cuda:12.4.1`, and `build-llama-server.sh` reused existing binaries, so a new toolkit would never have been picked up. |
| **Fix** | `live-build/nvidia-driver.pin`: 620.85.02 proprietary (SHA256 from NVIDIA's `.run.sha256sum`), `DRIVER_BRANCH=R620`, `CUDA_DRIVER_API=13.5`, `CUDA_RUNTIME=13.5.1`, `CUDA_DEVEL_IMAGE=nvidia/cuda:13.5.1-devel-ubuntu22.04` + digest (CUDA 13.5 ↔ R620 per the CUDA 13.5 release notes). `build-llama-server.sh` builds in that image by digest; `docker-build-llama.sh` refuses a container whose `CUDA_VERSION` is not the pin, drops older `libcudart`/`libcublas`/`libnccl`, checks `libggml-cuda` NEEDs `libcudart.so.13`, and writes `opt/stickllm/lib/cuda-runtime.env`; a missing or different stamp forces a full rebuild. 0120 hook records branch + CUDA in `nvidia-driver.pin.env`. RX 570 / Vulkan and CPU builds unchanged. **Hardware cost:** R620 drops Maxwell / Pascal / Volta (GTX 9xx/10xx, TITAN V; NVIDIA legacy 580.xx branch): those boxes lose the NVIDIA driver (Vulkan via Mesa/CPU at best). Blackwell still needs the open modules (pin stays proprietary). |

### ISS-308 — Model-load bar stuck at 92% after autoload; warmup frozen at "waiting" (item 38)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | In tree → bake v0.8.27 (branch `cursor/fix-item38-model-warmup`). On-stick self-test not yet run (needs an image) |
| **Short id** | WARM1 |
| **Mode** | all (kiosk seen on v0.8.25, 3090) |
| **Problem** | Autoload of the startup model at boot: llama "model loaded" 00:03:38, `/health` 200, chat works, but `/run/stickllm/llama-warmup.json` stayed `{"status":"waiting"}`, `warmup.log` empty, no warmup process; footer stuck at "Loading model… first reply takes a long time" (~92–95%) for 12+ min. Cause: autoload runs in `stickllm-startup-model.service` (`Type=oneshot`, default `KillMode=control-group`); `spawn_llama_warmup()` Popen'd the warmup as a child of that unit, so systemd killed it with the cgroup the moment `run_startup_model_once()` returned, while it was still polling a refusing `/health`. The UI then keyed "loaded" off the warmup state. Manual Models load runs in `stickllm-control.service` (`KillMode=process`), so it was not hit. |
| **Fix** | Warmup runs as its own transient unit (`systemd-run --collect`, Popen fallback) and the startup unit gets `KillMode=process`. `llama_warmup()` polls `/health` until 200 with `STICKLLM_WARMUP_HEALTH_TIMEOUT` (default 180 s), records pid + deadline, writes `ready` or `error` + reason (`health_timeout`; old `timeout` status gone). Gateway `/api/health` adds `model_listed` / `model_loaded` (= `/health` 200 + a model in loopback `/v1/models`; 401/403/404 → health only) and turns a dead / overdue / never-started warmup into `status:error`. UI: loaded = `model_loaded`, warmup never draws the bar; warmup error shows in the chip meta ("warmup failed", warn colour, tooltip), the model popover, and one toast. Tests: `tests/test_item38_model_warmup.py`. On-stick check: `scripts/selftest-model-warmup.py boot|manual` (RELEASE.md hardware gate). |

### ISS-307 — Bake container downloads fail on Docker Desktop's network (v0.8.26 bake 1 + retry)

| | |
|---|---|
| **Date** | 2026-12-11 |
| **Status** | Option in tree → bake v0.8.26 (`STICKLLM_DOCKER_NETWORK`, default `host`). Root cause on the bake host not fixed: see Problem |
| **Short id** | NET1 |
| **Problem** | v0.8.26 lab-twin bake 1 and its retry failed rc=123 in `lb build` package download (`E: Failed to fetch http://deb.debian.org/… connection timed out [IP: 140.248.162.132 80]`, after ~500 good downloads). Isolated runs (no bake), bulk trixie download of the bake's package set: `--network host` failed 4/4 (two mirrors); bridge passed 2/3 with plain flags but failed with the bake's own `docker run` flags (427 debs, then `connection timed out`). Control without Docker: Windows `curl` fetched all 1225 URLs, 0 failures. So the drop is inside Docker Desktop 4.27.2's networking on this host, not the mirror or the code. |
| **Fix** | `scripts/build.sh` reads `STICKLLM_DOCKER_NETWORK` (`host` default, `bridge` opt-in; anything else exit 2 before any docker work) for both bake containers (`lb build` and the A/B image), and prints `docker_network=` at start. Tests: `tests/test_build_docker_network.py` (14). Host remedy (restart/update Docker Desktop) needs Nink's go. |

### ISS-306 — First boot: black screen for minutes before the UI shows (item 34)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.26 |
| **Short id** | BOOT34 |
| **Problem** | On first boot the kiosk window stays black for a long time. The UI posted `ui-boot` (which lets Agent Zero start loading) before Chromium had actually painted, so the multi-GB Agent Zero image load plus dockerd/containerd saturated the USB stick's IO while the first frame was still pending. A GPU that never paints had no fallback once a window existed, and the "waiting" page was white. |
| **Fix** | UI posts `/api/ui-boot` only after two animation frames (a real paint). `stickllm-agent install` runs at idle IO / nice 10 and waits for the desktop first; `stickllm-dockerd.service` and the background dockerd run with idle IO class, low CPU weight and nice 10. `stickllm-xfce-open` restarts Chromium with `--disable-gpu` when the window has been mapped for 20 s without a paint (`STICKLLM_KIOSK_NO_PAINT_S`), logged as `no-paint-20s-after-window`. Dark splash and a dark `loading.html` that hands over to the gateway when it answers. Tests: `tests/test_v0826_first_boot_paint.py` (12), `tests/test_v0825_boot_kiosk.py`. |

### ISS-305 — F10 SSH dialog hides its third line; title does not name the login (item 35)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.26 |
| **Short id** | F10T1 |
| **Problem** | The F10 result dialog had a blank line, so only two of the three lines showed, and the title did not say which user and address to log in with. |
| **Fix** | Result is exactly three lines (password, login line, session line); title `stickllm-test@<LAN IP> SSH password`, or `stickllm-test SSH password (no LAN IP yet)`; window 480×220; single-instance kill/focus match the new title. Tests: `tests/test_f10_dialog_text.py` (22). |

### ISS-304 — publish-downloads could upload an IMG, guess N-1, and prune without asking

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.26 (maintainer script; no image change) |
| **Short id** | DL2 |
| **Problem** | `scripts/publish-downloads.py` defaulted `--previous`, would upload any file in the bake folder (including the multi-GB IMG) and pruned old R2 versions automatically. Nink: enforce the R2 rules in the script, not only in the doc. |
| **Fix** | `--previous` is required (no default; must differ from the version). Only `*.iso` and checksum files may be uploaded; anything else (IMG) fails non-zero before any upload. Pruning happens only with `--prune`: it lists exactly what would be deleted and deletes only after a typed `DELETE` on a TTY; non-interactive or no confirmation deletes nothing. `docs/RELEASE-PROCESS.md` step 14. Tests: `tests/test_publish_downloads_guards.py` (21). For 0.8.26 use `--previous 0.8.18`. |

### ISS-302 — v0.8.25 "release" bake came out as a lab build

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.26 |
| **Short id** | KIND1 |
| **Problem** | `scripts/build.sh` never forwarded the build kind into the build container, so `docker-build-live.sh` fell back to `lab` and the v0.8.25 image says `lab` in `etc/stickllm/build-kind` (and Update Admin correctly refused stable). Store reports: `internal/v0825-lab-vs-release-stable-block.md`, `internal/v0825-how-it-became-lab.md`. |
| **Fix** | `build.sh --kind lab\|release` is mandatory: no default, env `STICKLLM_BUILD_KIND` / `BUILD_KIND` alone is refused, invalid values refused, exit 2 before any docker work. The kind goes into the container (`-e STICKLLM_BUILD_KIND`), the container refuses an empty/unknown kind, the kind is printed at start and end, and after the bake `scripts/check-build-kind.py` reads `etc/stickllm/build-kind` from the ISO's squashfs and fails the bake on mismatch. Update Admin shows the kind of the bake and refuses stable unless it is `release` on every path (`/api/ship`, `/api/sign`, `/api/publish` via `build-kind.json` bound to the tar sha). Tests: `tests/test_build_kind_flag.py` (23), `tests/test_update_admin_kind_progress.py` (13); docker forwarding and the checker proven on the real v0.8.25 ISO (lab PASS, release FAIL). |

### ISS-301 — Version tag created before the update test, on a merge commit instead of the baked commit

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | Docs rule in tree (RELEASE.md, BUILD-RUNBOOK.md, UPDATE-SHIP.md); guard script proposed, needs Nink's go |
| **Short id** | TAG1 |
| **Problem** | Annotated tag `v0.8.25` was created 2026-12-10 21:20:53 EST, 89 s after PR #27 was merged (`c8c421b`). It was created manually with `git tag -a` under this machine's git identity (`Nink <peter_finn@hotmail.com>`, shared by agent sessions), not by any script: no repo script creates tags. The tag message cites the bake tip and both merges. It landed on merge `c8c421b`, before the lab update test passed, while the image is stamped `7ff7e50` (`stickllm.json` `commit`). The only old instruction was RELEASE.md "`git tag vX.Y.Z` on the bake commit", with no update-test gate, no stamp check and no existence check. Nink: keep `v0.8.25` as is (`c8c421b` vs `7ff7e50` differ only by `checksums/v0.8.25.sha256` + 2 docs). |
| **Fix** | Release tag rule: tag only after the lab update test passes and Nink approves; only on the image's stamped `commit` (`BUILD_COMMIT`); `git ls-remote --tags origin vX.Y.Z` and the local check must be empty first; push only `refs/tags/vX.Y.Z`; never move or delete a pushed tag. Proposed guard: `scripts/tag-release.py --version X.Y.Z --bake <dir>`. It reads the stamp from the squashfs, then refuses if the tag exists locally or on origin, if the stamp commit is not on `origin/main`, if the stamp version differs from X.Y.Z, or if no "update test passed" record exists. It prints the exact `git tag` / `git push` commands, and creates the tag only with `--yes`. Not written yet. |

### ISS-300 — No way to switch a stick between lab and prod update channels

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.26. Settings → Updates picker (Production / Lab); `stickllm-updater set-url --default \| --channel lab\|stable` writes one of two fixed URLs atomically or removes the override; lab refused on release builds unless booted with `stickllm.ssh`; kiosk reaches it only via `stickllm-updater-channel@lab/stable.service` (loopback + UI client); exact test-mode sudo entries. Tests: `tests/test_chan1_update_channel.py` (21) |
| **Short id** | CHAN1 |
| **Problem** | The only switch is the root-owned file `Data/stickllm/update-url`. On 0.8.25 nobody can clear it in the field: `stickllm-test` sudo is a fixed list (livepatch, `stickllm-updater check/install/commit/status`; item 31) and the kiosk Terminal has no sudo password. Found when removing the lab override on 10.0.0.165 after the 0.8.18 → 0.8.25 lab update test. |
| **Fix** | Kiosk UI channel picker (About → Updates): shows the current channel / manifest URL clearly; choosing **lab** or **prod** writes or clears the override through a privileged helper (e.g. the updater service or a root-owned helper with a fixed allow-list of two URLs), never by widening `stickllm-test` sudo and never via a shell. Guard so prod users cannot land on lab by accident: lab offered only on test-mode boots (`stickllm.ssh`) and/or behind an explicit confirmation; prod (clear override) always allowed. Alternative or companion: updater subcommand `stickllm-updater set-url --default` / `--channel lab|stable`, added to the test-mode sudo list as a fixed command. Tests: picker state matches resolved URL; lab hidden on release boots; no arbitrary URL accepted. |

### ISS-299 — Update Admin: Sign and publish shows no progress

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.26 (maintainer tool). Update Admin progress bar + step list for prepare (bake check, build kind, sign, verify) and publish (upload tar with bytes, upload manifest, verify host) via `/api/progress`. Tests: `tests/test_update_admin_kind_progress.py` |
| **Short id** | SHIPPROG1 |
| **Problem** | After **Sign and publish** the page shows one static line until the whole sign + upload finishes; a multi-GB tar upload looks hung. |
| **Fix** | Live status/progress per step: sign (+ post-sign verify), upload tar (bytes sent / total), upload manifest; each step ends done/failed. No change to signing, guards or seed handling. |

### ISS-298 — Update Admin: seed copies not wiped consistently

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | Agreed → implement (bake v0.8.26; Nink: log now, do not fix in PR #28) |
| **Short id** | SEEDWIPE1 |
| **Problem** | The advanced `/api/sign` path keeps the seed as plain `bytes` (only `del`), and every path hands `bytes(seed)` to `make-update-bundle.build()` / `build_from_existing_tar()` / `ed.public_key()`; immutable `bytes` cannot be zeroed, so seed copies stay in process memory until garbage collection. `/api/ship` and `seed_info` zero their own `bytearray` only. |
| **Fix (plan)** | One seed holder: `read_seed()` returns a `bytearray` that is passed (not copied) through signing (`sign_manifest` / Ed25519 accept a buffer) and zeroed in one `finally`; `/api/sign` uses the same path; a test asserts the buffer is zero after sign and after a failed guard. |

### ISS-297 — One update-signing process (Update Admin on main) with guards

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.26 (maintainer tool + docs; not in the image) |
| **Short id** | SIGN1 |
| **Problem** | Updates were signed several ways: lab 0.8.17 via `ship-update.py` / `make-update-bundle.py`, stable 0.8.17 via Update Admin launched from the OneDrive Desktop bat, which runs a stale worktree (`stickllm-v0812-int-wt`, old branch at v0.8.18, uncommitted edits, old tars in `out/`). Nothing checked that the seed is the key baked in the image or that the update equals the flashed IMG, and simple mode defaulted min-from to the published version (strands older sticks). |
| **Fix (in tree)** | Update Admin on `main` is the one process ([docs/UPDATE-SHIP.md](docs/UPDATE-SHIP.md)). Signs from the bake folder: ISO/IMG vs `checksums/`, slot from the ISO must equal OS-A `SLOT-MANIFEST` of the IMG, stable needs build kind `release`, the seed must equal the image's `update-pubkey.json` (hand-over only with `handover_pubkey`), min-from fixed at 0.8.16, post-sign `verify_bundle` before the publish dry-run. `Update-Admin.bat` runs its own checkout and refuses non-`main`, dirty or behind. Core in `scripts/make-update-bundle.py`; tests `tests/test_update_signing_guards.py`. |
| **Also** | Seed path confirmation: a path the page found itself (remembered or drive scan) is shown and not read until the operator clicks *Use this key file*; a new or changed path asks again (`read_seed` gate; `tests/test_update_admin_seed_confirm.py`). Launcher's `git fetch` (read-only) documented in the README. |
| **Desktop** | Done with Nink's OK (2026-12-10): shortcut and both Desktop bats call `C:\Users\peter\stickllm-main-wt\tools\update-admin\Update-Admin.bat`. v0.8.25 is a **lab** build (prod key): lab channel only. |

### ISS-296 — Self-test gaps (item 32)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | SELFTEST2 |
| **Fix (in tree)** | SUDO-06 allow-list judge, SUDO-09 via `sudo -l`, BOOT-03 reads the baked version; new BOOT-07 (ordering cycles), BOOT-08 (boot-to-UI), KIOSK-07 (white page), UI-01/02, VAULT-01..03, DATA-01. Tests: `tests/test_v0825_selftest_judges.py`. |

### ISS-295 — Blanket sudo for stickllm-test / stickllm (item 31)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | SUDO10 |
| **Fix (in tree)** | No `(ALL:ALL) ALL` for either user; journal/adm log groups on test boots only. |

### ISS-294 — timesyncd ordering cycle (item 30)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | TSYNC1 |
| **Fix (in tree)** | Dropped the `After=network.target` drop-in that formed the cycle; oneshot kick after network. |

### ISS-293 — Boot regression: slow GRUB → UI, white page (item 29)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 (boot timing unverified until Nink boots the stick) |
| **Short id** | BOOTREG1 |
| **Fix (in tree)** | Non-blocking close-dialogs, KMS bind wait, software GL fallback, first-paint mark + splash; `iommu=pt` / `amd_pstate=active` moved to the `tunetest` entry; Agent Zero after the desktop at idle I/O. |

### ISS-292 — Model config card layout (item 28)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | MCFG2 |
| **Fix (in tree)** | Column layout, max 90vh, scrolling body, pinned Save/Test/Reset. |

### ISS-291 — MoE expert cache flags + per-GPU defaults (item 27)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | MOE1 |
| **Fix (in tree)** | Expert-cache section on the card; per-GPU `model-defaults.toml`. |

### ISS-290 — Big drives: vault cap and DATA grow (item 26)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | BIGDRV1 |
| **Fix (in tree)** | Vault create/grow capped by host free space minus reserve (was 2000/500 GiB). A/B first-boot grow only touches the STICKLLM-DATA partition on the disk holding the live medium. `stickllm-usb-claim` accepts a >512 GiB boot disk when the live medium names it (guessed disks keep the cap). Tests: `tests/test_v0825_big_drives.py`, `tests/test_v0825_vault_bigblob_real.py` (real LUKS, 2.55 TiB sparse on ext4/NTFS). |

### ISS-289 — Download / import into a vault (item 25)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | VDL1 |
| **Fix (in tree)** | Destination picker; `.partial` inside the vault then rename (no RAM stage, no mirror); locked = refusal, full = grow offer; GGUF import with sha256; move-to-vault lists SSD/host models and no longer copies back to the clear host folder. Tests: `tests/test_v0825_vault_downloads.py`. |

### ISS-288 — Several vaults, one passcode (item 24)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Status** | In tree → bake v0.8.25 |
| **Short id** | MVAULT1 |
| **Fix (in tree)** | `stickllm-vaults` registry (primary = existing vault); unlock/lock all; per-vault wrong-passcode wipe; add/grow/move/delete with typed words; re-key all vaults + USB settings, rolled back on failure. Passcodes on stdin / pipe fd only (env var and temp file removed). Extra vaults have no recovery-phrase slot. Tests: `tests/test_v0825_multi_vault.py`, real LUKS re-key in `tests/test_v0825_vault_bigblob_real.py`. |

### ISS-287 — Livepatch integrity and rollback gaps (items 2, 19–23)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Livepatch / updater |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | LPATCH2 |
| **Found by** | Fix list v0.8.24 items 2, 19–23 |
| **Fix (in tree)** | Archives only from `/home/stickllm-test/livepatch/`; create-only rollback deletes created files; rejected apply leaves no backup set, unique backup ids, clean error on corrupt gzip; all members validated before the first write, atomic writes; `--sha256` required plus Ed25519 `<archive>.sig` over the sha256 with the baked update key (`scripts/sign-livepatch.py`); `stickllm-updater` as non-root → one-line error. Tests: `tests/test_livepatch_integrity.py`, `tools/selftest/patch_suite.sh` (PATCH-01..13, `--destructive --sign-seed`). A/B slot rollback untested. |

### ISS-286 — Boot-time ttm / GTT sizing on AMD APUs

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Boot / kernel |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | TTM1 |
| **Found by** | Fix list v0.8.24 item 18 |
| **Fix (in tree)** | `stickllm-ttm-opts` via `/etc/modprobe.d/stickllm-ttm.conf` install hooks (copied into the initrd): ttm `pages_limit` = `page_pool_size` = MemTotal minus 8 GiB (32 GiB RAM and up) or 4 GiB; `amdgpu.gttsize` only on kernels < 6.10; nothing under 12 GiB, on Intel or discrete-only; `stickllm.nottm` opt-out. KERN-01. |

### ISS-285 — Kernel parameters for Default and Test boots

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Boot / GRUB |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | KPARAM1 |
| **Found by** | Fix list v0.8.24 items 17–18 |
| **Fix (in tree)** | `$stickllm_tune` = `amdgpu.ppfeaturemask=0xfff7ffff iommu=pt transparent_hugepage=madvise amd_pstate=active` on entries 1 and 3 (grub.cfg, grub-ab.cfg, isolinux). `pcie_aspm=off` once; no `mitigations=off`. Tests: `tests/test_v0824_grub_kernel.py`; KERN-01..03 on the stick, KERN-04 (other hardware) needs a person. |

### ISS-284 — Safe mode boot entry removed

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Boot / GRUB |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | NOSAFE1 |
| **Found by** | Fix list v0.8.24 item 16 |
| **Fix (in tree)** | Removed from grub.cfg, grub-ab.cfg and isolinux; menu is 1 Server / Local, 2 Terminal, 3 Test - SSH Enabled. Runbooks/selftest drop MODE-SAFE-*; MODE-NOSAFE-01 added. |

### ISS-283 — Hidden GRUB self-test boot

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Boot / test |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | SELFTEST1 |
| **Found by** | Fix list v0.8.24 item 15 |
| **Fix (in tree)** | GRUB `function selftest` (no menu line; `c` → `selftest`), isolinux hidden label. `stickllm-selftest-boot.service` (only with `stickllm.selftest`) runs `run-selftest.py --local` from `/usr/local/share/stickllm/selftest/`, shows PASS/FAIL on tty9, saves the report on the Data partition (else `/run/stickllm`), reboots on a key. MODE-SELFTEST-01. |

### ISS-282 — Terminal mode: F10 vault prompt hangs; no network for SSH

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Term |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | TERMF10 |
| **Found by** | Fix list v0.8.24 item 13 (Nink on v0.8.23 GRUB Terminal) |
| **Fix (in tree)** | Cause: under bash `bind -x` readline leaves the TTY raw, so `input()`/getpass never see Enter (reproduced). Fix: `stickllm-ssh-grant` reads with a line-mode termios helper on /dev/tty; the profile wrapper runs `stty sane` and prints `ssh stickllm-test@<LAN IP>`. `stickllm-net-up.service` (stickllm.ssh without chat) brings up wired + live Wi-Fi. Saved Wi-Fi is vault-encrypted (ISS-166): needs `stickllm-vault unlock`. Tests: `tests/test_terminal_f10_tty.py`. Untested on the stick. |

### ISS-281 — Security review: test-mode sudoers wildcard and kiosk hotfix NOPASSWD

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Security |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | SUDOX1 |
| **Found by** | Nink security review of FIX 9–14 (v0.8.24) |
| **Fix (in tree)** | `/etc/sudoers.d/stickllm-testmode` lists explicit units (restart/status for 12 StickLLM units), livepatch and `stickllm-updater check|install|commit|status` — no wildcards, so `restart stickllm-docs sshd` cannot match. Kiosk `/etc/sudoers.d/stickllm` no longer has passwordless `stickllm-hotfix` (it installs sudoers files = root); `scripts/vm.ps1` vmtest now needs a password for it. SUDO-08/09. |

### ISS-280 — Advanced panel duplicates the Model card (merge them)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Local / UI |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | ADVMERGE1 |
| **Found by** | Nink, v0.8.23 review |
| **Notes** | Remove `#sec-advanced`; move its settings onto the Model card (Ctx slider + quick-pick) with nothing lost. Current Advanced settings: allowed GPUs (`advGpus`), pin models to one GPU (`advPin`), default model (`advDefaultModel`), per-model load: model / ctx / `-ngl` / parallel / `-ctk` / `-ctv` / `--override-tensor` / GPU for this model / mmap / mlock (`advModel`…`advMlock`, `saveAdvModel`), override flags (`advOverride`), app agent toggle (`advAppAgent`). Most per-model fields already exist on the Config card (`openModelConfig` / `mcfgCollect`); GPU allow/pin, default model, override flags and app agent need a new home. Deliverable must list where each old setting lives. |
| **Fix (in tree)** | `#sec-advanced` and the Models-page Advanced panel removed. Models page Model card: context quick pick, Ctx slider + VRAM bar, KV, sampling. GPUs card: allowed GPUs, pin, default model, override flags, app agent toggle. Config card adds parallel, override tensor, GPU for this model, mmap, mlock. Map in `docs/APP-PATCH-ACCEPTANCE.md` item 10. Test: `tests/test_v0824_model_card_merge.py`. |

### ISS-279 — Config card does not show the context actually loaded

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Local / UI + control |
| **Status** | In tree → bake v0.8.24 |
| **Short id** | CTXSHOW1 |
| **Found by** | Nink, v0.8.23 review |
| **Notes** | Show requested and actual loaded context (llama `n_ctx`) on the Config card. Reconcile `overlay/etc/stickllm/profile.toml` `ctx_size = 32768` with control `LLAMA_CTX_DEFAULT = 65536` (UI default). When `--fit` drops context (e.g. to 8192) say so on the card instead of silently. |
| **Fix (in tree)** | Control `llama_loaded_ctx()` reads `/props` `n_ctx`; `load_settings_get` returns `ctx_status` (requested, loaded, note when `--fit` loaded less); Config card shows it. `profile.toml` `ctx_size = 65536` (both profiles). Test: `tests/test_v0824_model_card_merge.py`. |

### ISS-278 — "Qwen3.5 defaults" button applies Qwen numbers to every model

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Local / UI |
| **Status** | Open — In tree → bake v0.8.24 |
| **Short id** | MDEF1 |
| **Found by** | Nink, v0.8.23 review |
| **Fix (in tree)** | Button renamed "Model defaults" (`mcfgModelDefaults`). `load_settings_get` returns `sample_defaults` from the model's GGUF `general.sampling.temp/top_k/top_p/min_p`; a Qwen3.5 file without those keys gets the Qwen3.5 recommendation; any other model gets nothing and the button says so and leaves the fields alone. Test: `tests/test_model_defaults_button.py`. |

### ISS-277 — Health caption shows a planner guess ("about 128 tok/s") instead of real speed

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Local / health |
| **Status** | Open — In tree → bake v0.8.24 |
| **Short id** | TOKS1 |
| **Found by** | v0.8.23 stick test LLM-04 (caption ~128 tok/s; measured ~33 tok/s on RX 570) |
| **Cause** | `/api/health` `llama_load.caption` is the pre-load planner caption (`estimate_tok_s` ballpark). |
| **Fix (in tree)** | FIX 14: gateway records `timings` (`prompt_per_second`, `predicted_per_second`) from the last real chat reply (stream final chunk and non-stream); caption = planner text without its guess + "Prompt: ~X tok/s · Generation: ~Y tok/s". No request yet → no number; another model loaded → no borrowed number; fully cached prompt keeps the last real prompt rate. Model picker estimate unchanged. |


### ISS-276 — App agent disabled at boot; acceptance treated it as a failure

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | App agent / acceptance |
| **Status** | Superseded by item 14 — app agent enabled at boot, In tree → bake v0.8.24 |
| **Short id** | AAGENT1 |
| **Found by** | v0.8.23 stick test SVC-08 / SVC-09 (run 1 FAIL; run 2 PASS after the chat loaded it) |
| **Cause** | By design since 0.5.6/0.5.9 the app agent is experimental and on demand: the bake hook disables it and the chat "App agent: on" toggle runs `appagent_load` (systemctl start + port wait). The selftest expected it active at boot and probed `/` (404 even when up). |
| **Fix (in tree)** | FIX 13 decision: keep on demand (no boot RAM/CPU, DynamicUser, loopback only; uses the shared chat model). Acceptance D (+ new M) starts it first (chat toggle, or `sudo -n systemctl restart stickllm-appagent` under FIX 9), then `/health` 200. SVC-08/09 updated; tests pin hook-disabled + control start path. |


### ISS-275 — "Agent Zero status monitor stopped" while Agent Zero is still installing/starting

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Kiosk / Agent Zero status |
| **Status** | Open — In tree → bake v0.8.24 |
| **Short id** | A0PROG1 |
| **Found by** | v0.8.23 stick test KIOSK-06 / KIOSK-04 (Nink saw an error starting A0) |
| **Cause** | ISS-261 stale-poller check fired on any `state=starting`; steps 1–5 (written by `start_step`, no poller yet) have no `poller_ts`, so the status flipped to error until step 6. A retry could also carry an old `poller_ts`. |
| **Fix (in tree)** | FIX 12: stale check only at step 6 (phase `health`); missing first beat gets `POLLER_STALE_S` from the status-file mtime; never error while `stickllm-agent-install` / `stickllm-agent` / `stickllm-agent-ready` is `activating`. Kiosk line: "Agent Zero installing… (step N of 6: name NN%)" / "Agent Zero starting… (…)". A dead step-6 poller still surfaces. |


### ISS-274 — F10 prompt/result wording (vault password; minimal result screen)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Test-mode SSH / local F10 |
| **Status** | Open — In tree → bake v0.8.24 |
| **Short id** | F10TXT |
| **Found by** | v0.8.23 stick test SEC-11 (Nink) |
| **Cause** | Prompt said "Vault passcode (does not unlock the vault)"; result showed user@host, host key and help text. |
| **Fix (in tree)** | FIX 11: `zenity --forms` with field label and text exactly "Enter vault password" (hidden entry); TTY prompt same label. Result screen = password, "Use within 5 minutes", "SSH stays open 59 minutes" (keep-open shows its remaining minutes). Password only on the dialog's stdin; grant CLI has no network imports and never prints/logs it. Host key still via `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the console. |


### ISS-273 — F10 opens a new grant dialog per press; zenity orphaned after timeout

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Test-mode SSH (`stickllm.ssh`) / local F10 |
| **Status** | Open — In tree → bake v0.8.24 (security review required) |
| **Short id** | F10LOCK |
| **Found by** | v0.8.23 stick tests SEC-09 / SEC-10 |
| **Cause** | No single-instance lock in `stickllm-ssh-grant`; `subprocess.run(timeout=600)` killed `runuser` only, leaving the `zenity` child; no zenity timeout; nothing cleared stray dialogs on a desktop reload. |
| **Fix (in tree)** | FIX 10: non-blocking `flock` on `/run/stickllm/ssh-grant-dialog.lock` (second press focuses the open dialog and exits); every dialog runs with `start_new_session=True` and its process group is killed on timeout, on exit (atexit + SIGTERM/HUP/INT) and after it closes; `zenity --timeout=60` on prompts (result screen 300 s); `stickllm-ssh-grant --close-dialogs` called from `restore_display_console` on every desktop (re)start. Offline: 3 concurrent presses → 1 dialog; timed-out child gone (Linux). |


### ISS-272 — Test-mode NOPASSWD granted to kiosk user, not the SSH user (livepatch unusable)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Test-mode SSH (`stickllm.ssh`) |
| **Status** | Open — In tree → bake v0.8.24 (security review required) |
| **Short id** | SUDO9 |
| **Found by** | v0.8.23 stick tests SUDO-02/03/06, PATCH-01..03 |
| **Cause** | FIX 7 wrote `stickllm ALL=(root) NOPASSWD: …` but SSH logs in as `stickllm-test`; livepatch only accepted `/home/stickllm/livepatch` (not writable by `stickllm-test`). Also `90-stickllm-testmode` sorts before `stickllm-ssh`, whose password `ALL` rule would win for the same user (last match). |
| **Fix (in tree)** | FIX 9: bootstrap writes `/etc/sudoers.d/stickllm-testmode` (sorts last) for `${TEST_USER}` only: systemctl restart/status `stickllm-*` + `/usr/local/sbin/stickllm-livepatch`; kiosk `stickllm` gets none; legacy `90-…` removed; console-setup removes both when `stickllm.ssh` is off; release path removes both. `TAR_ROOT=/home/stickllm-test/livepatch` (bootstrap creates, owner stickllm-test, 0700); archive must sit directly in it and is opened with `O_NOFOLLOW` via a dir fd. Offline: sudoers last-match model + `visudo -cf` + apply/rollback sha256 (Linux). |


### ISS-271 — ISS-099 health-subshell gate false-positive after ISS-261

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Bake / overlay pre-bake gate |
| **Status** | Open — In tree → bake v0.8.23 (bake-1 blocker; proven isolated) |
| **Short id** | A0GATE1 |
| **Found by** | Bake 1 of 2 v0.8.23 (`BAKE_EXIT=1`) |
| **Cause** | ISS-261 removed the background health subshell that ended at `) 9>&- &`. Pre-bake / smoke / ISS-099 tests still split on that marker; when absent, they scanned to EOF and flagged valid function `local`s (`restarts`, `c_err`, `start_agent_unit`). |
| **Fix (in tree)** | Only scan for forbidden `local` when `) 9>&- &` still follows `start_step health 6`; otherwise require readiness unit path (ISS-261). Proven: isolated gate script + `pytest tests/test_overlay_integrity_099.py` (7 passed) + smoke awk. |


### ISS-270 — Dec 8 app-patch gaps vs v0.8.22 (Files/Notepad/Solitaire + CI + test-mode livepatch)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | App agent / Agent Zero / test-mode SSH |
| **Status** | Open — In tree → bake (post-v0.8.22); stick acceptance pending |
| **Short id** | APPATCH1 |
| **Found by** | Nink / AUDIT-APP-PATCHES-v0822.md |
| **Cause** | Dec 8 JS adapters shipped; Python manuals lagged (Files delete missing `confirm:true`; Notepad `save_as: true` opened picker; Solitaire LEGAL MOVES wording + v8 new_game/stuck). No CI tying manuals to adapters. files-legacy adapter still had `window.confirm`. Test-mode SSH user could not live-patch without full sudo/rebake. |
| **Fix (in tree)** | FIX1 FilesApp `confirm:true` + MANUAL_files; FIX2 NotepadApp string `save_as` + MANUAL_notepad; FIX3 LEGAL MOVES `none, so draw`; FIX4 Solitaire new_game noop + `stuck` + worked example + A0 SKILL/app_act; FIX5 `check_manual_refs.py` + `docs/APP-PATCH-MANIFEST.json` bake gate; FIX6 sync files-legacy adapter; FIX7 `/etc/sudoers.d/90-stickllm-testmode` (stickllm.ssh only) + `/usr/local/sbin/stickllm-livepatch` (`--list` / `--rollback` [date-id]). FIX8 F10 re-shows SSH password OSD above kiosk (60 s; loopback-only). No bake/flash without Nink. Security review required before bake for FIX7. |


### ISS-269 — Qwen3.5-9B+mmproj capped at 32K; need per-model config cards (MC1)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Local kiosk / Models / llama.cpp Vulkan |
| **Status** | Open — In tree → bake (post-v0.8.22); stick acceptance pending |
| **Short id** | MC1 |
| **Found by** | Nink — RX 570 8 GB race: measured 64K q8_0 + all layers + mmproj CPU ≈ 6.5 GB / 23 tok/s |
| **Cause** | (1) `kv_bytes_per_token` counted every layer as full attention (hybrid Qwen3.5 KV ~3–4× overestimate). (2) `plan_gpu_fit` charged a flat 1.5 GiB buffer + full mmproj even when the projector runs on CPU. (3) Only global Advanced override existed; `--no-mmproj-offload` not allowlisted. |
| **Fix (in tree)** | Hybrid KV from GGUF interval / layer_types / arch defaults + fixed recurrent state; ctx-scaled compute buffer; mmproj charged only when GPU-offloaded. Per-model Config card (ctx/ngl/KV/vision CPU|GPU/spec/sampling) in `load-settings.json`; precedence card › override › planner; honor saved ctx; one auto fallback keeps the card. Allowlist `--no-mmproj-offload` / `--mmproj` / sampling / `--spec-type ngram-mod`. Queue auto-advance; bare `mmproj-F16` pairing; download filename sanitize. |


### ISS-268 — Last/default model never auto-loads on boot (SM1)

| | |
|---|---|
| **Date** | 2026-12-10 |
| **Mode** | Local kiosk / vault unlock |
| **Status** | Open — In tree → bake (post-v0.8.22); stick acceptance pending |
| **Short id** | SM1 |
| **Found by** | Nink — dealcheck over SSH on v0.8.22 test boot |
| **Cause** | `stickllm-llama.service` needs `/run/stickllm/model.env`; `restore_last_model()` existed but nothing called it after the OOM fix removed ensure-addons restore. Advanced Default model was display-only. |
| **Fix (in tree)** | Settings → Advanced: Startup model dropdown + Load at startup. Persist `startup-model.json` (vault/USB). `stickllm-startup-model.service` runs once after A0 running/error (never parallel with A0 init). |


### ISS-267 — F10 SSH password OSD not visible / not triggered (SSOSD1)

| | |
|---|---|
| **Date** | 2026-12-09 / root-cause update 2026-12-10 |
| **Mode** | Test/Terminal kiosk (stickllm.ssh) |
| **Status** | Open — In tree → bake (post-v0.8.22); stick acceptance pending |
| **Short id** | SSOSD1 |
| **Found by** | Nink — F10 from desktop; dealcheck over SSH |
| **Cause** | (1) `issueSshHotkey()` only fetched `/api/health` and never triggered OSD. (2) `stickllm-ssh-osd.service` oneshot at boot only. (3) Hotkey unit may be missing on image. (4) No plain F10 in xfce shortcuts. (5) Help text claimed F10 shows password. OSD also could sit behind fullscreen Chromium. |
| **Fix (in tree)** | Local F10 → control `ssh_show_osd` (show only; no secret in JSON). OSD `--on-top` / wmctrl raise, ~30s dismiss. Help text matches. Fallback: `stickllm-ssh-grant` on console. |


### ISS-266 — Second A0 start in same boot / unclean leftover container (A0S5)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Agent Zero start (hypothesis H3) |
| **Status** | Open — In tree → bake (post-v0.8.22) |
| **Short id** | A0S5 |
| **Found by** | Nink RCA — hung boot was a second start after dockerd restart |
| **Fix (in tree)** | Graceful `docker stop -t 20` before run; stop A0 before dockerd halt; pre-start scan + quarantine bad `chat.json`; `start_count_this_boot` + start reason in status. |


### ISS-265 — F10 "Failed to fetch" + empty journal-previous (F10J1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Local kiosk |
| **Status** | Open — In tree → bake (post-v0.8.22) |
| **Short id** | F10J1 |
| **Found by** | Nink — 23:04 boot: current 230 KB, previous 0 bytes |
| **Fix (in tree)** | Honest F10 offline toast; rotate current→previous before rewrite; 60s + shutdown flush; gateway liveness on bootstatus. |


### ISS-264 — A0 init network / watch-tree dependence (A0OFF1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Agent Zero first start |
| **Status** | Open — In tree → bake (post-v0.8.22) |
| **Short id** | A0OFF1 |
| **Found by** | Nink RCA (H2) |
| **Fix (in tree)** | Default HF/transformers/datasets offline + short hub timeouts; HF/ST caches outside `/a0/usr`; wait DATA/SSD + dockerd socket + egress (30s) before `docker run`. |


### ISS-263 — A0 hang diagnostics (A0DIAG1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Agent Zero hang |
| **Status** | Open — In tree → bake (post-v0.8.22) |
| **Short id** | A0DIAG1 |
| **Found by** | Nink RCA (defect B not pinned) |
| **Fix (in tree)** | StickLLM sitecustomize (faulthandler SIGUSR2 + 180s dump); host capture stacks/proc/net (no Env); docker log-driver local 5m×2; host py-spy on non-release bakes. |


### ISS-262 — Bounded A0 startup watchdog (A0WD1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Agent Zero start |
| **Status** | Open — In tree → bake (post-v0.8.22) |
| **Short id** | A0WD1 |
| **Found by** | Nink RCA |
| **Fix (in tree)** | 240s (600s first install) deadline → diagnostics + `docker restart` (max 2, 10s/30s backoff) → visible error with top frame. Status shows attempt N of 3. Never wipe images/volumes. Related: ISS-088. |


### ISS-261 — Readiness poller dies silently on empty a0-init.log (A0POL1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Agent Zero start (confirmed healthy boot 23:05) |
| **Status** | Open — In tree → bake (post-v0.8.22) |
| **Short id** | A0POL1 |
| **Found by** | Nink RCA — root cause A PROVEN |
| **Cause** | Bash step-6 subshell under `set -euo pipefail`: `detail="$(grep…\|…)"` exits 1 on empty log → poller dies iteration 1; status freezes at step 6; timeout never runs. Same class as ISS-199. |
| **Fix (in tree)** | Python `a0-readiness` / `a0-watchdog` via `stickllm-agent-ready.service`; heartbeats `poller_ts`; stale → "Agent Zero status monitor stopped". Root-causes ISS-199. Related: ISS-088, ISS-099. |


### ISS-260 — Maintenance SSH v5.2 (SSHv52)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Maintenance SSH (GRUB 2/3/4) |
| **Status** | Open — In tree → bake (post-v0.8.22); stick acceptance pending |
| **Short id** | SSHv52 |
| **Found by** | Nink — SSH-ACCESS-PLAN.md status v5.2 |
| **Summary** | No boot password; F10 / stickllm-ssh-grant after vault passcode; single-use 5-min grant; EFF 5-word password; unified lock; release images ignore stickllm.ssh. |
| **Fix (in tree)** | Grant module + PAM consume + prep/sessiond/hotkey; remove `__stickllmKioskSsh`; Safe boot gets stickllm.ssh; dedicated `stickllm-test`; Kex from `sshd -Q kex`; PerSourceMaxStartups/NetBlockSize; acceptance matrix docs/SSH-V52-ACCEPTANCE.md. |



### ISS-259 — A0 wipe parent gate before any deletion (A0P1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Agent Zero / DATA docker graph |
| **Status** | Open — In tree → bake v0.8.23 (post-v0.8.22) |
| **Short id** | A0P1 |
| **Found by** | Nink stick test (partial FAIL on wipe_a0_image) |
| **Cause** | Parent check only ran inside `fail_safe`; readable `repositories.json` skipped missing/empty parents; fail-safe still scrubbed A0 imagedb/repos; early `_full_docker_graph_wipe` ran before parent gate. |
| **Fix (in tree)** | Compute parent-file status first; gate every selective and early full-wipe path; on bad parent delete nothing (no chains/imagedb/repos/full wipe); `ok=False` + `reflash_required:layer_parent_unreadable`. Unit tests (i)(ii)(iii). |


### ISS-258 — Wi-Fi psk vault + live NM only (WIFI1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Local kiosk `.165` (v0.8.21 Lexar) |
| **Status** | Closed — by design (confirmed read-only; no code change) |
| **Short id** | WIFI1 |
| **Found by** | Grok / TEST-RESULTS-v0.8.21.md |
| **Summary** | Confirm Wi-Fi `psk=` is not stored on unencrypted media. |
| **Findings** | Live NM `0600` + LUKS vault copy only. Settings partition: no psk. DATA `*.nmconnection` hits are only under `stickllm-docker/overlay2/…/var/run/live/overlay/rw/…` (container-visible live overlay paths), not product Wi-Fi persistence. |

### ISS-257 — FileBrowser Quantum CHDIR loop before DATA dir exists (FBCH1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Boot / Files |
| **Status** | Open — In tree → bake v0.8.22 |
| **Short id** | FBCH1 |
| **Found by** | Grok TEST-RESULTS: 24× “Changing to the requested working directory failed” |
| **Cause** | Unit set `WorkingDirectory=` under DATA; systemd chdirs before `ExecStartPre`, so missing dir → status 200/CHDIR every `RestartSec`. |
| **Fix (in tree)** | Drop `WorkingDirectory`; `RequiresMountsFor` + `mkdir -p` in `ExecStartPre`; absolute `ExecStart` paths. |

### ISS-256 — SSH password embedded in loopback kiosk HTML (SSHPW1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Test / Terminal (stickllm.ssh) |
| **Status** | Open — In tree → bake v0.8.22 |
| **Short id** | SSHPW1 |
| **Found by** | Grok: `__stickllmKioskSsh.ssh_password` plaintext on `http://127.0.0.1/` (LAN `/` and `/api/health` already clean) |
| **Fix (in tree)** | Inject status only (`ssh_password: null`); local X11 `stickllm-ssh-osd` streams password on stdin only (no msg file/argv/env/clipboard); UI Copy/Paste hidden; dead `_ssh_password_local` removed. |

### ISS-255 — First-boot white kiosk until F5 (KIOSK1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Local kiosk first boot |
| **Status** | Open — In tree → bake v0.8.22 |
| **Short id** | KIOSK1 |
| **Found by** | Nink + Grok TEST-RESULTS |
| **Cause** | Chromium opened before usable JS/assets; window title always `StickLLM` so title-based F5 never fired on blank pages. |
| **Fix (in tree)** | `wait_gateway_ready`; app.js `POST /api/ui-boot` → `/run/stickllm/ui-boot.ready`; `schedule_home_reload` one F5 only if marker missing after 8s (never during setup once app.js booted); Chromium stderr log. |

### ISS-254 — A0 install exec-format + 11 min load after power-cut (A0L1)

| | |
|---|---|
| **Date** | 2026-12-09 |
| **Mode** | Boot `stickllm-agent-install` (A/B DATA bundle) |
| **Status** | Open — In tree → bake v0.8.22 (L5-R parent fail-closed) |
| **Short id** | A0L1 |
| **Found by** | Grok TEST-RESULTS: `exec /bin/sh: exec format error`; 0-byte overlay layers after mid-load power loss |
| **Cause** | Power-cut mid-`docker load` left 0-byte layer files; next boot reused them; smoke hung ~8 min in `ovl_sync_fs`; failed smoke did not wipe graph. Review of 7bafbb8/51d6f65/59f0301/2bf77b9: `timeout docker_cli` 127; wipe cleared marker + wrong repos shape; timeout left in-progress so next start wiped; `docker rmi` no-op when config absent; bad repos/empty repos/malformed non-A0 could still full-wipe or orphan-sweep foreign layers. |
| **Fix (in tree)** | in-progress → wipe; after sync → smoke-pending (smoke only, never wipe); install_running guard before wipe; any-layer 0-byte critical → corrupt; real `docker_bin` smoke + `rm -f` between retries; offline A0 wipe (engine-only full wipe when A0-only; fail-safe L1–L5 transitive ancestors; missing/empty/unreadable non-A0 `parent` → delete no A0 + `reflash_required:layer_parent_unreadable`; write-status) + `Repositories` scrub; release/halt dockerd before wipe; do-not-unplug. |

### ISS-253 — Stick manuals/audio/voice bake-in (MAN1 / AUD1)

| | |
|---|---|
| **Date** | 2026-12-08 |
| **Mode** | Local kiosk + bake |
| **Status** | Open — In tree → v0.8.20 bake |
| **Short id** | MAN1 / AUD1 |
| **Found by** | Nink manual test stick + `E:\stickllm-manuals\CHANGES-FOR-CURSOR.md` |
| **Summary** | Live PipeWire/Kokoro/Whisper base.en + app manuals/adapters + Files A0 bridge + vault size table + docs restart loop must bake into the image. |
| **Fix (in tree)** | PipeWire unit, voice seed from host cache, manuals/SKILL/app_act, XDG on browser_open, max_tokens 6144, docs exit 0. Plus StickLLM Kokoro `:8179`, conversation mode, speaker tray, Quantum follow, appagent A–G, pause→relay cancel, Documents mount, OO poll doc_key. |

### ISS-252 — NVIDIA pin install self-copies .run in WORKDIR (NVCP1)

| | |
|---|---|
| **Date** | 2026-12-08 |
| **Mode** | Bake (live-build chroot hook 0120) |
| **Status** | Open — In tree → bake 2; isolated bake-layout proof required before bake |
| **Short id** | NVCP1 |
| **Found by** | Bake 1 of 2 for v0.8.19: `cp: '.../NVIDIA-….run' and '.../NVIDIA-….run' are the same file` |
| **Cause** | Hook 0120 copies staged `.run` into `/tmp/stickllm-nvidia-pin/` and sets `STICKLLM_NVIDIA_RUN` to that path; `nvidia-run-pin-install.sh` always `cp`’d into the same WORKDIR filename → self-copy. Prior isolated proof used `/cache/…` (different path) so it passed. Not network. |
| **Fix (in tree)** | Skip `cp` when source `-ef` dest; hook logs staged copy; 0130 same-file guard; unit tests + bake-layout proof. |

### ISS-251 — Live Files hotfix shipped UI without gateway/Quantum unit (FBQ2)

| | |
|---|---|
| **Date** | 2026-12-08 |
| **Mode** | Local kiosk `.165` + bake wiring |
| **Status** | Open — In tree → bake 2 |
| **Short id** | FBQ2 |
| **Found by** | Nink: after “Files/Quantum” live hotfix, Files opened old UI / stuck; Quantum binary existed but no unit + old gateway (no `/apps/files`→8088). |
| **Cause** | Partial hotfix: `app.js` opened `/apps/files/` expecting Quantum; image/gateway on stick lacked 8088 proxy and `stickllm-filebrowser-quantum.service` was never enabled in bake (0130 installed binary only). |
| **Fix (in tree)** | 0130 `systemctl enable` Quantum unit; `check-files-quantum.sh` (binary + enabled wants + gateway `/apps/files`+`8088`) in docker-build + smoke; live restore of gateway+unit on `.165`. |

### ISS-250 — Live hotfix flat-backup overwrote desk `index.html` with Files (IDX1)

| | |
|---|---|
| **Date** | 2026-12-08 |
| **Mode** | Local kiosk `.165` |
| **Status** | Open — In tree → bake 2 |
| **Short id** | IDX1 |
| **Found by** | Nink: kiosk full-screen old Files page; F5 could not escape |
| **Cause** | Hotfix backup/install used basename-only paths; `apps/files/index.html` replaced `/opt/stickllm/ui/index.html`. Chromium `--app=http://127.0.0.1/` served Files as the whole desk. |
| **Fix (in tree)** | Restored desk UI on stick; `check-desk-ui.sh` fails bake if desk index is Files / missing app.js·desktop.js; committed `scripts/live-hotfix-stick.py` (exact remote maps + sha verify + served title checks). |

### ISS-249 — Strata context slider Load does not change --max-context (CTX2)

| | |
|---|---|
| **Date** | 2026-12-08 |
| **Mode** | Local / kiosk Strata (lab Lexar 10.0.0.167) |
| **Status** | Open — In tree → next bake; lab-hotfixed on `.167` |
| **Short id** | CTX2 |
| **Found by** | Nink: “changing context size no longer working?” / “we had a problem with this before” |
| **Prior fix** | **e043ca6** (2026-10-14): “Enable Activate to reload running model when context slider changes” — llama.cpp only (`STICKLLM_CTX_SIZE` + `--ctx-size`). **ISS-179 / CTX1** (Vulkan honour selected ctx). Neither covered Strata. |
| **Cause** | `experimental_strata_model_activate` treated `already_ready` as a no-op reload: rewrote `STICKLLM_CTX=` in `model.env` and returned ok, but left the engine at `--max-context 65536`. `active_ctx_size()` also ignored `STICKLLM_CTX` / Strata `--max-context`, so the UI could not see the live size. Not caused by ISS-248 (no `unload_blocked` on same-model ctx change). |
| **Fix (in tree)** | When live `--max-context` ≠ slider, unload+load with `context`/`contextChosen` (and patch run-config JSON); refuse mid-generation; write both `STICKLLM_CTX` and `STICKLLM_CTX_SIZE`; extend `active_ctx_size`. Same spirit as e043ca6. |
| **Retry** | Models → select loaded Qwen4 → set Context to 32K → **Reload with these settings** → wait until healthy → About/health should show `max_context: 32768`. Then 64K again. Finish any chat first if told. |

### ISS-248 — Strata Compact/PLE install unloads running model (SD1)

| | |
|---|---|
| **Date** | 2026-12-08 |
| **Mode** | Local / kiosk Strata (lab Lexar 10.0.0.167) |
| **Status** | Open — In tree → next bake; lab-hotfixed on `.167` |
| **Short id** | SD1 |
| **Found by** | Nink: Qwen4 UD-IQ4_XS unloaded mid-generation during ML8/ML8b B17 PLE badge / Compact install; afterward Load failed (`Finish or cancel the current engine operation` / stale activate) while Compact `setup.py` + PLE curl held the host. |
| **Cause** | Strata's native `install` job **unloads every loaded model** before setup (`native-control.mjs`). StickLLM `experimental_strata_model_download` (and activate's register-via-install path) posted that install without refusing when a model was already loaded. Companion `ple_download` itself is safe (HF enqueue only); the Compact Strata install job that started ~00:46 was the eject. Stuck install then blocked re-activate until cancelled; PLE curl on the same Host SSD also starved the reload. |
| **Fix (in tree)** | Refuse Strata install/download (and activate register-install) while any instance is loaded (`unload_blocked`); refuse switching/unload while generation is busy; defer MTP reload when `restartNeeded` during a chat. PLE badge path unchanged (never install). |
| **Lab restore** | Cancelled Compact install job; paused PLE curl briefly; re-activated `qwen4-35b-a3b-ud-iq4_xs` — `:8080` health ok / `llama_ok`. |
| **Related** | ISS-241 / ML8; ISS-108 (missing-engine refuse-before-unload). |

### ISS-246 — Storage picker lists OSA/OSB/experimental + stale unplugged mounts (DRV1)

| | |
|---|---|
| **Status** | Open — In tree → next bake; lab `.167` hotfixed (vault `list_devices` + `storage_targets` + Files sources) |
| **Short id** | DRV1 |
| **Found by** | Nink (2026-12-08): Settings → Storage & Vault “Choose data location” showed Host SSD, StickLLM stick, Other mount STICKLLM-OSA/OSB, experimental, Other USB |
| **Cause** | `list_devices` treated almost every `findmnt` mount as selectable; `storage_targets` listed every `/mnt/stickllm-host/*` child including A/B; Files Quantum hosted USB mounts the same way until filtered. Unplugged USBs left ghost mounts. |
| **Fix (in tree)** | Hide StickLLM system labels/paths; lazy-unmount stale host mounts; refuse Mount of OSA/OSB/BT/SETTINGS; UI belt filter; **`list_storage_targets` + Files `host_mount_points` skip OSA/OSB** |
| **Related** | ISS-241 data location; ISS-247 Files sources |

### ISS-247 — Files app down: Quantum binary missing from v0.8.19 squash (FBQ1)

| | |
|---|---|
| **Status** | Open — In tree → next bake; lab Lexar hot-installed binary on `.167` |
| **Short id** | FBQ1 |
| **Found by** | Nink (2026-12-08): “files doesnt work” on Local v0.8.19 |
| **Cause** | `/usr/local/lib/stickllm/filebrowser-quantum/filebrowser` absent; unit skipped; gateway 503 `filebrowser_down`. Bake hook soft-skipped when pin not in mount (same class as NVPIN1). Not DRV1/KMS. Secondary: Quantum indexes a few seconds before listen. |
| **Fix (in tree)** | Hook fails without pin; smoke/docker gates; DATA-or-baked ConditionPathExists; seed DATA-only OK; gateway connect retries; skip OSA/OSB in Files sources. |
| **Related** | FileBrowser Quantum pin `baea867`; NVPIN1 |

### ISS-245 — v0.8.19 baked without NVIDIA proprietary driver (NVPIN1)

| | |
|---|---|
| **Status** | Open — In tree → next bake; lab Lexar hot-installed 575.57.08 |
| **Short id** | NVPIN1 |
| **Found by** | Nink (2026-12-07): Local hang / “NVIDIA KMS not active”; Terminal showed no `nvidia.ko` / no `nvidia-smi` |
| **Cause** | Bake log: `missing /stickllm/live-build/nvidia-driver.pin — leaving apt nvidia packages as-is` (hook soft-`exit 0`). Pin is in git since `23f31ae`, but the bake mount/context did not see it, and the hook **soft-skipped** instead of failing. Squashfs shipped with no proprietary driver. |
| **Fix (in tree)** | Hook **fails** if pin missing or `nvidia-smi`/`nvidia.ko` absent; `docker-build-live.sh` + `smoke-iso-verify.sh` gate the same; unit `tests/test_nvidia_driver_pin.py`. Pin remains committed. |
| **Extension (Nink 2026-12-08)** | Gate also fails if there is **no `nvidia.ko` for the shipped kernel**, or if the installed/pinned driver is **below 575.51** (Strata cuda12). Shared `scripts/lib/nvidia_bake_gate.py` prints kernel + driver in the build log; tests pass at 575.57.08 and fail at 550.x / missing. |
| **Lab stick** | Installed 575.57.08 `.run` on Terminal; `nvidia-smi` OK; `modeset=Y`; rebuilding OSA squashfs for persistence. **No ISO** until Nink OK. |
| **Related** | ISS-241 / ML5c (575 pin); KMS no-remount / alias fix. |

### ISS-241 — Kiosk model loading: ngram exclude, PLE, data location, Strata pack, override (ML1–ML8)

| | |
|---|---|
| **Date** | 2026-12-07 |
| **Mode** | Local / kiosk (3090 lab 10.0.0.165) |
| **Status** | Open — In tree → bake **v0.8.19** |
| **Found by** | Nink on RTX 3090: Qwen4-35B-A3B GSQ IQ3_S + ngram USB; kiosk loaded ngram BF16 as main; Strata Set default missing CUDA pack; downloads aimed at nearly-full model USB. |
| **ML1** | Exclude n-gram/PLE GGUFs (name 
gram / metadata) from model list + auto-restore. |
| **ML2** | Auto --ple on every load stage; -00001-of-00002 without -00002 OK when matching ngram present. |
| **ML3** | /api/health + model.env show the weights actually loaded; rgv_preview keeps --model path. |
| **ML4** | Separate **data location** (downloads) from **model sources** (read-only scan). Free-space warn before download. |
| **ML5** | Strata download includes strata-q4-lite/strata-engine CUDA pack + checksum; plain-words driver min (575.51); rebuild components from data location at boot; bake pin **575.57.08**. **ML5b alesha-pro swap DECLINED** — stay Niko1221/Strata. |
| **ML6** | Partial offload via --fit then smaller ctx → q8_0 KV → CPU; plain-words mode. |
| **ML7** | Settings → Advanced override: allowlisted flags only; reset; auto-drop after failed load. |
| **ML8 / ML8b** | PLE badge click-to-download; Strata Compact also queues MTP.strata + Drafting→MTP. |
| **Tests** | 	ests/test_kiosk_model_loading_fixes.py, 	ests/test_ple_companion.py. |
| **Short ids** | **ML1**…**ML8b** |

### ISS-244 — About shows sticky firstboot fail (“Storage could not be expanded…”) (FB1)

| | |
|---|---|
| **Date** | 2026-12-07 |
| **Mode** | A/B firstboot (stickllm_firstboot.py) / About |
| **Status** | Open — Agreed → implement → bake **v0.8.19** (docs queued) |
| **Found by** | Nink on 128 GB stick after reboot onto committed slot A. About falsely shows the grow-fail string while DATA is already full and Agent Zero is running. |
| **Cause** | Sticky grow.json ailed + max retries never re-checks a healthy disk; _data_geometry last-partition check can leave a permanent fail. |
| **Fix (planned)** | Re-verify when DATA already fills the disk; clear sticky failed; harden geometry. Short id **FB1**. |
| **Related** | ISS-181 / ISS-186 / ISS-189. |

### ISS-243 — Check for updates should show “vX.Y.Z, up to date” (USTAT1)

| | |
|---|---|
| **Date** | 2026-12-07 |
| **Mode** | Kiosk About / Settings update status paint |
| **Status** | Open — Agreed → implement → bake **v0.8.19** |
| **Found by** | Nink: after Check, status should show e.g. **0.8.18, up to date** instead of bare “Current Version”. |
| **Cause** | updPaint forces idle/up-to-date messages to literal **Current Version**. |
| **Fix (planned)** | Use {running}, up to date. Short id **USTAT1**. |
| **Related** | ISS-242 / ULOC1; ISS-224 / SU1. |

### ISS-242 — Check for updates lives in two places; pick one (ULOC1)

| | |
|---|---|
| **Date** | 2026-12-07 |
| **Mode** | Kiosk Settings → System / About → Updates |
| **Status** | Open — Agreed → implement → bake **v0.8.19** |
| **Found by** | Nink: Check exists under both System and About. |
| **Recommendation** | Keep Check/Install/progress under **About → Updates**; Settings → System links there. |
| **Fix (planned)** | Implement recommendation; one paint path. Short id **ULOC1**. |
| **Related** | ISS-224 / SU1, ISS-230 / SU2, ISS-243 / USTAT1. |

### ISS-240 — Trial commit requires a loaded model via /health 503 (HC1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Updater os_commit / gateway /health |
| **Status** | **Decided for v0.8.19: (1) leave as is** — model still required for /health 200; TRIAL1 kick stays. Options (2)/(3) deferred. |
| **Found by** | Nink: Lexar trial slot B; /health 503 “no model” while /api/health 200. |
| **Facts** | ui/gateway require /health 200 (llama_ok). TRIAL1 kicks Spark. GRUB burns 	ries_left per trial boot. |
| **Options** | (1) leave as is · (2) OS/services health only · (3) keep model requirement but surface in UI. |
| **Related** | ISS-226 / TRIAL1. |

### ISS-239 — OS update progress bar stalls mid-download then vanishes during Install (UPB1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Kiosk About / Settings Updates UI + updater |
| **Status** | Open — In tree on `main` → bake **v0.8.19** (**not** in shipped v0.8.18 ISO/img `4d44e3c2…` / `859d2f47…`) |
| **Found by** | Nink (Lexar 0.8.18 → lab 0.8.19 Install): bar ~75% then paused; then “Installing update” with **no** bar; then Restart. Same class of report earlier when Download UI was skipped / Install had no % — see ISS-229 clean-boot note + coordinator `internal/v0817-stock-selfupdate-errno30.md` (“Why no Download progress”). |
| **Cause** | Download progress throttled and never forced to 100% before `verifying`; `installing` wrote no `progress_percent`; gateway only derived % from `done/bytes` (absent in install); UI hid `#updBarRow` unless `progress_percent != null`. |
| **Fix (in tree)** | Updater writes `progress_percent` through download (ends at 100), verify (100), and install extract/prepare/verify (0→100). Gateway prefers that field. UI keeps the bar visible for all busy states (indeterminate if % missing). Short id **UPB1**. |
| **Tests** | `tests/test_updater.py` (`test_progress_percent_helper_and_stage_reaches_100`, `test_install_reports_progress_during_write`). |

### ISS-238 — Staging cleanup after successful Install (STG1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Updater / DATA |
| **Status** | Open — In tree → bake v0.8.18 |
| **Found by** | Lab stick left `os-0.8.17.tar` + `os-0.8.19.tar` under `updates/staging/` (~4.3 GiB). |
| **Fix (in tree)** | `cleanup_staging()` after successful `install()` removes `StickLLM-os-*.tar` / `os-*.tar` / `*.tar.part` from staging. Short id **STG1**. |

### ISS-234 — Devices & Pairing: QR first, Wi‑Fi last; SSH password behind View (DP1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Local (kiosk Settings → Devices & Pairing) |
| **Status** | Open — in tree → bake v0.8.18; lab-hotfixed on `10.0.0.165` |
| **Found by** | Nink: page order put Wi‑Fi/LAN pair above StickLink QR; SSH password always visible at oversized font. |
| **Fix (in tree)** | Reorder: StickLink `#sl1:` QR card at top; LAN/Wi‑Fi pair card at bottom. SSH password masked until **View** (toggle **Hide**); F10 / Show SSH still reveals. Restore Settings password font to **13px** mono (pre-PW1; keep exact hyphenated BIP39 form). Files: `ui/{index.html,app.js,style.css}` = `overlay/opt/stickllm/ui/*`. Units: `tests/test_devices_pairing_layout.py`, `tests/test_ssh_bootstrap_testmode.py`. Short id **DP1**. |
| **Notes** | Do not touch llama-server launch or model status UI. No ISO/bake/version bump for this hotfix alone. |

### ISS-235 — Experimental llama.cpp Update button did nothing (LC2)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Settings → Experimental → llama.cpp **Update** |
| **Status** | Open — Agreed → diagnose + fix (not blocking LLAMA1 bake) |
| **Found by** | Nink: Update button did not install a newer build. |
| **Findings** | Lab hotfix proved install path works (b13026 Vulkan+CPU via experimental engines). Remaining bug is kiosk Update check/toast no-op. Short id **LC2**. |
| **Fix** | Make Update install a newer build or show a clear failure; no silent no-op. Baked bump is **ISS-237 / LLAMA1**. |

### ISS-236 — Partial GPU offload when the model exceeds VRAM (PO1) + PLE/ngram (PLE1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Kiosk / llama-server launch (CUDA + Vulkan) |
| **Status** | Open — In tree → bake v0.8.18 |
| **Found by** | Nink: RX 570 (Vulkan) failed to load Qwen4-35B-A3B IQ3_S (~15.5 GB); large cards that already full-offload must stay as fast. |
| **Finding** | Stock ISO b12617 lacks ``--fit on`` / Qwen4 ``--ple``. Lab stick hotfixed to **b13026**. |
| **Fix (in tree)** | Probe ``-h`` for ``--fit`` → ``--fit on`` else planner ``-ngl``. Retry ladder. Auto ``--ple`` / draft-MTP when ngram GGUF present (Spark unchanged). Status modes. Lab: Qwen4 partial ~11.05 tok/s; Spark full ~33.3 tok/s. Short ids **PO1**, **PLE1**. |

### ISS-237 — Bake llama.cpp b13026+ into the ISO (LLAMA1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Bake / overlay llama-server (Vulkan + CPU; CUDA if present) |
| **Status** | Open — In tree + overlay baked → bake ISO v0.8.18 |
| **Found by** | PO1/PLE1 need b13026+; lab only had experimental hotfix. |
| **Fix** | Force rebuild to tag **b13026**; update `LLAMA_CPP_BAKED_TAG` / commit in `stickllm_experimental.py`. Short id **LLAMA1**. |
| **Bake note (2026-12-06)** | Overlay has CUDA + Vulkan + CPU `llama-server` from **b13026** (`libggml*.so.1.2.0` / `libllama*.so.1.1.1`). SONAME helper now copies newest three-part `.so` (NTFS-safe; no stale `.1.0.0` → GLIBC_2.38 probe fail). |

### ISS-233 — Vault recommend wording + capacity-aware default on stick DATA (VS3)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Setup wizard / product PDF |
| **Status** | Open — In tree on `main` → bake **v0.8.19** (**not** in shipped v0.8.18 ISO/img) |
| **Found by** | Nink: on a **128 GB** key, setup pre-selected **8 GB** vault (old PDF Suggested Vault was **32 GiB** for 128 GB). Other sizes were offered. |
| **Fix (in tree, wording)** | Wizard copy: “Recommended Vault size to leave space for Models and Data” (no “(recommended)” on the 8 GiB button; no “matches PDF … 8 GiB”). Review PDF **v3** drops Suggested Vault / Remaining number columns; keeps Expanded Data. Generator: `scripts/gen-usb-upgrade-review-pdf.py`. |
| **Fix (Agreed 2026-12-06, landed 2026-12-06)** | `stickVaultDefaultGiB(capacity)`: **8** if ≤32 GiB USB, **16** if ≤64 GiB, **32** if larger (picker stays 8/16/32). Control `storage_targets` adds `total_gb` + `stick_capacity_gb` (whole live USB). Short id **VS3**. |

### ISS-232 — Shrink OS slots OSA/OSB from 10 GiB to 6 GiB (SLOT1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Layout / bake / flash image |
| **Status** | Closed — shipped in v0.8.18 ISO/img (new flashes only; existing 10 GiB sticks keep GPT layout) |
| **Found by** | Nink: 0.8.17 slot uses ~2.17 GiB of 10 GiB; smaller flash image helps downloads upload (~35 GiB → ~25 GiB class). |
| **Fix (in tree)** | `stickllm_layout.OS_MIB = 6 * 1024`; plan/sfdisk/`image_bytes`/tests follow. GRUB and updater unchanged (by label; need only inactive-slot capacity ≥ new image). |
| **Mixed fleet** | Sticks already flashed with **10 GiB** slots keep that GPT layout forever under OTA — updater does **not** repartition. Only new flashes of the next image get 6 GiB slots. Same update tar works on both while the squash+kernel fit. |
| **Short id** | **SLOT1** |

### ISS-231 — Update Admin / ship-update should refuse label≠OS-content (unless explicit lab relabel) (VER2)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Maintainer Update Admin / ship-update |
| **Status** | Open — In tree → bake v0.8.18 |
| **Found by** | Nink: suspected old panel UA3 banner/override mismatch caused lab **0.8.19** to contain **0.8.16** payload. |
| **Read-only verdict (2026-12-06)** | **UA3 is not the cause.** Lab labels with SM1 retarget left 0.8.16-era squash under newer labels. |
| **Fix (in tree)** | `make-update-bundle.require_version_matches_os` reads squash `opt/stickllm/ui/stickllm.json` via 7z/unsquashfs; refuses mismatch unless `allow_relabel` (CLI `--allow-relabel`; Update Admin lab-only). Wired into ship-update + Update Admin sign/prepare. Short id **VER2**. |

### ISS-227 — Choose published version to install (incl. downgrade); GRUB updates unsafe without extra care (VS1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Updates / A/B / roadmap |
| **Status** | Open — **Agreed → design only** (future; not v0.8.17 bake) |
| **Found by** | Nink: releases can break; users should pick which published version to install, including downgrade. |
| **Design** | Channel exposes a **versions list** (not only one latest manifest). Install still writes **one** chosen OS into the inactive A/B slot; the other slot remains fallback. Per-version **signed** manifests; keep **min-from** gates. |
| **GRUB / bootloader** | Lives on **STICKLLM-BT** (ESP), runs **before** A/B slot selection — **outside** A/B fallback. A bad GRUB update can brick. If ever updated: fallback copy, write new beside old, verify, flip only after verify; ideally one-time gated script. Normal OS updates today only rewrite OSA/OSB `live/*` + `grubenv` trial bits, not GRUB binaries. **Reflash is last-resort recovery** (data loss unless backed up) — GRUB changes should be rare and heavily tested. |
| **Short id** | **VS1** |

### ISS-225 — No hardcoded/default passwords in any shipped artefact (CRED1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Release / ISO / update tar / squashfs |
| **Status** | Open — In tree → bake v0.8.17 (`scripts/check-release-creds.py` + build.sh) |
| **Found by** | Nink: per-boot Test/Terminal passwords OK; **no** backdoor/hardcoded/default passwords or credentials in any shipped file. |
| **Rule** | Fail release if ISO/update tar/squashfs/rootfs contains hardcoded passwords, password hashes for `stickllm`/`root`/`user` that are not locked, empty-password sshd, or default creds. Test-mode generator may ship **only** if gated so it cannot run on shipping boot (menu 1 / no `stickllm.ssh`). |
| **Scan (read-only 2026-12-05)** | `StickLLM-os-0.8.19.tar` + latest ISO `StickLLM-v0.8.15.iso`: `/etc/shadow` **root** and **stickllm** locked (`*`/`!`); bootstrap uses `$PASS` (no literal chpasswd); `stickllm-ssh.service` has `ConditionKernelCommandLine=stickllm.ssh`; GRUB menu 1 is `stickllm.chat` only (no SSH). 0.8.19 tar bakes **lab-2026-12** pubkey (not a password; still violates UPK1 for customer ship). |
| **Proposed gate** | Extend release checklist / `scripts/check-release-creds.py` (name TBD): unpack squashfs; refuse non-locked shadow for interactive users; refuse `PermitEmptyPasswords yes`; refuse hardcoded `chpasswd` literals; require SSH unit condition; require GRUB menu 1 without `stickllm.ssh`; keep existing `check-release-key.py` for prod pubkey. Short id **CRED1**. |

### ISS-226 — Real update images must carry matching OS content + trial health/model (VER1 / TRIAL1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Updates / A/B trial |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Path L “0.8.19”: Nink **prod-signed** a tar whose OS bits are **0.8.16-era** (live `stickllm.json` **0.8.16** commit `8cb9c69`, four-group SSH) while `SLOT-MANIFEST` / outer manifest say **0.8.19**. Not a bad signature or a stamp-only glitch on new bits — that is the image he signed. Trial boot also had llama down → `/health` 503 until manual model load. |
| **Clarification (Nink)** | Do **not** call the signed image “wrong” or a “stamp bug.” Path L proved install/trial/commit **mechanics** + hash/sig path; it did **not** prove shipping **newer** OS content under that label. Updater does **not** compare squash/`stickllm.json` version to outer manifest version. |
| **Fix (in tree)** | (VER1) When baking a real next ship, content + `stickllm.json` must match the labelled version (**0.8.17** this bake). (TRIAL1) `os_commit` kicks Spark load and waits for `/health` 200. Short ids **VER1**, **TRIAL1**. |
| **Confirm (2026-12-05, stick `10.0.0.165`)** | Path L to Nink’s signed labelled-0.8.19: slot **b** committed; OS content still **0.8.16-era**; OSA still real **0.8.17**. Sig/hash checks passed (prod key, tar `e1e9505f…`). |

### ISS-224 — Settings → System “Online check for updates” permanently disabled (SU1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Kiosk Settings → System |
| **Status** | Open — In tree → bake v0.8.17 (lab hotfix after 0.8.19 Path L commit) |
| **Found by** | Nink: Settings → System “Online check for updates” unavailable / disabled. |
| **Cause** | Not lab `update-url`, not 0.8.19 busy state. HTML `#checkUpd` was hardcoded `disabled title="Coming soon"` with copy “Online updates are not available yet.”, and `app.js` coming-soon stubs forced a toast. The real updater lives under About (`#updCheck`) when `updater_implemented` is true. |
| **Fix (in tree)** | Wire Settings `#checkUpd` to the same `/api/update/check` path as About; remove from coming-soon stubs; paint/disable only while download/install busy. Short id **SU1**. |
| **Lab stick hotfix** | 2026-12-06 ~00:12 America/Toronto on `10.0.0.165` (running **0.8.16**): applied SU1 to `/opt/stickllm/ui/{index.html,app.js}` from commit `2e9eb03`; backups `*.bak-su1-*`. Cleared stale lab `update.json`; `stickllm-updater check` → stable **0.8.17** available. |

### ISS-230 — Settings Check vs About Download/Install unclear (SU2)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Kiosk Settings → System / About → Updates |
| **Status** | Open — In tree → bake v0.8.18 |
| **Found by** | Nink: Settings Check showed update available but no Install there; Download and install only under About. |
| **Fix (in tree)** | Settings → System: **Download and install** (`#sysUpdInstall`) beside Check when available/staged; same `/api/update/install` as About. Short id **SU2**. |

### ISS-229 — Install fails writing grubenv when ESP is mounted RO (ESP1)

| | |
|---|---|
| **Date** | 2026-12-06 |
| **Mode** | Updates / A/B / ESP |
| **Status** | Closed — shipped in v0.8.18 image (updater remount). Stock 0.8.17→0.8.18 hop may still need one-time remount on sticks whose *running* updater lacks ESP1. Handoff: [docs/ESP1-HOTFIX-0.8.17.md](docs/ESP1-HOTFIX-0.8.17.md) |
| **Found by** | Stable 0.8.17 install on `10.0.0.165`: slot A write OK, then `OSError: [Errno 30] Read-only file system` on `/run/stickllm/esp/EFI/stickllm/grubenv.tmp`. UI stuck on “Installing…”. Same class as Path L ESP RO (umount then rw). |
| **Cause** | Boot leaves ESP mounted **ro** at `/run/stickllm/esp`. Stock `install()` did `mount -o rw` without remounting an already-mounted path → still RO for grubenv. |
| **Fix (in tree)** | `stickllm_updater.install`: if ESP already mounted, `mount -o remount,rw`; else fresh `mount -o rw`. Tests updated. **Not** in published stable 0.8.17 tar. |
| **Clean-boot proof (2026-12-06)** | After commit + reboot into **stock** 0.8.17 (no ESP1 on stick): lab Install of labelled 0.8.19 → **Errno 30** again. Staging reused local `os-0.8.19.tar` (skipped Download UI). Stick left on slot A / 0.8.17; lab URL removed. Short id **ESP1**. |
| **Forward** | Ship ESP1 in **0.8.18** (or next) update image; 0.8.17→next still needs one-time `mount -o remount,rw /run/stickllm/esp` on the stick before Install, because the **running** updater is still stock. |

### ISS-228 — Update Admin override path does not update step 2 banner (UA3)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Maintainer Update Admin (localhost) |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: Advanced “Override update file path” set to real `0.8.17` tar, but step 2 still showed auto-detected `StickLLM-os-0.8.19.tar` slot 0.8.19. |
| **Cause** | Step 2 banner only painted `/api/ready` auto-detect; override was used for sign if filled, but UI did not re-inspect. Confirm dialog showed published-as name only. |
| **Fix (in tree)** | `inspect_os_tar` + `/api/inspect-tar`; Advanced path input refreshes step 2 (name/size/slot) or shows error; confirm shows source path + slot. Short id **UA3**. |

### ISS-223 — Update Admin stale process on :8765 shows plain 404 (UA2)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Maintainer Update Admin (localhost) |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: opened new one-page UI, got Python `http.server` “Error response 404 Not Found”. |
| **Cause** | Desktop bat correctly launches worktree `server.py` (port still **8765**). Static files are read from disk each request, so new HTML appeared, but **3 old `server.py` processes** were still listening — in-memory code had no `/api/ready` / `/api/ship` → bare 404. Not a missing Desktop sync of `index.html`, not a port change. |
| **Fix (in tree)** | `Update-Admin.bat` kills prior :8765 / `server.py` listeners before start; server sets `allow_reuse_address=False` and refuses a second bind with a plain-English message; UI shows “OLD Update Admin” if `/api/ready` 404s. Short id **UA2**. |

### ISS-222 — Update Admin one-page ship UI (UA1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Maintainer Update Admin (localhost) |
| **Status** | Open — In tree → bake v0.8.17 (Desktop launcher points at worktree) |
| **Found by** | Nink: panel too many lab/path fields; wants key → file → version → Sign and publish. |
| **Fix (in tree)** | Default view: auto USB key detect, auto newest `StickLLM-os-*.tar`, version gate vs currently published, one **Sign and publish** (prepare dry-run + Yes/Cancel, then upload with R2 retries). Channel defaults to **stable**; lab only under Advanced. Stable confirm is a single **Yes** (backend still sends `PUBLISH-STABLE`). Short id **UA1**. |
| **Lab stick note** | Stick `update-url` → lab is unchanged. To test on lab stick without removing the override: Advanced → channel **lab**. Do not clear the stick override without Nink’s OK. |

### ISS-221 — Existing-tar version bump must rewrite SLOT-MANIFEST (SM1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Updates (A/B) + Update Admin |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Prod-signed lab `0.8.18` Check passed on stick; Install failed: `slot manifest is for a different version` (outer 0.8.18, tar SLOT-MANIFEST still 0.8.17). |
| **Fix (in tree)** | `make-update-bundle.retarget_existing_tar` / `build_from_existing_tar`; Update Admin + `ship-update.py --existing-tar` rewrite SLOT-MANIFEST and re-tar. Short id **SM1**. |
| **Publish note** | Bad `v1/lab/StickLLM-os-0.8.18.tar` cannot be overwritten — prefer publish **0.8.19** (no unpublish) or CLI `--unpublish-lab 0.8.18` then republish. Agent does not R2-write. |

### ISS-220 — Lab update host e2e + ship-update runbook (UPH1 / Path L)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Updates (A/B) + R2 host |
| **Status** | Open — In tree + lab stick → bake v0.8.17 (lab channel live; stable still empty) |
| **Found by** | Nink: Check for Updates unavailable; approved Path L to make shipping an update work. |
| **Fix (in tree)** | Lab-signed `0.8.17` published to `v1/lab/` only; `scripts/ship-update.py` + `docs/UPDATE-SHIP.md`; `publish-update.py --pubkey-file`. Stick `10.0.0.165`: restored `lab-2026-12` pubkey (prod kept at `update-pubkey.prod-2026-12.keep.json` + Data copy), `update-url` → lab manifest; Check → Install → trial reboot slot B → commit after model load. Short id **UPH1L**. |
| **Lab stick** | Hotfixed 2026-12-05 (America/Toronto): lab pubkey restored; update-url set; committed on slot `b`. Test bundle reused **0.8.16-era** live bits under a newer SLOT-MANIFEST label (not a stamp-only mismatch). |
| **Lab stick (later same day)** | After v0.8.17 flash: restored Nink’s **prod-signed** `out/update-0.8.19-lab` on lab channel (replaced mistaken lab-resign). Stick: prod key + lab `update-url`; check/install/trial B/Spark/**commit b**. Prod key hotfixed after OS left lab. Stable untouched. **Mechanics + hash/sig PASS**; payload is the **0.8.16-era image Nink signed** (labelled 0.8.19), not a content upgrade (ISS-226). |
| **Next (real 0.8.17 → stable)** | **Stable published** (Nink Update Admin): version **0.8.17**, prod-2026-12, tar sha `932f541e…` (Admin re-tar). Lab 0.8.19 left alone. Stick `10.0.0.165` was on **0.8.16** (four-group SSH) with lab `update-url`; **removed** override 2026-12-06 ~00:08 America/Toronto → Check resolves stable; evaluate **available**. Nink presses UI Check → Download and install; agent monitors trial/health/commit (ask post-reboot password; never print). |
| **Needs Nink** | Update Admin Sign and publish (prod USB, stable). Agent does not hold prod seed. |

**Source of truth for next bake:** [docs/NEXT-0.8.19.md](docs/NEXT-0.8.19.md) (v0.8.19). **v0.8.18 SHIPPED** (tag `v0.8.18` on bake `71d8480`; R2 `downloads/v0.8.18/`). Prior inventories: [NEXT-0.8.18.md](docs/NEXT-0.8.18.md), [NEXT-0.8.17.md](docs/NEXT-0.8.17.md), [NEXT-0.8.16.md](docs/NEXT-0.8.16.md), [NEXT-0.8.15.md](docs/NEXT-0.8.15.md).  
**v0.8.15** remains **N-1** (SHA-256 `2b355350…ab326b`). Older shipped ISS ids are under **Closed** below.

### ISS-213 — Remove `#wp1:` zero-identity Wi‑Fi pair (keep `#sl1:` + F9) (WPX1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Devices & Pairing (kiosk) + gateway |
| **Status** | Open — In tree + lab stick → bake v0.8.17 |
| **Found by** | Nink after v0.8.16 lab boot: drop WP1 from product; StickLink `#sl1:` and F9 LAN code remain. StickApp RO. |
| **Fix (in tree)** | Kiosk: remove Wi‑Fi pair (no account) button/QR mint; Devices copy points at F9 + StickLink. Gateway `/api/lan-pair/offer` + `/claim` return 410 `wp1_removed`. Keep `/api/lan-pair/ping` + `/info` device ID (ISS-208). Short id **WPX1**. |
| **Lab stick** | Hotfixed on `10.0.0.165` 2026-12-05 (America/Toronto): offer/claim 410; UI button gone; `stickllm-ui` restarted. |

### ISS-214 — Files open as Browser window with URL bar (FW1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Files app (kiosk desk) |
| **Status** | Open — In tree + lab stick → bake v0.8.17 |
| **Found by** | Nink: double-click in Files opened a naked fullscreen tab; later WinBox preview showed “127.0.0.1 refused to connect” on `.png` and lacked a URL bar. |
| **Root cause** | WinBox iframes `/api/files/read`, but gateway CSP used `frame-ancestors 'none'` on that route — Chromium blocks framing and surfaces it as connection refused on `127.0.0.1`. URL bar missing because WinBox ≠ Browser (`browser_open` with `app=false` / `--new-window`). |
| **Fix (in tree)** | `files.js` opens via `stickDesk.openBrowser(absUrl, name)` (same origin as the UI; no hard-coded host/port; omit `app` so Chromium keeps the address bar + taskbar toggle). Office/PDF → `/apps/docs/?open=…`; image/text/other → `/api/files/read?…`. Gateway `csp_for_path` sets `frame-ancestors 'self'` for `/api/files/read` (+ attachment content) so same-origin iframes (Media, any desk preview) also work. Short id **FW1**. |
| **Break (first hotfixes)** | (1) `openStickApp` / `openBrowser(app=true)` → fullscreen / broken; reverted to v0.8.16 `files.js` (`8711e82e4a17`). (2) WinBox `openFileWindow` → no URL bar + CSP frame block on png. |
| **Lab stick** | Hotfixed on `10.0.0.165` 2026-12-05 (America/Toronto): Browser-path `files.js` + gateway CSP; `stickllm-ui` restarted. |

### ISS-215 — Welcome centre dumps RX 580 / no-looping verified prose (WC1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Setup / welcome default-model step |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: centre block shows RX 580 + “no tool looping” verified detail. |
| **Fix** | Keep Verified pill; remove long `verifiedWhat` hardware/checks centre copy from the welcome/setup default-model card. Short id **WC1**. |

### ISS-216 — Vault create progress skips keygen / hits 100% early (VP1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Vault create |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: progress does not include keygen; can read 100% before done. |
| **Fix** | Rebalance `_vault_setup_progress` `stage_pct` so keys/keygen is visible; `100` only on `done`. Short id **VP1**. |

### ISS-217 — BIP39-style vault phrases + SSH word phrase (PH1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Vault / Terminal (Test boot) |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: want BIP39-style vault recovery (~≥100 bits) and a word-phrase SSH proposal/impl. |
| **Fix** | Replace/extend vault phrase generator with BIP39 (~≥100 bits); propose + implement SSH word phrase alongside OCR charset (ISS-209). Short id **PH1**. |

### ISS-218 — Prod update key + “Current Version” idle copy (UPK1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | About > Updates / bake gate |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: bake production update public key; when no server / already latest show “Current Version”. |
| **Fix** | Bake `docs/update-pubkey.prod-2026-12.json` into overlay; About Updates idle wording. Release gate remains. Short id **UPK1**. |

### ISS-219 — Refresh stale catalog + release-gate check (CG1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Models catalog / build |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: catalog pins stale; confirm release-gate. |
| **Fix** | Refresh stale `catalog.toml` hashes/sizes; keep `scripts/check-release-key.py` + tests green. Short id **CG1**. |

### ISS-209 — Test-mode SSH password hard to OCR from phone photo (PW1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Terminal / Test boot (console + F10 + kiosk SSH row) |
| **Status** | Open — In tree → bake v0.8.17 |
| **Found by** | Nink: boot-screen password mixed-case / look-alikes hard to read from a phone photo. Agents later struggled with spaced dashes in photos; Nink reads fine — keep format, fix display only. |
| **Fix (in tree)** | Primary: PH1 **10 lowercase BIP39 words** hyphen-joined (`word1-…-word10`, ≈110 bits). Display = **exact stored form** (dashes, **no spaces** around them). Settings font later restored to **13px** + View/Hide (ISS-234 / DP1); READY/F10 console still show the hyphenated phrase. Fallback OCR alphabet `acdefhkmnpqrtxy3479` as `aaaa-bbbb-cccc-dddd` (no `0/O 1/l/I 5/S 8/B…`). Per-boot, `stickllm.ssh` only. Unit: `tests/test_ssh_bootstrap_testmode.py`. Short id **PW1**. |

### ISS-212 — Settings control to set default model; persist across update (DM3)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Settings / Models |
| **Status** | Open — **Agreed → design only** (next version after v0.8.16). **Not in this bake** (Nink). |
| **Gap** | No `set_default_model` API; catalog `is_default` is bake-time only. Persist on Data/settings across A/B update. Short id **DM3**. |

### ISS-210 — Autoload default / last model at vault unlock (DM2)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Settings / Models / vault unlock |
| **Status** | Open — **Agreed → design only** (next version after v0.8.16). **Not in this bake** (Nink). |
| **Diagnosis** | Settings default is display-only; `last-model.json` on settings partition; unlock skips `--restore-last-model` by design. Short id **DM2**. |

### ISS-211 — Kiosk says “load failed” while GPU/model indicators show Spark loaded (LF1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Models Load / setup Load default (kiosk) |
| **Status** | Open — In tree + lab stick → bake v0.8.16 (`b2eba67`; bake 6 `5aad02bc…` on Disk 3 …6940; lab-key, not public ship). |
| **Found by** | Nink after soft reboot: GPU + Model show loaded; kiosk still says load failed. |
| **Diagnosis (lab `10.0.0.165`, read-only)** | Not a missing GGUF / Vulkan OOM / vault issue. Boot 00:27 ET; no llama until Activate ~00:30:56; Spark staged to `/dev/shm/…` (4,375,021,824 B, SHA-256 `145c2aa6…8b81`); Vulkan0 full fit ctx 65536; `model loaded` 00:31:01; warmup ready; now `llama_ok=true`, fail_count 0, VRAM ~6.2/8.0 GiB. **Exact error:** `stickllm-control` `BrokenPipeError` at 00:30:58 writing Activate JSON after handle returned (client already gone) — 3s before llama finished mapping. UI Models catch (and setup ISS-195 catch) treated that transport abort as load failure and set sticky `loadMismatchText` / toast **"Model load failed…"**, which `refreshStatus` preferred over later `llama_ok`. **Not DI1:** `52972bd` only touches lan-pair/UI discovery; no llama/gateway startup path. Reboot only surfaces it because unlock does not autoload (ISS-210) so a manual Activate is required. Related but insufficient: ISS-115 (stale prior-model GPU error), ISS-195 (background Activate; toast on reject). Short id **LF1**. |
| **Fix (in tree)** | `ui/app.js` (+ overlay twin): treat Activate transport errors as transient — keep load poll; heal sticky `loadMismatchText` when `llama_ok` / control shows running. `stickllm-control` `_send` ignores BrokenPipe after the action already ran. |

### ISS-208 — Public LAN device ID + discovery for `#wp1:` (DI1)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | Devices & Pairing (kiosk) + StickApp (StickApp RO) |
| **Status** | Open — In tree + lab stick → bake v0.8.16 — Phase1/2 + reboot accepted; bake 6 `5aad02bc…` on Disk 3 …6940 (lab-key, not public ship) |
| **Found by** | Nink: public discovery should show a stable local device ID + LAN address; owner-approved `#wp1:` offer still required for access. |
| **Fix (in tree, branch `cursor/wifi-pair-device-id-2433`)** | Mint `stk_…` once into `/mnt/stickllm-data/stickllm/lan-device-id.json` (survives A/B OS update + vault reset; wiped on Data re-flash). Public `GET /api/lan-pair/ping` + `/api/lan-pair/info` return only `device_id`, host/port, version, `lan_pair` (no secrets). Offer fragment gains optional `D=` (V=1 compatible); claim soft-binds when client sends `device_id`/`D`. Kiosk shows Device + LAN URL. Independent of StickLink / trial. Spec proposal in coordinator store `docs/wifi-pairing-device-id-proposal.md`. Short id **DI1**. |
| **StickApp** | **Read-only here.** Optional: parse `D=`, send on claim, show device id from ping/info. |

### ISS-207 — iOS Safari / WKWebView HTTPS page → HTTP private IP blocked (WP1 transport)

| | |
|---|---|
| **Date** | 2026-12-05 |
| **Mode** | StickApp web / iPhone Safari → LAN stick |
| **Status** | Open — track only; **do not fix in DI1 / WP1 stick patch** |
| **Found by** | Nink lab: `https://lab.stickllm-com.pages.dev` → “Pinging kiosk failed. Network request failed.” Same iPhone direct `http://10.0.0.165/api/lan-pair/ping` OK. |
| **Diagnosis** | Stick CORS/PNA for lab + stickllm.com origins verified OK from LAN host and stick. Root cause is **browser transport**: public HTTPS page → `http://` RFC1918 is mixed content / no Chrome LNA on iOS Safari. Gateway access logs do not record Origin. See store `internal/wp1-iphone-lab-ping-fail.md`. |
| **Out of scope here** | Native StickApp cleartext-to-LAN, or a trusted stick hostname/cert. Stick-side device-ID work (ISS-208) does not address this. |
| **Related** | ISS-204 / WP1 |

### ISS-204 — Zero-identity StickApp Wi‑Fi pair (`#wp1:`) without StickLink (WP1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Devices & Pairing (kiosk) + StickApp (StickApp RO) |
| **Status** | Superseded for product UI by ISS-213 / WPX1 (removed in v0.8.17). Lab v0.8.16 bake still had WP1; StickApp `#wp1:` parse unused. |
| **Found by** | Nink: wants phone pair on a fresh stick with **no** StickLink identity, email, or trial (ISS-200 `#sl1:` still needs identity). |
| **Diagnosis** | StickApp only accepts `#sl1:` / `sl1:` today. Homemade `#lanpair=` is rejected. True zero-identity needs a new fragment scheme plus stick-side mint/claim over LAN HTTP (Chrome LNA; no self-signed HTTPS for StickApp-from-web). |
| **Fix (in tree + lab)** | Gateway `/api/lan-pair/{ping,status,offer,claim}`; kiosk **Wi‑Fi pair (no account)** mints `#wp1:C&H&P&S&E&N&V=1` QR; claim returns normal Bearer pair token (`paired_via=lan-pair-wp1`). CORS for stickllm.com + Private Network. Kiosk discloses unencrypted Wi‑Fi pair and links to the free 30-day trial. Fixed UI validator that rejected valid `stickllm.com/app/#wp1:C=…` (looked for `&C=` after `wp1:`). Devices UI consolidated: WP1 on Wi‑Fi card; ISS-200 `#sl1:` remint under StickLink. Spec: [docs/WIFI-PAIR-WP1.md](docs/WIFI-PAIR-WP1.md). Demo: `scripts/demo-lan-pair-wp1.py`. Short id **WP1**. |
| **Lab stick** | Hotfixed on `10.0.0.165` 2026-12-04 (America/Toronto): ping/CORS, offer/claim+chat offline; encryption notice; QR mint validator + UI consolidate. |
| **StickApp** | **Read-only here.** Nink implements `#wp1:` parse + LNA/claim in StickApp. |

### ISS-206 — A0 Office/Desktop canvas `127.0.0.1` refused (container xpra not on host) (VD1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Agent Zero Office / Desktop canvas (kiosk) |
| **Status** | In tree + lab stick → bake v0.8.16 — **Nink confirmed on hardware** 2026-12-04 (America/Toronto): PowerPoint displays in the Office canvas. |
| **Found by** | Nink on lab stick: Agent Zero opened a page at `127.0.0.1` → “refused to connect”. |
| **Diagnosis** | A0 virtual-desktop / Xpra listens on **container** `127.0.0.1:14500` and publishes session URLs as same-origin `/desktop/session/<token>/`. The Office iframe resolves that against the **StickLLM host** (`:80`/`:443`), which did not proxy `/desktop/` to A0 `:5099` (only `:5099` itself did) → host 404 / connection failure. Separately, `/agent-zero/desktop/...` ran the A0 embed HTML rewriter on Xpra pages (layout CSS + path prefix), which also broke the canvas. Not Collabora; not a missing docker `-p 14500`. Related to ISS-205 canvas symptoms. |
| **Fix** | Gateway proxies `/desktop/*` (HTTP + WebSocket) to `127.0.0.1:5099` with no HTML rewrite; `/agent-zero/desktop/*` also skips embed rewrite. Short id **VD1**. |
| **Lab stick** | Hotfixed gateway 2026-12-04 ~23:10 America/Toronto; `/desktop/session/…` returns Xpra HTML on host `:80`. **Confirmed** by Nink (PPTX displays). |

### ISS-205 — A0 Office/Impress canvas broken icon + looping plugin-reload toast (OF1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Agent Zero Office / Desktop canvas |
| **Status** | In tree + lab stick → bake v0.8.16 — **Nink confirmed on hardware** 2026-12-04 (America/Toronto): plugin-reload toast no longer loops; PowerPoint displays. |
| **Found by** | Nink on lab stick `10.0.0.165`: Agent Zero created `Benefits of AI.pptx` under `/a0/usr/workdir/documents/`, opened it in the Office/Impress canvas, panel showed a broken-file icon; toast “Plugins with frontend extensions updated, page reload recommended” with Reload looped. |
| **Diagnosis** | (1) Agent-created Office docs were `0600`; LibreOffice open could fail / show a dialog, then a post-open **Escape** dismissed the dialog and left an empty frame that looked like a broken file. (2) Plugin watchdog treated `_office`/`_desktop` hooks/state churn as frontend-extension updates and fired a sticky (`display_time=0`) reload toast; Reload re-armed the same toast. Not Collabora; path-with-spaces was fine (argv element). No prior ISS for this toast loop. |
| **Fix** | Bind-mount hotfix `overlay/usr/local/share/stickllm/a0-office-hotfix/`: `document_store` defaults new workdir docs to `0644`; `desktop_session` chmod-readable before open, uses proper `UserInstallation` URI, **no Escape on first fit**; `helpers/plugins.py` skips empty/`_office`/`_desktop` reload toasts and uses `display_time=8`. `stickllm-agent` mounts the three files over `/a0`. Short id **OF1**. |
| **Lab stick** | Hotfixed 2026-12-04 ~22:57 America/Toronto; agent restarted; mounts present; PPTX `0644`. **Confirmed** by Nink (toast stopped looping; PPTX displays with ISS-206). |

### ISS-203 — Settings About/System llama.cpp build shows "—" (no version/backend) (LV1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Settings > System / About (`system_info`) |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink on `10.0.0.165` (8 GB AMD): About "llama.cpp build" blank. |
| **Related** | ISS-176 / AB1 fixed the *source* (marker/baked tag) but `system_info` still did `__import__("stickllm_experimental")`, which fails because `/usr/local/lib` is not on `sys.path` in the control process — exception swallowed → empty string → UI "—". |
| **Fix** | Load via `_experimental_mod()` (file-based); label includes baked commit; append runtime backend (`· Vulkan` / CUDA / CPU) from `llama-runtime.env`; live `llama-server --version` fallback with proper `LD_LIBRARY_PATH`. Short id **LV1**. |
| **Inference check** | Lab stick uses **Vulkan** on the AMD RX 570/580 (`backend=vulkan`, `llama-server-vulkan`, device `Vulkan0`, PCI `0000:10:00.0`, 8 GiB VRAM) — not CUDA/ROCm. |

### ISS-202 — Settings System GPU shows AMD + raw nvidia-smi error as "driver" (GL1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Settings > System GPU row |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink on `10.0.0.165` (8 GB AMD): `AMD GPU · driver NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver…`. |
| **Diagnosis** | `system_info()` always ran `nvidia-smi --query-gpu=driver_version` when the binary exists. On AMD-only hosts nvidia-smi exits 9 and prints the failure on **stdout**; that text was stored as `system.driver`. UI appended `driver ` + text. Not a wrong GPU detect — inventory correctly says AMD/Vulkan. |
| **Fix** | Vendor-aware `system_driver_label()`: NVIDIA only when an NVIDIA GPU answers; AMD uses amdgpu/rocm-smi/sysfs; reject non-version strings. UI also filters nvidia-smi failure text. Short id **GL1**. |

### ISS-201 — Qwen3.5-4B Q4_K_M catalog SHA-256 pin stale vs Hugging Face (MH1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Models download (catalog pin) |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink on `10.0.0.165`: download of `qwen35-4b-q4km` failed with **hash mismatch**. |
| **Diagnosis** | Not truncation/corrupt: curl reached 100%; DATA had ~20 GiB free; no `.part` left (file deleted after verify). Stick got `00fe7986ff5f6b46…`; catalog/verified expected `25082a7dd3776cc3…`. HF API LFS oid for `unsloth/Qwen3.5-4B-GGUF/Qwen3.5-4B-Q4_K_M.gguf` is **`00fe7986…`**, size **2 740 937 888** (catalog still said ~2.79 GB). Upstream re-pushed; our pin was stale. No prior ISS for this pin. |
| **Fix (in tree)** | Update `config/models/catalog.toml` + regenerate `verified.json` (`scripts/pins.py manifest`). Short id **MH1**. |
| **Lab stick** | Hotfixed `/etc/stickllm/models/catalog.toml` + `/usr/local/share/stickllm/verified.json`. Clean re-download verified 2026-12-04 ~22:21 America/Toronto: file size **2 740 937 888**, SHA-256 **`00fe7986…`** matches pin + HF LFS; no HASH MISMATCH. |

### ISS-200 — StickApp Wi‑Fi/LAN pair QR without active trial (LP1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Devices & Pairing (kiosk) + StickApp |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink on Drive F / `10.0.0.165`: cannot get a phone-pair QR for StickApp over Wi‑Fi without going through registration UI; StickLink Generate hidden while `needs_enrollment` / after trial end. |
| **Correction (Nink)** | He did **not** want a homemade LAN-browser QR. StickApp already pairs over Wi‑Fi/LAN after the free trial expires (he tested). The button must mint the **StickApp-accepted** join payload. |
| **StickApp parse (read-only)** | `stickapp/app/js/join-parse.js` accepts only `https://stickllm.com/app/#sl1:…`, `?ws=&qr=sl1:…`, or bare `sl1:`. Verified: `http://stick/#lanpair=123456` → `ok:false, code:not-join`. StickDroid `Qr.kt` / `JoinLink.kt` likewise only `sl1:`. **No StickApp change** — it already has the LAN (direct WebRTC) path after trial. |
| **Wrong first fix** | `#lanpair=<6-digit>` QR for the phone **browser** — StickApp cannot parse it. |
| **Cause** | (1) Generate hidden on enrollment / trial_expired screens. (2) Gateway refused `sticklink-join-refresh` when `trial_expired`. (3) Peer slept 1 h with `check_remint=False` after trial end. |
| **Fix (in tree)** | **Pair phone (Wi‑Fi only)** remints StickLink join and draws the StickApp URL (`#sl1:`). Gateway allows remint after trial expiry; peer honours remint while parked. Without a StickLink identity, button explains StickApp cannot connect (identity required) — zero-identity StickApp LAN is **ISS-204 / WP1** (#wp1:). Short id **LP1**. |
| **StickApp** | **No change for LP1** (`#sl1:`). Zero-identity path is ISS-204 / WP1 (`#wp1:`). |

### ISS-199 — Agent Zero status file stuck at "starting" while container already answers (A0S2)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | First-boot / vault unlock (A/B bake 5, Drive F @ 10.0.0.165) |
| **Status** | Open — root-caused by ISS-261 (A0POL1); bake with ISS-261 |
| **Found by** | Nink hardware test; SSH check after Test entry |
| **Summary** | `/run/stickllm/agent-status.json` stayed at `state=starting` / step 6 health wait while `stickllm-agent` was active, A0 websockets accepted, and StickLLM chat returned PONG. Desktop usable; status chip can look stuck. |
| **Root cause** | ISS-261: bash step-6 poller died on empty `a0-init.log` under `set -euo pipefail` (confirmed 2026-12-09 healthy boot: health 200 @ 23:05:08, status mtime frozen at container create, no poller child). |
| **Notes** | Fix lands with ISS-261 Python readiness unit. Related: ISS-088, ISS-099. |

### ISS-198 — System monitor "USB ~27 GB free" sums boot + Data + settings (MON1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Desktop System monitor |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink on Drive F after grow: monitor showed "USB 27GB free" with a ~37G Data partition (~20G Data free alone). |
| **Cause** | `stickllm_system` summed `fs_free` across every mount on the USB disk (`/run/live/medium` ~7.5G free + DATA ~20G + settings ~0.2G ≈ 27.6G). |
| **Fix (in tree)** | Prefer `/mnt/stickllm-data` for USB free/used/total; else sum non-boot mounts. Short id **MON1**. |

### ISS-197 — Vault recovery phrase screen empty after create ("no phrase in response") (VR1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | First-boot setup wizard |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink: recovery step showed "(no phrase in response — check stick logs)"; `recovery.sha256` was written (phrase generated). |
| **Cause** | UI races `vault_setup` vs unlock poll. When unlock wins, it waited only **8s** for the RPC phrase; this create took ~89s so the phrase was dropped. Same class as older ISS-096 timeout races. |
| **Fix (in tree)** | Await the full `vault_setup` RPC after unlock; control writes a 0600 one-shot `/run/stickllm/vault-recovery-once` that `setup_status` returns once. Short id **VR1**. |

### ISS-196 — Wizard vault on stick DATA used 32→shrink (~19 GiB) instead of PDF/CLI 8 GiB (VS2)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | First-boot setup (no SSD; stick DATA) |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink: no SSD; expected ~8 GB vault from product PDF; got **19 GiB** vault on grown Data. |
| **Spec** | CLI `stickllm-vault setup` defaults to **8 GiB**. `docs/VAULT.md` previously said wizard default **32 GiB** (shrink). No PDF checked into this repo; CLI + printed PDF both say 8. A/B Data itself is not user-sized (grows to fill the stick; here 12→~36.9 GiB). |
| **Cause** | Sparse DATA path had no size picker and always requested 32 GiB, then ISS-097 shrink left 19 GiB (free − reserve after models/A0 seed). |
| **Fix (in tree)** | Stick DATA default **8 GiB** with 8/16/32 picker; host SSD stays 32. Docs updated. Short id **VS2**. Existing 19 GiB vault on the lab stick is left as-is (no destroy). |

### ISS-195 — Setup "Load default model" blocked the wizard until activate finished (ML1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | First-boot setup wizard |
| **Status** | In tree + lab stick → bake v0.8.16 |
| **Found by** | Nink: chose Load early so setup could continue in parallel; wizard stayed on the model step until he pressed Skip. |
| **Cause** | `STEP_MODEL` `await`ed `model_activate` before `step += 1`. |
| **Fix (in tree)** | Fire `model_activate` in the background, keep load UI/poll running, advance setup immediately. Short id **ML1**. |

### ISS-194 — GRUB startup: `insmod sleep` not in bake-5 BOOTX64 → error + "Press any key"; menu timeout eaten (USB3)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | A/B UEFI GRUB (`boot/grub-ab.cfg` on ESP) |
| **Status** | In tree + lab stick (Drive F ESP hotfix) → bake next image |
| **Found by** | Nink retest after ISS-192 rewrite: no menu delay; had to smash keys through "Press any key to continue" to reach the menu / test entry. |
| **Cause** | Hotfixed `grub.cfg` ran `insmod sleep`, but bake-5 `BOOTX64.EFI` was built without the `sleep` module (`grub-mkstandalone --modules=…` had echo/configfile but not sleep). Failed `insmod` prints an error and pauses; that eats `timeout=5` so the menu never idles visibly. v0.8.15 used `timeout=20` and never needed `sleep`. |
| **Fix (in tree)** | Drop `insmod sleep` and all `sleep` calls from `grub-ab.cfg`; retry with repeated `search --file` only. `timeout=10`, `timeout_style=menu`, `pager=0`. Nested `load_env`/`loadfont` so a miss does not pause. Next bake still embeds `sleep` in BOOTX64 for embed.cfg retries. |
| **Lab stick** | Source ready (no `insmod sleep`, `timeout=10`, `timeout_style=menu`, SHA `490C57B5…D7F8`). **ESP write still pending** — Drive F remains in the test PC after Nink's Test entry (Debian/SSH up). Apply when stick returns to desktop disk 3 Lexar `…6940`. No build. |

### ISS-193 — Lab flash of bake 5 verified layout only; OSA/DATA on Drive F were corrupt (FLV1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Maintainer flash (`scripts/flash-image-win.py`) |
| **Status** | In tree → operate (read-back required; bake-5 image unchanged) |
| **Found by** | After ISS-191 ESP hotfix, Nink still saw a StickLLM-OSA device error. Read-only inspect of disk 3 Lexar `…6940`: GPT PARTLABELs `STICKLLM-OSA` etc. were present, but OSA/DATA had no valid ext4 magic and no `/live/vmlinuz` in the first 64 MiB; bake-5 image at the same offsets is healthy (`0xef53`, label `STICKLLM-OSA`). First flash had only checked partition layout. |
| **Fix (in tree)** | Full SHA-256 read-back of the written image byte range is **required**; `--no-verify` refused. Mid-stream short writes and slow-chunk warnings logged. Runbook: `docs/FLASH.md`, `docs/DEV-WORKFLOW.md`. |

### ISS-192 — GRUB must not use `search --label` for the OS slot on real UEFI USB (USB2)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | A/B image UEFI boot |
| **Status** | In tree + lab stick (Drive F rewrite + ESP hotfix) → bake next image |
| **Found by** | Nink retest after ISS-191: `error: no such device StickLLM-OSA` (mixed case as typed; FS/PART labels are all-caps `STICKLLM-OSA`). |
| **Cause** | `search --label` only sees filesystem volume labels, not GPT PARTLABELs. On the corrupt stick there was no FS label. Even on a healthy stick, label lookup on slow USB is fragile vs v0.8.15's `search --file`. |
| **Fix (in tree)** | Menuentries find `/live/vmlinuz` by file only (retries/sleeps), `set root`, relative `linux`/`initrd`. `live-media=/dev/disk/by-label/STICKLLM-OSA` stays for the kernel. No `search --label` / `search_label` in `grub-ab.cfg`. Tests updated. |
| **Lab stick** | 2026-12-04: bake-5 rewrite + ESP file-only grub. **Confirmed on hardware (Nink):** Test entry loads Debian (kernel/initrd). Menu still paused by ISS-194 until ESP updated. **R2 HOLD.** |

### ISS-191 — Real UEFI USB: GRUB "no server is specified" / "you need to load the kernel first" (USB1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | A/B image UEFI boot (all modes) |
| **Status** | In tree + lab stick (Drive F / disk 3 Lexar ESP hotfix) → bake next image (no rebuild without Nink approval) |
| **Found by** | Nink, real hardware: USB boot of Drive F (v0.8.16 bake 5, `6323d04c…`, no internal SSD, 8 GB GPU). QEMU/OVMF with the same image had passed. Screen: `error: no server is specified.` / `error: you need to load the kernel first.` / `Press any key to continue...` |
| **Cause** | After ISS-185, `boot/grub-ab.cfg` still did a one-shot `search --label $os_label --set=osroot` at config parse time, then every menuentry ran `linux ($osroot)/live/vmlinuz`. On real firmware the OS partitions can still be invisible at that moment, so `$osroot` stays empty; `($osroot)/…` expands to `()/…`, which GRUB treats as a net/tftp path ("no server is specified") and never loads the kernel. v0.8.15 avoided this by `search --file /.disk/info` then relative `/live/vmlinuz`. Fast OVMF hid the race. |
| **Fix (in tree)** | Re-probe label then `/live/vmlinuz` by file inside each menuentry; refuse `linux`/`initrd` when `$osroot` is empty; embedded `embed.cfg` retries the ESP file search with sleeps and never `configfile` with an empty `($esp)`. Tests: `test_grub_refuses_empty_osroot_and_reprobes_in_menuentries`. QEMU A/B helper must attach the image as `usb-storage,removable=on` (`scripts/qemu-ab-usb-boot.sh`). |
| **Lab stick** | 2026-12-04: ESP hotfixes + bake-5 rewrite with full read-back. **Confirmed on hardware (Nink):** after ISS-192 file-only search + healthy OSA, selecting Test loads Debian (kernel/initrd OK). Superseded for menu-pause by ISS-194. **R2 HOLD.** |

### ISS-190 — ISO downloads move from Google Drive to R2 (`updates.stickllm.com/downloads/`), N and N-1 only (DL1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | Release hosting (outside the ISO content) |
| **Status** | In tree → operate (publish script + token path; public GitHub/website links wait for Nink's ISO confirmation) |
| **Fix (in tree)** | `scripts/publish-downloads.py` uploads verified artefacts + `SHA256SUMS` to `downloads/vX.Y.Z/`, writes `downloads/latest.json` (current + previous), verifies by HEAD size and range GET, then prunes older than N-1. R2 token lives at `C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt` (path only in docs); override with `STICKLLM_R2_TOKEN_FILE`. Approximate cost above the 10 GB free tier: about US$0.015/GB-month. |

### ISS-189 — On a larger disk, first-boot grow trusted the stale GPT `lastlba` before `sgdisk -e`, skipped the grow, then tripped the free-space gate (GRW2)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | A/B image first boot (`stickllm_firstboot.py`) |
| **Status** | In tree → bake v0.8.16 |
| **Found by** | QEMU/OVMF test of rebake 4 on a 61.9 GB virtual stick: the image booted unaided and reached setup, but Data stayed 12 GiB and there was no `space-gate.state`, so Agent Zero never became installable. Offline read of the booted overlay showed `grow.json` with `already_full: true`, `before_bytes = after_bytes = 12884901888`, while the virtual disk itself was 61,865,984,000 B. |
| **Cause** | In `_step_preflight`, `already_full` was decided from `sfdisk -J`'s GPT `lastlba` **before** `sgdisk -e` moved the backup GPT to the end of the larger stick. On an image booted on a larger disk, that header still reports the original image geometry, so the grow is skipped incorrectly. |
| **Fix (in tree)** | Preflight now computes the real disk end from `lsblk` (`disk_bytes // 512 - 34`) and uses that for the `already_full` decision, while still recording the GPT header `last_lba` for diagnostics. Unit test `test_stale_gpt_header_on_a_larger_disk_still_grows` simulates a 61.9 GB disk whose GPT header still reports the old 35.17 GB image end and proves that the grow now runs, writes `space-gate.state`, and passes. |

### ISS-185 — First bake would not boot unaided: the FAT boot label was truncated (`STICKLLM-BOOT` stored as `STICKLLM-BO`), GRUB dropped to `grub>` (BTL1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Mode** | A/B image (all modes) |
| **Status** | In tree → bake v0.8.16 (first bake `30413bc7…` was found defective in QEMU/OVMF and superseded; never flashed) |
| **Found by** | QEMU/OVMF test of the first v0.8.16 image: embedded GRUB searched for label `STICKLLM-BOOT`, the FAT volume keeps 11 characters, so no ESP was found. The OS booted fine once the ESP was located by file. |
| **Fix (in tree)** | `LABEL_ESP = "STICKLLM-BT"` (11 chars); GRUB (`boot/grub-ab.cfg` and the embedded `embed.cfg`) finds the ESP by file (`search --file /EFI/stickllm/grub.cfg`, module `search_fs_file` added); `stickllm_layout.label_problems()` rejects labels longer than FAT 11 / ext4 16 and runs in the image validation; the build reads the FAT label back with `fatlabel` and fails if it differs; the updater finds the boot partition with `blkid -L` on the new label. Tests: `tests/test_ab_build_pieces.py`. |

### ISS-186 — First-boot grow never ran: `sfdisk -J` JSON parse died on sfdisk's stderr warnings, so Data stayed 12 GiB ("4.4 GB free") and Agent Zero never loaded (GRW1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Status** | In tree → bake v0.8.16 (real defect, not a manual-boot artefact) |
| **Evidence** | Serial journal of the first image: `stickllm-firstboot` traceback `json.decoder.JSONDecodeError: Extra data` in `_sfdisk`, service "Finished" (exit 0). Offline read of the stick afterwards: GPT unchanged (Data still 12 GiB, backup GPT not at the end), ext4 block count 3,145,728, no `.stickllm/firstboot` state. Reproduced: `sfdisk -J` on a not-yet-grown stick prints `GPT PMBR size mismatch…` and `The backup GPT table is not on the end of the device.` and the runner concatenates stderr to the JSON. The offline tests used a clean fake sfdisk, so they missed it. |
| **Fix (in tree)** | `parse_sfdisk_json` / `_json_object` take the first JSON object and ignore tool chatter; any unparseable tool output now fails the grow cleanly (retry, then state `failed` with the kiosk message) instead of crashing; the fake disk in `tests/test_firstboot_grow.py` now emits the real stderr lines. |

### ISS-187 — Setup wizard showed "Not verified in the manifest." for the default model when the catalog had not loaded yet (WIZ1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Status** | In tree → bake v0.8.16 (cause inferred from code: the card showed the fallback "about 4 GB", i.e. the catalog was empty when the step rendered; confirmed or not on the new image in QEMU) |
| **Fix (in tree)** | STEP_MODEL re-reads the catalog (up to 8 tries, 4 s apart) and repaints; while empty it says "Reading the model manifest…" instead of the false "Not verified in the manifest." (`app.js`, overlay and `ui/` twin; `tests/test_default_model_verified.py`). |

### ISS-188 — Release gate: customer-bound images must carry the production update key; lab-key bakes need an explicit opt-in (KEYG1)

| | |
|---|---|
| **Date** | 2026-12-04 |
| **Status** | In tree → bake v0.8.16 (build-time gate, no image content change) |
| **Fix (in tree)** | `scripts/check-release-key.py` runs first in `scripts/build.sh`: `STICKLLM_BUILD_KIND=release` fails on the lab key and requires the staged `docs/update-pubkey.prod-*.json`; the default `lab` kind needs `STICKLLM_ALLOW_LAB_KEY=1` for a lab key and prints a "NOT FOR CUSTOMERS" banner. Runbook text in `docs/DEV-WORKFLOW.md` and `docs/UPDATE-SIGNING-KEY.md` section 6 (keep the lab seed until lab sticks move to the production key through a lab-signed update). Tests: `tests/test_release_key_gate.py`. v0.8.16 is the deliberate lab-key bake (Nink, 2026-12-04). |
### ISS-184 — Stand up the update host: DNS, hosting, signed manifest publishing, production key (UPH1)

| | |
|---|---|
| **ID** | ISS-184 (short id **UPH1**) |
| **Date** | 2026-12-04 |
| **Mode** | Infrastructure / release process (outside the v0.8.16 bake) |
| **Status** | Open — **follow-up task, NOT part of the v0.8.16 bake.** Agreed host `https://updates.stickllm.com/v1/stable/manifest.json` (D4); it does **not exist** today (no DNS, no server). Until it does, About > Updates says "No update server is available yet." (ISS-183). |
| **Owner** | Nink (domain, hosting account, offline signing key); agent can prepare files and test scripts with the public key only. |
| **Checklist** | See below. |

**Progress (2026-12-04): host is up; tooling done.** R2 bucket `stickllm-updates` with custom domain `https://updates.stickllm.com` exists; the Nink-supplied R2 S3 token file was parsed locally (key id, secret and endpoint found by shape; values never printed or stored; the token is not in the repo or the ISO). Verified: single PUT, 150 MB multipart PUT, HEAD and DELETE through the S3 endpoint; objects served over HTTPS from the custom domain with a valid certificate (200 for a PUT test object, 206 for a range request, 404 after delete); test objects deleted. Note: this PC's resolver does not resolve `updates.stickllm.com` yet (1.1.1.1 does, so it is local negative caching); the test connected to the edge IP with the correct hostname/SNI and certificate checks. `scripts/publish-update.py` + `scripts/lib/r2_s3.py` (stdlib SigV4) upload tar first then manifest last, never overwrite an existing tar, default channel `lab` (`v1/lab/`); `stable` is refused for lab-signed manifests and needs `--confirm-stable PUBLISH-STABLE`. Still open: production key from Nink (`scripts/make-update-key.py`, `docs/UPDATE-SIGNING-KEY.md`), the end-to-end lab-stick update test (after v0.8.16 is flashed and Nink agrees to touch the lab stick), and flipping `host_status` in `update-config.json` once a real signed update is published.

**Production public key recorded (2026-12-04):** key id `prod-2026-12`, public key `Gbdqz/xFAtbDzpNo8D1B5/KroyvSRANj2Y8zRSGYucA=`, fingerprint `FFD9:3FE5:8FCC:C043:F3CA:7D99:A238:5452` (re-derived and matching). Staged as `docs/update-pubkey.prod-2026-12.json`; **not baked** (v0.8.16 keeps the lab key; a prod-key bake needs Nink's approval and a new build). What it changes: `docs/UPDATE-SIGNING-KEY.md`. A lab-key stick can be moved to the prod key by one lab-signed update whose OS slot contains the prod key file (lab channel only). Private key never seen by an agent.

- [ ] **Domain and DNS**: confirm Nink controls `stickllm.com`; create the `updates` record (CNAME to the host below). **As of 2026-12-04 there is no DNS record and no server.**
- [ ] **Hosting**: e.g. Cloudflare R2 bucket with custom domain `updates.stickllm.com`, or Cloudflare Pages. Static files only; HTTPS only; HTTP Range requests must work (the updater resumes downloads).
- [ ] **Layout**: `/v1/stable/manifest.json` (short cache TTL) and `/v1/stable/StickLLM-os-<version>.tar` (immutable names, never overwritten, long cache).
- [ ] **Production key (Nink)**: generate offline, public half swapped into `update-pubkey.json`, rebake (plan 9.2). Private key never leaves Nink's offline storage.
- [ ] **Publishing procedure**: build the bundle with `scripts/make-update-bundle.py` (sign offline), upload the tar first, verify its SHA-256 from the host, upload `manifest.json` last. Keep the previous manifest copy for rollback of the publication itself.
- [ ] **End-to-end test on a lab stick** with the production key: check finds the update, staged download resumes after a network drop, install, trial boot, commit; a lab-signed manifest is rejected; a bad-signature manifest says "could not be trusted"; with the host switched off the screen says "No update server is available yet."
- [ ] **Privacy**: no per-device logging beyond standard edge request logs; the request carries only `User-Agent: StickLLM/<version>` and `Accept`.
- [ ] **Docs**: update plan 9.2 / FLASH / RESTORE with the live status; change `host_status` in `update-config.json` from "planned, not live".

### ISS-183 — Check-for-updates: signed manifest, staged download, inactive-slot install, trial boot, commit or rollback (UPD1)

| | |
|---|---|
| **ID** | ISS-183 (short id **UPD1**) |
| **Date** | 2026-12-04 |
| **Mode** | A/B image only (inert on the hybrid ISO); kiosk Settings > About |
| **Status** | In tree → bake v0.8.16 (offline-tested; not run on a stick yet) |
| **Fix (in tree)** | `stickllm_updater.py` + pure-Python Ed25519 (`stickllm_ed25519.py`, RFC 8032 vectors pass) + `stickllm-updater` + `stickllm-updater@.service` + gateway `POST /api/update/check|install` (kiosk UI only: AB layout, loopback, not via StickLink, `X-StickLLM-Client: ui`) + About "Updates" block. Manifest `{payload, sig}` signed over canonical JSON; https only; user-initiated check sending only `User-Agent` and `Accept`; Range-resume staging verified by size and SHA-256; install refuses unless `grubenv slot` equals the booted slot, mkfs the **inactive** slot only, safe tar extract, SLOT-MANIFEST check, ro remount and a read-back hash, then `begin_trial`. Status states: idle, available, downloading, verifying, staged, installing (added to the plan's seven), trial, failed. `scripts/make-update-bundle.py` builds the signed tar + manifest. |
| **No server yet (Nink, 2026-12-04)** | **Update host is PLANNED, NOT LIVE (Nink, 2026-12-04).** `updates.stickllm.com` has no DNS and no server. The updater handles that honestly: unreachable host, DNS failure, timeout, HTTP error or a non-manifest answer all end in state `idle` with `server_available: false` and the message "No update server is available yet." (not an error, no red state); one attempt per click (10 s timeout), a 60 s cooldown reuses the last answer so repeated clicks make no network calls; `stickllm-updater check` exits 0. Nothing in the boot, grow, free-space or Agent Zero load path references the updater (`stickllm-os-commit` only runs the local `commit`). The manifest address is one value: env `STICKLLM_UPDATE_URL`, else the one-line file `stickllm/update-url` on Data, else `update-config.json` (baked default, marked planned), so the host can change without a rebuild. Bad signature stays a separate message ("could not be trusted"). |
| **D4 resolved (Nink, 2026-12-04)** | Host `https://updates.stickllm.com/v1/stable/manifest.json`; Nink holds the offline Ed25519 signing key (no agent generates or stores the private key). **Still open:** the production public key must be generated by Nink and swapped into `update-pubkey.json`, then a rebake. Until then the tree and the lab bake carry only the **lab key** `lab-2026-12`: such a stick accepts lab-signed manifests and rejects production-signed ones, so the lab build is **not publishable** as the public v0.8.16. Steps and the lab-key trust statement: plan section 9.2. No update host content exists yet; publish nothing there before the swap. |

### ISS-182 — Finding: the `ui/` twin lacked the ISS-179 context toast; twins had diverged (UI1)

| | |
|---|---|
| **ID** | ISS-182 (short id **UI1**) |
| **Date** | 2026-12-04 |
| **Mode** | Repo hygiene (`ui/` vs `overlay/opt/stickllm/ui/`) |
| **Status** | In tree → bake v0.8.16 |
| **Finding** | At the start of the A/B UI work `ui/app.js` did not contain the ISS-179 "loaded at a smaller context" toast that the shipping overlay copy had; copying `ui/app.js` over the overlay would have silently dropped it. Fixed by restoring the block in `ui/` and keeping both files byte-identical (now also contain the About Updates block). Rule: edit both twins in the same change. |

### ISS-181 — A/B partition image, shared Data, first-boot grow with ordering and free-space gates, os-commit (AB-LAYOUT)

| | |
|---|---|
| **ID** | ISS-181 (short id **AB-LAYOUT**; also covers the grow-then-load ordering and free-space gate of ISS-178 / MIN1) |
| **Date** | 2026-12-04 |
| **Mode** | New A/B image `StickLLM-v0.8.16.img` (UEFI, GPT); hybrid ISO paths unchanged |
| **Status** | In tree → bake v0.8.16 (offline-tested; image assembly dry-run passed; boot behaviour verified only as listed in NEXT-0.8.16) |
| **Fix (in tree)** | Layout (`stickllm_layout.py`): 1 STICKLLM-BT ESP 512 MiB (first bake: STICKLLM-BOOT, truncated, ISS-185), 2 STICKLLM-OSA 10 GiB, 3 STICKLLM-OSB 10 GiB, 4 raw 256 MiB settings slot, 5 STICKLLM-DATA 12 GiB grown once at first boot to the end of the stick. GRUB (`boot/grub-ab.cfg`, `grubenv` slot/trial_slot/tries_left/failed_slot) with a tested state machine. `stickllm_firstboot.py` / `stickllm-firstboot.service`: restartable grow (preflight, fix GPT, grow partition, re-read, resize2fs, verify; 3 retries) then the free-space gate (11.4 GiB required) then state files; `stickllm-agent install` loads Agent Zero only when `require-ready` passes for this boot; on failure the screen says "Storage could not be expanded; Agent Zero not installed." or the 64 GB message. `stickllm-os-commit.service` commits the trial slot after a health check. Build: `STICKLLM_LAYOUT=ab` (OS-only squashfs, Spark and Agent Zero bundle live in Data) then `scripts/lib/build-ab-image.sh`. Never mkfs Data or the vault. |
| **Deviation** | The deliverable is a raw `.img` (plus the OS-only `-ab-source.iso`), not a hybrid `StickLLM-v0.8.16.iso` (D6). |

### ISS-180 — Spark X2.6 MTP (multi-token prediction) via a custom llama.cpp build: later test, OFF for now (MTP1)

| | |
|---|---|
| **ID** | ISS-180 (short id **MTP1**) |
| **Date** | 2026-12-04 |
| **Mode** | Engine / default model (llama.cpp binary, planner, About) |
| **Status** | Open — **backlog, later test; OUT OF SCOPE for v0.8.16 (dropped from the release).** Decision (Nink, 2026-12-04): leave MTP **off**, keep stock llama.cpp. Nothing is built, downloaded or changed for it. |
| **What it is** | Multi-token prediction (speculative-style decoding: the model proposes several tokens per step and verifies them), which can raise generation tokens/s. Per Nink, Spark X2.6 has a **custom llama.cpp build** for MTP. Stock llama.cpp runs Spark X2.6 without MTP (native `spark2_5` support from upstream `b10828`; the baked CUDA binary is `b12617`). |
| **Source of the custom build** | **Unconfirmed.** The Hugging Face model card for `XHToken/Spark-X2.6-4B-GGUF` (read 2026-12-04) mentions only stock llama.cpp `b10828`+, Ollama, LM Studio and Unsloth, with no MTP or custom-build link; its Spark plugin lives at `github.com/XHToken/Spark-plugin` (for vLLM) and `XHToken/Spark-MLX-LLM`. Nink to supply the repo/URL, branch/commit and licence of the MTP build before any test. Nothing was fetched or built. |
| **Risks** | (1) **Separate binary**: a second llama-server (CUDA, Vulkan, CPU variants) to build, bake, sign and size; the ISO and the llama update path (Settings > Experimental) would have two engines. (2) **Version pinning**: a custom fork lags upstream; every upstream fix (planner-relevant arch support, Vulkan fixes) needs a re-merge; pin by commit and record it. (3) **About tab llama.cpp version row** (ISS-176 / AB1): a second binary needs its own row/tag; today About reads `b12617` from `stickllm_experimental`, which would be wrong or ambiguous while MTP is active. (4) **Planner / KV assumptions**: MTP needs a draft/extra head and extra buffers, so VRAM and KV per token (calibrated 20.7 KB/token, planner 24.6 KB/token, ISS-179) and the context-fit decision change; the 8 GB card margin must be re-measured. (5) Engine selection: which binary Activate launches, fallbacks if the custom one fails, and the Experimental update flow not replacing it. (6) Verification: the Verified record (ISS-177) is for stock llama.cpp; an MTP build is a different engine and needs its own verification before it can be a default. |
| **Proposed test plan** (lab stick only, after Nink supplies the source; no ISO) | (a) Build or fetch the custom binary side by side under a distinct name, never replacing `/opt/stickllm/bin/llama-server*`. (b) **Tokens/s vs stock**, same model file, same prompts and sampling, short and 14K-token prompts, on the **8 GB RX 580 (Vulkan)** and the **24 GB RTX 3090 (CUDA)**; record generation and prompt tok/s, time to first token, and acceptance rate if the build reports it. (c) **VRAM and KV**: idle and long-prompt VRAM at 64K and 128K, compare with the planner; note extra MTP buffers. (d) **Stability**: 30-minute soak and repeated load/unload and Activate cycles; no crashes, no OOM, no output differences beyond sampling. (e) **Agent Zero loop test** (PHONE OK x3 fresh chats, tool-use task): no new looping or malformed tool calls compared with stock. (f) Decision: adopt (second engine, planner profile, About row, verification record) or drop. |
| **Runbook** | [docs/CHANGE-DEFAULT-MODEL.md](docs/CHANGE-DEFAULT-MODEL.md): "check whether the model needs a custom llama.cpp build and record the decision" (recorded for Spark X2.6: stock, MTP off). |

### ISS-179 — Selected 44K context loads as 32K on an 8 GB Vulkan card, silently (CTX1)

| | |
|---|---|
| **ID** | ISS-179 (short id **CTX1**) |
| **Date** | 2026-12-04 |
| **Mode** | Kiosk Models > Load (llama.cpp, Vulkan/AMD), v0.8.15 |
| **Severity** | MEDIUM (user setting not honoured, and the UI does not say so) |
| **Status** | In tree + lab stick → bake v0.8.16 (runtime patch on stick 10.0.0.165 only; not in any ISO; no version bump) |
| **Evidence** | Stick 10.0.0.165, RX 580 8 GB (Vulkan), model Spark X2.6 4B Q8_0 (4,375,021,824 B), KV q8_0. **Selected:** `STICKLLM_CTX_SIZE=45056` in `/run/stickllm/model.env` and `ctx_size 45056` in `last-model.json`. **Launched:** `llama-server-vulkan ... --ctx-size 32768 --n-gpu-layers 34 --cache-type-k q8_0`; `stickllm-llama-start` logged `capping ctx-size 45056 to model limit 32768`. **Loaded:** `/props` `default_generation_settings.n_ctx` 32768 and `n_ctx_slot = 32768` in the server log. |
| **Cause** | Not a preset or UI-state bug; three disagreeing estimators. (1) The Models slider max comes from `estimate_context_budget`, which assumes `0.85 x (VRAM - 1.05 x weights)` and no buffer: for this model it offers up to **45056 (44K)** (computed on the stick with the shipped code: 45056 when the size is taken as 4.07 GiB, 40960 as 4.38 GB; which one the UI shows depends on the model row's size). (2) `activate_model` pre-checks with `plan_gpu_fit(gpus=fit_gpus)` where `fit_gpus` comes from `nvidia_gpu_rows()`, which is **empty on Vulkan/AMD**; the plan degenerates to `fit cpu, ctx unchanged` (reproduced on the stick: ctx 45056 -> 45056 "CPU"), so Activate writes 45056 unchecked. (3) At service start `build_offload_plan` uses the real Vulkan row (free 7865 MiB, 327 MiB already used) and `plan_gpu_fit` needs weights + KV + a fixed 1.5 GiB buffer: 44K needs about 8876 MiB, room gives a full-fit ctx of about 30K, below the 32K floor, so it falls back to partial offload (`-ngl 34` of 37) at the **32K floor**, sets `STICKLLM_PLAN_CTX_MAX=32768` (`ctx_max = ctx` when shrunk), and `stickllm-llama-start` caps the ctx and calls it a "model limit" (the model's trained context is 1,048,576). The cap is a VRAM-fit decision, not a model limit. Balanced (64K in the presets) is irrelevant here: the user typed 44K, and the same cap would apply to any value above about 32K on this card. |
| **Intended?** | The VRAM-aware cap is intended (comment in `plan_gpu_fit`: partial offload at the floor rather than refuse). The silence is not: Activate returns and stores the requested 45056, the log says "model limit", and nothing in the UI shows the effective 32K. The slider offering 44K when the launcher will always cap it is a bug. |
| **Measured (lab stick, Spark X2.6 4B Q8_0, q8_0 KV, `-ngl 37` full offload, RX 580 8 GB, ~321 MiB desktop baseline)** | All loads succeeded in about 6 s, no OOM or fallback. Idle VRAM / after a 14,410-token prompt: **64K** 5953 / 6048 MiB, **96K** 6601 / 6692 MiB, **128K** 7244 / 7337 MiB. Speed: short prompt 33.2 (64K), 33.2 (96K), 32.4 (128K) tok/s generation, ~51 tok/s prompt; 14.4K-token prompt: pp ~263 tok/s, tg 25.2-25.3 tok/s at every size (context size does not change speed). KV cost from the VRAM step: 648 MiB per +32768 tokens = **about 20.7 KB/token** at q8_0 (weights 4172 MiB, compute buffers ~155 MiB, constant). The launcher planner assumed 73,728 B/token (3.6x too high) because `spark2_5` has no `full_attention_interval` key but is sliding-window (512): only ~1 layer in 3.6 keeps full KV. **Real max full-fit on this card is above 128K** (128K leaves ~855 MiB of 8192 free after a long prompt; extrapolated limit about 160-170K; 160K+ not tested). The planner now caps at 105472 (103K) with its conservative 1.5 GiB buffer; 128K physically fits but is above the planned cap. |
| **Fix (in tree)** | (1) `planning_gpu_rows()`: NVIDIA rows, else the Vulkan card(s), free VRAM taken as total; used by `activate_model` (pre-check) and `build_offload_plan` (launcher), so both see the Vulkan card. (2) `SWA_FULL_LAYER_DIVISOR = {spark2_5: 3}` in `gguf_arch_dims`: sliding-window arch counts 12 KV layers (24,576 B/token at q8_0, 19% above the measured 20.7 KB; applies only to archs measured, never guessed). (3) Slider max (`ctx_max` in the model list) is clamped by the same planner, so the UI never offers what the launcher would cut. (4) Activate returns `ctx_requested` (what the user asked), `ctx_applied` and `ctx_note` when reduced; `model.env` / `last-model.json` hold the effective context; kiosk `app.js` toasts the note and moves the slider. (5) `stickllm-llama-start` log now says "GPU memory fit or model limit". Still caps when it does not fit (planner: 256K requested on the 8 GB card -> 105472). Offline tests: `tests/test_ctx_honour_iss179.py` (Vulkan rows at 7865 and 8192 MiB, 64K plans full offload at 65536, 1M request still capped, slider max reloads unchanged). |
| **Lab hotfix (stick 10.0.0.165 only)** | Applied 2026-12-04 as an in-place patch on the stick's RAM overlay (root is `overlay` on `/run/live/overlay/rw`, so it is lost on reboot/reflash): `/usr/local/bin/stickllm-control`, `/usr/local/bin/stickllm-llama-start`, `/opt/stickllm/ui/app.js` (the same diff as in tree: [docs/hotfix-iss179-ctx.diff](docs/hotfix-iss179-ctx.diff), applied with `cd / && patch -p2`; patched `stickllm-control` md5 509a8d95…, equal to the tree file). Originals backed up in `/root/iss179-backup/` on the stick. `stickllm-control.service` restarted; the earlier manual 64K wrapper and drop-in were removed. **Verified through the real Activate path** (`model_activate` action on the control port, as the UI calls it, `ctx_size` 65536): response `ctx_requested` 65536, `ctx_applied` 65536, plan `fit full`, `-ngl 37`; `model.env` `STICKLLM_CTX_SIZE=65536`, `last-model.json` ctx_size 65536; process args `--ctx-size 65536 --n-gpu-layers 37 --device Vulkan0`; `/props` **n_ctx 65536**; VRAM 5973 MiB. Cap check: a 262144 request returned `ctx_applied` 105472 with note "Context reduced from 256K to 103K to fit this GPU's memory" and loaded n_ctx 105472 (6762 MiB). Stick left on 64K. **Revert:** `cd /root/iss179-backup && cp -p usr/local/bin/stickllm-control usr/local/bin/stickllm-llama-start /usr/local/bin/ && cp -p opt/stickllm/ui/app.js /opt/stickllm/ui/app.js && systemctl restart stickllm-control.service` (or reboot: the RAM overlay reverts to the v0.8.15 ISO). The earlier manual override (wrapper + `zz-lab-ctx64k.conf` drop-in under `/run`) is already removed. |
| **Not in** | No existing fix found in ISSUES, CHANGELOG, or other branches (`model-load-llama-controls`, `v089-mustbake-170c`, `main`). Not in any ISO; v0.8.15 ships the bug. Only the lab stick is patched (RAM only). Planner buffer (1.5 GiB) and the 160K+ range are not re-measured; no product choice needed (honour whenever it fits, cap otherwise). |

### ISS-178 — v0.8.16 sizing: the "~11 GB Agent Zero Docker store" figure was wrong as a USB figure; plan uses verified numbers only (SZ1)

| | |
|---|---|
| **ID** | ISS-178 (short id **SZ1**) |
| **Date** | 2026-12-04 |
| **Mode** | Documentation / plan correctness (`plans/v0.8.16-ab-layout-and-updates.md` sections 1, 2, 10) |
| **Status** | Open — docs corrected 2026-12-04 (fit analysis rewritten per Nink: 12 GiB is flash-time only, not a problem); the unmeasured items below remain. Implementation of the ordered grow-then-load first boot is part of the v0.8.16 layout work (Agreed → plan; design only). No ISO change. |
| **What was wrong** | The plan and reports quoted "Agent Zero Docker store about 11 GB". That came from `du -sb /opt/stickllm/docker` on the running stick (11,527,998,367 B): the **uncompressed** size of the Docker seed inside the read-only OS squashfs, which is stored compressed on the ISO partition. It is not space used on any USB partition. Nink's kiosk reading (62 GB total, 9.3 GiB used, 44.8 GiB free) is correct. |
| **Verified numbers** (stick 10.0.0.165, read-only, 2026-12-04) | USB 61,865,984,000 B. `sdb1` iso9660 9,466,877,952 B, 100% used (squashfs 9,392,021,504 B). `sdb3` DATA ext4: 0.48 GiB used (512,008,192 B), 44.56 GiB free. `sdb4` LUKS settings 256 MiB, 44 KiB used. Docker (`docker system df`): image 8.601 GB, container writable layer 443 MB, volumes 0, build cache 0, nothing reclaimable. Models: Qwen2.5-7B Q4_K_M 4,683,073,632 B (parts 3,993,201,664 + 689,872,384). The image layers live in the squashfs (bind-mounted into the DATA Docker root); DATA holds only the container layer (489 MB allocated) and Docker metadata (14 MB). `du` over the DATA Docker root reads 23.4 GB only because it walks those bind mounts repeatedly. |
| **Fit result** | 12 GiB is the **flash-time** Data size only (keeps the flashed image small). As flashed, Data holds the shipped model (4.36 GiB) plus the compressed Agent Zero seed (2.98 GiB, 3.20 GB) plus filesystem overhead: about 7.6 GiB, which fits 12 GiB. First boot grows Data to the full stick **before** Docker loads Agent Zero; the loaded image (8.601 GB, 8.01 GiB) is a post-grow free-space check: a 64 GB stick leaves about 18 GiB free (30.9 GiB after an 8 GiB Vault, minus 12.37 GiB). Not a sizing problem. Details in the plan, section 2. |
| **Acceptance (boot test)** | First boot grows Data, verify the filesystem actually grew (`lsblk -b`, `resize2fs`, `df -B1`), **then** load Agent Zero. `docker load` must not start before the grow is verified (enforced ordering gate, not best effort). If the grow fails: bounded retry, then a hard failure with a clear kiosk message and Agent Zero left unloaded. Interrupted grow resumes without formatting. |
| **Minimum stick size (MIN1)** | **Supported minimum is 64 GB; 32 GB sticks are unsupported by design.** After the Data grow is verified and before `docker load`, check Data free space (`df -B1 --output=avail`) against `required_free = ceil_0.1GiB(A0_loaded x 1.10 + 0.5 GiB + 2 GiB + model_copy)` = 11.4 GiB today (A0_loaded 8.01 GiB from the manifest; 10% margin and 2 GiB headroom are proposed, unmeasured; model copy is 0 because the model ships in Data). Insufficient: do not load, no format, no modification, nothing half-loaded; show an on-screen message (stick too small, 32 GB unsupported, 64 GB minimum, GiB missing). Acceptance test: offline gate table, VM with a 36 GiB disk (fail) and 64 GiB (pass), real 32 GB stick only with Nink's explicit go; no writes to Drives D or F without his say-so. Decision (Nink, 2026-12-04): no separate device-size floor; a 32 GB stick cannot be imaged and the gate covers anything that gets through. Plan section 2 and section 10(f). |
| **The one real risk left** | **Ordering and the grow step failing on some sticks**, plus the first-start `docker load` time (unmeasured). Not capacity. |
| **Unmeasured (must close before sizes are final)** | (1) Agent Zero compressed size inside the squashfs (at most 4.7 GB; registry gzip layers 3.20 GB; the ISO has no separate bundle parts). (2) OS-only compressed size (slot sizing). (3) The 2.9 GB gap between the seed in the squashfs (11.5 GB) and Docker's 8.6 GB image size, concentrated in layer dir `overlay2/1906668c…` (6.89 GB). (4) First-start `docker load` time from the bundle (counts against the two-minute target). (5) EFI partition usage. (6) Whether the grow succeeds on every stick model (not yet tested on Drives D and F). (7) The pre-load gate's 10% margin, 2 GiB headroom and Docker load staging overhead (proposed, not measured). |
| **Plan** | [plans/v0.8.16-ab-layout-and-updates.md](plans/v0.8.16-ab-layout-and-updates.md) sections 1.1, 1.2, 2. |

### ISS-177 — Better default model for 8 GB-class hardware (Qwen2.5-7B loops in Agent Zero) (DM1)

| | |
|---|---|
| **ID** | ISS-177 (short id **DM1**) |
| **Date** | 2026-12-04 |
| **Mode** | Default model choice (ISO baked file under `/opt/stickllm/models/appagent`, manifest `config/models/catalog.toml`), first-run setup, Agent Zero (A0) prompts and loop limits |
| **Status** | In tree → bake v0.8.16 (**decision changed 2026-12-04**: Nink's testing passed, so **Spark X2.6 4B Q8_0 is the default in v0.8.16**, replacing Qwen2.5-7B; the earlier "no model change" (D9) is superseded). Code and docs committed in the 0.8.16 tree; **not baked, no ISO, nothing flashed**, lab stick unchanged. Agent Zero loop guards / prompt limits: still not decided (D9b). |
| **Implemented in tree** | Manifest-driven default (`base_model_id = "spark-x26-4b-q8"` in `config/models/catalog.toml`; row has `quality_rank` 47, Apache-2.0, 4,375,021,824 B, SHA-256 `145c2aa6...8b81`). Build chain bakes the single file (`build.sh`, `docker-build-live.sh` refuses to also bake Qwen2.5-7B), hook, `default-model.env`, `profile.toml`, appagent unit, `bootstatus`, `model-probe` fallback, `verified.json`. `stickllm-control`: `BAKED_BASE`, `is_default` flag, `verified` record parsed from the manifest. **First-run setup now asks "Load the default model?"** (name, size, **Verified** with date, hardware, tester and checks from the manifest, a note that it can be changed in Settings or Models; **Skip** or **Load it**, then loads it). **Verified label** in setup, Models catalog (row and detail), Settings > Model load settings > Default model, About > Default model, all driven by the `verified*` fields (not hard coded). **Verification gate:** the ISO build fails unless the default's manifest row is `verified = true` with date, tester, hardware, checks and evidence. Runbook [docs/CHANGE-DEFAULT-MODEL.md](docs/CHANGE-DEFAULT-MODEL.md); evidence [docs/evidence/default-model-spark-x26.md](docs/evidence/default-model-spark-x26.md). Tests: `tests/test_default_model_verified.py` (new), `test_model_4b_catalog.py`, `test_appagent.py`, `test_v067/068_version.py` updated. |
| **Decisions (Nink 2026-12-04)** | **Closed:** (1) **24 GB and larger tiers:** keep offering the baked Spark on every card, including 24 GB+; the larger tier model stays an optional download (docs-level, no code change). (2-ctx) **Default and setup context raised from 32K to 64K** (`LLAMA_CTX_DEFAULT` 65536 in `stickllm-control`, `DEFAULT_CTX` and the Balanced preset in the UI, slider default 65536). The ISS-179 planner still caps: tested offline with Spark Q8_0 + q8_0 KV, a 64K request is **honoured on 8, 12 and 24 GB** (full offload) and **capped to the 32K floor on 4 GB (12 of 37 layers on GPU) and 6 GB (30 of 37)**, never refused; no-GPU plans run on CPU. (3) **Apache-2.0 compliance** done: verbatim upstream licence text (`licenses/Spark-X2.6-4B-GGUF-LICENSE.txt`, SHA-256 `525c465a...4c36`, "Copyright 2026 XHToken") plus a source/attribution note (`licenses/Spark-X2.6-4B-GGUF-SOURCE.txt`: repo link, copyright, licence, **changes: none**, same GGUF SHA-256) are baked next to the model (`/opt/stickllm/models/appagent/`) and into the UI (`/opt/stickllm/ui/licenses/`); `THIRD_PARTY_NOTICES.md` (shipped in the ISO, served at `/THIRD_PARTY_NOTICES.md`) has a new Spark section; README names the model and licence; About has a Third-party licences link. The upstream repo has no NOTICE file. The ISO build checks the licence hash. (4) **CPU fallback:** no test needed (see known limitation). CPU-only default context stays at the 32K floor, not 64K (`LLAMA_CTX_DEFAULT_CPU`, `defaultCtx()`); an explicit user choice is still honoured. **Still open:** (a) `quality_rank` 47 (one above Qwen2.5-7B Q4 so it wins the 8 GB tier), confirm; (b) the HF sidecar lists 4,375,497,932 B vs the 4,375,021,824 B file we hold (SHA-256 matches the full file; 476,108 B unexplained); (c) Q4_K_M sibling (3.5 GB) never tested, not offered; (d) raw transcripts of Nink's PHONE OK / 24 GB tests are not archived; (e) MTP custom llama.cpp is ISS-180 (backlog); (f) browsers that already saved a Models tune (`stickllm_tune`) keep their saved context, so only fresh profiles start at 64K. |
| **Known limitation (CPU fallback)** | With no usable GPU, Spark X2.6 4B Q8_0 **runs, but very slowly**. The CPU `llama-server` (`build 1`, `f477f79`) was **not tested** with `spark2_5` (Nink: no test needed). Mitigation: the CPU-only default context is the 32K floor (not 64K) so prompt processing stays as short as the product allows. A lower CPU default is not applied because 32K is the Agent Zero floor (`LLAMA_CTX_FLOOR`); **flagged for Nink:** if CPU-only use matters, consider a lighter model for CPU (for example the Q4_K_M sibling, untested) or a CPU-only 16K exception to the floor. |
| **Symptom** | 2026-12-04, Work chat in Agent Zero with the shipped default Qwen2.5-7B Instruct: the model looped on browser tool calls (14+ calls), filled about 93% of the context window, and never produced a `response` item, so the phone showed nothing. The same Work test on Qwen3.8-27B Q4_K_M with 64K context answered normally ("PHONE OK" in about 4 s on A0). |
| **Candidate** | "sparkx 2.6" = **Spark X2.6 4B Q8_0** (`XHToken/Spark-X2.6-4B-GGUF`, 4,375,021,824 B). Tested by Nink on the RTX 3090 (pass) and on the 8 GB RX 580 (pass, 2026-12-04); lab measurements in ISS-179 (64K to 128K fit in 8 GB, 25 to 33 tok/s). Now the default; see the runbook and evidence file. |
| **Acceptance criteria** | (1) On a stick with an **8 GB GPU**, the chosen model answers the Work test **"Reply with PHONE OK"** from the phone with a `response` item and **no tool loop** (no browser/tool call at all for this prompt, or at most one, and the turn ends with a response). (2) Same test passes 3 times in a row, fresh chat each time. (3) Prompt eval and generation speed on the 8 GB card are recorded (tokens/s, time to first token) and are acceptable to Nink. (4) Context size that fits in 8 GB VRAM is recorded; A0 context stays within it. (5) Fits the Data/ISO budget in the v0.8.16 plan. (6) Qwen2.5-7B stays available as a fallback until the new default is proven (kept as an optional catalog download in v0.8.16, not baked). **Status of the criteria:** (1) passed per Nink on the 8 GB card (raw transcripts not archived); (2) to be repeated on the flashed ISO; (3) speed recorded in ISS-179; (4) 64K+ fits (ISS-179); (5) smaller than before. |
| **Also consider** | Agent Zero loop guards and prompt limits independent of the model: a cap on consecutive tool calls per turn (for example 6), a context-fill guard (stop tool use and force a final response at about 70 to 75% of context), duplicate-tool-call detection, and a shorter A0 system prompt for small models. Design only; separate test with Qwen2.5-7B to confirm the guard turns the 93% loop into a response. |
| **Plan** | [plans/v0.8.16-ab-layout-and-updates.md](plans/v0.8.16-ab-layout-and-updates.md) (item DM1). |

### ISS-176 — About's llama.cpp row shows "—" instead of the llama.cpp version (AB1)

| | |
|---|---|
| **ID** | ISS-176 (short id **AB1**) |
| **Date** | 2026-12-04 |
| **Mode** | `stickllm-control` `system_info`, kiosk Settings > About |
| **Status** | In tree → bake v0.8.16 (offline-tested; also in the lab stick runtime only if applied there). Found on the flashed v0.8.15 ISO. |
| **Symptom** | Settings > Experimental shows llama.cpp `b12617`; Settings > About "llama.cpp build" shows "—". |
| **Cause** | `system_info` runs `llama-server-cpu --version` (the CPU fallback, tried first and only) with no `LD_LIBRARY_PATH`, and parses only `version: <n> (<hash>)`. The CPU binary cannot load `libllama-server-impl.so` without a library path, and even with one prints `version: 0.9.0-dev (build 1, commit f477f79)`, which does not match. See ISS-175 for the stick evidence. |
| **Fix** | Read the version from the same source as Experimental (`stickllm_experimental.llama_cpp_current_tag()` and its baked commit, honouring the update marker), not from the CPU binary. Offline test: no marker gives the baked `b12617`; a marker gives its tag. |

### ISS-175 — Full production customer flow passed on the flashed v0.8.15 ISO (production backend) (PF1)

| | |
|---|---|
| **ID** | ISS-175 (short id **PF1**) |
| **Date** | 2026-12-04, about 12:24 EST |
| **Status** | Verification record only (no code, not a bake item). Result is on the **flashed v0.8.15 ISO**. Kiosk Settings > About reads `GET /stickllm.json` (the file `/opt/stickllm/ui/stickllm.json`, baked into the ISO) and shows **"StickLLM v0.8.15 (f4f7b0e)"** in the Version row (the HTML default is `StickLLM v0.8.15`; the page script appends the commit). `/api/health` also reports `version` `0.8.15`. The running stick `10.0.0.165` reports (`/opt/stickllm/ui/stickllm.json`) `version` `0.8.15`, `commit` `f4f7b0e`, `build_time` `2026-12-04T07:44:59Z`, `profile` `amd-rtx3090`, `mode` ephemeral; `f4f7b0e` is the "Bump version to 0.8.15" commit and every commit after it on the integration branch is docs only. Build `out/v0.8.15/StickLLM-v0.8.15.iso` (9,466,910,720 bytes) has SHA-256 `2b3553503497e42bcd732cac2b0950fbcc202574f30a8e40de75c82529ab326b` (matches the `.sha256` file and the flash+readback record, 03:28 ET). On this branch it has no `v0.8.15` tag and no `checksums/v0.8.15.sha256`, so it is not yet a published ship. An earlier version of this entry wrongly called it a v0.8.13 ISO plus hotfixes; that was wrong. Other About rows come from `stickllm-control system_info`: Default engine "llama.cpp (default)" (active engine file reads `llama.cpp`). **llama.cpp version, two different sources (checked on the stick, read-only; Nink reports Settings > Experimental shows `b12617`):** Experimental reads `llama_cpp` from `stickllm_experimental.py`: the update marker `/var/lib/stickllm/experimental/llama-cpp-version.json` if present, else the constants baked in the ISO (`LLAMA_CPP_BAKED_TAG` `b12617`, commit `44c20b1c0`, date 2026-11-21). The marker does not exist on this stick (never updated), so it shows the baked `b12617`, and that matches the running CUDA `llama-server` (`--version`: build 12617, commit 44c20b1c0). The About "llama.cpp build" row is different: `system_info` runs `llama-server-cpu --version` (the CPU fallback, tried first and only) with no `LD_LIBRARY_PATH`, and matches only `version: <n> (<hash>)`. Here the CPU binary fails to load `libllama-server-impl.so` without a lib path, and even with one it prints `version: 0.9.0-dev (build 1, commit f477f79)`, so the regex cannot match and About's row falls back to "—" instead of `b12617`. This is derived from the code and the commands above; I did not see the kiosk About screen. Not agreed as a fix yet (candidate: have About use the same source as Experimental). |
| **Passed (Nink, on the phone)** | Kiosk email OTP, trial, QR, pairing, then Work chat and Direct chat, each with voice and text, over production (`link.stickllm.com`, production StickApp, Worker version `ea3b34c5`). |
| **Log corroboration** | Peer: joined 12:21:15 to 12:21:22 (datachannel open, noise ok, `pair_psk+confirm ok`, `published connected`, `sess.open ok`, `resume.put durable ok`). Through 12:24:52 the peer served 89 phone requests via the mux (85 A0 `poll`, 1 `chat_create`, 1 `message_async`, `csrf_token`, `/api/chat/status`), all 200, no non-2xx, no peer leave or error after the 12:21:22 reconnect blip. Local model served 13 tasks in the same window. `trial.json` has `caps` (`bytes_day`, `bytes_total`), `ent_until` 2027-01-03 (30 days) and `trial_days` 30. The logs do not independently show Direct chat or voice requests (only the one A0 chat appears in the mux log), so those two rest on Nink's report. |
| **Follow-ups** | ISS-174 (stale `/run` resume token) hit once during this switch, worked around by hand. |

### ISS-174 — Stale resume token makes the kiosk show "phone reconnecting" (no QR) after an identity change (SR1)

| | |
|---|---|
| **ID** | ISS-174 (short id **SR1**) |
| **Date** | 2026-12-04 |
| **Mode** | `stickllm-methodc-peer`, `stickllm-sticklink-ensure-identity`, `/run/stickllm/sticklink-*` |
| **Severity** | Medium (wrong screen, no QR; self-heals only by clearing the state) |
| **Status** | In tree → bake v0.8.16 (`reconcile_volatile_state` in `methodc_peer.py`, offline-tested; not in any ISO). Workaround on the lab stick: stop the peer, move the four `/run/stickllm` files below aside, start the peer. |
| **Symptom** | After a fresh enrollment (new trial or a lab to production switch) with **no phone ever paired to the new identity**, the kiosk showed "phone reconnecting" and no QR. |
| **Cause** | The peer treats an existing `/run/stickllm/sticklink-resume.token` as "a paired phone" without checking that it belongs to the current device identity. It logged "mint needed: resume offer for paired phone", registered the old session's token as a resume offer on the new service, and published `reconnecting reason=resume-offer` (which has no QR). Stale volatile state that survived the switch: `sticklink-resume.token`, `sticklink-methodc-bearer`, `sticklink-join.json`, `sticklink-join-remint.json`. |
| **Fix** | When the device identity changes or is newly enrolled, delete (or key to the device id and ignore on mismatch) the resume token, bearer and join/remint state in `/run/stickllm` before the peer mints. Add an offline test: old resume token + new identity must yield a fresh QR, not `resume-offer`. |
| **Runbook** | [docs/SWITCH-STICK-TO-PRODUCTION.md](docs/SWITCH-STICK-TO-PRODUCTION.md) now includes the four `/run` files. |

### ISS-173 — Lab stick 10.0.0.165 switched to production StickLink (ops change, SW1)

| | |
|---|---|
| **ID** | ISS-173 (short id **SW1**) |
| **Date** | 2026-12-04 |
| **Status** | Done on the lab stick only (ops, no code, not a bake item). Rollback: restore the backups below. |
| **What** | Lab endpoint `https://sticklink-signalling-lab.stickllm.workers.dev` and the lab identity/trial/pairing state moved aside; the peer now uses production `https://link.stickllm.com` (`wss://link.stickllm.com/v1/ws`). Kiosk email trial and QR check follow. |
| **Gotcha found** | The peer and `stickllm-sticklink-ensure-identity` **restore** identity, pairing, resume token and session key from the USB data partition (`/mnt/stickllm-data/sticklink-identity/`, `/mnt/stickllm-data/sticklink/`). Moving only `/var/lib/sticklink/*` is not enough; the mirrors must be moved aside too (done) or the stick comes back as the lab identity. |
| **Runbook** | [docs/SWITCH-STICK-TO-PRODUCTION.md](docs/SWITCH-STICK-TO-PRODUCTION.md). Follow-up ISS-174 (stale `/run` resume token). |
| **Backups** | PC: `out/backups/lab-identity-20261204T171152Z/{lab-identity,lab-data-partition}.tar` (SHA-256 `31df9b41…`, `816ffe97…`, git-ignored). Stick: `/var/lib/sticklink-backups/lab-20261204T171152Z{,.tar}` and `lab-data-partition-20261204T171152Z.tar` (root only), with the original files under `moved-aside/` and `moved-aside-2/`. |

### ISS-172 — A0 API keys / tokens must never land on the unencrypted USB data partition (A0K1)

| | |
|---|---|
| **ID** | ISS-172 (short id **A0K1**) |
| **Date** | 2026-12-04 |
| **Mode** | `stickllm-agent`, `stickllm_agent.py`, `stickllm-journal-persist` |
| **Severity** | Medium hardening (audit found no leak; closes the remaining routes) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: **In tree -> bake v0.8.15.** Not on any stick, not in any ISO. |
| **Findings (lab stick `10.0.0.165`, read-only, no key value read)** | Agent Zero stores Settings > Models > API keys as `API_KEY_<PROVIDER>` in `/a0/usr/.env`, the Secrets page in `/a0/usr/secrets.env`, other settings in `/a0/usr/settings.json`. `.env` and `settings.json` are bind mounts from the LUKS settings partition (`/mnt/stickllm-settings/agent-zero/`, mode 0600); with the vault locked they come from `/run/stickllm/a0-ephemeral` (tmpfs). `secrets.env` is under the `usr` state mount (vault, or tmpfs when locked). StickLLM Settings > API KEYS live in the central keystore on the settings partition `secrets/` (or the vault `settings/`); `stickllm_agent.sync_hosted_keys_env` copies hosted-LLM keys into A0's `.env` only in Public mode and removes them in Vault/Ephemeral (ISS-127). `docker diff` of the running container shows no `.env`/`settings.json`/`secrets.env` in the writable layer; a pattern scan (names only) of USB DATA found no key material. Remaining routes: (1) the `--log-driver local` container log under the docker data-root on plain DATA would hold anything A0 prints; (2) a stray `.env`/`secrets.env` in a container layer from a differently-mounted older run; (3) the persisted journal snapshot on DATA only redacted Wi-Fi secrets. |
| **Fix** | (1) A0 container runs with `--log-driver none` (A0's own logs stay in `usr/logs` on the vault or tmpfs; nothing used `docker logs`). (2) `stickllm-agent scrub-secrets` (`scrub_unencrypted_agent_secrets`) zero-fills and deletes `.env`/`secrets.env`/`settings.json` under `a0/usr` and `a0/tmp` of every overlay2 layer plus legacy plain copies, before every container start. (3) `stickllm-journal-persist` also redacts `*api_key*`/`*token*`/`*secret*` assignments, `Authorization`/`Bearer` values, `sk-`/`hf_`/`ghp_`-style tokens. Keys are not moved to env-only injection: A0's own UI writes `.env`, so the file stays on the encrypted settings partition (or tmpfs); no key goes in `docker -e` and none in the image. |
| **Tests** | `tests/test_v0815_a0_keys_and_boot.py`. |

### ISS-171 — `stickllm-usb-claim` could reformat an existing DATA partition at boot (DA1)

| | |
|---|---|
| **ID** | ISS-171 (short id **DA1**) |
| **Date** | 2026-12-04 |
| **Mode** | `stickllm-usb-claim` (run every boot by `stickllm-usb.service` with `--auto --yes`) |
| **Severity** | Medium (data loss path, only reached when DATA will not mount even after `e2fsck -fy`) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: **In tree -> bake v0.8.15.** |
| **Fix** | `mount_existing_data` never runs `mkfs`; an unmountable existing `STICKLLM-DATA` is a `soft_exit` with a plain message. The only `mkfs.ext4` left creates a brand-new partition. |
| **Tests** | `tests/test_v0815_a0_keys_and_boot.py`. |

### ISS-170 — Agent Zero starts after the vault unlock, not at boot (A0W1 interim)

| | |
|---|---|
| **ID** | ISS-170 (short id **A0S1**) |
| **Date** | 2026-12-04 |
| **Mode** | `stickllm-agent.service`, live-build hook, smoke check |
| **Severity** | Medium hardening (interim for ISS-167) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: **In tree -> bake v0.8.15.** Nink approved 2026-12-04. |
| **Fix** | `stickllm-agent.service` is no longer enabled (hook disables it, unit has no install section). Unlock still starts it (`stickllm-vault start_agent_addon` -> `stickllm-agent start`); the Agent window Retry and the Ephemeral choice still start it on demand. No A0 container is created at boot on the unencrypted data partition before an unlock. Residual: a vault lock followed by the Ephemeral restart still runs A0 on the plain layer (ISS-167 stays open for the read-only/relocated-layer fix). |
| **Tests** | `tests/test_v0815_a0_keys_and_boot.py`, `tests/test_agent_zero.py`, smoke check `smoke-iso-verify.sh`. |
### ISS-169 — A failed Wi-Fi connect (wrong password) overwrote the working profile and the vault copy (WF5)

| | |
|---|---|
| **ID** | ISS-169 (short id **WF5**) |
| **Date** | 2026-12-04 |
| **Mode** | `stickllm-wifi-apply`, `stickllm-vault` (`sync_vault_wifi`), `stickllm-bootstatus`, kiosk Settings → Network |
| **Severity** | **High** (one wrong password takes a stick offline and destroys the only saved network) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: **Fixed in source (`5ad6900`) → bake. Not on any stick, not in any ISO.** Lab stick `10.0.0.165` was recovered by Nink re-entering the password; the fix is NOT hotfixed there. |
| **Summary** | Before: `stickllm-wifi-apply` wrote the new profile into NetworkManager, the vault copy, the RAM pending copy and `wifi.json` first, then tried to connect, and always printed `OK` (exit 0). A wrong password left the bad credential in all of them, replaced the previous network (one fixed profile name/UUID) and dropped the working link. Also an invalid WPA passphrase (shorter than 8 characters) was written anyway; NetworkManager then logs "secrets are required / no secrets: No agents were available" and never tries. |
| **Evidence (lab stick `10.0.0.165`, 2026-12-04, read-only, no PSK read)** | NetworkManager journal: 01:50:35 activation of `stickllm-wifi` started, 01:50:36 "has security, but secrets are required", "no secrets: No agents were available", `need-auth -> failed (no-secrets)`: at that moment the only saved profile (fixed name/UUID `stickllm-wifi`) had already been replaced by one with no usable secret, so the previous good profile was gone before success was known. 01:53:13 re-entry (new `wifi-apply` runs, one `connection-update` rejected "key-mgmt: property is missing", then profile with secrets), 01:53:18 `Activation: successful`. Now: live `stickllm-wifi.nmconnection` and vault `settings/network/stickllm-wifi.nmconnection` both mtime 01:53:13, same SHA-256 prefix `0a5b39201c91`, ssid `nink`; `wifi.json` and `wifi-vault.state` stamped 01:53:13; no `wifi-pending` dir (vault open); `/mnt/stickllm-data/network` empty (no plaintext on USB). No copy of the pre-attempt profile survives (vault copy was overwritten), so a failed attempt DID replace the good profile; the vault holds a good one only because Nink re-entered it. |
| **Fix (design)** | Transactional connect. `stickllm-wifi-apply` snapshots the previous profile and the active Wi-Fi connection, installs only the new live NM profile, and waits for `nmcli -w` activation. Only on success does it write the vault copy (or the RAM pending copy before a vault exists) and `wifi.json`. On failure it restores the previous profile for that SSID (or removes the new one), re-activates the Wi-Fi that was up before, leaves the vault, pending copy and `wifi.json` untouched, prints `FAIL ...` and exits 1. A WPA passphrase must be 8-63 characters or 64 hex digits; anything else exits 2 before anything is touched. |
| **Tests** | `tests/test_vault_wifi_restore.py`: failed connect for a new SSID and for the same SSID keeps the old profile, vault copy and `wifi.json` and re-activates the old network; failed first connect leaves no profile anywhere; invalid passphrases change nothing; no password in logs. 38 passed with `test_v061_network.py` and `test_live_user_lockdown.py`. |

### ISS-168 — Wi-Fi: keep every saved network in the vault (multi-network, no forget button) (WF4)

| | |
|---|---|
| **ID** | ISS-168 (short id **WF4**) |
| **Date** | 2026-12-04 |
| **Mode** | `stickllm-wifi-apply`, `stickllm-vault` (`sync_vault_wifi`), `stickllm-bootstatus` |
| **Severity** | Medium (usability: connecting to another network used to replace the only saved one) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: **Design changed by Nink 2026-12-04: no forget/disable button ("won't do": he can disable from the terminal).** Replaced by multi-network: **fixed in source (`5ad6900`) → bake. Not on any stick, not in any ISO.** |
| **Summary** | First proposal was a forget/disable action; Nink first chose replace-on-new-SSID, then refined it: keep ALL saved Wi-Fi networks in the vault (one profile per SSID, the vault is encrypted). A new SSID adds a profile, the same SSID updates its own profile, a failed connect never overwrites or removes a working profile (ISS-169). Live profiles stay RAM-only, no plaintext outside the vault, Wi-Fi stays up when locked. |
| **Layout** | Same `settings/network/` directory, now one file per SSID: `stickllm-wifi-<first 12 hex of sha256(ssid)>.nmconnection` (connection id = file name, UUID derived from the SSID hash). The old single `stickllm-wifi.nmconnection` stays valid as one more profile and is reused in place when the same SSID is entered again. Live NM dir and the RAM pending dir use the same names. `sync_vault_wifi` backs up every live profile into the vault (newer wins), restores every vault profile that is not already live, never overwrites a live profile, and tries the most recently saved first (NetworkManager autoconnect covers the rest). `stickllm-bootstatus` tries every `stickllm-wifi*` profile before unlock. |
| **Not done (by decision)** | No forget/disable button; the user can remove a profile from the terminal. Profiles accumulate; priority is NetworkManager's (all `autoconnect-priority=50`, last used wins). |
| **Tests** | `tests/test_vault_wifi_restore.py`: two SSIDs keep one profile each, same SSID updates in place without touching the other; sync restores every saved network and never overwrites a live profile; bootstatus tries every profile; existing single-profile tests still pass. |
### ISS-167 — A0 container writable layer sits unencrypted on the USB data partition (Medium hardening, A0W1)

| | |
|---|---|
| **ID** | ISS-167 (short id **A0W1**, security hardening) |
| **Date** | 2026-12-04 |
| **Mode** | Agent Zero container (`stickllm-agent`, `stickllm-dockerd`), all modes where A0 runs |
| **Severity** | **Medium.** No user data was found in it on the lab stick, but the design lets anything A0 writes outside its binds land on the unencrypted USB. |
| **Status** | **Open — Agreed → implement; not implemented.** Bake in the next version (v0.8.14 or later). Re-audit queued after the first chat/tool run (see Notes). |
| **Summary** | The Agent Zero Docker data-root is `/mnt/stickllm-data/stickllm-docker` on the unencrypted ext4 `STICKLLM-DATA` (`/dev/sdb3`). Image layers are overlay mounts from the ISO seed (read-only), but the container is not `--read-only`, so its writable layer (`overlay2/<id>/diff`, about 415 MB, 12.5k files) is on the USB. Read-only audit of lab stick `10.0.0.165` (2026-12-04 01:40–01:45 EST, names/sizes/types only): that layer holds a copy of A0 app code (`a0/` git repo, webui, docs, plugins; `opt/venv-a0`, pyenv), bind-mount placeholders (0 bytes) and a few container files; image/container metadata (`config.v2.json` stores env values such as `ALLOWED_ORIGINS` and proxy URLs, no key/token/secret env names). A0 chats, memory, workdir, logs, plugins/state are bind-mounted from the vault; `settings.json`, `.env` (API keys), skills, prompts and the open-app token from the LUKS settings partition. Nothing user-derived was found in the USB docker root, but no chat turn or tool run had happened yet. Anything the agent or its code-execution tool writes outside its binds and `/tmp` (pip installs, files under `/root`, `/opt`, `/var`, other paths) goes to the USB in clear and survives power-off. Already noted as "not `--read-only`" in `docs/ARCHITECTURE-AGENTZERO.md`. **Autostart:** `stickllm-agent.service` (`WantedBy=multi-user.target`, `ExecStart=stickllm-agent run`) starts A0 at boot before any unlock (ISS-076 ephemeral mode, binds on tmpfs) and unlock restarts it with the vault binds, so the container is running, and writing its code/venv into the USB writable layer, before the vault is unlocked; the pre-unlock container and layer are deleted, not shredded, on the unlock restart. |
| **Fix (choose one)** | (a) run the container `--read-only` with only the existing vault/settings binds and RAM tmpfs for `/tmp`, `/root`, `/var/tmp`, pip/cache dirs (as the add-ons already do), or (b) put the docker data-root / the container writable layer inside the vault so it is encrypted and locks with it (A0 would then start only after unlock, which conflicts with the ISS-076 goal of A0 without a vault; (a) is preferred). Either way verify A0 still installs plugins and runs code. |
| **Notes / re-audit** | **Queued: repeat the read-only audit of the USB docker root after the first chat turn and first tool/code-execution run on the lab stick** (new files in the writable layer, `containers/<id>`, `stickllm-logs`, `logs/journal-*`; names/sizes/types only, no contents) and record the result here. Evidence: `C:\Users\peter\stick-backups\10.0.0.165-2026-12-04\TEST-B-result.md` (section "A0 Docker data on the USB data partition"). |

### ISS-166 — SECURITY (high): Wi-Fi password stored in plaintext on the USB data partition (v0.8.13 and earlier)

| | |
|---|---|
| **ID** | ISS-166 (short id **WF3**, security) |
| **Date** | 2026-12-04 |
| **Mode** | all (any stick that ever saved Wi-Fi): `stickllm-wifi-apply`, `stickllm-bootstatus`, `stickllm-vault`, `stickllm-journal-persist` |
| **Severity** | **High / security.** The Wi-Fi SSID and WPA password are readable in clear text by anyone who can read the USB stick offline; the "your secrets are only in the vault" expectation does not hold for Wi-Fi. |
| **Found by** | Lab Test A (stock reboot of `10.0.0.165`, clean `v0.8.13` ISO, 2026-12-04 01:12 EST): Wi-Fi came up before the vault was unlocked. Trace: `stickllm-wifi-apply` (stock) wrote `/mnt/stickllm-data/network/stickllm-wifi.nmconnection` (dir 0700, file 0600 root, plaintext NM keyfile with `ssid=` and `psk=`, on the unencrypted ext4 `STICKLLM-DATA`), and stock `stickllm-bootstatus` `ensure_network()` copied it into `/etc/NetworkManager/system-connections/` (RAM) and ran `nmcli connection up stickllm-wifi` at every boot, with no vault involved. |
| **Affected** | Every ISO that contains stock `stickllm-wifi-apply` writing `$DATA/network` and `stickllm-bootstatus` restoring it: present in the oldest history in this tree (v0.7.5 import `72ccb9a`, 2026-11-19) through the `v0.8.13` lab ISO `07a80dc`, including shipped `v0.8.11` and earlier sticks of that line (earlier ISOs not inspected). The unreleased lab ISO `StickLLM-v0.8.14.iso` (from `f88f8a8`) is also affected: it does **not** contain WF2 (`9bd69c2` is not an ancestor of `f88f8a8`) and its ISS-155/WF1 code still wrote `$DATA/network`. `STICKLLM-DATA` survives reflash, so an old plaintext copy stays on a stick until a build with WF2 runs and the vault is unlocked. |
| **Status** | Fix = ISS-163 / WF2 (`9bd69c2`). In tree → bake in the next build; **do not bake v0.8.14 from `f88f8a8`**. Lab-hotfixed on `10.0.0.165` (Test B, 2026-12-04 01:18:43 EST; legacy copy purged 01:18:52); not in any ISO. Open until a WF2 ISO is flashed, the legacy copy is gone from the stick, and the stick checklist passes (source gaps are closed, see below). |
| **Other places a Wi-Fi password can exist outside the vault** | (1) legacy `STICKLLM-DATA/network/` copy (above); (2) the live NM profile in `/etc/NetworkManager/system-connections/` (RAM overlay; needed for the link; not scrubbed on vault lock); (3) `/run/stickllm/wifi-pending/` (tmpfs, until unlock); (4) argv: `stickllm-control` and `stickllm-wifi-setup` pass the password to `stickllm-wifi-apply` on the command line (`ps`, and a `sudo` journal line when run via `sudo`), and the fallback `nmcli ... password` does the same; (5) `stickllm-journal-persist` copies the last 5000 journal lines to `STICKLLM-DATA/logs/journal-current.txt` in clear (checked on the lab stick: no password in it); (6) `stickllm-hotfix` installs any `*.nmconnection` found in a hotfix bundle; (7) PC backups of a stick (lab: see `WIFI-TRACE-stock-vs-WF2.md`); (8) flash remnants after delete/`shred` on USB flash. |
| **Gaps WF2 left and their status** | **Closed in source (In tree → bake, MUST SHIP; not in any ISO):** (a) no password in argv: `stickllm-wifi-apply` reads it with `--pass-stdin` (positional form kept only for old callers), `stickllm-control` `wifi_connect` and `stickllm-wifi-setup` pipe it over stdin, and the `nmcli ... password` fallback is removed; (b) `stickllm-journal-persist` redacts `psk=`/`password`/`passphrase` values and `stickllm-wifi-apply`/`-setup` command lines before writing `STICKLLM-DATA/logs/journal-*.txt`; (c) a legacy plaintext copy on the data partition is moved to RAM and shredded at every boot (`stickllm-vault wifi-quarantine-legacy`, called once per boot from `stickllm-bootstatus`, which still never reads `STICKLLM-DATA/network`), so it no longer waits for a vault unlock; (d) stale "save WiFi on DATA" wording removed from `stickllm-wifi-setup`, `stickllm-bootstatus` and `FEATURES.md`; (e) WF1 CHANGELOG text about restoring into `STICKLLM-DATA/network/` is superseded by WF2. **Decided (Nink 2026-12-04): no scrub of the RAM NM profile on vault lock** (see Design decision row). **Still open:** (1) no deliberate "forget / disable Wi-Fi" action exists, tracked as ISS-168 / WF4; (2) `stickllm-hotfix` still installs any `*.nmconnection` found in a bundle (do not put a Wi-Fi profile in a bundle); (3) `shred -u` is not reliable on flash: an affected USB data partition should be reflashed/erased; (4) PC backups of a stick may hold the profile (lab: purged, see TEST-A-result.md); (5) only a build + flash makes any of this real on a stick.
| **Design decision (Nink 2026-12-04)** | "Wi-Fi stays up when locked. RAM-only credentials. We need Wi-Fi access unless we deliberately disable it." The Wi-Fi credential exists only in RAM (live NM profile in `/etc/NetworkManager/system-connections/` on the tmpfs overlay, plus `/run/stickllm/wifi-pending/` until the vault is unlocked) while the stick is powered, and in the encrypted vault (`settings/network/`) once saved. It is never written to the USB (`STICKLLM-DATA`) and is gone at power-off. Locking the vault does **not** scrub the RAM profile or drop the Wi-Fi link. The only thing that removes it from RAM is a deliberate disable/forget action; none exists yet (ISS-168 / WF4). A checklist item in `docs/NEXT-0.8.14.md` verifies the RAM-only behaviour. |
| **Fix** | WF2 (ISS-163, `9bd69c2`) plus the gap closure committed after it (see above). **Must ship in the next version (v0.8.14 or later); do not close until the stick checklist in `docs/NEXT-0.8.14.md` (WF3) passes on a flashed build.** Website/in-product claims are audited separately (no edits applied). |
| **Evidence** | `C:\Users\peter\stick-backups\10.0.0.165-2026-12-04\WIFI-TRACE-stock-vs-WF2.md` and `TEST-A-result.md` (Wi-Fi = FAIL). |

### ISS-165 — Lab StickApp: relay allowance used up is explained (not "Connection interrupted"), resume pauses until reset

| | |
|---|---|
| **ID** | ISS-165 (short id **RC1**, lab StickApp item, **not an ISO item**) |
| **Date** | 2026-12-04 |
| **Mode** | StickApp (static PWA), repo `C:\Users\peter\stickapp`, worktree `stickapp-lab-wt`, branch `lab/email-trial-stickapp`: `app/js/relay-cap.js` (new), `app/lib/agent_join_client.js`, `app/js/app.js` |
| **Severity** | Usability (lab cap test 2026-12-04 00:17 EST: the Worker sent `{"t":"err","code":"relay_cap","scope":"day","resets_at":1796428800}` and closed 4413, but the phone only said "Connection interrupted. Waiting to reconnect." and retried forever) |
| **Root cause** | StickApp dropped the plaintext `err` after the Noise handshake, turned close 4413 into a generic transport loss, threw away `sess.resume err {...relay_cap...}` in the resume retry loop, ignored `/v1/resume` 429/402, and the Direct Chat watch showed a hardcoded message. |
| **Status** | In lab StickApp preview only (commit `c57a139` on `lab/email-trial-stickapp`, local, not pushed; lab Pages preview `lab.stickllm-com.pages.dev`). **Not in production StickApp. Not in any ISO.** No Worker change. Production StickApp still has the old behaviour. |
| **Fix** | Typed `RelayCapError` from err frame, close 4413, `sess.resume` err and `/v1/resume` 429 (day) / 402 (total); `sticklink-relay-cap` event; banner and Direct Chat status say "Today's relay allowance for this free trial is used up ... It resets at <local time>." (total cap: "used its whole relay allowance"); automatic resume paused until `resets_at` (clock-gated), one retry then, five-minute backoff if the cap is still on, a **Try again** button for a manual retry. No promise of a direct path: wording stays silent about direct connections until a fresh-QR direct join has been tested on a phone. Unit tests: `tests/relay-cap.test.mjs`. |
| **Related observation (not an ISS)** | After the cap fired, the stick logged ~361 `err code=offline` lines (about 9 s) while the in-flight stream finished; cosmetic. The kiosk connected/reconnecting flip every few minutes while the relay mux is idle is also an observation only. |

### ISS-164 — Trial code email lands in Junk: tell the user where to look and who sends it

| | |
|---|---|
| **ID** | ISS-164 (short id **TR4**) |
| **Date** | 2026-12-03 |
| **Mode** | Kiosk free-trial code-entry screen and resend state (`ui/index.html`, `ui/app.js`, identical overlay copies) |
| **Severity** | Usability (the verification email from `no-reply@mail.stickllm.com` went to Junk on the first real activation, hotmail.com, so the user could not tell why no code arrived) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: In tree + lab stick -> bake (next version after v0.8.13). Hotfixed on the second lab stick `10.0.0.165` only (UI files copied; backup `/var/tmp/junkhint-backup-20261203-233946/`). Not in any ISO. |
| **Fix** | The code-entry screen shows "Check your spam or junk folder if you don't see it within a minute, then mark the email “Not junk”. It comes from no-reply@mail.stickllm.com." beside the 6-digit code field (`#pairTrialJunkHint`, visible whenever the code stage is shown, so after the first send and after every resend). The resend confirmation repeats the same advice and sender. Wording updated 2026-12-04 (adds "then mark the email Not junk"); the first wording ("Check your Junk or Spam folder ...") was the one hotfixed on the lab stick. |
| **Wording follow-up status** | In tree -> bake (next version after v0.8.13). The updated wording is **not** on any stick yet and not in any ISO; the lab stick `10.0.0.165` still shows the first wording until the two UI files are copied again (needs the owner's go-ahead). |
| **Tests** | `tests/sticklink_enroll_ui.test.js` (hint and sender on the code screen, resend text; overlay copies byte-identical). |

### ISS-163 — Wi-Fi credentials live only in the vault (RAM-only until a vault exists; prompt when unlocked with none)

| | |
|---|---|
| **ID** | ISS-163 (short id **WF2**) |
| **Date** | 2026-12-03 |
| **Mode** | Kiosk setup/Settings, `stickllm-wifi-apply`, `stickllm-vault`, `stickllm-bootstatus`, `stickllm-control` `net_info`, `ui/app.js` |
| **Severity** | Usability (Wi-Fi lost after a reflash/unlock) and security (Wi-Fi password was mirrored in plaintext on the USB `STICKLLM-DATA`) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: In tree → bake (next version after v0.8.13). Lab-hotfixed on the second lab stick `10.0.0.165`; see the NEXT truth table for what is verified. Not in any ISO. |
| **Decision** | Nink 2026-12-03: Wi-Fi SSID/password are stored only in the encrypted vault (`settings/network/`). Before a vault exists or is unlocked they are RAM-only (tmpfs, 0600, cleared on reboot/after use). If a vault is already unlocked when Wi-Fi is entered, it is saved straight into it. Never stored outside the vault. **Addendum, Nink 2026-12-04:** Wi-Fi stays up when the vault is locked; the RAM profile is not scrubbed on lock. It persists only in RAM while powered, never on the USB, cleared at power-off; only a deliberate disable/forget removes it (ISS-166, ISS-168). |
| **Fix** | `stickllm-wifi-apply` no longer writes `STICKLLM-DATA/network/`: with the vault mounted it saves into `settings/network/`; otherwise it keeps the live NM profile (RAM overlay) plus a 0600 copy in `/run/stickllm/wifi-pending/` and prints `stored=ram`. `stickllm-vault` `sync_vault_wifi()` now runs on every vault create/unlock (`refresh_gateway_vault_view`): pending RAM profile (wins) or live profile is written into the vault and the RAM copy is shredded; with no live profile the vault copy is restored into NM and brought up (reflash/reboot). Legacy plaintext copies on `STICKLLM-DATA/network/` are migrated into the vault and shredded. `stickllm-bootstatus` no longer restores Wi-Fi from `STICKLLM-DATA`. It also writes `/run/stickllm/wifi-vault.state` (`saved=0|1`, no SSID/secret); `net_info` returns `wifi_vault_saved`. The kiosk opens the existing Settings → Network Wi-Fi entry (same Scan/SSID/password/Connect, no new prompt style) after an unlock when the stick has no network and the vault has no saved Wi-Fi; what is entered is saved in the vault. |
| **Notes** | Corrects the ISS-155 coverage check: the second stick's vault already held a profile from 17:52, so ISS-155 would have restored Wi-Fi on unlock; the stick simply lacked the ISS-155 code (clean v0.8.13 ISO). `stickllm-control` still passes the password to `stickllm-wifi-apply` as an argument (visible in `ps` for a moment); not changed here. |
| **Tests** | `tests/test_vault_wifi_restore.py` (RAM-only then vault, straight-into-vault, legacy migration/shred, reflash restore, state file, `net_info`, kiosk prompt logic under node), `tests/test_v061_network.py`. |
### ISS-162 — Free 30-day trial by verified email (replaces the USB-serial trial)

| | |
|---|---|
| **ID** | ISS-162 (short id **TR3**) |
| **Date** | 2026-12-03 |
| **Mode** | Kiosk StickLink setup, gateway, `stickllm-sticklink-ensure-identity`, `methodc_peer.py`, systemd units |
| **Severity** | Feature (new-customer onboarding); security (a USB serial must never allow takeover) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: In tree + lab stick → bake (second stick `10.0.0.165` only, lab endpoint selected; end-to-end mailbox/OTP check pending; approved by Nink 2026-12-03; implemented against the lab contract `internal/lab-endpoint.md` and `docs/stick-trial-email-design.md`; offline tests pass; not on any stick yet; no ISO; nothing deployed to production) |
| **Service selection** | `stickllm_sticklink_endpoint.py`: env `STICKLINK_SIGNALLING_BASE` (alias `STICKLINK_API_BASE`) → first existing file of `/etc/stickllm/sticklink-endpoint`, `/mnt/stickllm-data/sticklink-endpoint` (one `https://host` line) → production `https://link.stickllm.com`. Re-read on every call, https only (http only for loopback tests), a bad value falls back to production. The ensure-identity trial/enroll calls, the Method C peer relay and join URLs and the kiosk's "Test service" hint all use it. Lab: write `https://sticklink-signalling-lab.stickllm.workers.dev` into `/mnt/stickllm-data/sticklink-endpoint`; delete the file to go back to production. |
| **Kiosk states** | Email → 6-digit code (masked hint, expiry and resend countdowns, attempts left, lockout) → activated, or "trial already active" confirmation (10 min window, "Move trial to this stick") with a contact-support message on `replace_cap_reached`. Pending/lost reply shows "Finishing your free trial" and resolves by signed replay. Relay cap banner ("direct connections still work"), key-replaced screen ("Start over on this stick"), expired screen. |
| **Summary** | The kiosk "Start free 30-day trial" button verifies an email with a 6-digit code (10 min, 5 wrong tries across resends), then shows the unchanged StickLink pairing QR. One trial per verified account server-side. A lost reply is recovered by a signed replay (7 days, same key and original activation). After a clean reflash, verifying the original email asks for confirmation, authorizes the new key and revokes the old one, keeping the original expiry and relay usage (10 min confirmation window, rolling replacement limit with a contact-support message). Relay caps (250 MiB per UTC day, 2 GiB per trial) show a clear message and say direct connections still work; direct/LAN/P2P, identity and pairing are kept. The serial reader and every serial path are removed. The endpoint is chosen by a config file on the stick and defaults to production. The existing lab trial (`oHUuPBouoj60RFTBxLjr3Q`) and enrolled sticks are untouched. |
| **Supersedes** | ISS-159 (TR1) and the serial parts of ISS-160 (TR2); the identity mirror of ISS-160 is kept. |
| **Tests** | `tests/test_trial_kiosk.py` (email-trial simulator), `tests/sticklink_enroll_ui.test.js`. |

### ISS-161 — Lab sticks drift from the ISO: every in-place patch since `v0.8.13` is listed and reapplied to every lab stick

| | |
|---|---|
| **ID** | ISS-161 (short id **PX1**) |
| **Date** | 2026-12-03 |
| **Mode** | Process / lab sticks (no ISO, no build) |
| **Severity** | Medium (a clean `v0.8.13` stick lacks fixes the original lab stick carries, so results differ between sticks) |
| **Status** | Open — Agreed → implement (inventory written; reapply to the second stick once it is reachable; no build or ISO) |
| **Summary** | The original lab stick was patched in place; the second stick was flashed from the unchanged `v0.8.13` ISO (`07a80dc`, SHA-256 `89695700…`), so it has none of those patches. Anything that fixed a problem on a lab stick must be in the next version, so the list lives here. |
| **Inventory (commits after `07a80dc`, oldest first; files vs the `v0.8.13` ISO)** | **1. `8b256c1` ISS-155 WF1 + ISS-156 A0E1:** `overlay/usr/local/bin/stickllm-vault` (`sync_vault_wifi`), `stickllm-wifi-apply`, `stickllm-agent-entrypoint` (`$A0_PY` SearXNG patch). **2. `093e520` ISS-157 NM3 + ISS-158 A0N1:** `overlay/etc/NetworkManager/conf.d/stickllm-no-block.conf`, `stickllm-bootstatus`, `stickllm-agent-entrypoint` (numpy wheel before uninstall). **3. `f88f8a8` version bump to 0.8.14:** `stickllm-kiosk`, `ui/index.html`, `stickllm.json`, `scripts/build.sh` — labels only, **not** reapplied (the stick is `v0.8.13` plus patches, not `v0.8.14`). **4. `837e364`/`89d211c` ISS-159 TR1 (USB-serial trial):** superseded and removed by the email trial (ISS-162); not reapplied. **5. `723808e` ISS-160 TR2 (identity mirror to `STICKLLM-DATA`):** carried into the email-trial code (`persist_mirror_identity`/`persist_restore_identity` kept), reapplied through it. **6. Email trial (ISS-162):** ensure-identity, gateway, `methodc_peer.py`, UI (`ui/*` = `overlay/opt/stickllm/ui/*`), both systemd units, `stickllm_boot_serial.py` removed. Live-only actions on the original lab stick (SearXNG settings patched live, `reset-failed` + restart, trial identity restore/expiry tests) are state, not files; when the lab stick is reachable again its installed file hashes are compared with the repo to catch any patch missing from this list. |
| **Fix** | Reapply items 1, 2 and 6 (and 5 inside 6) to the second stick in that order, each file installed with a backup, SHA-256 compared with the repo file after install, services restarted only where the changed files require it; the same set goes on the original lab stick through the email-trial hotfix. Nothing is built; no ISO. Items stay **Open — In tree + lab stick → bake** until an ISO contains them. |
| **Coverage of the Wi-Fi report** | See ISS-155 "Coverage check". |

### ISS-160 — Free trial survives reboot and reflash: persist the StickLink identity; rebind on a new key

| | |
|---|---|
| **ID** | ISS-160 (short id **TR2**) |
| **Date** | 2026-12-03 |
| **Mode** | `stickllm-sticklink-ensure-identity` + gateway/UI trial messages (+ backend rebind) |
| **Severity** | High (a customer could lose a trial they were granted) |
| **Status** | Open — In tree → next bake (version number open). Not on any stick yet; lab hotfix only after Nink/coordinator go (a reboot test would risk the live trial). Rebind side built against the revised contract, backend not deployed. |
| **Summary** | `/var/lib/sticklink` is on the RAM overlay, so a reboot dropped the device key and the trial bound to it. The server refused a new key for the same USB serial. Reflashing the USB wipes its data partition too. |
| **Fix** | (1) `ensure-identity` mirrors `device-auth-seed/pub`, `device.ids.json`, `<dev>.ids.json` and `trial.json` to `/mnt/stickllm-data/sticklink-identity` (dir 0700, files 0600, only when the data partition is a real mount) and restores them before any enrollment logic on boot (waits up to 20 s for the mount when the `STICKLLM-DATA` partition exists). Incomplete mirrors are ignored. Chosen over the vault because the vault needs the user's passcode and the identity must come back unattended before the QR; same trust level as the already-persisted noise key. (2) Reflash: the same activation request with a new key now returns `200 rebound:true` (original expiry, new dev/home, old device disabled). Kiosk saves it like an activation, shows "Your free trial is back on this stick. Scan the new QR" and phones re-pair. `429 rebind_cooldown` waits and retries with the same key; `409 rebind_limit` and `403 device_disabled` show "contact support"; `410 trial_expired` shows "Free trial ended"; `serial_in_use` stays terminal if it ever appears. |
| **Tests** | `tests/test_trial_kiosk.py` (`TestIdentityPersistence`, rebind tests), `tests/sticklink_enroll_ui.test.js`. |

### ISS-159 — Free 30-day trial: one-click "Start free 30-day trial" on the kiosk's StickLink setup

| | |
|---|---|
| **ID** | ISS-159 (short id **TR1**) |
| **Date** | 2026-12-03 |
| **Mode** | Kiosk StickLink setup + `stickllm-sticklink-ensure-identity` + `methodc_peer` |
| **Severity** | Feature (new-customer onboarding) |
| **Status** | Open — In tree → bake v0.8.14 (not in lab ISO `6e1b8c55…`); lab hotfix on `10.0.0.165` pending backend deploy |
| **Summary** | A new stick should activate its free trial and show the normal StickLink pairing QR in one click, with no website, serial typing or code copying. |
| **Fix** | Kiosk button reads the boot USB serial (`stickllm_boot_serial`, udev `ID_SERIAL_SHORT` of the disk behind `/run/live/medium`; refuses before any request if unusable), stages a request, and `ensure-identity` sends it over HTTPS to the StickLink trial endpoint signed with the stick's own key (idempotent retry with the persisted seed; original expiry is returned on retry). The result is saved as a normal identity and the unchanged pairing QR is shown. UI messages for serial unreadable, already used on another device, ended, offline (starts automatically when online) and rate limited. Peer stops reconnecting when the service reports the trial ended and the kiosk shows "Free trial ended". |
| **Contract** | Server contract: sticklink repo `docs/TRIAL-KIOSK.md`. |
| **Tests** | `tests/test_trial_kiosk.py`, `tests/sticklink_enroll_ui.test.js`. |

### ISS-158 — Offline A0 startup uninstalled `numpy` before checking PyPI reachability, breaking preload/memory/TTS/STT

| | |
|---|---|
| **ID** | ISS-158 (short id **A0N1**) |
| **Date** | 2026-12-03 |
| **Mode** | Agent Zero container startup (`stickllm-agent-entrypoint`) |
| **Severity** | HIGH (offline boot leaves `/opt/venv-a0` without `numpy`, breaking VectorDB/memory preload and `_kokoro_tts`/`_whisper_stt`) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.14 |
| **Summary** | On a v0.8.13 boot where Wi-Fi was down at vault unlock, `stickllm-agent-entrypoint` saw a `scipy.special` ABI error, ran `pip uninstall -y numpy` twice, then failed `pip install "numpy>=2.0,<2.3"` with `502 Bad Gateway` from the offline egress proxy — leaving `/opt/venv-a0` with `ModuleNotFoundError: No module named 'numpy'`. |
| **Fix** | Download `"numpy>=2.0,<2.3"` into a temp wheel directory (`pip download --no-deps`) *before* uninstalling `numpy`, and install from that local wheelhouse (`--no-index --find-links`). When offline, keep the existing `numpy` intact. |
| **Tests** | `tests/test_vault_wifi_restore.py` (incl. `test_entrypoint_reinstalls_a_missing_numpy_iss158_selfheal`). |
| **Follow-up (2026-12-03, second lab stick `10.0.0.165`)** | The guard only PREVENTS a repeat; it does not repair a venv that was already stripped. On this stick the first boot ran the `v0.8.13` ISO entrypoint offline, which uninstalled `numpy` from `/opt/venv-a0` (in the container's writable layer, so it persisted); Agent Zero then failed with `No module named 'numpy'` / `RuntimeError: Numpy is not available`. Direct chat was unaffected. Lab repair: `pip download` + `pip install --no-index --no-deps numpy-2.2.6` inside the container (pip freeze saved in `/var/tmp/a0numpy-backup-20261203-235420/`); torch caches the NumPy failure per process, so one Agent Zero restart is also needed. Verified 2026-12-04: Nink's own close/reload of the model did NOT restart the A0 `run_ui.py` process (pid 146 unchanged since boot) and a probe prompt still logged `RuntimeError: Numpy is not available` from memory recall while chat replied; after one `systemctl restart stickllm-agent` (phone off) the same probe replied `pong` with no numpy warning, and the entrypoint log showed the normal `numpy 2.2.6 scipy 1.17.1` ABI-repair line. The new missing-numpy branch was not exercised (numpy was already present). In tree for the next bake: `stickllm-agent-entrypoint` now also reinstalls a MISSING `numpy` (online start, never uninstalls) before the scipy ABI check, and logs when PyPI is unreachable. Offline starts with `numpy` already missing still cannot self-heal until the next online start. |

### ISS-157 — NetworkManager hijacked Agent Zero's Docker `veth*` interface (`stickllm-ethernet`), detaching it from `stickllm-a0` and killing Agent Zero (`503` / input dead)

| | |
|---|---|
| **ID** | ISS-157 (short id **NM3**) |
| **Date** | 2026-12-03 |
| **Mode** | Local / Agent Zero (`NetworkManager`, `stickllm-bootstatus`) |
| **Severity** | CRITICAL (Agent Zero UI stops accepting input / Enter does nothing; `/agent-zero/*` returns `503 agent_not_running` forever until container restart) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.14 |
| **Summary** | On an offline boot after Docker created `stickllm-agent-zero`, `stickllm-bootstatus`'s `ensure_network()` iterated `nmcli device` entries with `TYPE=ethernet` (which includes Docker's `veth*`), ran `nmcli device set veth… managed yes` and activated `stickllm-ethernet` on it. NetworkManager logged `device (stickllm-a0): detached bridge port veth…`, dropping the `stickllm-a0` bridge to `DOWN` (`linkdown`). Host traffic to `172.30.0.2:5099` became unreachable (`Connection reset by peer` via `docker-proxy`), so `/agent-zero/*` returned `503` while `agent-status.json` still reported `running` and the kiosk A0 window ignored input/Enter. |
| **Fix** | (1) Add `[keyfile] unmanaged-devices=interface-name:veth*;interface-name:docker*;interface-name:stickllm-a0;interface-name:br-*;interface-name:virbr*;interface-name:cni*;interface-name:podman*` to `overlay/etc/NetworkManager/conf.d/stickllm-no-block.conf`. (2) Filter virtual interfaces in `stickllm-bootstatus` (`is_physical_eth()` checks virtual prefixes and `/sys/class/net/$dev/device`) and bind `nmcli connection up stickllm-ethernet` explicitly to `ifname "$phys_eth"`. |
| **Tests** | `tests/test_vault_wifi_restore.py`. |

### ISS-156 — `stickllm-agent-entrypoint` used bare `python3` for SearXNG engine patching under `set -eu`

| | |
|---|---|
| **ID** | ISS-156 (short id **A0E1**) |
| **Date** | 2026-12-03 |
| **Mode** | Agent Zero container startup (`stickllm-agent-entrypoint`) |
| **Severity** | MEDIUM (can abort A0 container startup silently before `initialize.sh` if `/usr/bin/python3` loses `+x` on a fresh overlay) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.14 |
| **Summary** | The ISS-154 SearXNG engine-patching block in `overlay/usr/local/bin/stickllm-agent-entrypoint` invoked bare `python3 - "$searx"` under `set -eu` before `exec >>/tmp/a0-init.log`, whereas every other Python snippet in the entrypoint uses `"$A0_PY"` (`/opt/venv-a0/bin/python` fallback) specifically because bare `python3` can fail on fresh sticks. |
| **Fix** | Switch the SearXNG engine patch block to `"$A0_PY" - "$searx" <<'PYSEARX' || true` so it uses the verified A0 interpreter and can never abort container boot. |
| **Tests** | `tests/test_vault_wifi_restore.py`. |

### ISS-155 — Saved Wi-Fi credentials lost on USB reflash (not persisted in or restored from vault)

| | |
|---|---|
| **ID** | ISS-155 (short id **WF1**) |
| **Date** | 2026-12-03 |
| **Mode** | Local / Vault unlock (`stickllm-wifi-apply`, `stickllm-vault`) |
| **Severity** | HIGH (user must re-enter Wi-Fi manually after reflashing USB even after unlocking an existing SSD vault) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.14. Not in the `v0.8.13` ISO and not on any stick (never hotfixed onto the lab stick); lab-hotfix pending the second stick (see ISS-161). |
| **Coverage check (2026-12-03, second stick = clean `v0.8.13` ISO)** | Nink had to enable Wi-Fi by hand on the second stick even after unlocking the vault. This fix does **not** cover that boot, for two reasons: (1) the `v0.8.13` ISO (`07a80dc`) predates `8b256c1`, so the stick has none of `sync_vault_wifi()`; (2) even with the code present, it only restores a profile that is already in `$VAULT/settings/network/`, and the pre-fix `stickllm-wifi-apply` never wrote one there, so the existing vault holds nothing to restore. After the fix is installed the profile has to be saved once (enter Wi-Fi, or unlock with a live profile: `sync_vault_wifi` backs it up); later reflashes then restore automatically. ISS-156 (python path), ISS-157 (Docker `veth*`, Ethernet only) and ISS-158 (`numpy`) are not Wi-Fi fixes. Unverified on the stick: logs (`/run/stickllm/vault-wifi-restore.log`, `nmcli`, `rfkill`) are needed to rule out a blocked radio; check them when the second stick is reachable. The "first boot with an empty vault still needs manual Wi-Fi" part is **not an agreed fix**; ask Nink whether to add an in-kiosk Wi-Fi prompt after unlock. |
| **Summary** | `stickllm-wifi-apply` persisted `stickllm-wifi.nmconnection` only to `/mnt/stickllm-data/network/` (USB `STICKLLM-DATA`, wiped on every USB reflash) and `stickllm-bootstatus` restored only from there. Unlocking an existing SSD vault never saved or restored Wi-Fi profiles, so a freshly flashed v0.8.13 boot stayed offline after vault unlock until Wi-Fi was re-entered manually. |
| **Fix** | `stickllm-wifi-apply` now mirrors `stickllm-wifi.nmconnection` (0600) into `$VAULT/settings/network/` whenever the vault is mounted. `stickllm-vault` adds `sync_vault_wifi()` (backgrounded from `start_agent_addon()` on unlock): on a fresh USB without a live NM profile it restores `$VAULT/settings/network/*.nmconnection` to `/etc/NetworkManager/system-connections/` and `/mnt/stickllm-data/network/`, reloads NetworkManager, brings up `stickllm-wifi` if offline, and refreshes LAN IP/NTP; if a live profile was already entered before unlock, it leaves it intact and backs it up to the vault so subsequent reflashes restore automatically. |
| **Tests** | `tests/test_vault_wifi_restore.py`. |

### ISS-154 — Direct Chat web search returned Czech/adult junk (`seznam` + `safe_search: 0`), lacked observability, and allowed raw `<tool_call>` stops

| | |
|---|---|
| **ID** | ISS-154 (short id **WS2**) |
| **Date** | 2026-12-03 |
| **Mode** | Direct Chat (kiosk + StickApp, SearXNG config) |
| **Severity** | HIGH (junk/adult search results, silent `<tool_call>` stops, low user confidence in web search) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.13 (lab stick `10.0.0.165` hotfixed 2026-12-03: gateway `400e1c98b942`, ui `840e98a043e1`, agent-entrypoint `5e22a918a719`, SearXNG live settings patched + `run_searxng` restarted; kiosk + phone `web:"on"`/`"auto"` live-verified; ISO bake on hold) |
| **Summary** | Live kiosk vault chats and probes showed three compounding web-search defects: (1) `stickllm-agent-entrypoint` enabled `seznam` (Czech engine) with `safe_search: 0` and `request_timeout: 12.0` while disabling google/ddg/brave/startpage, causing SearXNG to hit dead `yahoo` (HTTP 500, 12s timeout) and return Czech weather/spam (`slunecno.cz`, `meteobox.cz`, `price-check.cz`) and adult (`xnxx.com`) hits, and Bing's bot-mitigation silently truncated multi-word conversational queries (`"What is the current price of Bitcoin in USD"` → `current.com`, `"weather in Toronto"` → geo-IP Ottawa; iPhone curly apostrophe `’` `\u2019` and ASCII `'` turned `"What's the weather in Markham"` into `'What s ...'` / `'What’s ...'` so Bing returned `off_topic` → `all_backends_failed`); (2) queries like `"what is high and low in ottawa"` or `"what about ottawa"` missed `needs_web()`, and with no no-tools instruction in the system prompt Qwen emitted raw `<tool_call>{"name":"search",...}</tool_call>` and stopped; (3) the UI sources chip showed bare URLs without titles, gave no inline failure notice when search failed, `stream_events: true` without `stream: true` skipped SSE streaming, and the gateway journal lacked a single per-search summary line. |
| **Fix** | (1) `stickllm-agent-entrypoint`: idempotently disable `seznam` and `yahoo`, set `safe_search: 1` and `request_timeout: 3.5`, keep `bing` + `wikipedia`. (2) `stickllm-gateway`: pass `engines=bing,wikipedia`, `safesearch=1`, `language=en` to SearXNG and `adlt=strict` to Bing; enforce hard timeouts (`SEARXNG_TIMEOUT_S=4s`, `WEB_BACKEND_TIMEOUT_S=4s`, `WEB_FETCH_TIMEOUT_S=4s`, `WEB_SEARCH_BUDGET_S=8s` total cap); filter out `seznam`, adult/spam domains, off-language ccTLDs, and non-Latin spam for English queries in all backends AND inside `fetch_url()` before any HTTP request; detect Bing single-word truncation via `_hits_match_query()` (`off_topic`, top-5 check, apostrophe-normalized) and cascade to Bing News RSS + DuckDuckGo Lite (`lite.duckduckgo.com/lite/`); normalize curly apostrophes/quotes (`\u2018`/`\u2019`/`\u02bc`), preserve contraction apostrophes (`What's` no longer splits to `What s`), strip `[[...]]` client wrappers, loop-strip conversational lead-ins (`_simplify_search_query`), and handle subject-swap follow-ups (`what about ottawa`); supplement weather queries with live Open-Meteo current+3-day high/low and fall back to Open-Meteo directly when search engines fail; honor `stream_events: true` for SSE (`chat_meta` / `chat_delta` / `chat_done`); log one structured summary line per search (`query`, `engine`, `results`, `domains`, `fetch`, `search_ms`, `fetch_ms`, `ms`); always inject `DIRECT_CHAT_NO_TOOLS_NOTE` (and `DIRECT_CHAT_WEB_FAILED_NOTE` on failure) via `_prepare_chat_messages()`; wrap `augment_with_web()` non-fatally; intercept/suppress `<tool_call>` in both streaming (`_ToolCallStreamFilter`) and non-streaming paths with a one-shot search retry and clean strip. (3) `ui/app.js` (= overlay copy): render real `title — url` entries in `<details class="sources">` and show an inline `"Web search failed / no results"` notice when `webInfo?.unavailable`. |
| **Tests** | `tests/test_iss154_direct_chat_web_quality.py` + `tests/test_iss150_direct_chat_web_search.py` + `tests/test_direct_chat_restore.py`. |

### ISS-153 — StickLink `StickWS.req()` dropped live `sess.frame` messages during WSS resume-token rotation

| | |
|---|---|
| **ID** | ISS-153 (short id **SL3**) |
| **Date** | 2026-12-03 |
| **Mode** | StickLink (`methodc_peer.py`) |
| **Severity** | MED-HIGH (intermittent dropped phone frames / timeouts during resume-token rotation) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.13 (lab stick `10.0.0.165` hotfixed 2026-12-03: `methodc_peer.py` `8fd88aa3fc10`, `stickllm-methodc-peer` active + durable resume verified; ISO bake on hold) |
| **Summary** | While `StickWS.req()` waited for a `resume.put` / control reply on the shared signalling WebSocket, interleaved `sess.frame` messages from an active phone session could be read and discarded instead of dispatched/buffered, causing intermittent client timeouts when token rotation overlapped a live request. |
| **Fix** | `overlay/usr/local/lib/sticklink/methodc_peer.py`: route interleaved non-reply frames through the active reader / pending frame queue instead of discarding them, and fail fast when the WebSocket closes. |
| **Tests** | `tests/test_stickws_no_drop.py`. |

### ISS-152 — StickLink mux logged nothing for forbidden or never-answered requests (Sun "http timeout" could not be traced)

| | |
|---|---|
| **ID** | ISS-152 (short id **MX1**) |
| **Date** | 2026-12-03 |
| **Mode** | StickLink (mux bridge, diagnostics) |
| **Severity** | LOW (observability); found while tracing Sun readiness on the v0.8.13 lab stick |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.13 (lab stick `10.0.0.165` hotfixed 2026-12-03; verified with rolled-back StickApp; ISO bake on hold) |
| **Summary** | On the lab stick Sun (Direct Chat) showed `http timeout /app/chat/status` and the input stayed blocked. The stick journal had no record of any `/api/chat/status` request, and `app_mux_bridge.py` answered a path outside `ALLOWED_PREFIXES` with an instant `403 forbidden path` **without logging it**, so "never arrived" and "refused" looked identical. The only per-request line was written after a successful upstream call. Deployed StickApp (`app.js` `stickapp-sun-direct.5`) calls `GET /api/chat/status` with a 12 s client timeout (`request("GET", "/api/chat/status")`); the stick code contains no `http timeout` text, so that error is StickApp's own timer. |
| **Fix** | `AppMuxBridge._http_req` logs `http_req id=<24 chars> <METHOD> <path>` on arrival (query strings dropped), and `... -> 403 forbidden path (0ms)` for a refused path. The existing completion lines (`http ... -> <status> (<B>, up=<ms>ms)`, `http stream ... (<frames>, <ms>ms)`) now end with the same `id=`, and an upstream exception logs `-> 502 <ExceptionClass> (<ms>ms)`. No behaviour change; no path alias for `/app/chat/status` (StickApp does not send it, and `/app/*` is not a stick route). |
| **Tests** | `tests/test_app_mux_trace_log.py` (arrival + forbidden + id on the reply, long ids truncated, query string never logged, no `/app/chat/status` alias). |

### ISS-151 — Kiosk pairing QR too dense for older phone cameras (shorten the join link)

| | |
|---|---|
| **ID** | ISS-151 (short id **QR2**) |
| **Date** | 2026-12-03 |
| **Mode** | StickLink (kiosk QR, StickApp) |
| **Severity** | MED (older phones cannot pair by camera) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.13 (lab stick `10.0.0.165` hotfixed 2026-12-03; stick side: `fragment` default + integer-cell/quiet-zone/ECC L render, sealed `short` mode off by default). Worker CORS + StickApp `#p=` redeem still to ship before `short` can be enabled |
| **Summary** | Nink: older phone cameras can't read the QR in detail. The kiosk QR encoded a 215-char URL (`?ws=<pct-encoded wss>&qr=<pct-encoded sl1>`) at ECC M: 61 modules drawn in 200 px (3.28 px/module, fractional) with about a 3-module margin. |
| **Fix** | (1) `methodc_peer.kiosk_join_url` now emits `https://stickllm.com/app/#sl1:M=…&K=…&P=…&E=…` (153 chars; no `ws=`, no percent-encoding; the deployed StickApp already parses it). `SL_JOIN_QR_FORMAT=query` keeps the legacy long URL; the join document also carries `url_long` + `qr_format`. (2) Kiosk `paintSticklinkQr`: ECC L, whole-pixel modules (`pairQrLayout`), 4-module quiet zone: 49 modules at 5 px with a 20 px margin (was 61 at 3.28 px). (3) Opt-in `SL_JOIN_QR_FORMAT=short`: QR carries only `https://stickllm.com/app/#p=<22-char token>` (50 chars, 29 modules at 8 px); the stick parks a sealed (ChaCha20-Poly1305, key/id derived from the token) copy of the sl1 payload with the existing `resume.put`, so the worker never sees `P`; on any failure the stick keeps the `#sl1:` QR. Spec + exact worker/StickApp deliverables + rollout order: [docs/sticklink/SHORT-JOIN-LINK.md](docs/sticklink/SHORT-JOIN-LINK.md); test vector `vectors/short-join-v1.json`. |
| **Not done (other repos)** | Worker: CORS + OPTIONS on `GET /v1/resume`. StickApp: parse `#p=`, redeem, decrypt, rebuild `sl1:`, cache bump. Do not enable `short` on shipped sticks until both are live. |
| **Lab action (stick only, 2026-12-03 ~13:33 America/Toronto)** | On `10.0.0.165` (no ISO; vault, partitions, saved chats, model and identity untouched): backed up the previous files to `/var/tmp/qr2-backup-20261203-133336/` (with `ROLLBACK.sh`), installed the exact committed (`c105245`) files and verified SHA-256 after install: `overlay/usr/local/lib/sticklink/methodc_peer.py` → `/usr/local/lib/sticklink/methodc_peer.py` (`405748e5…`, was `e746154b…`, the pre-ISS-149 peer, so this also brought the ISS-149 peer-waits-for-identity change), `pair_qr.py` (`3e092c98…`, was `b078f233…`), `/etc/stickllm/methodc-peer.env` (`b27d909b…`, was `9cb15093…`), `/etc/systemd/system/stickllm-methodc-peer.service` (`4b3838af…`, was `4a705a08…`), `overlay/opt/stickllm/ui/app.js` → `/opt/stickllm/ui/app.js` (`bc83ace6…`, was `320d0334…`). Gateway (`4e562bcd…`) and `index.html` (`dfd11abc…`) already equalled `c105245` and were not re-installed. `daemon-reload`, then `systemctl restart stickllm-methodc-peer` only (active, 0 restarts after). Live check: a Generate-a-new-QR equivalent (`POST /api/pair/sticklink-join-refresh` from loopback) published a join with `qr_format: fragment`, URL **153 chars** (was 215), `url_long` **215** kept in `/run/stickllm/sticklink-join.json`; the served `app.js` hash equals the installed one. Rendered with the kiosk's own vendored qrcode lib (ECC L) and the real `pairQrLayout`: **49 modules** (long form: 53), **5 px/module**, **4-module quiet zone** (20 px), 285 px image; both forms decode (OpenCV QRCodeDetector, 1x and 3x) back to the exact URL, and the **deployed StickApp `parseJoinInput`** returns `ok:true`, relay `wss://link.stickllm.com/v1/ws`, `source:app-url` for both. Kiosk page reloaded with F5 so the new `app.js` is used; `/api/chat/status` still `ready`, `session_mode: vault`, `vault_unlocked: true`; llama, gateway and peer all `active`. Not changed: the stick's ensure-identity unit (ISS-149 unit file) and the gateway. Lasts until the stick reboots; not in any ISO. |
| **Tests** | `tests/test_iss151_short_qr_link.py`, `tests/short_qr_layout.test.js` (real qrcode lib + `pairQrLayout`), `tests/test_iss124_pairing_qr_app_url.py` (legacy long form). |

### ISS-150 — Direct Chat web search returned "no results" (DuckDuckGo bot challenge) and trashed the prompt; Web defaulted to forced-On

| | |
|---|---|
| **ID** | ISS-150 |
| **Date** | 2026-12-03 |
| **Mode** | Direct Chat (kiosk + StickApp) |
| **Severity** | MED-HIGH ("the chat doesn't talk to the internet") |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.13 (committed code hotfixed onto lab stick `10.0.0.165` only; not in any ISO) |
| **Summary** | Nink: chat "doesn't seem to talk to the internet". Host, DNS and Agent Zero/SearXNG all had internet. Direct Chat's own lookup (`duckduckgo_search`) POSTed to `html.duckduckgo.com`, which now returns **HTTP 202 + an `anomaly` bot-challenge page**; the scraper found no `result__a` links and returned an empty-success `"no results"` hit with no journal line. The kiosk Web chip defaulted ON and sent `web:"on"` (forced search), so **every** message ran the failing search, then `augment_with_web` replaced the system prompt (dropping the stick prompt and Agent Zero note) and rewrote the user turn as "…no results… User question: …". |
| **Fix** | Backend (`stickllm-gateway`): `web_search()` tries **SearXNG** (Agent Zero's, on the container loopback; reached with `docker exec` on `/run/stickllm/agent-docker.sock`, ~1 s), then **Bing** (HTML parse, `/ck/a` redirects unwrapped), then **DuckDuckGo**. DDG HTTP 202 / anomaly page is an explicit `bot_challenge` failure; every backend failure is journaled (`stickllm-gateway: web search: <backend> failed (<code>)`). Web mode respected: `none` makes no request and returns `web_mode_none`; `tor` sends SearXNG via the agent egress proxy (Tor upstream) and Bing/DDG via the Tor HTTP proxy. On failure the messages are returned **unchanged** with `web: {used:false, unavailable:true, reason, message, results:[]}`; on success the stick system prompt is kept (web note appended), not replaced. `/api/web/search` returns `ok/backend/unavailable/reason`. Page-fetch failures no longer inject "fetch failed" text. UI (`ui/app.js`, `index.html`, identical overlay copies): Web chip is 3-state **Web: Auto / On / Off**, default **Auto** (so plain chat does not search; `needs_web()` queries do), Settings "Web lookup by default" is an Auto/On/Off select defaulting to Auto, and a toast shows when search was unavailable. Contract documented in `docs/DIRECT-CHAT-STICKAPP.md`. Short id **WS1**. |
| **Left in place (Nink's decision)** | App Agent, hidden A0 chip, A0 system-prompt note, `open <app>` fast path, file uploads, image passthrough. |
| **Lab action (stick only, 2026-12-03 ~11:40 America/Toronto)** | On `10.0.0.165` (no ISO, no vault/partition/model/chat changes): backed up the previous files to `/var/tmp/ws1-backup-20261203/`, installed the exact committed (`19682c0`) `overlay/usr/local/bin/stickllm-gateway` → `/usr/local/bin/stickllm-gateway` (sha256 `4e562bcd…bbc95`), `ui/app.js` → `/opt/stickllm/ui/app.js` (`320d0334…1f`), `ui/index.html` → `/opt/stickllm/ui/index.html` (`dfd11abc…bf7`), then `systemctl restart stickllm-ui` (the gateway unit; `active`, `/api/chat/status` ready, model still loaded, `session_mode: vault`). The stick previously ran exactly `f025bd3`, so this also brought the ISS-149 gateway/UI parts and ISS-147/148 UI parts onto it; `stickllm-control` was **not** deployed. Live results: auto chit-chat 0.5 s no search; auto weather → `searxng` ×5, grounded answer (6 s); auto news (non-stream + SSE meta) → `searxng` ×5 (SearXNG relevance for vague "latest news" queries is weak, answer says so honestly); `web:"off"` no search; `web:"on"` searches; `/api/web/search` ok via searxng (1.8 s). Fallback checked read-only by loading the deployed gateway with a bogus A0 container name: journal `searxng failed (agent_not_running)` then `bing answered after failures`, 5 real results; DDG direct → `bot_challenge (HTTP 202)`; web mode `none` (patched in-process, live mode left `internet`) → zero requests. Not live-tested: `tor` mode (unit tests only). |
| **Tests** | `tests/test_iss150_direct_chat_web_search.py` (SearXNG primary + Bing/DDG fallback, DDG 202 detection, all-fail unavailable + journal, `none`/`tor` respected, no prompt rewrite on failure, auto chit-chat no search, UI default Auto, `ui/` = overlay copies). |

### ISS-149 — "Create join key" does nothing: StickLink identity never registered (ensure-identity hit start limit on a Wi-Fi-only boot)

| | |
|---|---|
| **ID** | ISS-149 |
| **Date** | 2026-12-03 |
| **Mode** | StickLink |
| **Severity** | HIGH (blocks QR pairing / StickApp) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.13 (code not on the stick; the **live stick `10.0.0.165` was unstuck by a manual `reset-failed` + `restart`**, see Lab action; not in any ISO) |
| **Summary** | Lab v0.8.13: selecting **Create join key** showed "Creating join key…" then timed out. Related: ISS-137 / BT2 (`b030ee2`), ISS-135 / EN1. |
| **Cause** | `b030ee2` moved `StartLimitBurst=12` / `StartLimitIntervalSec=120` for `stickllm-sticklink-ensure-identity` into `[Unit]` (now effective). The lab PC is Wi-Fi only and joins Wi-Fi in the Setup Wizard after boot, so all 12 attempts (RestartSec=5) failed with `URLError` inside ~60 s → `start-limit-hit`, no `/var/lib/sticklink/device.ids.json`. `methodc_peer` then raised `FileNotFoundError('no device ids')` and spun in its 5 s retry loop while consuming `remint.req` instantly, so `systemctl is-active` passed and the UI waited forever. Confirmed on the stick (journal: 12× `provision failed: URLError`, `Start request repeated too quickly`, empty `/var/lib/sticklink`). |
| **Fix** | (1) ensure-identity unit: `StartLimitIntervalSec=0` (still in `[Unit]`), `Restart=on-failure`, `RestartSec=15` — retries until the network is up. (2) Gateway: `request_sticklink_join_remint()` and `GET /api/pair/sticklink-join` check for identity (`device.ids.json`/`*.ids.json` + `device-auth-seed`); when missing they kick ensure-identity (`reset-failed` + `start --no-block`, rate-limited 10 s), drop any stuck `remint.req`, and return `no_identity` (503 on refresh) with "connect this PC to the internet…". (3) `methodc_peer.py`: `wait_for_identity()` parks (no crash-loop, publishes the no-identity message) until the identity exists. (4) UI (`ui/app.js` = overlay copy): `paintSticklinkQrNoIdentity` shows the message instead of a spinner/timeout. Short id **JK1**. |
| **Lab action (stick only)** | 2026-12-03 ~01:35 EST on `10.0.0.165`: `systemctl reset-failed stickllm-sticklink-ensure-identity && systemctl restart …` → registered (`device.ids.json`, `device-auth-seed`, `device-auth-pub` created); peer minted a join key (`sticklink-join-remint.json` status `done`). Nothing else on the stick was changed. Lasts until reboot only if identity persists on that stick; **not** a shipped fix. |
| **Tests** | `tests/test_sticklink_identity_retry.py` (unit never gives up + limits in `[Unit]`, gateway kick + message + no `remint.req`, kick rate limit, no kick when identity exists, peer waits instead of raising). |

### ISS-148 — Models list empty after vault unlock / SSD select until "Refresh models"

| | |
|---|---|
| **ID** | ISS-148 |
| **Date** | 2026-12-03 |
| **Mode** | all (Models) |
| **Severity** | MEDIUM (UX) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13 (not hotfixed on the lab stick `10.0.0.165`; not in any ISO) |
| **Summary** | Lab v0.8.13 (vault unlocked): after selecting the SSD the Models list showed no models until **Refresh models** was clicked. Related earlier work: ISS-116 / DL1 (download completion) and 0.6.1 item 20 (vault change refresh); neither covered this path. |
| **Cause** | (1) The UI refreshed with plain `refreshModels()` after unlock / mount / models-folder pick / setup; only the Refresh button sent `{fresh:true}` (status `refresh:true` → GGUF index invalidate). A plain call also joins any in-flight status request that started before the change (stale list). (2) `stickllm-control` invalidated the 20 s GGUF index only at the **start** of unlock / mode-switch / models-dir actions, so a status poll landing while they ran re-cached the old mounts; `vault_mount` / `mount_host_partition` never invalidated at all. |
| **Fix** | Control: `handle()` invalidates the GGUF index before **and after** storage-changing actions; `vault_mount` and `mount_host_partition` added. UI (`ui/app.js` = overlay copy): `refreshModels({ fresh: true })` on vault open/close chrome change, at the end of `enterVaultModeNow` (after the mode switch), when the setup wizard closes, after Settings and wizard mounts, after the models-folder pick (Settings + wizard STEP_STOR), in the starter-model step, after Search-for-vault, and when the Models/Downloads tab opens. Short id **MR1**. |
| **Tests** | `tests/test_models_list_auto_refresh.py` (post-action invalidation with a mid-action cache fill, mount actions in the invalidate set, every UI trigger uses `fresh:true`, `app.js` copies identical). |

### ISS-147 — Setup Wizard did not see an existing vault (read `hits`/`exists`, not find-vault's `best`/`candidates`)

| | |
|---|---|
| **ID** | ISS-147 |
| **Date** | 2026-12-03 |
| **Mode** | all (Setup Wizard) |
| **Severity** | HIGH |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13 (not hotfixed on the lab stick `10.0.0.165`; not in any ISO) |
| **Summary** | `stickllm-vault find-vault` answers `{ best, candidates[] }` (ISS-096 already moved Settings / Delete / Erase onto it). The Setup Wizard callers `probeBootVault`, STEP_STOR Continue and STEP_VAULT still tested only `found.vaults \|\| found.hits \|\| found.paths` and `found.exists \|\| found.blob`, which `find-vault` never emits, so an existing SSD vault was invisible. On a fresh stick (no `stickllm-vault-location.json` for the `setup_status` fallback) the wizard set `vaultMode = "create"` and offered a new 4 GiB SSD vault (ISS-112 non-sparse default on exFAT) instead of unlock. Lab case: intact 32 GiB + 16 GiB LUKS2 blobs on the internal SSD (`/dev/sda2`). |
| **Fix** | Shared `vaultFindList` / `vaultFindMatch` in `ui/app.js` (= overlay copy) normalise `best`, `candidates` (matching `.blob` / `.root` / `.path`) and the legacy `hits` / `vaults` / `paths` / `blob` shapes; healthy LUKS first, damaged blobs still listed. `probeBootVault` asks once (find-vault is machine-wide) and prefers a hit on the best-ranked drive, else the overall best candidate, and sets path/blob from the candidate. STEP_STOR and STEP_VAULT unlock only when a candidate lives at the chosen vault folder. Short id **VF1**. Every other `vault_find` caller (Settings search, Delete list, Erase) already read `best`/`candidates`. |
| **Tests** | `tests/test_vault_find_wizard_schema.py` (both `app.js` identical, backend schema pinned, every `vault_find` caller reads the schema, wizard uses helpers) + `tests/vault_find_schema.test.js` (real lab payload; `probeBootVault` finds the SSD vault). |

### ISS-146 — Strata v0.2.24+ / engine 0.1.72 flat tarball not found by Set default

| | |
|---|---|
| **ID** | ISS-146 |
| **Date** | 2026-12-03 |
| **Mode** | Experimental (Strata) |
| **Severity** | HIGH |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree + lab stick → bake v0.8.13 |
| **Summary** | Newer Strata engine packs extract flat into `extracted/` (beside `squashfs-root/`), not under `strata-engine-*/`, so `find_strata_engine_pack` returned nothing and Set default / component install failed. |
| **Fix** | Commit `0d78fa5`: `find_strata_engine_pack` accepts the flat layout and the old nested layout (never inside `squashfs-root`); component install updated. **Hotfixed live on the lab stick on 2026-12-03** (not in any ISO; still must be baked). Short id **ST2**. |
| **Tests** | `tests/test_experimental_detect.py` (`test_find_strata_engine_pack_supports_flat_and_nested_layouts`, flat Set-default end-to-end, flat manifest normalization). |

### ISS-139 … ISS-145 — A0 start-failure quick wins Q1–Q7 (follow-up to ISS-136; source: `agent-zero-start-root-cause.md`)

A0 not starting has recurred across versions; ISS-136 fixed only `prepare_portable`/`sync_model`. These close the remaining locked-boot and unlock-path failures. All are **Open — In tree → bake v0.8.13** (local commits; not in any ISO, not on any stick). R1–R4 supervisor redesign is **not** done.

| ID | Short id | Summary | Fix | Tests |
|---|---|---|---|---|
| ISS-139 | BT4 / Q1 | `assemble_plugins()` raised `SystemExit("vault locked")`; `ensure_open_app_plugin` returned early; `open_app_token_file()` hardcoded `/mnt/stickllm-settings` on a locked boot | Plugins/prompt/skill/token/embedding/model-config use `addon_root()` / `portable_root()` (ephemeral when locked); `_addon_scope()` rebinds plugin paths | `TestLockedVaultPlugins` |
| ISS-140 | BT5 / Q2 | Unlock did a no-op `systemctl start` on an A0 already running the ephemeral profile, so it never moved to the vault profile | `/run/stickllm/agent-profile` marker; `stickllm-agent start` does `reset-failed` + `restart` when the running profile differs from the desired one | `TestUnlockMovesEphemeralAgentToVault` |
| ISS-141 | BT6 / Q3 | Gateway `_agent_restart`/`_agent_install` returned `403 vault_needed`; `desktop.js` gated `openAppNow`, `startChatAgentPoll`, `renderAgentPanel` on vault state | Gates removed (A0 runs ephemeral when locked); `ui/desktop.js` and overlay copy identical | `TestLockedVaultIsNotAGate` |
| ISS-142 | BT7 / Q4 | Vault → Ephemeral switch raced: ephemeral A0 could start while the vault was still unlocking/locking (and dockerd halt killed it) | `set_session_mode("ephemeral")` locks the vault synchronously (`vault lock --keep-dockerd`, halt-and-retry only if umount is busy), then restarts A0 | `TestEphemeralSwitchSerialization` |
| ISS-143 | BT8 / Q5 | `stickllm-agent.service` `Restart=always` respawned after clean early exits (`settings_missing`, `needs_install`, `no_ssd`) and burned the start limit | `Restart=on-failure`; clean exits leave the unit inactive. `exit 1` failures still retry, bounded by StartLimit; unlock/Retry use `reset-failed` | `TestSystemdUnits` |
| ISS-144 | BT9 / Q6 | `write_status()` was non-atomic (torn `agent-status.json`); gateway used raw TCP `:5099` (docker-proxy accepts early) | Temp file + `os.replace`; `set_session_mode`, `set_chat_store`, speech, `_agent_chat` use `_agent_http_ready(5099)` | `TestStatusAndReadinessChecks` |
| ISS-145 | BT10 / Q7 | Full overlay `os.walk` chmod on every start | Sentinel check (`bash`, `python3`, `venv-a0` python via `seed_layers_executable`) first; walk only if a sentinel is not executable (ensure_seeded writable-root path and `materialize_seed`) | `TestSeedPerformance` |

### ISS-138 — A0 boot cost: chmod walks RO bind-mounts, double seed, agent not ordered after USB claim
| | |
|---|---|
| **ID** | ISS-138 |
| **Date** | 2026-12-02 |
| **Mode** | all |
| **Severity** | MEDIUM |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13 |
| **Summary** | Each A0 start spent 5–10 s CPU: `ensure_seeded()` ran twice (ExecCondition + start) and `chmod_overlay_exec()` walked ~23 read-only bind-mounted layer diffs (always EROFS). |
| **Fix** | `ensure_seeded()` is a no-op when every seed diff is already bound; chmod skipped when layers are RO binds (and `diff` mount points pruned); `stickllm-agent.service` `After=stickllm-usb.service`. Short id **BT3**. |
| **Tests** | `tests/test_v0812_a0_boot_resilience.py` (`TestSeedPerformance`, `TestSystemdUnits`). |

### ISS-137 — `stickllm-exp-engine` crash-loops with no NInfer model; StartLimit in `[Service]`
| | |
|---|---|
| **ID** | ISS-137 |
| **Date** | 2026-12-02 |
| **Mode** | Experimental |
| **Severity** | MEDIUM |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13 |
| **Summary** | With `ninfer-all` selected and no model, the unit exited 1 every ~8 s (82 restarts in 10 min) and kept `/api/health` on "Loading NInfer weights…". Its `StartLimit*` sat in `[Service]` (ignored by systemd). Same misplacement in `stickllm-sticklink-ensure-identity.service`. |
| **Fix** | Limits moved to `[Unit]` in both; serve exits 78 when no model is selected/downloaded, unit has `SuccessExitStatus=78` + `RestartPreventExitStatus=78`. Unit scan test fails on any `StartLimit*` outside `[Unit]`. Short id **BT2**. |
| **Tests** | `tests/test_v0812_a0_boot_resilience.py` (`TestSystemdUnits`). |

### ISS-136 — A0 never starts after locked-vault boot (start-limit-hit); RELEASE-BLOCKING, recurring
| | |
|---|---|
| **ID** | ISS-136 |
| **Date** | 2026-12-02 |
| **Mode** | all |
| **Severity** | HIGH — **release-blocking for v0.8.13** |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. Not in any ISO. |
| **Summary** | **A0 not starting has recurred across versions** (see ISS-075, ISS-076, ISS-087, ISS-088, ISS-099; present in v0.8.10 and v0.8.12 trees). Locked-vault boot: `prepare-portable` demanded the settings partition and exited 1 five times, systemd hit `start-limit-hit`, then vault unlock ran `systemctl start` without `reset-failed` and was refused. A0 stayed dead. Diagnosis: `a0-slow-start.md`. |
| **Fix** | `prepare_portable()` / `sync_model()` use `portable_root()` (ephemeral when locked) and fail only if the vault is mounted and settings are not. `stickllm-agent start` does `reset-failed` + `start` with a bounded 3-try retry (`start_agent_unit`), independent of earlier unit state. Release gate: locked boot, unlock after 60+ s, A0 healthy ([HW-BOOT-CHECKLIST.md](docs/HW-BOOT-CHECKLIST.md)). Short id **BT1**. |
| **Tests** | `tests/test_v0812_a0_boot_resilience.py` (`TestLockedVaultPrepare`, `TestUnlockAfterStartLimit`). Hardware verification still required. |

### ISS-135 — Shared lab provision token baked into ISOs (security, beta blocker)
| | |
|---|---|
| **ID** | ISS-135 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / all |
| **Severity** | HIGH (security) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: In tree + lab stick → bake v0.8.13 (lab stick `10.0.0.165` hotfixed 2026-12-03; stick side, short id **EN1**). Worker side (`POST /v1/enroll`, private repo commit `c7ce56f`) is **not deployed**; the old `/v1/lab/device-provision` route still exists until rollout step D. Not in any ISO yet; v0.8.11 and v0.8.12 ISOs still carry the shared token. |
| **Summary** | First-boot registration was gated by a single shared static token embedded in the image. |
| **Fix (stick side, in tree)** | Token-free `stickllm-sticklink-ensure-identity`: owner types a single-use `XXXXX-XXXXX-XXXXX` code (kiosk, or `/var/lib/sticklink/enroll-code`), the stick persists its Ed25519 seed (`device-auth-seed.pending`) **before** the first request, redeems it with `POST /v1/enroll {v:1,code,ak}` (no Authorization header) and reuses the same seed on retry; every enroll error code is handled (400/403/404/409 `code_used`/409 `ak_in_use`/410/429/503); network errors keep the ISS-149 behaviour (exit 1, 15 s retry, no start-limit death). Gateway/kiosk: distinct `needs_enrollment` state with a code form (separate from the "connect to the internet" message), `POST/GET /api/pair/sticklink-enroll`, `sticklink_enroll` on `/api/pair/status`. Build: no token read or baked (`scripts/build.sh`, `docker-build-live.sh`, hook `0110`, `stickllm-hotfix` no longer stage `sticklink-factory.env`); `scripts/lib/check-no-lab-secrets.sh` fails the build if the factory env or any token name is in `config/includes.chroot` or the post-build `chroot/` (optional value check via `STICKLINK_LAB_TOKEN_CHECK_FILE`). Dev/lab switches off in release: `METHODC_DEV_AUTH`, `STICKLINK_TESTING`, `STICKLINK_LAB`, `STICKLINK_FAST_KDF` removed from the peer unit and peer code; `pair_qr_lab.py` / `webrtc_lab.py` removed; the peer now gets its gateway Bearer from the root-only `stickllm-sticklink-grant` via the loopback-only `/api/pair/sticklink-grant` (replaces `stickllm-sticklink-lab-grant` and `/api/pair/sticklink-lab`). |
| **Remaining (not stick code)** | Owner (Nink): mint codes offline with `worker/scripts/enroll-mint.mjs` in the private repo; rollout A (deploy worker with `LEGACY_LAB_PROVISION="1"`), B (ship token-free stick / hotfix lab sticks), C (audit shows no more `dev.provision`), D (`LEGACY_LAB_PROVISION="0"`), E (rotate/delete the shared token, only after C). Drive ISO lockdown and `dev.provision` audit review remain Nink decisions. Do not rotate before C. |
| **Lab action (stick only, 2026-12-03 ~13:36 America/Toronto)** | On `10.0.0.165` (no ISO; vault, partitions, saved chats, model and the enrolled identity untouched). Identity files were copied root-only to `/var/tmp/en1-identity-backup-20261203-133637/` and hashed; the previous runtime files were backed up to `/var/tmp/en1-backup-20261203-133643/` (with `ROLLBACK.sh`). Installed the exact `5f529a6` files, SHA-256 verified after install (gateway, peer, ensure-identity, grant, units, sudoers, UI together, because the route and helper names changed): `/usr/local/bin/stickllm-gateway` `6bfc0668…` (was `4e562bcd…`), `/usr/local/lib/sticklink/methodc_peer.py` `867f208d…` (was `405748e5…`), `/usr/local/bin/stickllm-sticklink-ensure-identity` `3f6b6468…` (was `e3372ffc…`), new `/usr/local/bin/stickllm-sticklink-grant` `eca75882…`, `stickllm-sticklink-ensure-identity.service` `8b6d0230…` (was `a1da0cd6…`), `stickllm-methodc-peer.service` `bd322ba8…` (was `4b3838af…`), `/etc/sudoers.d/stickllm` `c48c44d3…` (was `4f31987c…`; `visudo -cf` passed on the staged file before install), `/opt/stickllm/ui/app.js` `4907dcf2…`, `index.html` `893ea1db…`, `style.css` `5bfb88e7…` (was `bc83ace6…`, `dfd11abc…`, `2db82de3…`). Removed (originals in the backup): `/usr/local/bin/stickllm-sticklink-lab-grant`, `/usr/local/lib/sticklink/pair_qr_lab.py`, `/usr/local/lib/sticklink/webrtc_lab.py`, and the stale tmpfs files `/run/stickllm/sticklink-lab.enabled` and `sticklink-lab-dev.flag`. `daemon-reload`, then restarted `stickllm-ui`, `stickllm-sticklink-ensure-identity` and `stickllm-methodc-peer` only (llama not restarted; model stayed loaded). Kiosk page reloaded with F5. Verified live: identity hashes unchanged (`device.ids.json` `abe69564…`, `device-auth-seed` `e5a6f8aa…`, `device-auth-pub` `41d505b9…`), no `device-auth-seed.pending` or `enroll-code` file; ensure-identity logged `already provisioned` (no network call) and `/run/stickllm/sticklink-enroll.json` is `{state: enrolled}`; `GET /api/pair/sticklink-enroll` and `/api/pair/status.sticklink_enroll` return `enrolled` / `needs_enrollment: false`; `/api/pair/sticklink-join` has no `needs_enrollment`; the old `/api/pair/sticklink-lab` is 404; `POST /api/pair/sticklink-enroll` on the enrolled stick is refused `409 already_enrolled` (no state change); `/api/pair/sticklink-grant` is loopback-only (`403 ui_only` from the LAN) and refuses a wrong grant (`403 bad_grant`) while the root-only helper refuses non-root (rc 2); the peer process environment has no `METHODC_DEV_AUTH`, `STICKLINK_TESTING`, `STICKLINK_LAB` or `STICKLINK_FAST_KDF`; no reference to `sticklink-lab`/`pair_qr_lab`/`webrtc_lab` remains in the installed gateway, peer, unit or sudoers; peer active, durable resume reconnected a phone right after the restart (`sess noise resume ok`), `/api/chat/status` ready, `session_mode: vault`, `vault_unlocked: true`, model unchanged. **Not exercised live:** (a) a real enrollment with an owner code (needs a code minted by Nink with `worker/scripts/enroll-mint.mjs`; deliberately not simulated on this enrolled stick), (b) the peer's fresh Bearer mint through the new grant route: the peer reused the existing boot Bearer, and redeeming a grant replaces the gateway's single Bearer and would have dropped the live phone session, so only the route's gates were probed. It runs at the next boot or whenever the boot Bearer dies. Lasts until the stick reboots; not in any ISO. |
| **Tests** | `tests/test_iss135_enrollment.py` (simulated enroll server for every status code, seed persistence/reuse, no Authorization header, no code/seed in logs or status, gateway state/endpoints, peer blob, release-switch and token-name lint, secret-check script), `tests/test_sticklink_identity_retry.py` (ISS-149 behaviour kept). Hardware / live-stick verification pending (no stick was changed). |

### ISS-134 — Read-only `/api/update/status` contract stub for StickApp
| | |
|---|---|
| **ID** | ISS-134 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / all |
| **Severity** | LOW |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. Stick side stub only (no updater implemented). |
| **Summary** | StickApp needed a stable read-only update status endpoint, capabilities handshake, and `stick_event` schema ahead of the future OS updater while keeping all write `/api/update/*` routes blocked. |
| **Fix** | `GET /api/pair/status` adds `stick_version` and `api_capabilities`. `GET`/`HEAD /api/update/status` returns running version, `update_in_progress`, `state: "idle"`, `last_trial_boot`, `last_rollback`, and `last_result` (`updater_implemented: false`). `methodc_peer.UpdateStatusWatcher` emits `stick_event` `update_status`. `app_mux_bridge.path_allowed` allows `GET`/`HEAD /api/update/status` and blocks all `/api/update/*` writes with `403 update_write_blocked` (loopback returns `501 updater_not_implemented`). Contract: [docs/STICKAPP-STICK-CONTRACT.md](docs/STICKAPP-STICK-CONTRACT.md). Short id **UP1**. |
| **Tests** | `tests/test_v0812_stickapp_gaps.py`, `tests/test_app_mux_files_allow.py`. |

### ISS-133 — Structured Agent Zero attachments + Range downloads over StickLink
| | |
|---|---|
| **ID** | ISS-133 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / all |
| **Severity** | MEDIUM |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. |
| **Summary** | Agent Zero generated files (charts, presentations, spreadsheets, PDFs) needed structured attachment metadata and open-time-enforced download/Range endpoints over StickLink. |
| **Fix** | Reuses `stickllm_files` (ISS-095) safety rules with `ATTACHMENT_ALLOWLIST` (`png`, `jpg`/`jpeg`, `pdf`, `pptx`, `xlsx`, `csv`; 32 MiB limit) and `AttachmentRegistry`. Agent Zero polls (`/api/agent/poll`, `/agent-zero/api/poll`, `/agent-zero/chat_load`) and `POST /api/docs` automatically register and attach `file_id`, `display_name`, `mime_type`, `ext`, `file_type`, `size`, and download URLs. Adds `POST /api/files/attachments/register`, `GET`/`HEAD /api/files/attachments/<id>`, and `GET`/`HEAD /api/files/attachments/<id>/content` with `Range` (`206`/`416`) support and open-time mode + Vault-lock revocation (`423 vault_locked` / `403 access_revoked`); `stickllm-files` `/read` also gains `HEAD` and `Range`. Contract: [docs/STICKAPP-STICK-CONTRACT.md](docs/STICKAPP-STICK-CONTRACT.md). Short id **AT1**. |
| **Tests** | `tests/test_v0812_stickapp_gaps.py`, `tests/test_app_mux_files_allow.py`. |

### ISS-132 — StickApp mode state (`allowed_transitions`, Public confirm) & Vault lock revocation
| | |
|---|---|
| **ID** | ISS-132 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / all |
| **Severity** | HIGH (privacy) |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. |
| **Summary** | Paired phones needed allowed-transition hints, pending/confirmed state, explicit confirmation before entering Public mode, hard cloud key-validation blocking outside Public, and immediate private-state clearing on Vault lock. |
| **Fix** | `session_mode_snapshot` and `stick_event` `session_mode` include `state` (`pending`/`confirmed`), `allowed_transitions`, `can_request_vault_unlock`, and `clear_private_state`. Entering `public` via `POST /api/session-mode` requires `confirm_public: true` (`409 confirmation_required` otherwise) and starts a fresh `chat_id`. Locking the Vault cancels active Direct Chat (`reason: "vault_locked"`), revokes all issued attachment `file_id`s, and emits `stick_event` `vault_locked` (`clear_private_chat: true`, `clear_attachments: true`). `POST /api/keys` `validate`/`test` on LLM providers returns `403 cloud_blocked_in_mode` outside `public` regardless of local engine state. Contract: [docs/STICKAPP-STICK-CONTRACT.md](docs/STICKAPP-STICK-CONTRACT.md). Short id **SM5**. |
| **Tests** | `tests/test_v0812_stickapp_gaps.py`, `tests/test_iss127_keys_modes.py`, `tests/test_iss091_public_mode.py`. |

### ISS-131 — Direct Chat restore + unified stick-side streaming & error contract
| | |
|---|---|
| **ID** | ISS-131 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / all |
| **Severity** | MEDIUM |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. |
| **Summary** | Restore Direct Chat in the kiosk UI and unify stick-side `/api/chat` + StickLink streaming (`stick_event` / chunked SSE) with stick-selected models, typed errors, local-only enforcement, and mid-reply mode-change cancellation. |
| **Fix** | Restored Direct Chat on kiosk + StickLink mux (`stream_events: true` `chat_meta`/`chat_delta`/`chat_done`/`chat_error` and incremental `http_res`+`http_chunk`). Gateway selects the configured local model, returns `supported` on `/api/chat/status` + `501 unsupported` when unsupported in Public, `409 busy`, `503 engine_unavailable` (never falls back to cloud in Vault/Ephemeral), and reports `cloud_provider` before cloud use. Mode changes or `/api/chat/stop` cancel generation immediately and emit `chat_done` (`stopped: true`, `reason: "mode_changed"` / `"user_stop"` / `"vault_locked"`). Includes documented live/mock streaming proof script `scripts/test-direct-chat-stream-lab.py`. Contract: [docs/STICKAPP-STICK-CONTRACT.md](docs/STICKAPP-STICK-CONTRACT.md). Short id **DC1**. |
| **Tests** | `tests/test_direct_chat_restore.py`, `tests/test_v0812_stickapp_gaps.py`, `scripts/test-direct-chat-stream-lab.py --mock`. |

### ISS-130 — Move the vault to the SSD or to the USB
| | |
|---|---|
| **ID** | ISS-130 |
| **Date** | 2026-12-02 |
| **Mode** | Vault |
| **Severity** | MEDIUM |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. Branch `cursor/vault-move-ssd-usb-b537` (merged into `cursor/v0.8.12-integration`); no ISO, not lab-tested on a real stick. |
| **Summary** | The vault is created USB-first, but there was no way to move it later to the SSD (or back to the USB). |
| **Fix** | Two actions only: Move vault to SSD, Move vault to USB. `stickllm_vault_migrate.py` does a logical copy (new LUKS blob, fresh ext4, rsync, fsck, passphrase re-test), runs as a background job with progress and cancel, then cuts over atomically: backup of any destination vault (`.backup-<ts>`), rename into place, mount, update container/root/location pointers, old blob kept as `.migrated-<ts>`, computers json synced. A journal plus reconcile at boot/unlock rolls back or finishes forward after a crash. Preflight checks free space, FAT32 limit, locked vault, and unsafe or same destination. Passphrase travels on stdin only. Replacing an existing destination vault needs an explicit confirm. No sync/merge/delete handling (deferred). Short id **VM1**. |
| **Tests** | `tests/test_vault_migrate.py` (fake host: preflight, moves both ways, backup, cancel, failure rollback, reconcile, stdin-only passphrase, UI ids). |

### ISS-129 — Remote write-only API keys + two-way mode sync
| | |
|---|---|
| **ID** | ISS-129 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / all |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. Stick side only; StickApp not edited. |
| **Summary** | Keys are hard to paste on the kiosk, and mode changes made on the kiosk must reach the phone with vault state. |
| **Fix** | `/api/keys` is mux-allowlisted; remote clients (StickLink, paired browser) can set / replace / delete and see masked status only; `reveal` is kiosk-only (403 `write_only_remote`; `keys_reveal` also local-UI-only in `/api/control`). `stick_event` `session_mode` adds `vault_unlocked` and `source`. Vault requested while locked returns 409 and publishes SSE `session_mode_request` so the kiosk prompts for the passcode. Contract: [docs/STICKAPP-MODE-KEYS-CONTRACT.md](docs/STICKAPP-MODE-KEYS-CONTRACT.md). Short id **KY2**. |
| **Tests** | `tests/test_iss127_keys_modes.py`, `tests/test_iss091_public_mode.py`. |

### ISS-128 — Settings > API keys tab with one central key store
| | |
|---|---|
| **ID** | ISS-128 |
| **Date** | 2026-12-02 |
| **Mode** | all |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. Passphrase re-prompt deferred (hook only). |
| **Summary** | Cloud keys and the HF token were scattered (cloud-config.json, Models box, hf-token file) and not shared by other tools. |
| **Fix** | New `stickllm_keystore.py`: one 0600 file on the LUKS settings partition, mirrored into the unlocked vault; legacy `hf-token` and `cloud-config.json` `api_key` migrate in. New Settings tab "API keys" (xAI, Gemini, Claude, OpenAI, OpenRouter, Groq, Mistral, DeepSeek, Together, Fireworks, Perplexity, Cohere, Hugging Face, GitHub, Brave, Tavily). HF field removed from Models; `read_hf_token()` (downloads, NInfer, Strata) reads the store. Hosted keys are pushed into Agent Zero `.env` only in Public and removed otherwise. Hook for a later passphrase gate: `KEYS_REQUIRE_PASSPHRASE` / `keys_gate()` / `keysGate()`. Short id **KY1**. |
| **Tests** | `tests/test_iss127_keys_modes.py`, `tests/keys_tab.test.js`, `tests/test_iss091_public_mode.py`. |

### ISS-127 — One mode control + popup; Ephemeral locks the vault
| | |
|---|---|
| **ID** | ISS-127 |
| **Date** | 2026-12-02 |
| **Mode** | all |
| **Status** | **Closed — shipped in v0.8.15 ISO** (`StickLLM-v0.8.15.iso`, commit `f4f7b0e`, SHA-256 `2b355350…ab326b`; Nink flashed and verified 2026-12-04). Status before ship: Open — In tree → bake v0.8.13. |
| **Summary** | Public / Vault / Ephemeral showed as three side-by-side options, and Ephemeral left the vault open. |
| **Fix** | `ui/desktop.js` tray is one item (active mode); click opens one popup with all choices. Ephemeral locks the vault; Vault toggles unlock/lock. Cloud model access is blocked outside Public in control, the agent proxy and egress (more provider hosts added); hosted keys are removed from Agent Zero outside Public. Short id **MP1**. |
| **Tests** | `tests/test_iss127_keys_modes.py`, `tests/test_iss091_public_mode.py`. |

### ISS-126 — Remote (StickLink) mode read/switch + mode-change push to paired phones
| | |
|---|---|
| **ID** | ISS-126 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / all |
| **Severity** | MEDIUM |
| **Status** | Open — In tree → bake v0.8.11. Stick side only; StickApp is not edited. |
| **Summary** | A paired phone could not read or change the stick's Public / Vault / Ephemeral mode, and was not told when the kiosk changed it. |
| **Fix** | `app_mux_bridge.ALLOWED_PREFIXES` gains `/api/session-mode` (GET read, POST switch; `/api/cloud-config` is deliberately NOT routable, so keys cannot be entered or read over the phone). `set_session_mode` now returns the backend-confirmed `mode`, `cloud_allowed`, `provider`, and a fresh `chat_id` when entering Public (`fresh_chat`); Vault while locked returns 409 `vault_locked`. The gateway publishes `session_mode` on the kiosk SSE bus; `methodc_peer.SessionModeWatcher` watches `/run/stickllm/session-mode.json` and sends a Noise `stick_event` frame `{event:"session_mode", mode, fresh_chat, chat_id, cloud_allowed, provider}` to the live paired client (the mux buffers whole HTTP responses, so SSE cannot carry it). Short id **RM1**. |
| **Tests** | `tests/test_iss091_public_mode.py` (set_session_mode result shape, mux allowlist, `SessionModeWatcher` frames). |

### ISS-125 — Public / Vault / Ephemeral: one selector, backend-confirmed, cloud hard-blocked outside Public (ISS-091 hardening)
| | |
|---|---|
| **ID** | ISS-125 |
| **Date** | 2026-12-02 |
| **Mode** | all |
| **Severity** | HIGH (privacy) |
| **Status** | Open — In tree → bake v0.8.11. |
| **Summary** | Mode switching was duplicated across the status bar and two Settings segmented controls, the UI applied the requested mode optimistically rather than the backend's, cloud-key controls were visible in every mode, and the block on cloud keys / validation / inference was enforced only by the local engine path. |
| **Fix** | `ui/desktop.js` tray is the single Public / Vault / Ephemeral selector (Settings `modeSeg2/3` replaced by read-only badges). `setSessionMode` applies the backend `mode` and toasts if it differs; entering Public starts a fresh chat. Cloud key panel (`#cloudForm`) is enabled only in Public and loads via new `/api/cloud-config` (never returns the key; 403 `cloud_blocked_in_mode` outside Public). `stickllm-control` `cloud_config_get/set/validate` actions refuse outside Public (key file is 0600 and preserved across switches). `stickllm_agent.agent_cloud_denied()` blocks Agent Zero validate / settings writes that carry cloud keys, cloud `*_provider` or non-local `*_api_base` unless Public (including when the session-mode file is missing), even if the local engine is down. Direct Chat `/api/chat` stays local-only. Short id **PM2**. |
| **Tests** | `tests/test_iss091_public_mode.py` (agent deny matrix, control gating + key preservation, gateway mode transitions, UI source assertions). |
### ISS-124 — Pairing QR should open StickApp (https://stickllm.com/app/)
| | |
|---|---|
| **ID** | ISS-124 |
| **Date** | 2026-12-02 |
| **Mode** | StickLink / pairing |
| **Severity** | MEDIUM |
| **Status** | Open — In tree → bake v0.8.11. Stick side only; StickApp is not edited (its `join-parse.js` already accepts the URL). |
| **Summary** | The kiosk QR encoded `https://link.stickllm.com/browser/agent_join.html?ws=…&qr=sl1:…`, so a phone camera landed on the legacy join page instead of StickApp. |
| **Fix** | `methodc_peer.kiosk_join_url()` builds `https://stickllm.com/app/?ws=<wss relay>&qr=<sl1 payload>` from new `SL_APP_JOIN_URL` (default that URL; set in `methodc-peer.env` + service). `SL_JOIN_PUBLIC_BASE` (relay origin in `agent_ready`, legacy `resume.put` offer, durable `?mode=sess` URL) is unchanged. Short id **QR1**. |
| **Tests** | `tests/test_iss124_pairing_qr_app_url.py` (URL shape + StickApp `parseJoinInput` round trip when the StickApp checkout is present). |
### ISS-123 — Hugging Face token pre-filled in the Models box (STI-19)
| | |
|---|---|
| **ID** | ISS-123 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all |
| **Severity** | HIGH (saved secret echoed into the UI and into every status response) |
| **Status** | Open — In tree → bake v0.8.11. |
| **Summary** | `stickllm-control` `status` returned the full saved token as `hf_token` on every poll, and `ui/app.js` wrote it into `#hfToken` whenever the box was not focused. The value comes from the saved `hf-token` file on the USB settings partition (portable secrets dir) or the vault settings dir (legacy), not from browser storage, env vars or any baked file. |
| **Fix** | `status` returns only `hf_token_saved` (bool). The Models box is never filled from status; it stays empty and the placeholder says “Saved — type a new token to replace” when one is saved. The token is still used for downloads and Test. Short id **HF1**. |
| **Tests** | `tests/test_sti15_19_nink_issues.py`. |

### ISS-122 — Strata model (Ornith 1.5) listed under llama.cpp (STI-18)
| | |
|---|---|
| **ID** | ISS-122 |
| **Date** | 2026-12-02 |
| **Mode** | Local (llama.cpp) |
| **Severity** | MEDIUM |
| **Status** | Open — In tree → bake v0.8.11. Extends ISS-113 / MS1. |
| **Summary** | The ISS-113 filter only pruned a directory literally named `strata` / `packs` / `ninfer-models` and the UI only matched a `/strata/` path. An Ornith GGUF saved anywhere else (models root, a model-named folder, a differently cased or suffixed Strata dir) still reached the llama.cpp list. |
| **Fix** | `is_strata_gguf()` matches any path segment containing a Strata/NInfer token (any case, prefixes/suffixes), the Ornith family name in any path segment or catalog id/name/file, a `.strata`/`.ninfer` file, or GGUF metadata (`general.architecture`/`name`/`basename` = ornith/strata). The GGUF walk and local discovery skip those; `enrich_models` marks rows `strata_only` + `format: strata`; `isStrataModel()` in `app.js` honours that flag and the same patterns, so they are hidden under llama.cpp and shown under Strata. Inkling stays a llama.cpp model (it has a stock GGUF + mmproj). Short id **MS2**. |
| **Tests** | `tests/test_sti15_19_nink_issues.py`, `tests/test_llama_cpp_engine_and_load_state.py`. |

### ISS-121 — Vault creation hangs on SSD with no end (STI-17)
| | |
|---|---|
| **ID** | ISS-121 |
| **Date** | 2026-12-02 |
| **Mode** | Local / vault |
| **Severity** | HIGH |
| **Status** | Open — In tree → bake v0.8.11. Extends ISS-098 / ISS-112 (the v0.8.10 stick predates ISS-112). |
| **Summary** | `stickllm-vault setup` had no deadline on `cryptsetup`, `mkfs.ext4` or the USB-settings helpers, and `stickllm-control` only killed the bash parent on its own timeout, leaving a wedged mkfs and an “active” progress file; a half-built blob could then look like an existing vault on retry. On a non-sparse (exFAT/NTFS-style) SSD the long zero-fill made the stall look endless. |
| **Fix** | LUKS calls run under `timeout` (600 s), `mkfs.ext4` under a size-scaled timeout (cleanup + clear message on 124), USB-settings helpers under 120 s. `stickllm-control` runs setup in its own process group with a 1740 s deadline (before the gateway's 1800 s), kills the whole group, closes the mapper, removes the half-built blob, and flips progress to a terminal `error`. Short id **VT3**. |
| **Tests** | `tests/test_sti15_19_nink_issues.py`, `tests/test_vault_exfat_progress.py`, `tests/test_v0810_vault_gateway_timeout.py`. |

### ISS-120 — Wi‑Fi step needs an extra Continue click (STI-16)
| | |
|---|---|
| **ID** | ISS-120 |
| **Date** | 2026-12-02 |
| **Mode** | Local (setup wizard) |
| **Severity** | LOW |
| **Status** | Open — In tree → bake v0.8.11. Extends ISS-111. |
| **Summary** | Enter on the SSID field joined (ISS-111) but a secured network with an empty password still tried to continue, and after a successful Join the wizard stayed on the step waiting for another Continue (which re-joined). |
| **Fix** | Enter on SSID moves to the password box for a secured network; a successful online Join advances automatically; Continue does not re-join an already-joined SSID/password. Short id **NM4**. |
| **Tests** | `tests/test_sti15_19_nink_issues.py`, `tests/test_wifi_enter_continue.py`. |

### ISS-119 — Network still shows a Docker IP from fallback paths (STI-15)
| | |
|---|---|
| **ID** | ISS-119 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all |
| **Severity** | MEDIUM |
| **Status** | Open — In tree → bake v0.8.11. Extends ISS-110. Nink's v0.8.10 stick predates ISS-110 entirely. |
| **Summary** | Besides `net_info()` (fixed in ISS-110), `stickllm-wifi-setup` and `stickllm-status` fell back to `hostname -I`, `stickllm-bootstatus` used the default-route source regardless of interface, and the monitor skip list lacked podman/cni/lxc/tailscale/stickllm-* bridges, so a container IP could still be shown. |
| **Fix** | Fallbacks only accept physical prefixes (en/eth/em/wl/wlan/wwan/usb/rndis) and never loopback/link-local; the boot status route fallback ignores virtual interfaces; `_NET_SKIP` extended. Short id **NM5**. |
| **Tests** | `tests/test_sti15_19_nink_issues.py`, `tests/test_network_lan_detection.py`. |
### ISS-118 — System monitor shows 0 tok/s for running llama.cpp b12617 models (e.g. Bonsai Q2_0)
| | |
|---|---|
| **ID** | ISS-118 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all (System monitor + llama.cpp b12617+) |
| **Severity** | MEDIUM (Model card displays `0 tok/s gen` and flat `peak 0 tok/s` sparkline while healthy/generating) |
| **Status** | Open — In tree + lab stick → bake v0.8.11. Lab-hotfixed on Nink's v0.8.10 stick (10.0.0.165) 2026-12-02 only: `stickllm_system.py` + `monitor.js` installed via `stickllm-hotfix`, `stickllm-ui` (gateway) and `stickllm-kiosk` restarted; `/api/system` `llama` returns `phase`, `slots_busy`, `last_gen_tok_s`. Not in any ISO. |
| **Summary** | In llama.cpp `b12617` (`tools/server/server-context.cpp`), `/metrics` resets its `predict_bucket`/`prompt_bucket` gauges on every scrape (`metrics_reset_bucket = true`), only flushes `predicted_tokens_seconds` on `slot.callback_on_reset` (after generation ends, never during generation), and excludes single-token warmup from decode steps. Polling `/metrics` every 2 s therefore read `0` throughout active generation and on every idle poll; `monitor.js` treated `0` as a live rate (`0 tok/s gen`). `b12617` also replaced `/slots` `n_past` with `n_prompt_tokens`. |
| **Fix** | `stickllm_system.llama_live()` now derives live generation/prompt tok/s from active `/slots` `next_token[0].n_decoded` (and `n_prompt_tokens_processed`) deltas across polls while generating (with `n_decode_total` delta fallback if `/slots` is disabled), reads `/metrics` gauges and cumulative counter deltas on completion, falls back to `/slots` `n_prompt_tokens` for `ctx_used`, omits `0` rates when idle while remembering `last_gen_tok_s` (reset on server restart/stop), and `cached_snapshot()` waits a short grace window (≤0.25 s) when triggering a refresh so normal polls have zero 1-tick lag. `ui/apps/monitor/monitor.js` only displays positive live rates, shows `Generating…` while starting, and shows `Idle · last X tok/s` or `Idle · — tok/s` when idle without drawing a flat 0 sparkline. Short id **SM4**. |
| **Tests** | `tests/test_download_refresh_and_monitor_responsiveness.py`, `tests/starter_logic.test.js`. |

### ISS-117 — System monitor times out while a model is downloading
| | |
|---|---|
| **ID** | ISS-117 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all (System monitor) |
| **Severity** | MEDIUM (System monitor blanks to "The status request timed out." while downloading models even though Wi-Fi is up) |
| **Status** | Open — In tree → bake v0.8.11. |
| **Summary** | `GET /api/system` ran `stickllm_system.snapshot()` synchronously on every 2 s poll with unbounded `shutil.disk_usage()` (`statvfs()`) across all mounts and 4–5 sequential subprocesses (`systemctl show` ×2, `nvidia-smi` ×2, `iwgetid`, plus sequential `:8080` HTTP calls). Under heavy download writeback/USB fsync, `statvfs()` and fork/exec stalled past 8 s, and `monitor.js`'s overlapping `setInterval(tick, 2000)` piled up concurrent `/api/system` requests until `AbortError` wiped the board. |
| **Fix** | Added non-blocking `cached_snapshot()` in `stickllm_system.py` (single-flight background sampler with fast in-memory `/proc`+`/sys` cold fallback), TTL-cached bounded-timeout `_disk_usage_cached()` (1.5 s timeout, 10 s TTL, single-flight per mount), combined `systemctl show` + concurrent collectors, and wired `stickllm-gateway` `/api/system` to `cached_snapshot()` with `daemon_threads=True` / `request_queue_size=64`. `ui/apps/monitor/monitor.js` switched to single-flight chained `setTimeout` polling with 12 s timeout and transient-error tolerance (keeps rendered cards visible for 1–2 delayed ticks). `stickllm-download-model` runs `curl` under `ionice -c 2 -n 7` when available. Short id **SM3**. |
| **Tests** | `tests/test_download_refresh_and_monitor_responsiveness.py`, `tests/starter_logic.test.js`. |

### ISS-116 — Models app does not show newly downloaded model until manual refresh
| | |
|---|---|
| **ID** | ISS-116 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all (Models app) |
| **Severity** | MEDIUM (completed downloads stay showing Download until manual refresh) |
| **Status** | Open — In tree → bake v0.8.11. |
| **Summary** | `stickllm-control` cached `gguf_index()` for 20 s (`GGUF_INDEX_TTL`) and ran `enrich_models_cached()` before `pump_download_queue()`, so `refreshCatalogAfterDownload()`'s ~3.7 s retries kept hitting the stale index after `.partial` → `.gguf` rename. In addition, `"moving"` was omitted from active download states (both control and `app.js`), `startDlPoll()` used overlapping `setInterval`, failed/multi-queue completions did not consistently force a fresh refresh, and HF Browse hits did not match newly discovered `local-*` catalog rows by filename. |
| **Fix** | `stickllm-control` runs `pump_download_queue()` before catalog enrichment, invalidates `gguf_index` when `_drop_finished()` completes/fails a job, when `download_progress()` observes a new `done`/`failed` state, or when `status` receives `refresh: true`, and preserves `"moving"`/`"persisting"`. `overlay/opt/stickllm/ui/app.js` and `ui/app.js` (identical) include `"moving"` in active states, switch `startDlPoll()` to single-flight chained `setTimeout`, force `refreshModelsNow({ fresh: true })` + `renderModelsList()` on every download finish (success or failure, single or queued), and match HF search rows against installed catalog rows by filename basename. Short id **DL1**. |
| **Tests** | `tests/test_download_refresh_and_monitor_responsiveness.py`. |

### ISS-115 — Stale model-load error stays after clicking a different model
| | |
|---|---|
| **ID** | ISS-115 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all (llama.cpp) |
| **Severity** | HIGH (taskbar "GPU load failed" + toast stay on while the next model is healthy) |
| **Status** | Open — In tree → bake v0.8.11. Seen live after PQ2_0 failed and Qwen2.5-7B Instruct Q4_K_M loaded fine: `/api/health` still reported `llama_load.error = "ggml_cuda_init: found 1 CUDA devices…"` with `fail_count=4`. Backend + UI fix is not on any stick or ISO yet. |
| **Summary** | `llama-fail.txt` / `llama-fail-count` / systemd `NRestarts` / the UI `lastLlama` snapshot carried model A's failure and were shown for model B. The failure text could also be the `ggml_cuda_init: found …` info banner, because the journal grep treated any `cuda` line as an error. |
| **Fix** | `model_activate` first clears the previous failure (`llama-fail*.txt`, fail count, `systemctl reset-failed stickllm-llama`, journal lookups bounded by `llama-load-since`, NRestarts baseline). Failures are attributed to the model file that failed (`llama-fail-model`); a failure for another model is dropped by `llama_service_snapshot` and the gateway `llama_load_info`; a healthy llama (`llama_ok`) clears failure state. Info banners (`ggml_cuda_init`, `Device N:`, `Total VRAM`) are never picked as errors (control, `stickllm-llama-start --capture-fail`, gateway, app.js). `beginModelLoadUi` drops `lastLlama`, the fewer-layers banner and the failed pill; `llamaView` ignores failure state until `model_activate` returns and ignores errors recorded for another model. New control action `llama_clear_error`. Short id **LE1**. |
| **Tests** | `tests/test_llama_cpp_engine_and_load_state.py`. |

### ISS-114 — Experimental tab: llama.cpp row with Update and Set default (no Delete)
| | |
|---|---|
| **ID** | ISS-114 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all (llama.cpp) |
| **Severity** | MEDIUM (llama.cpp cannot be updated without a new ISO) |
| **Status** | Open — In tree → bake v0.8.11 (live Update on a stick not yet exercised). |
| **Summary** | Strata and NInfer have Update/Set default in Experimental; llama.cpp had none, and the baked build pin (b12617, commit 44c20b1c0, published 2026-11-21) was not visible. |
| **Fix** | Experimental llama.cpp row shows the current build (tag, commit, published, baked vs updated, previous) and the latest release, with **Update** and **Set default** only (no Delete; the baked build is the rollback). Update downloads the latest ggml-org/llama.cpp Linux x64 archives (CUDA for the detected GPU, plus the CPU fallback `llama-server-cpu` when available), verifies the GitHub sha256 digest, extracts safely, probes `llama-server --version` for each build, then writes `llama-engine.env` (read by `stickllm-llama.service`) and `llama-cpp-version.json` and restarts `stickllm-llama`. Nothing switches unless every build probes OK. Set default writes `active-engine.json` = `{"engine":"llama.cpp"}`. Strata / ninfer behaviour unchanged. Short id **LC1**. |
| **Tests** | `tests/test_llama_cpp_engine_and_load_state.py`. |

### ISS-113 — Models list: false Load, hidden unfit, Strata under llama.cpp, slow starts (STI-8)
| | |
|---|---|
| **ID** | ISS-113 |
| **Date** | 2026-12-02 |
| **Mode** | Local / all (llama.cpp) |
| **Severity** | MEDIUM |
| **Status** | Open — In tree → bake v0.8.11. |
| **Summary** | (1) Strata packs listed under llama.cpp. (2) VRAM baseline used live free MiB, so 15.9 GB / 13.5 GB models showed unfit on a 24 GB card. (3) Dense partial offload was overwritten to unfit so Activate refused. (4) UI KV default f16 vs backend q8_0. (5) PQ2_0 (file_type 141) and dflash GGUFs showed Load but cannot run on stock llama.cpp. (6) 4K/8K native-context models showed Load but blamed VRAM. (7) `LD_PRELOAD` in `cuda.env` added ~12 s to ExecStartPre. (8) Baked USB models were not RAM-staged (73–104 s random-read stalls). |
| **Fix** | Strata/packs/ninfer-models pruned from llama.cpp discovery and hidden in the UI; fit uses total VRAM; dense partial path kept (Activate refuses only with a RAM warning); KV default q8_0; **PQ2_0 stays cant_load: "PQ2_0 needs the Prism llama.cpp fork"**; **dflash (DFlash2 TQ8_0, segfaults in libggml-base even on b12617) stays cant_load**; native context < 32K is cant_load with that reason; `stickllm-pick-gpus` no longer writes `LD_PRELOAD` into `cuda.env`; RAM staging enabled for baked USB models. Short id **MS1**. |
| **Tests** | `tests/test_llama_cpp_engine_and_load_state.py`. |

### ISS-112 — Vault creation on exFAT SSD stalls 12–30+ min with no stage or progress
| | |
|---|---|
| **ID** | ISS-112 |
| **Date** | 2026-12-02 |
| **Mode** | Setup wizard / Settings → Storage / `stickllm-vault` |
| **Severity** | HIGH (creating a vault on an exFAT SSD appears hung for 12–30+ minutes and consumes 32 GiB immediately) |
| **Status** | Open — In tree → bake v0.8.11. Seen on v0.8.10 Lexar boot creating a 32 GiB vault on `/dev/sda2` (`exfat`): `mkfs.ext4` forced a full 32 GiB physical zero-fill (~12m 10s), while UI polling stopped at 5 min with no stage or progress. |
| **Summary** | `exfat` (and `vfat`) does not support sparse files. Allocating a 32 GiB logical blob causes `mkfs.ext4` to synchronously zero-fill the entire 32 GiB on disk, stalling setup for 12–30+ minutes with only a static spinner and no stage/progress or failure feedback. |
| **Fix** | Detect target filesystem and sparse capability before vault creation (`stickllm-vault`, `stickllm-control` `storage_targets` + `vault_fs_info`, and UI). Offer **4–8 GiB** initial size on exFAT (4 GiB recommended default; 3 GiB max on FAT32; 32 GiB sparse kept on ext4/xfs/btrfs/sparse NTFS; no expansion promised until growth is tested). Pass `-E nodiscard,lazy_itable_init=1,lazy_journal_init=1` to `mkfs.ext4` and clean up mapper/blob on failure. Emit live structured stage + disk-write progress in `/run/stickllm/vault-setup-progress.json`, read non-blockingly in `setup_status` so the kiosk stays responsive, extend UI polling to 1800 s, show size/stage/progress bar, and show a clear error on failure. Short id **VT2**. |
| **Tests** | `tests/test_vault_exfat_progress.py` (+ `tests/test_v0810_vault_size_a0_ssd.py`). |

### ISS-111 — Wi‑Fi password Enter should continue setup
| | |
|---|---|
| **ID** | ISS-111 |
| **Date** | 2026-12-02 |
| **Mode** | Setup wizard / Settings → Network |
| **Severity** | LOW (keyboard-only users must mouse to Continue/Join) |
| **Status** | Open — In tree → bake v0.8.11. |
| **Summary** | On the Network setup step, pressing Enter in the Wi‑Fi password field did nothing; the user had to click **Continue**. |
| **Fix** | Enter in the setup wizard SSID/password fields clicks the primary **Continue** button (same path as the mouse). In Settings → Network, Enter in the SSID/password fields clicks **Join Wi‑Fi**. Short id **NM3**. |
| **Tests** | `tests/test_wifi_enter_continue.py`. |

### ISS-110 — Setup says “Connected via Ethernet · 172.17.0.1” with no LAN
| | |
|---|---|
| **ID** | ISS-110 |
| **Date** | 2026-12-02 |
| **Mode** | Setup wizard / Network |
| **Severity** | MED (first boot claims a cable/LAN address the user does not have; user can proceed as if online) |
| **Status** | Open — In tree → bake v0.8.11. Seen on the v0.8.10 Lexar boot: Network showed `Connected via Ethernet · 172.17.0.1` while boot status still said no LAN IP. |
| **Summary** | `172.17.0.1` is Docker’s `docker0` bridge. Network detection fell back to the first global IPv4 and called anything non-Wi‑Fi “Ethernet”, so the first-boot wizard treated the internal bridge as a LAN cable. |
| **Fix** | Ignore `lo`, `docker`, `veth`, `br-`, `virbr`, and other virtual interfaces in `net_info()` and LAN-IP detection; only a physical Ethernet interface with carrier (or IP + carrier) is `Ethernet`. Wi‑Fi scanning also carries `ethernet_ok`/`wifi_optional`, and Settings only calls Ethernet connected with an IP or carrier. Short id **NM2**. |
| **Tests** | `tests/test_network_lan_detection.py` (Docker-only is not LAN; cable wins over Docker; disconnected cable with a stale address is not connected). |

### ISS-109 — Failed Inkling download stays in the queue and Delete does not remove it
| | |
|---|---|
| **ID** | ISS-109 |
| **Date** | 2026-12-01 |
| **Mode** | Models / Downloads / Strata |
| **Severity** | MED (a finished failed download cannot be cleared) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Hotfixed @ 10.0.0.165 2026-12-01. Delete cleared Inkling-2-Mini SQ-20. Queue empty. Ornith stayed ready. |
| **Summary** | After Inkling-2-Mini SQ-20 failed, the row stayed in the download queue. Delete did not remove it. Strata keeps the finished error job, and every status refresh put that job back. Cancel only works while a job is still running. |
| **Fix** | Delete records that finished job id and the queue stops showing it. A download that is still running is cancelled. Short id **SG5**. |

### ISS-108 — Inkling download unloads the loaded model, then fails with no engine
| | |
|---|---|
| **ID** | ISS-108 |
| **Date** | 2026-12-01 |
| **Mode** | Models / Strata / Inkling-2-Mini |
| **Severity** | HIGH (a download stopped the model that was already on the GPU) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Hotfixed @ 10.0.0.165 2026-12-01. A retry of Inkling-2-Mini SQ-20 was refused; Ornith stayed ready. |
| **Summary** | Download of Inkling-2-Mini SQ-20 called Strata install. That installer unloads every loaded model first. The unload returned `server_stop_failed`, so Ornith dropped. The install then failed: the update feed has no Inkling engine for this computer, and nothing was downloaded. |
| **Fix** | StickLLM refuses an Inkling (or HY4) download when `components/shapes/<shape>/` has no engine pack, and does not call Strata install. The loaded model stays up. Short id **SG4**. |

### ISS-107 — System monitor peak stays 0 tok/s while Strata is generating
| | |
|---|---|
| **ID** | ISS-107 |
| **Date** | 2026-12-01 |
| **Mode** | Desktop / System monitor / Strata |
| **Severity** | MED (speed graph reads 0 while the model is answering) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Hotfixed @ 10.0.0.165 2026-12-01. Live read: gen 27.0 tok/s, prompt 761.6, context 29061/32768. |
| **Summary** | The 60 s spark says “peak 0 tok/s” during Strata generation. Strata’s `/metrics` is JSON (`live.tok_s`, about 28 while Ornith answers). The monitor only parsed llama.cpp Prometheus gauges. |
| **Fix** | Read Strata JSON metrics into the same gen tok/s, prompt tok/s, and context fields. Do not draw a 0 spark when no rate was reported. NInfer-all build `2026-12-01.4` on the lab stick publishes Prometheus `llamacpp:predicted_tokens_seconds` and `llamacpp:prompt_tokens_seconds`; the existing llama.cpp parser reads those. Not switched live (Strata holds :8080; the NInfer archive is downloaded, not extracted). Short id **SM2**. |

### ISS-106 — System monitor says Strata service is inactive while the model is running
| | |
|---|---|
| **ID** | ISS-106 |
| **Date** | 2026-12-01 |
| **Mode** | Desktop / System monitor / Strata |
| **Severity** | MED (monitor reports the parked llama.cpp unit) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Hotfixed @ 10.0.0.165 2026-12-01. Live check: engine strata, service active, model ornith-1.5-35b-a3b-q4_k_m. |
| **Summary** | With Strata loaded, System monitor shows “Service inactive” because it reads `stickllm-llama.service`. That unit is stopped on purpose; Strata is served by `stickllm-strata-openai.service`. |
| **Fix** | Monitor follows the active engine (`model.env` / `active-engine.json`): Strata → strata OpenAI bridge, NInfer → exp-engine, llama.cpp → llama. The model card says `Service active · strata` while Ornith (or any loaded Strata model) is up. Short id **SM1**. |

### ISS-105 — Experimental engines: Delete and Update beside Download and Set default
| | |
|---|---|
| **ID** | ISS-105 |
| **Date** | 2026-12-01 |
| **Mode** | Experimental / Strata / NInfer |
| **Severity** | MED (installed engines could only be re-downloaded or set as default; no delete or version check) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Hotfixed @ 10.0.0.165 2026-12-01 (UI + control restarted). |
| **Summary** | Each Experimental engine row (Strata, NInfer, and later engines) needs Delete and Update directly under Download and Set default. |
| **Fix** | Four-button block: Download, Set default, Update, Delete. Delete asks the user to type `DELETE_ENGINE`, then removes that engine’s install folder and switches back to llama.cpp if it was active (downloaded models stay). Update checks GitHub `releases/latest` and starts a download only when the tag is newer. Short id **EU1**. |

### ISS-104 — Strata Models list shows only Strata models (machine + Hugging Face)
| | |
|---|---|
| **ID** | ISS-104 |
| **Date** | 2026-12-01 |
| **Mode** | Experimental / Strata / Models |
| **Severity** | MED (GGUF and NInfer rows appear while Strata is the active engine; Hugging Face search was skipped) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Hotfixed @ 10.0.0.165 2026-12-01 (`/opt/stickllm/ui/app.js` + `stickllm-control`; ui and control restarted). |
| **Summary** | With Strata active, Models still fell back to the llama.cpp catalog when the Strata catalog was empty, and Browse did not search Hugging Face. NInfer already limits the machine list and Hugging Face to `.ninfer` and says so in the banner. |
| **Fix** | While Strata is active, the machine list is only `strata_catalog` (never the GGUF catalog). Browse searches Hugging Face with `format=strata` and keeps Ornith, Inkling, and Qwen3.6 files; other GGUF hits are dropped. Banner matches the NInfer shape: only Strata models on this machine and on Hugging Face; other GGUF stays under llama.cpp. Short id **SG3**. |

### ISS-103 — System monitor: add network monitor block (Wi-Fi / Ethernet)
| | |
|---|---|
| **ID** | ISS-103 |
| **Date** | 2026-12-01 |
| **Mode** | Local / Term / Server / all |
| **Severity** | MEDIUM (diagnosability: Wi-Fi/Ethernet drops and stalls were invisible in the monitor while debugging ISS-102) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Hotfixed on @ 10.0.0.165 2026-12-01 (`/api/system` `network` verified: wlp41s0 up, -54 dBm, 80% quality; enp42s0 no carrier). Reboot resets the lab copy. |
| **Summary** | System monitor showed CPU / memory / GPU / disk / model but nothing about the network, so link drops, weak Wi-Fi, or a dead Ethernet port could not be seen. |
| **Fix** | `stickllm_system.network_block()` adds a `network` section to `/api/system`: per interface (skips lo/docker/veth/virtual) kind (Wi-Fi/Ethernet), operstate/carrier, default-route flag, IPv4, SSID (if `iwgetid`), Wi-Fi link quality + dBm from `/proc/net/wireless`, Ethernet speed, rx/tx throughput (bytes/s from `/sys/class/net/*/statistics` deltas), totals, errors, drops. `ui/apps/monitor/monitor.js` renders one tile per interface (signal gauge, state, IP, down/up rate, errors/dropped, 60 s throughput sparkline). Tests: `tests/test_monitor_network_103.py`. |
| **Notes** | Read-only; never touches NetworkManager or radios. First sample has no rate (shows —). |

### ISS-102 — PCIe ASPM / mt7921e hard lockup under sustained download (MediaTek RZ608)
| | |
|---|---|
| **ID** | ISS-102 |
| **Date** | 2026-12-01 |
| **Mode** | Local / Term / Server / all |
| **Severity** | HIGH (kiosk + network freeze under sustained ~30 MB/s Strata model download; user must power-cycle) |
| **Status** | Open — In tree → bake v0.8.10, **but NOT proven to fix the freeze**. 4th hard lockup on 2026-12-01 (~21:25 ET, ~60 s after resuming the Ornith download) happened with ASPM disabled and `power/control=on` already applied live. Root cause now points at the RX 570 (see Notes): with it disabled, the same download completed with no freeze. |
| **Summary** | On lab box (AMD 500-series chipset), MediaTek MT7921K / RZ608 Wi-Fi 6E (`mt7921e`, `disable_aspm=N`), ASM1064 SATA SSD, RX 570 GPU, and RTL8168 Ethernet all share one PCIe switch. Sustain ~30 MB/s (Strata Ornith 21.7 GB download) hangs `mt7921e` and takes down Wi-Fi, the kiosk desktop (RX 570 `AMD-Vi IOTLB_INV_TIMEOUT`), and the SSD. Caused 3× hard lockups on 2026-12-01. |
| **Fix** | (1) `boot/grub.cfg` + `boot/isolinux/live.cfg`: add `pcie_aspm=off` to all boot entries. (2) New `overlay/usr/local/bin/stickllm-pcie-pm` + `stickllm-pcie-pm.service` (early boot, before NetworkManager): sets `pcie_aspm policy=performance`, `mt7921e disable_aspm=Y`, and `power/control=on` for all `/sys/bus/pci/devices/*` and net devices. (3) `overlay/etc/modprobe.d/stickllm-pcie-pm.conf`: `options pcie_aspm policy=performance`, `options mt7921e disable_aspm=1`. Best-effort; never blocks boot. |
| **Verified on lab stick @ 10.0.0.165** | Live set `power/control=on` for Wi-Fi/SATA/RX 570/Ethernet; `lspci -vv` shows ASPM Disabled on `29:00.0` and `21:00.0`; gateway ping 0% loss. Ornith partial (351/648 chunks, ~54%) left intact. |
| **Notes** | Lab-only runtime change before bake; reboot resets rootfs overlay. **Soak test FAILED (RX 570 present):** resuming the Ornith download (~12.5/21.7 GB) with the live settings froze the whole box again within ~1 min (no ping, no SSH), so ASPM / runtime PM is not the (sole) cause. Next: bisect after reboot with network-only (curl to /dev/null) vs disk-only (dd to the SSD) load, and check for a persisted journal. **Finding (2026-12-01 21:31-21:37 ET):** user disabled the RX 570 (it sits on a 1x PCIe riser) and rebooted; the same Ornith resume then ran 12.5 → 21.7 GB over Wi-Fi at 30-60 MB/s for ~4 min with no freeze (4 prior freezes, each ~1 min in, all with the RX 570 present), and the E2E load/chat/unload also ran clean. Strong evidence the lockup is the AMD GPU on the riser (consistent with its `AMD-Vi IOTLB_INV_TIMEOUT` logs), not Wi-Fi ASPM; one clean run, not a soak. Keep PM1 as harmless hardening but do not claim it fixes the lockup. Follow-up to decide: how the product should treat a display GPU on a x1 riser (e.g. `amd_iommu=off` / `iommu=pt` test, or boot option to skip the AMD card). Users who can disable ASPM in BIOS get the same effect. |

### ISS-101 — Strata Models tab: Download / Load / Unload / Delete wired to Strata host (:47831)
| | |
|---|---|
| **ID** | ISS-101 |
| **Date** | 2026-12-01 |
| **Mode** | Experimental / Strata / Local |
| **Severity** | HIGH (Strata worked in its own UI but StickLLM Models could not download, load, unload or delete; `:8080` health was misleading) |
| **Status** | Open — In tree + lab stick → bake v0.8.10. Live Download/Load/chat/Unload E2E **passed** on the lab stick 2026-12-01 (Ornith-1.5-35B-A3B Q4_K_M, 21.7 GB). |
| **Summary** | ISS-092/ISS-081 only bridged a model loaded in the Strata UI. Models › Download/Load/Unload/Delete under Strata did not drive Strata, and `/health` could report stale llama state. |
| **Fix** | Strata control host runs on `:47831`; StickLLM control drives it through `/api/native` (`install`, `load`, `remove`, cancel, instance unload). Download dir redirected from tmpfs to the SSD `models/strata`. Catalog rows from the live Strata catalog (Ornith first, Inkling last). `models_status` merges Strata downloads/status. `:8080` bridge tries all candidates and returns an honest 503 (`no_model` / `loading` / `error`). Gateway has no stale-GGUF fallback for ninfer/strata. UI wiring in `ui/app.js` (identical to the overlay copy). |
| **Verified on lab stick @ 10.0.0.165** | `no_model` health; 40-row catalog; download-dir redirect; Ornith-1.5-35B-A3B Q4_K_M install started and resumed through StickLLM control (progress 4% → 41%+ before link loss); `local/preview` on 19 SSD GGUFs. 26/26 unit tests pass. |
| **Verified live @ 10.0.0.165 (21:37-21:38 ET)** | Download finished 7/7 to SSD `models/strata`. Load: VRAM 142 MiB → 23.5 GiB of 24 GiB (RTX 3090), `:8080/health` 503 while loading then 200 in ~25 s, `/api/health` llama `ok`. `/v1/chat/completions` on `:8080` answered (reasoning model; 24-token cap ended mid-thought, `finish_reason: length`). Unload: VRAM back to 141 MiB, `:8080` 503. |
| **Notes** | (1) **Strata does not load generic llama.cpp GGUFs.** `local/preview` rejects all 19 non-mmproj SSD GGUFs (llama, gemma, glm4, qwen2vl, qwen3vl, qwen35, dflash) with “not supported by the Strata engine — add as Custom model API (llama-server)”; GLM-4.7-Flash is rejected as DeepSeek. Only Strata catalog models work; use **Use llama.cpp** for the GGUFs. (2) Inkling-2-Mini install fails: update feed has no engine for this computer. (3) A reboot resets on-stick overlay hotfixes and the ISS-099 BOM returns until baked. (4) Lab stick Wi-Fi (`wlp41s0`) drops repeatedly; Ethernet `enp42s0` was unplugged. Short id **SG2**. |

### ISS-100 — StickApp Open browser page from vault/Programs (open_file)
| | |
|---|---|
| **ID** | ISS-100 |
| **Date** | 2026-12-01 |
| **Mode** | StickApp / Agent Zero open_file / vault Programs |
| **Severity** | MEDIUM (kiosk URL works; phone chat cannot open the generated page) |
| **Status** | Open — In tree + lab stick → bake v0.8.10 (StickLLM) + StickApp client build |
| **Summary** | “Write Hello World and display it in a browser” returns a kiosk-only `http://127.0.0.1/browser-pages/<token>/` URL. StickLLM already saves the same HTML under `vault/Programs` when unlocked, and StickApp can fetch files over StickLink `/api/files`, but chat never carries the **exact** saved path (including ` 2` duplicate suffixes) into an Open browser page control. |
| **Fix** | (1) Kiosk keeps `http://127.0.0.1:80/browser-pages/<token>/` via UI open_url. (2) `save_browser_page` exposes exact `files_href`; `open_file` echoes `[Open browser page](…)`. (3) Programs saves chown to `stickllm` so `/api/files` can read (was root:root 750 → StickApp 500). (4) No double `.html` on titles already ending in `.html`. (5) StickApp sandboxed preview via StickLink files only. |
| **Notes** | StickApp in `C:\Users\peter\stickapp`. Short id **BP1**. Lab Lexar @ 10.0.0.165: gateway + files + agent hotfixed; animated Hello World dual-path verified (kiosk bytes == files bytes). Combined **test** preview only: https://test-stickapp-bp1-integrated.stickllm-com.pages.dev/app/ (**no production** promote in this pass). |

### ISS-099 — UTF-8 BOM on stickllm-agent breaks systemd ExecCondition → A0 never starts
| | |
|---|---|
| **ID** | ISS-099 |
| **Date** | 2026-12-01 |
| **Mode** | Agent Zero start (all) |
| **Severity** | HIGH (A0 unit never leaves `inactive (Result: exec-condition)`; no dockerd / `:5099`) |
| **Status** | Open — In tree + lab stick → bake v0.8.10 |
| **Summary** | Agent Zero does not start: `stickllm-agent.service` stays dead with `Result=exec-condition` because `ExecCondition=/usr/local/bin/stickllm-agent image-ready` cannot exec. |
| **Cause** | (1) `/usr/local/bin/stickllm-agent` began with a **UTF-8 BOM** (`EF BB BF`). Linux shebang requires `#` as byte 0; with BOM the kernel does not honor `#!/bin/bash`, so systemd’s ExecCondition fails before AZ1/AZ2/AZ3 paths run. (2) After BOM strip, health poller subshell used `local ready=0` under `set -e` → subshell exited immediately → status stuck on step 6 even when `:5099` returned 200. |
| **Fix** | Strip BOM from overlay `stickllm-agent`; `stickllm-hotfix` strips `EF BB BF` from staged `usr/local/bin/stickllm-*` before install; health subshell must not use `local` (plain `ready=0`). Hardened build & release gates so BOM/CRLF/syntax/A0 regressions cannot enter future ISOs: `scripts/lib/docker-build-live.sh` strips BOM+CRLF across all overlay bins/units/sudoers/libs and fails the build on any BOM, CRLF shebang, missing byte-0 `#!`, `bash -n`, `py_compile`, or A0 startup contract failure; `scripts/lib/smoke-iso-verify.sh` verifies all `/usr/local/bin/stickllm-*` + `stickllm-agent.service` + A0 seed inside the built squashfs; `tests/test_overlay_integrity_099.py` + `.gitattributes` lock these checks in git; normalized existing CRLF in overlay sticklink scripts/units/libs. |
| **Notes** | Lab Lexar @ 10.0.0.165 (v0.8.9): vault left unlocked/mounted intact. Distinct from AZ1 (corrupt graph), AZ2 (initialize soft-fail), AZ3 (step 6 arming/timeout) — AZ3 assumed the poller runs; BOM + `local`-in-subshell prevented start / status flip. |

### ISS-098 — Vault create UI times out while setup still succeeds
| | |
|---|---|
| **ID** | ISS-098 |
| **Date** | 2026-12-01 |
| **Mode** | Setup / Settings → Create vault |
| **Severity** | MED (false failure UI; vault often finishes OK; risk of operator/agent “cleanup” wiping a good blob) |
| **Status** | Open — In tree + lab stick → bake v0.8.10 |
| **Summary** | Creating a large Host-SSD vault (`stickllm-vault.img` ~16 GiB+) shows **Control error timed out** while `stickllm-vault setup` + LUKS format + `mkfs.ext4` are still running; create then completes unlocked/mounted (recovery phrase may never reach UI). |
| **Cause** | Gateway `/api/control` only extended timeout for download/activate/lock/delete; **`vault_setup` / `vault_create_file` / `vault_unlock` fell through to default `timeout = 180`** while control allows **600s**. Real create on SSD can take many minutes (lab ~5 min / 16 GiB ~337s). Gateway closes early → control **BrokenPipeError** writing success JSON. Free space was a red herring. |
| **Fix** | Gateway: `vault_setup` / `vault_create_file` / `vault_grow` / `vault_unlock` / `vault_attach` / `vault_use` → **1800s** (≥ control 600s). Control: setup + grow subprocess timeouts → **1800s**. Do **not** treat client timeout alone as license to destroy/recreate. |
| **Notes** | Lab Lexar @ 10.0.0.165 (v0.8.9): create finished unlocked/mounted; blob intact — **do not delete**. Hotfixed gateway+control 2026-12-01 (`gw_ok`/`ctl_setup_1800`; vault still unlocked+mounted). |

### ISS-097 — Vault create size shrink + A0 Move-to-SSD free-space refuse
| | |
|---|---|
| **ID** | ISS-097 |
| **Date** | 2026-12-01 |
| **Mode** | Setup / Settings → Storage & Vault / Agent Zero |
| **Severity** | HIGH (create can “succeed” sparse over a shortage; Move to SSD can fill disk) |
| **Status** | Open — In tree + lab stick → bake v0.8.10 |
| **Summary** | Wizard/Settings default vault create is **32 GiB** and UI/control auto-`SPACE-OK` past free-space shortage (weak preflight). Move Agent Zero to SSD must not start a full seed copy without enough free space. |
| **Fix** | (1) **VS1:** If free on target &lt; requested/default 32 GiB, **shrink** create size to fit free − reserve; hard refuse only when free is too small for a usable vault (min size + reserve). Do **not** auto SPACE-OK past a real shortage. (2) **AZS1:** Before Move Agent Zero to SSD, measure free vs seed need (+ headroom); refuse with a clear UI error when short. |
| **Notes** | Product rules agreed 2026-12-01 for **v0.8.10**. In tree: `stickllm-vault` setup shrink; control no auto SPACE-OK; UI suggest size + omit SPACE-OK; `move_ssd_space_check` gates Move to SSD + drive_status. Lab hotfixed Lexar @ 10.0.0.165 2026-12-01 (with ISS-098). |

### ISS-096 — Cannot delete corrupt / present-locked SSD vault (find hides non-LUKS; Settings destroy refuses)
| | |
|---|---|
| **ID** | ISS-096 |
| **Date** | 2026-12-01 |
| **Mode** | Setup / Settings → Storage & Vault |
| **Severity** | HIGH (setup stuck when vault header corrupt or path only via present-locked) |
| **Status** | Open — In tree + lab stick → bake v0.8.10 |
| **Summary** | User cannot delete a vault that “won’t open” (corrupt LUKS header / truncated `stickllm-vault.img`) or when health is `absent` + `usb_settings: present-locked` after reflash. Setup **Delete vault and start fresh** and Settings **Delete vault** look broken or missing the blob. |
| **Cause** | (1) `stickllm-vault find-vault` `cand()` **dropped** any file that failed `cryptsetup isLuks` → Delete picker “No vault file found”, setup erase often had **empty path**. (2) Settings `destroy` **refused** non-LUKS with `not a LUKS vault blob` and required passcode (impossible on dead header). (3) Setup `erase-setup` can wipe non-LUKS, but only if a path was passed — present-locked without DATA pointer/meta left “no vault configured”. |
| **Fix** | (1) find-vault lists non-LUKS `stickllm-vault.img` with `luks: false` + lower score. (2) `destroy` wipes non-LUKS after `DELETE_VAULT` without passphrase test; LUKS still needs passcode. (3) `erase-setup` auto-`find-vault` when path omitted; UI erase resolves path via find; Settings picker labels “(damaged header)” and skips passcode for those rows. |
| **Not** | Dual-USB DU1 `settings_missing` (ISS-074) — different symptom after successful unlock. |
| **Notes** | Lab @ 10.0.0.165 (v0.8.9 Lexar): on attach, vault blob was already **absent** (empty Host SSD `…/vault/` + sibling `models/`); `usb_settings: present-locked`; setup passcode + DATA `vault.key` both **wrong passphrase** for `sdb4` (not “not LUKS”). Hotfixed ISS-096 CLI/UI onto stick 2026-12-01; planted truncated non-LUKS `stickllm-vault.img` → find listed `luks:false` → `destroy` / `erase-setup` wiped blob only; sibling `models/` kept. Bake still required for ISO. |

### ISS-095 — StickApp secure file downloads via StickLink (`/api/files`)
| | |
|---|---|
| **ID** | ISS-095 |
| **Date** | 2026-11-30 |
| **Mode** | StickApp / StickLink / Agent Zero / Files |
| **Severity** | HIGH (A0 PPTX/DOCX/PDF links render as dead text on phone) |
| **Status** | Open — In tree → bake v0.8.9 (StickLLM mux) + StickApp client build |
| **Summary** | A0 returns Markdown like `[StickLLM.pptx](/api/files/read?root=a0work&path=documents/StickLLM.pptx)` but StickApp does not make the link clickable, and StickLink mux **does not allowlist** `/api/files` (Vault Files review gap). Need authenticated downloads of original binaries (PPTX, DOCX, XLSX, PDF, ZIP, CSV, TXT, images) over encrypted StickLink only — no public URLs, no traversal, no auto-download. |
| **Relation** | Extends **ISS-064** (Closed — shipped v0.8.7: mux identity/gzip skip for A0 `download_work_dir_file`). Do **not** reopen ISS-064; this covers StickLLM `/api/files/read` + StickApp chat UI. |
| **Fix** | (1) Mux `ALLOWED_PREFIXES` + `/api/files/read` identity body / long timeout. (2) StickApp markdown recognises stick file links → download chips; images stay inline via mux blob URLs. (3) Save to Files app (iOS) / normal download (Android/desktop); progress/error/retry. Previews/open-in-app nice-to-have. |
| **Notes** | Gateway already proxies `/api/files` after pair auth to loopback `stickllm-files` (roots + resolve_inside). StickApp lives in `C:\Users\peter\stickapp` (not this tree). |

### ISS-094 — RAM download/cache opt-in (default off) + Clear RAM cache
| | |
|---|---|
| **ID** | ISS-094 |
| **Date** | 2026-11-30 |
| **Mode** | Models / NInfer / HF / Local |
| **Severity** | MEDIUM (USB flash needed RAM staging; SSD hosts waste RAM + complexity when always-on) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | Models download/Load still prefer **ram+usb** / USB→RAM stage when MemAvailable allows. Under SSD that staging is unnecessary. Default **off**; user can opt in via Models settings checkbox; **Clear RAM cache** frees unused `/dev/shm`/`/tmp` stage without tearing down an actively loaded staged model. |
| **Fix** | Persist `ram-stage.json` (`enabled` default false). Gate `can_land_download` / `should_stage` / Load stage / post-download stage. UI checkbox + Clear button. Keep ISS-090 drain reclaim when RAM mode is enabled. |
| **Notes** | Related to ISS-070/071/073/086/089/090 land path — this is UX default + controls, not a re-open of those fixes. |

### ISS-093 — A0 open_file HTML: inline JS blocked by dual CSP
| | |
|---|---|
| **ID** | ISS-093 |
| **Date** | 2026-11-30 |
| **Mode** | all |
| **Status** | Open — bake in v0.8.9 (In tree + lab stick) |
| **Summary** | Agent Zero `open_file` / `open_url` HTML (e.g. Space Invaders) opens in kiosk Browser at `http://127.0.0.1/browser-pages/<token>/` but **inline JavaScript does not run**. Same game via Strata client at `:47831` runs JS fine — kiosk Chromium is OK; StickLLM serve path is not. |
| **Cause** | `/browser-pages/` set `BROWSER_PAGE_CSP` (`script-src 'unsafe-inline'`) then `end_headers()` appended StickLLM’s default CSP (`script-src 'self'`). Browsers **intersect** multiple CSP headers → inline scripts blocked. HTML still paints; JS silent. |
| **Fix** | Serve browser-pages with `_skip_stick_headers` so only `BROWSER_PAGE_CSP` is sent; handle HEAD the same way. Lab: hotfixed gateway on 192.168.72.50; user verified Space Invaders JS works (2026-11-30). |
| **How to open** | Ask A0 to `open_file` the HTML (not Files app download — `.html` is still octet-stream there). Page must open via stick Browser on loopback `/browser-pages/…`. |

### ISS-092 — Strata Set default: install CUDA engine into components + :8080 (glue)
| | |
|---|---|
| **ID** | ISS-092 |
| **Date** | 2026-11-30 |
| **Mode** | Experimental / Strata / Local |
| **Severity** | HIGH (Set default looks OK; “No Strata engine for this PC”; nothing useful on `:8080`) |
| **Status** | Open — In tree + lab stick → bake v0.8.9 |
| **Summary** | After Experimental **Strata → Set default**, StickLLM extracted `strata-engine-…-cuda12` under `…/engines/strata/…/extracted/` but never registered it where Strata Control looks (`/root/.local/share/strata/components/engine/…`). Host reported no engine for this PC; inference stayed stopped. Even after components + a model loaded in the Strata UI, **Agent Zero still saw no local model** because Strata desktop serves OpenAI on a **private port (18500+)** with a **per-instance API key**, while A0 dials `172.30.0.1:8080` with `api_key=dummy`. Models GGUF Load under Strata still hits llama Activate refuse (full catalog/Load parity remains **ISS-081**). |
| **Cause** | (1) `ensure_strata_extracted` only AppImage-extracted + tar’d the CUDA pack beside squashfs-root; Strata resolves engines only from the components folder (local packs must be pinned). (2) Strata desktop `#6475` defaults model port to **18500+** and **skips 8080** unless Settings → General sets modelPort; `STRATA_MODEL_PORT=8080` alone does not rebind UI loads. (3) Native instances require Bearer auth; StickLLM/A0 never received that key. |
| **Fix** | After extract, install/link pack into `STRATA_COMPONENTS_DIR` with `engine-component.json` + pin; serve sets `STRATA_COMPONENTS_DIR` + `STRATA_MODEL_PORT=8080`; **`stickllm-strata-openai`** discovers the loaded native instance and publishes OpenAI on `127.0.0.1:8080` (injects Strata API key; kicks `sync-model`); gate via `strata-openai.enabled`; honest Models Load refuse under Strata. |
| **Lab (2026-11-30)** | Stick 192.168.72.50: engine `0.1.70` installed + pinned; Ornith loaded on `:18500` with API key; host `:8080` empty until bridge. After hotfix: `:8080/v1/models` lists Strata model; A0 preset syncable. User must still **Load a model in the Strata UI**. |

### ISS-091 — Public mode + BYO keys: cloud only when Public; Vault/Ephemeral local-only
| | |
|---|---|
| **ID** | ISS-091 |
| **Date** | 2026-11-28 |
| **Mode** | Session mode / Agent Zero / direct chat / all |
| **Severity** | CRITICAL (accidental cloud leak while user believes offline/protected) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | Agent Zero already supports BYO API keys / cloud providers. StickLLM must not let users accidentally talk to a public cloud while Session Mode is **Vault** or **Ephemeral** (today’s local/privacy modes). Add a distinct **Public** session mode for cloud/BYO inference; keep Vault and Ephemeral on **local models only**. |
| **Notes** | Align with product words: Session Mode **Ephemeral** / **Vault** (`session_mode` in VAULT.md / WEB-MODE); new **Public**. Enforce for Agent Zero **and** StickLLM direct chat (`/api/chat`), including A0 **chat**, **utility**, **embedding**, **browser**, and **custom** model endpoints / providers — not UI-only. If local inference fails: keep the chat local and surface the error — **no silent cloud fallback**. Switching into Public starts a **fresh chat** (no private history/attachments carried over) and, before the first send, warns that messages go to a **public cloud provider**. |
| **Fix** | Restrict cloud/BYO inference to **Public** mode only; backend-block cloud API calls in Vault/Ephemeral for A0 + direct chat (chat/utility/embedding/browser/custom); no silent cloud fallback on local failure; Public switch = fresh chat + pre-send cloud-provider disclosure. **In tree:** session mode `public`; `enforce_session_providers` + egress cloud-LLM host block outside Public; keys snapshotted to sidecar; UI Public tab + disclosure. |

### ISS-090 — Orphan usb-drain “Saving to USB” blocks Load after cancel/delete
| | |
|---|---|
| **ID** | ISS-090 |
| **Date** | 2026-11-25 |
| **Mode** | Models / NInfer / HF community / Local |
| **Severity** | CRITICAL (finished model cannot Load while spool looks busy) |
| **Status** | Open — In tree + lab stick → bake v0.8.9 |
| **Summary** | Lab: two models in queue; one finished (Inkling-2-Mini); Load refused with wait-until-Saving-to-USB. Stop/delete of the second download did not clear the block. |
| **Cause** | ISS-073 `usb-drain.json` left `state=draining` with **dead** `usb-drain.pid` after stop/delete. `_ninfer_usb_persist_busy` trusted starting/draining without checking the worker was alive. `stop_async_usb_drain` only wrote STOP + SIGTERM — never wrote a terminal state. Drain worker could also exit the loop without rewriting state, and on finalize could promote an incomplete `*.partial` to the final name. |
| **Fix** | `reclaim_stale_usb_drain` when pid gone; `usb_drain_status`/`Load` reclaim first; Stop/delete force-cancel drain state; worker writes `cancelled` on stop/exit and does not rename incomplete partials to final. |
| **Lab (2026-11-25)** | Stick 192.168.72.50: cleared orphan drain + Qwen3.8 partials; Inkling 17 GiB intact on EXT + `/dev/shm`; `experimental_ninfer_model_activate` returned `ok` (no `usb-persist` guard). |

### ISS-089 — HF/community .ninfer ram+usb: stuck “RAM busy with download” + Ternary fail
| | |
|---|---|
| **ID** | ISS-089 |
| **Date** | 2026-11-25 |
| **Mode** | Models / NInfer / HF community / Local |
| **Severity** | HIGH (Load blocked after failed download; community `.ninfer` ram+usb broken) |
| **Status** | Open — In tree + lab stick → bake v0.8.9 |
| **Summary** | Lab: `ternary-bonsai-2-27B-ninfer-v3` (HF `WaveCut/Ternary-Bonsai-2-27B-NInfer-v3`) continual fail; `BONSAI2-27B-V1` (`bonsai2_27b_vl`) downloaded but Load refused with **“RAM busy with download.”** User saw whole ISS-070 ram+usb path as buggy. |
| **Cause** | (1) HF/GGUF queue chose `land=ram+usb` → `--dest /tmp/stickllm/model-stage`, but `stickllm-download-model` **refused any dest outside `/mnt` or `/var/lib/stickllm`** and `exit 1` **before** the success-path `release_ram_busy`. (2) Soft lock left held with no downloader (`ram-busy.json` owner `gguf-dl:hf:…`). (3) ISS-071 `fallocate` of `{file}.partial` + drain `pick_src` treated `*.ninfer.stickllm.json` as a candidate (``.ninfer.`` in name) → USB got a **368-byte fake** `.ninfer`. (4) Stop/pause did not force-release the lock. |
| **Fix** | Allow StickLLM ram stage dirs as download dest; EXIT-trap always releases ram-busy; reclaim stale download locks when pid gone; no HF fallocate stub; drain ignores `*.stickllm.json` / prefers `final_name`; Stop releases lock + drain; sidecar written to USB dest. |
| **Lab (2026-11-25)** | Stick 192.168.72.50: cleared stuck lock + Ternary stub/fake USB; `bonsai2_27b_vl` intact on vault + `/dev/shm`. Hotfix overlay scripts on stick for bake-ahead retry. After lock clear, activate no longer hits ram-busy; `ninfer-serve` 2026-11-24.7 still fails this pack with `Qwen3.5 config: unknown member prism_hadamard` (engine/pack skew — separate from ISS-089 lock). |

### ISS-088 — A0 UI hangs forever on step 6 of 6 when container never answers
| | |
|---|---|
| **ID** | ISS-088 |
| **Date** | 2026-11-24 |
| **Mode** | Agent Zero / Local / StickLink |
| **Severity** | HIGH (desk stuck “Waiting for Agent Zero to answer”; looks like endless install) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | After phone pair / hello world (and other starts), UI stays on **step 6 of 6** forever when A0 cannot become healthy — corrupt overlay/`/bin/bash`, create-shim failures, or init that never binds `:5099`. |
| **Cause** | (1) Background status writer armed **before** `docker run` overwrote a real `error` with “waiting…”. (2) Health poller stopped updating after ~4 min but left `state=starting` / step 6 — never flipped to `error`. (3) Stacked with **ISS-075** (tagged image present while graph cannot exec). |
| **Fix** | Arm step 6 only after successful `docker run`; health wait ends in honest `error` if `:5099` never answers; stop painting step 6 once status is already `error`/`running`; cap in-place restart loops. Pair with ISS-075 auto-reseed. |
| **Lab (2026-11-24)** | Stick 192.168.72.50: UI stuck step 6; `docker run` saw `stat /bin/bash`; later container Up but no `:5099` for minutes. Not a bad shipping ISO — lab DATA graph + status UX. |

### ISS-087 — A0 first-start slow: soft-fail wiped by initialize.sh + DATA full delay
| | |
|---|---|
| **ID** | ISS-087 |
| **Date** | 2026-11-24 |
| **Mode** | Agent Zero / Local |
| **Severity** | HIGH (abnormal multi-minute first-start; desk stuck ~94%) |
| **Status** | Open — In tree + lab stick → bake v0.8.9 |
| **Summary** | Lab stick @ 192.168.72.50: A0 felt “never that slow.” Not RAM/OOM and not numpy this boot. |
| **Cause** | (1) **DATA nearly full** from ISS-086 stubs → `stickllm-agent` looped “2.3 GB free; need ~8 GB” / “Mount a drive” for ~5 min until stubs cleaned. (2) Entrypoint soft-fail for `_05_framework_dependencies` (ISS-038) patches **only `/a0`**, then `initialize.sh` **copies `/git/agent-zero` → `/a0`** and restores stock migration → `uv pip install` **TimeoutExpired 60s**, restart, then Local TTS `en-core-web-sm` GitHub wheel another **60s**. First `:5099` / gateway 200 ≈ **19:31:10 → 19:34:54** after container init. Numpy repair did **not** run. Model usb-to-ram stage started **after** A0 was already 200 — not the delay. No dmesg OOM; MemAvailable stayed tens of GiB. |
| **Fix** | Patch framework + Local TTS soft-fails on **both** `/a0` and `/git/agent-zero` before `initialize.sh`; stub Local TTS network prep (not just RuntimeError) so uv cannot burn 60s. Soft-fail **marker must be a `#` comment**; never rewrite `plugins/*/hooks.py` (bare marker → SyntaxError crash-loop on `_kokoro_tts/hooks.py`). Keep ISS-086 bake so DATA is not full at A0 start. |
| **Lab (2026-11-24)** | a0-init.log: framework TimeoutExpired then TTS timeout; journal: low-space then csrf 503 until 19:34:54 200. agent-status can remain `starting`/94% after 200 (status lag). **Lab hotfix same evening:** dual-tree entrypoint on stick; after ISS-075 reseed, bare TTS marker SyntaxError fixed + run_ui restarted → `:5099` 200 / `running`. |

### ISS-086 — NInfer ram+usb download: 99% then “32 GB of 16 GB”, ENOSPC, USB retry
| | |
|---|---|
| **ID** | ISS-086 |
| **Date** | 2026-11-24 |
| **Mode** | Models / NInfer / Local |
| **Severity** | HIGH (download fails; USB 100% on retry) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | On v0.8.8 ram+usb: progress hits **99%** near catalog size, then climbs to **~32 GB of ~16 GB**, fails; Retry resumes on USB at 100%. |
| **Cause** | ISS-071 `fallocate`’d a StickLLM `{id}.ninfer.partial` at full expect size, while NInfer `download-model.sh` writes a **second** artifact (e.g. `qwen3_6_27b.ninfer`). Progress **summed** all `.ninfer`/`.partial` sizes → ~2×; tmpfs fills; drain `pick_src` could prefer the stub (largest). Leftover partial ≥256 MB forces usb-only retry. |
| **Fix** | Stop pre-fallocate of StickLLM-named stub (soft-lock only); delete leftover id stubs; progress = **max** matching file (not sum); `bytes_total = max(expect, done)`; drain prefers finished `.ninfer` over stubby `.ninfer.partial`. |


### ISS-085 — Remote App store catalog (add / remove / update without rebake)
| | |
|---|---|
| **ID** | ISS-085 |
| **Date** | 2026-11-24 |
| **Mode** | Apps / all |
| **Severity** | PRODUCT (architecture; future) |
| **Status** | Open — Agreed → future (post-0.8.9) |
| **Summary** | Apps page today is a **local** list: hard-coded `stickllm_apps.CATALOG`, static HTML rows, baked `*.pin` / `verified.json`, hard `blocked-apps.list`. Adding or removing an installable app needs a new ISO. Want a **remote App store** so the published catalog can change without rebake. |
| **Notes** | Today: no remote catalog. Design direction: ISO seeds a fail-closed catalog + blocklist + installer code; stick fetches a **signed** overlay (e.g. stickllm.com) for rows / pins / remove; offline keeps seed; blocklist and sandbox never overridden by the network. Parallel to the signed OTA model-catalog idea in [docs/MODELS.md](docs/MODELS.md). Not a v0.8.9 must-bake. Related: ISS-022 (companion catalog planning). |


### ISS-084 — Models: Info popup (model card) before Download / Load
| | |
|---|---|
| **ID** | ISS-084 |
| **Date** | 2026-11-24 |
| **Mode** | Models / Local |
| **Severity** | LOW (UX; read catalog/HF notes before acting) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | Need a way to read about a model before Download or Load. |
| **Fix** | Per-card **Info** opens a model card modal: name, format, size, fit, trust, vision, ctx ceiling, catalog `notes` / NInfer `note`, HF repo link when present; primary Download or Load. Enrich official NInfer pin blurbs. |


### ISS-083 — Settings → About hardcodes “llama.cpp” (ignore active engine)
| | |
|---|---|
| **ID** | ISS-083 |
| **Date** | 2026-11-24 |
| **Mode** | Settings / About |
| **Severity** | LOW (misleading copy when NInfer/Strata is Set default) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | About said models run with llama.cpp and only listed a llama.cpp build row, even when Experimental **NInfer** / **Strata** is the active default on `:8080`. |
| **Fix** | Show **Default engine** (what is on `:8080` now) and keep **llama.cpp build** as the baked pin. Do **not** list “Supported engines” — Experimental offers must not read as product-supported. |


### ISS-082 — NInfer Models fit label uses GGUF math → false “Partial” at 32K/64K
| | |
|---|---|
| **ID** | ISS-082 |
| **Date** | 2026-11-24 |
| **Mode** | Models / NInfer / Local |
| **Severity** | MED (wrong fit UX; Load still works) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | Qwen3.6 27B (NInfer) shows **Partial** at 32K (and looks wrong at 64K) on a 24 GB 3090, but Load at **96K** succeeds at **~22.54 GB** VRAM — so 32K/64K should read **Fits in VRAM**. |
| **Cause** | UI `fitOf()` uses dense GGUF heuristic `need = file_gb + (gb/8)*(ctx/8192)*kvMul + 1`. NInfer MoE pack size ≠ dense weights+KV the same way; KV is overstated → need > 24 GB at 32K. |
| **Fix** | Separate NInfer fit estimate (weights ≈ pack; KV ~1.8 GiB / 32K calibrated to lab 96K@22.5 GB). Do not paint GGUF “Partial · offload” for NInfer. Related: TU3 / ISS-072 VRAM-ceiling warn. |
| **Lab** | 3090 24 GB; `qwen36-27b` Partial @ 32K UI; Load 96K ≈ 22.54 GB VRAM OK; 128K still VRAM-fails (separate). |


### ISS-081 — Strata: Models › Load works when Strata is active
| | |
|---|---|
| **ID** | ISS-081 |
| **Date** | 2026-11-24 |
| **Mode** | Experimental / Models |
| **Severity** | MED (product completeness; Models Load under Strata — not the Set-default engine-missing bug) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | Experimental **Strata** can download + Set default (since v0.8.2). **ISS-092** (SG1) covers engine-pack → components + `:8080` bridge (In tree + lab stick). **v0.8.9 must-bake scope:** normal StickLLM **Models › Load** / catalog activate must work while Strata is the active engine — not only Load via the Strata UI. |
| **Fix** | When Strata is active, Models Load / catalog activate → Strata load API (native instance), then existing **`stickllm-strata-openai`** `:8080` bridge so A0 lists/chats the model. Honest status while loading; no silent llama Activate. Broader Strata-scoped catalog/filters/queue/docs can follow the Load path. |
| **Already wired** | Engine download helper `strata`; Set default / Use llama.cpp; AppImage extract; **ISS-092** components install + pin + `:8080` OpenAI bridge. **ISS-081:** `experimental_strata_model_activate` + serve `--model-path` from Models Load / activate. |
| **Still to do** | Lab confirm on 3090 after bake; broader catalog/filter parity later. |
| **Later / nice** | Full Strata-scoped catalog + filters; queue/status parity with NInfer; docs walkthrough like [NINFER.md](docs/NINFER.md). Carry-forward from ISS-041 (“Strata same pattern later”) and ISS-044/045 notes. |
| **Not this ISS** | Maya + Inkling (ISS-080); sfnx 3× V100; narrow components glue (**ISS-092**). |


### ISS-080 — Experimental: Project Maya + Inkling-2-Mini on RTX 3090 (~125 plain / ~200 with DSpark)
| | |
|---|---|
| **ID** | ISS-080 |
| **Date** | 2026-11-24 |
| **Mode** | Experimental / Models / RTX 3090 |
| **Severity** | LOW (future Experimental offer; not blocking v0.8.9) |
| **Status** | Open — future requirement; no bake commitment yet |
| **Summary** | Future **Settings → Experimental** offer for **`maya-ik2`** + **Inkling 2 Mini** on StickLLM’s lab **RTX 3090** (24 GB). Public measurements: **~125–128 tok/s** plain decode (vs ~57 llama.cpp); **~182–212 tok/s** on code/edits with **DSpark** through HTTP — the “~200 tok/s” story. Prefill ~2.5–2.7k tok/s; full experts in VRAM (Unsloth `UD-Q4_K_XL` ~17.6 GB + FP8 KV; up to ~262K–344K ctx). OpenAI/Anthropic-compatible `/v1`. |
| **Primary reference** | **[alesha-pro/maya-inkling-mini](https://github.com/alesha-pro/maya-inkling-mini)** — Inkling 2 Mini on one RTX 3090 guide, benches, quick start. Upstream engine product: [mw00/project-maya](https://github.com/mw00/project-maya) (`maya-ik2`, `./maya.sh --setup --model inkling-2-mini`). Weights: Unsloth `Inkling-2-Mini-GGUF` / `Inkling-2-Mini-UD-Q4_K_XL`. |
| **Not the same as sfnx** | [johnfink8/sfnx](https://github.com/johnfink8/sfnx) is a **different** engine: **3× V100** layer-split for **Qwen3.8-Flash-Next** (~382 tok/s code-edit). Do **not** treat sfnx as the 3090+Inkling path. Optional later Experimental curiosity only. |
| **Related engines (context)** | StickLLM already ships **NInfer** Experimental; NInfer-3090 also serves Inkling-2-Mini on 3090 (~104 tok/s plain per HF card) — slower than Maya’s published 3090 numbers. vLLM Inkling Ampere path ~100 / ~177 with DSpark (TP=2). |
| **Fit** | Same Experimental pattern as NInfer / Strata: Cancel/Continue, download, Set default on `:8080` when mature; Models Activate for Inkling; no NVIDIA blobs in StickLLM git; no auto-install. Lab-verify tok/s + OpenAI compat on StickLLM Debian 13 / CUDA bake before UI row. |
| **Order** | After Strata Models parity (**ISS-081**). Keep NInfer as general MoE; Maya as optional **Inkling-fast** — do not replace NInfer. |
| **Out of scope for now** | Must-bake for v0.8.9; default engine; shipping Maya binaries or weights inside the ISO without opt-in. |


### ISS-079 — Phone web client (stickllm.com/app) as StickDroid APK alternative
| | |
|---|---|
| **ID** | ISS-079 |
| **Date** | 2026-11-24 |
| **Mode** | StickLink / Mobile / Web |
| **Severity** | MED (product roadmap; not blocking v0.8.9 must-bake) |
| **Status** | Open — roadmap; lab WIP has connection / timeout issues |
| **Summary** | Prefer a **browser web app** that can eventually replace the StickDroid APK. Staging/live entry today: https://stickllm.com/app/ — scans StickLink QR, then opens a phone website after connect. |
| **Current state** | Early development (lab 2026-11-23 area): QR → connect → launch site works in outline; **connection drops / timeouts** still open. Not a shipping phone client yet. |
| **Goal** | Reliable Always-On session (pair once, resume, Chat / Work / A0 from ISS-078) without requiring Play/sideload APK. APK may remain a fallback until the web path is solid. |
| **Notes** | StickLink Worker / signalling stays closed source. Public stickllm.com/app is the client shell only. Related: ISS-036 (WSS resume), ISS-077 (multi-device). |


### ISS-078 — Phone modes: Chat / Work / A0 (restore StickLLM Chat for simple)
| | |
|---|---|
| **ID** | ISS-078 |
| **Date** | 2026-11-24 |
| **Mode** | StickDroid / web client / StickLink |
| **Severity** | MED (product roadmap; not blocking v0.8.9 must-bake) |
| **Status** | Open — design agreed; implement on phone clients post-0.8.9 unless pulled forward |
| **Summary** | Today Android “Chat” and “A0” are **both Agent Zero** (Chat only hides complexity). Product: three modes like ChatGPT simple vs agentic. |
| **Modes** | **Chat** = old StickLLM Chat UI (`ui/#app`, `/api/chat`) — simple Q&A, optional Web lookup, no A0 monologue. **Work** = rename today’s simplified A0 “Chat” (agent tasks, chrome stripped). **A0** = full Agent Zero UI. |
| **Handoff (agreed)** | Chat must be able to **hand off to Agent Zero** when needed. Default UX: **explicit** — user switches to Work / A0, or uses a “send to agent” / Agent Zero control (ChatGPT-style escalate). Stick already has this in `#app`: Agent Zero toggle → `/api/agent/ask` + poll, inline steps, link to full A0 window, clipboard fallback. Soft “switch to Work?” suggestion from the Chat model is OK. **Silent auto-escalate** mid-Chat without a user affordance is **later / optional** (needs clear rules so simple Q&A never always jumps to A0). |
| **Why** | Simple asks (e.g. price lookup with Web) should not pay full A0 planning tax; complex multi-step work stays in Work/A0, reachable from Chat without starting over. Desk still A0-only until we choose to re-host `#app` there. |
| **Code already on stick** | Chat UI + `/api/chat` never deleted — only desk WinBox mount retired (~0.6.5). Phone / web client must route Chat → `/api/chat`, Work/A0 → Agent Zero, and preserve Chat→A0 handoff (`/api/agent/ask` path or equivalent StickLink mux). |
| **Related** | ISS-079 (web app may replace APK); ISS-077 (multi-device). |


### ISS-077 — Multi-device pairing: up to 8 clients on one stick (shared vault first)
| | |
|---|---|
| **ID** | ISS-077 |
| **Date** | 2026-11-24 |
| **Mode** | LAN / StickLink / Devices / all |
| **Severity** | MED (product roadmap; not blocking v0.8.9 must-bake) |
| **Status** | Open — design + implement after v0.8.9 unless pulled forward |
| **Summary** | Today StickLLM effectively supports **one** paired device at a time. Product need: **up to 8** devices paired to the **same stick** so a phone, LAN browser, AIKVM, speaker/mic, etc. can all stay paired and talk (same LAN and/or via StickLink). |
| **Phase 1 (agreed first step)** | Multiple concurrent paired sessions → **one stick / one vault** (shared session mode + shared models). Pair + resume for each device without kicking the others. Cap **8**. Device list / revoke in Settings → Devices. |
| **Phase 2 (open design)** | Admin vs other users; shared vault vs per-user vaults; who can unlock, change models, flash, or revoke peers. Do **not** block Phase 1 on Phase 2. |
| **Notes** | Old FEATURES P2 “Multi-user server, separate vault per client” was only the Phase 2 shape. Capture lives in [FEATURES.md](FEATURES.md) Client and networking. StickLink Always-On / Method C and LAN pair both need a concurrent-session story. |


### ISS-076 — Design: StickLLM + Agent Zero must work when vault is locked (ephemeral)
| | |
|---|---|
| **ID** | ISS-076 |
| **Date** | 2026-11-23 |
| **Mode** | Local / Agent Zero / StickLink / all |
| **Severity** | HIGH (product design; hard-gates A0 + dockerd on vault mount) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | **Agreed product rule:** StickLLM and Agent Zero must work when the vault is locked. Vault lock only means no durable chat/secrets persistence (ephemeral). Unlock enables save to vault / HF in settings / durable A0 chats — **not** a hard gate that blocks A0 or core StickLLM. |
| **Docs vs code** | Session mode already documents ephemeral A0 chats on `/run/stickllm/a0-chats` (tmpfs). Older Lock / ARCHITECTURE text said A0 stops until vault mounts — that hard-gate reading is **superseded** by this rule (see [docs/VAULT.md](docs/VAULT.md)). |
| **Fix (in tree)** | Removed vault-mount hard gate for A0/dockerd/core StickLLM. `docker_may_start` = DATA/SSD graph available; systemd ConditionPath removed from agent/dockerd/install; locked → `/run/stickllm/a0-ephemeral` binds; `status_document` no longer `state=locked`; UI starts A0 while locked. Settings still required when vault is unlocked (ISS-074). |
| **Not this ISS** | (a) Ephemeral A0 path itself — already partially in tree via session mode / `a0-chats-dir`. (b) Dual-USB settings discovery — **ISS-074**. (c) Corrupt USB docker graph — **ISS-075**. |


### ISS-075 — Corrupt A0 docker graph on USB DATA: `/bin/bash` missing → 503
| | |
|---|---|
| **ID** | ISS-075 |
| **Date** | 2026-11-23 |
| **Mode** | Local / Agent Zero / StickLink |
| **Severity** | HIGH (dockerd up; container never starts; StickLink 503) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | On a dual-USB lab stick (boot ISO + second-slot `STICKLLM-DATA`), `stickllm-dockerd` and image tag `stickllm/agent-zero:v2.15` look present, but `docker run … /bin/bash` fails with `stat /bin/bash: no such file or directory`. `stickllm-agent` restart-loops; gateway `/agent-zero/` returns `agent_not_running`. System `docker.service` masked is normal — StickLLM uses `stickllm-dockerd` + `/run/stickllm/agent-docker.sock`. |
| **Root cause (lab)** | Writable docker data-root at `/mnt/stickllm-data/stickllm-docker` held a broken overlay2 graph (corrupt/incomplete layer diffs or lost bind mounts / exec bits from prior USB use). `image-ready` / `image_present` stayed true so install was skipped; runtime only failed at runc. |
| **Fix** | (1) `graph_corrupt_reason` on active data-root (missing/non-exec bash, dangling overlay2/l links, empty repos). (2) `reseed_corrupt_graph` quarantines broken tree → `ensure-seeded` from ISO seed. (3) `stickllm-agent` smokes bash before run; on corrupt docker/runc errors reseed once and retry; UI “Agent image on DATA is damaged — repairing…”. (4) Honest `error` instead of endless starting — see **ISS-088**. |
| **Lab (2026-11-23 / 24)** | v0.8.8 Lexar boot + old DATA @ 192.168.72.50. Manual move-aside + ensure-seeded → A0 200. Later: ensure-seeded alone still left flaky bash/create-shim; force quarantine needed. Product path → bake v0.8.9. Related: ISS-074, ISS-088. |


### ISS-074 — Dual-USB: vault unlocks on second stick; A0 stuck `settings_missing` / `agent_not_running`
| | |
|---|---|
| **ID** | ISS-074 |
| **Date** | 2026-11-23 |
| **Mode** | Local / StickLink / Agent Zero |
| **Severity** | HIGH (UI looks unlocked; StickLink pairs then 503) |
| **Status** | Open — In tree → bake v0.8.9 |
| **Summary** | Boot from a **new** StickLLM USB (iso only) with the **old** vault/DATA USB in a second slot: `STICKLLM-DATA` mounts from the second stick, vault unlock succeeds, Terminal/session UI looks ready, StickLink pairs (`noise ok`, `agent_ready`) then `A0 ui/index HTTP 503 agent_not_running`. Control says `vault_unlocked: true` but `state: settings_missing` — “Unlock the USB settings partition to use Agent”. |
| **Root cause** | `stickllm-usb-settings find_settings_part` only accepts `STICKLLM-SETTINGS` on the **boot** disk. Lab: boot=`sda` (no DATA/settings), DATA+LUKS settings on `sdb3`/`sdb4`. Labeled `sdb4` is rejected (`pk != boot_disk`) → status `usb_settings: absent`. Vault unlock’s `sync_usb_settings` therefore never opens settings even though the passcode was just accepted. Stale `stickllm-settings-part.json` can still point at `/dev/sda4` (missing). Agent loops “USB settings partition is not mounted” → `start-limit-hit`. `vault.key` alone does **not** open settings LUKS (needs vault passcode / matching keyslot). |
| **Fix (in tree)** | (1) `classify_settings_partition` / `find_settings_part` accept settings on boot **or** DATA disk. (2) Vault unlock `open-or-init` opens labeled settings on DATA. (3) UI: vault unlocked + `settings_missing` honest copy / gate (not A0-ready). (4) Docs updated. |
| **Lab (2026-11-23)** | v0.8.8 Lexar boot + old DATA stick @ 192.168.72.50. `vault.key` alone cannot open settings; vault passcode opens `sdb4` → real `/mnt/stickllm-settings` (HF token present). Stacked with ISS-075 corrupt A0 graph; after manual settings open + reseed, A0 **running**. Product path for DATA-disk settings discovery → bake v0.8.9. |


### ISS-036 — Peer reconnect still requires a WebRTC DataChannel; durable `?rt=` WSS resume deadlocks
| | |
|---|---|
| **ID** | ISS-036 |
| **Date** | 2026-11-21 |
| **Mode** | StickLink Always-On (stick peer + StickDroid) |
| **Severity** | HIGH (phone can sit on *Reconnecting* with a healthy stick) |
| **Status** | Open — needs the phone online to design and test against |
| **Summary** | `run_one_session` runs pair confirm, `agent_ready` and `sess.bind` over the DataChannel, and only afterwards sets `sess_bound` / `use_wss`. A phone that resumes the documented Always-On way (WSS `?rt=` + `sess.resume`, no WebRTC) arrives as `sess.peer join`, after which the peer waits 120s for a `pmsg need-offer` that never comes and fails with `no need-offer from phone`. ARCHITECTURE-ALWAYS-ON-SESSION calls WSS primary and WebRTC "never required"; the peer has it backwards. |
| **Notes** | Observed 2026-11-21 03:19 UTC: a client joined the resume mailbox within 1s of `resume.put`, then sent nothing for 120s. The build now logs `peer join <conn> via=peer\|sess.peer` plus a warning on `sess.peer`, so the next occurrence is unambiguous. Fix direction: when the joiner is `sess.peer`, run the Noise responder over `sess.frame` (the `complete_wss_handshake` machinery already exists) and skip offer/answer entirely. |



### ISS-034 — Method C lab automation: repeated Send after response timed out
| | |
|---|---|
| **ID** | ISS-034 |
| **Date** | 2026-11-08 |
| **Mode** | StickLink Method C / lab browser E2E |
| **Severity** | MED (automation / UX flake; operator LTE chats succeeded) |
| **Status** | Open — do not block v0.7.2 TEST bake |
| **Summary** | In `_e2e_lte_acceptance.py`, after msg1 (Send) and msg2 (Enter + search) succeeded, a third Send (`AGAIN_OK`) did not observe the reply within timeout. Agent status often still showed not-idle (`waiting=false`) after answers appeared. |
| **Notes** | Real iPhone LTE acceptance still passed with multiple chat exchanges. Track as open; do not “fix” by redesigning Method C in this cycle. |



### ISS-033 — LAN / desktop Agent Zero pairing broken after StickLink phone lab
| | |
|---|---|
| **ID** | ISS-033 |
| **Date** | 2026-11-08 |
| **Mode** | Local / LAN / Agent Zero |
| **Severity** | HIGH (desktop Agent Zero via original pairing) |
| **Status** | Open — **re-verify**; was broken in earlier lab, operator reports **legacy LAN pair PASS** on v0.7.2 TEST ISO (AMD, 2026-11-08) |
| **Summary** | After StickLink phone-join lab + pairing UI for StickLink QR, desktop Agent Zero through the original LAN pairing path was reported broken. Phone StickLink Method C (lab-assisted) works. |
| **Notes** | Architect: defer dedicated fix work in Method C cycle. 2026-11-08 AMD TEST flash: operator says legacy method paired — do not close until desktop Agent Zero use after pair is confirmed; do not assume still broken either. |



**Security is parked** (2026-10-16). Do not implement NINO, firewalls, the client-stick lockdown, zero-trust remote access, pairing/TLS redesign, or signed updates until the working product is settled. See [FEATURES.md](FEATURES.md).

### ISS-023 — Complete offline / NINO network lockdown (“nothing in, nothing out”)
| | |
|---|---|
| **ID** | ISS-023 |
| **Mode** | Local / Server / Client stick (all) |
| **Severity** | PRODUCT (P1 security posture) |
| **Status** | Parked — design only; do not implement until the product architecture is settled |
| **Summary** | True air-gap mode: when the user wants it, **nothing in, nothing out** at the OS/network layer — not merely chat-level Web lookup off. Today the UI **Web** pill only gates chat live lookup; Terminal, HF downloads, and other processes still reach the internet when the NIC is up. Settings → Network **Offline mode** is “Coming soon” / not wired (`ui/index.html` `#offline`). |
| **Notes** | **Goal:** NINO (nothing in, nothing out) air-gap posture the user can enable consciously. **Local / Server on same machine:** a “disable network” control that kills the NIC and/or firewalls all ingress/egress (simpler path). **Remote client stick:** still must talk to the StickLLM server over the **secure tunnel** only; allowlist that tunnel (paired server) and block all other ingress/egress. **Do not confuse with Web pill** — Web off ≠ OS offline. **HF / catalog downloads, updates, Tor, AP setup, etc. must be blocked or refused** while NINO is on. Open design questions: iptables vs nftables vs NetworkManager disconnect; WireGuard/SSH tunnel allowlist shape; LAN-pair-only vs internet-reachable server; how client stick discovers/keeps the tunnel without opening general egress; persistence across reboot; UX copy that distinguishes Web / Offline / NINO; interaction with Term SSH and BMC (out of StickLLM control). Track in FEATURES + THREAT-MODEL; implement later — **docs/issue only for this entry**. |



### ISS-022 — Companion apps catalog (USB DATA / vault)
| | |
|---|---|
| **ID** | ISS-022 |
| **Mode** | all / product |
| **Severity** | PRODUCT (P2 plan) |
| **Status** | Open — first-pass catalog only; **not shipping**; list may change |
| **Summary** | Potential companion apps (docs, mail, calendar, notes, tasks, search, chat, creative tools, agent operator) for humans via browser/UI and agents via each app’s API/tool layer. Install target: StickLLM USB DATA and/or encrypted SSD vault. Catalog: [docs/APPS.md](docs/APPS.md). |
| **Notes** | Chat voice is decided and baked into the **v0.4.2** ISO: whisper.cpp tiny.en and KittenTTS mini 0.8 (not Piper, not Kitten TTS 2), resident `whisper-server`, Voice on/off, streaming speech, stop button, 80-token spoken replies, hidden brief prompt, thinking text skipped while Voice is on, and 1 second of silence auto-sends after real speech. Weights are an image-build pin (`overlay/usr/local/lib/stickllm-speech.pin`), not downloaded at runtime, and not stored in the vault. Wake word is still later. n8n is fair-code (not OSI); Node-RED (Apache) is the OSI-friendly alternative under consideration. The companion-apps catalog is still not shipping. Do **not** bake or ship those catalog apps in v0.3.8. |



### ISS-021 — Next focus: build HF download/search + shared load filters + Advanced
| | |
|---|---|
| **ID** | ISS-021 |
| **Mode** | Local / Term / Server (Models UI) |
| **Severity** | PRODUCT (P0 next focus after v0.3.8) |
| **Status** | Open — partial in v0.3.9. Search, queue, hash check, and fit labels ship. Remaining: shared filters on installed models, and Advanced knobs that are not applied |
| **Summary** | Hugging Face search and the download queue exist. **Still to finish:** the same filters (**Verified** / known-hash, **Fits in VRAM**, **Untrusted**, quant, licence, abliterated) on **installed models** when choosing what to **load**. Wire **Advanced** controls that are on screen but not sent to llama (temperature, top-p, top-k, repeat penalty, max reply tokens, KV cache type). The backend segment stays disabled on purpose until a manual override is real (`ui/app.js` `#backendSeg`, preset toast “sampling knobs greyed”). |
| **Notes** | Pairs with ISS-020 (slim ISO shipped in v0.3.9). Catalog trust: `config/models/catalog.toml`. Context size already moves from the preset buttons and the context slider. Sampling and KV are stored in the page only. |



### ISS-012 — stickllm-kiosk usermod + world-writable /run/stickllm
| | |
|---|---|
| **ID** | ISS-012 |
| **Mode** | Local |
| **Severity** | MEDIUM |
| **Status** | Open (deferred in v0.3 — avoid breaking Local) |
| **Summary** | `stickllm-kiosk` runs **usermod** at runtime and does `chmod 777 /run/stickllm` plus **666** on logs; pair files live there. |



### ISS-013 — Chromium launched with --no-sandbox
| | |
|---|---|
| **ID** | ISS-013 |
| **Mode** | Local |
| **Severity** | MEDIUM |
| **Status** | Open (deferred in v0.3 — avoid breaking Local) |
| **Summary** | Chromium is launched with `--no-sandbox`. |



### ISS-014 — Hardcoded DRM/NVIDIA/threads/model/runtime/serial paths
| | |
|---|---|
| **ID** | ISS-014 |
| **Severity** | LOW |
| **Status** | Open (partial: threads/CPU in v0.3; DRM auto-pick deferred) |
| **Summary** | Hardcoded `/dev/dri/card0`, device indices, runtime paths. |



### ISS-015 — Build hook || true, chmod gaps, services, MOTD, hosts
| | |
|---|---|
| **ID** | ISS-015 |
| **Severity** | LOW |
| **Status** | Open (partial in v0.3 hook; fail-hard cleanup deferred) |
| **Summary** | Hook soft-fails; MOTD/hosts/chmod completeness. |



### ISS-017 — Delete patch-iso scripts and weston/cog/pixman fallbacks
| | |
|---|---|
| **ID** | ISS-017 |
| **Mode** | Local |
| **Severity** | CLEANUP |
| **Status** | Open (deferred until ISS-010 HW-proven) |
| **Summary** | Delete patch-iso / weston/cog/pixman fallbacks after kiosk reproducibility is solid. |

---



## Closed (v0.8.6)

### ISS-043 — A0 “Automatic chat naming failed” on NInfer (empty content / thinking)
| | |
|---|---|
| **ID** | ISS-043 |
| **Date** | 2026-11-23 |
| **Mode** | Agent Zero / NInfer |
| **Severity** | MED (chat works; naming toast every turn) |
| **Status** | Closed — **shipped in v0.8.6** |
| **Summary** | With NInfer `qwen3.8-27b`, utility/chat-naming calls return empty `content` and fill `reasoning_content` (thinking). A0 only reads `content` → “Automatic chat naming failed (utility model busy or unreachable).” StickLLM already set LiteLLM `extra_body.chat_template_kwargs.enable_thinking=false` for Qwen3.5; **NInfer ignores `extra_body`** and needs top-level `enable_thinking: false` / `chat_template_kwargs`. Also sync util/chat model id to `/v1/models` id (`qwen3.8-27b`), not a leftover GGUF name. |
| **Fix** | `_util_model_kwargs` + `presets.yaml` pass top-level thinking-off as well as `extra_body`; sync-model after NInfer Set default. |
| **Resolution** | Shipped in v0.8.6 ISO.


### ISS-042 — NInfer Set default never serves: STICKLLM_ACTIVE_ENGINE env path collision
| | |
|---|---|
| **ID** | ISS-042 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / NInfer |
| **Severity** | HIGH (Set default appears to work; :8080 never comes up) |
| **Status** | Closed — **shipped in v0.8.6** |
| **Summary** | `active-engine.env` sets `STICKLLM_ACTIVE_ENGINE=ninfer-all` for systemd. `stickllm_experimental.ACTIVE_ENGINE_PATH` also read that same env var as the **JSON file path**, so serve looked for a file named `ninfer-all`, defaulted to llama.cpp, and exited (`active engine is llama.cpp — use stickllm-llama.service`). Crash-loop / inactive; Models Load also fails because GGUF Activate is blocked while “NInfer is default” and nothing is on :8080. |
| **Fix** | Path env is `STICKLLM_ACTIVE_ENGINE_FILE` only; engine id keeps `STICKLLM_ACTIVE_ENGINE`. Unit: `test_active_engine_env_id_does_not_override_json_path`. |
| **Resolution** | Shipped in v0.8.6 ISO.


### ISS-041 — NInfer models via Models page (same path as llama); Set-default copy
| | |
|---|---|
| **ID** | ISS-041 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / NInfer-all / Models |
| **Severity** | MED (engine installed; weights UX is invisible / GGUF-only) |
| **Status** | Closed — **shipped in v0.8.6** |
| **Summary** | NInfer Set default toast/dialog implies a single auto `qwen38-27b` (~19 GiB) into a side path. Product: after Set default, user must **download a compatible NInfer model** like any other model — **no hard-coded default weight**. Models page filters by **active engine** (NInfer → NInfer-compatible only; llama.cpp → GGUF). **Storage path is the same as llama/GGUF downloads** (StickLLM models dir / Downloads queue), not a separate `experimental/ninfer-models` silo. Today lab DL uses `download-model.sh` → `/mnt/stickllm-data/experimental/ninfer-models/` and Models stays GGUF-only. |
| **Fix (v0.8.6)** | (1) **Copy:** Experimental Set default Confirm + success toast: engine is default on :8080; **download a compatible NInfer model from Models** before chat works; do **not** name only `qwen38-27b` / imply auto-download of one pin. (2) **Models:** when `active_engine=ninfer-all`, catalog + filters show NInfer-compatible artifacts; llama default → GGUF as today. (3) **Path:** enqueue/install into the **same models directory** as GGUF; `NINFER_MODEL_DIR` / serve points there. (4) Activate selects which `.ninfer` NInfer serves. Strata same pattern later. |
| **Resolution** | Shipped in v0.8.6 ISO.


### ISS-040 — Agent Zero work files are undiscoverable in Files / Office
| | |
|---|---|
| **ID** | ISS-040 |
| **Date** | 2026-11-23 |
| **Mode** | Local kiosk / Files / Office |
| **Severity** | MED (files exist in vault but users cannot find them) |
| **Status** | Closed — **shipped in v0.8.6** |
| **Summary** | Agent Zero writes user artifacts under `/a0/usr/workdir` → `vault/addons/agent-zero/work`. StickLLM Files only exposed Home / Vault / SSD apps, so opening Vault meant digging `addons/agent-zero/work`. Office “choose file” shows the raw `/var/lib/stickllm/vault/...` path. Nobody finds that without help. |
| **Fix** | Files gains an **Agent Zero** root (same folder) and opens there by default when the vault is unlocked. Carry: optional desk shortcut; teach A0 / `open_document` to prefer `vault/Documents` for user-facing PDFs. |
| **Resolution** | Shipped in v0.8.6 ISO.


### ISS-039 — Minesweeper intermittent open on LAN / StickLink browser
| | |
|---|---|
| **ID** | ISS-039 |
| **Date** | 2026-11-23 |
| **Mode** | Local / LAN browser desk |
| **Severity** | MED (opens sometimes; blank/401 or half-loaded board other times) |
| **Status** | Closed — **shipped in v0.8.6** |
| **Summary** | Minesweeper (and other `/apps/*`) intermittently fail to open in a paired LAN browser: race between `primeAppsSession` cookies and WinBox iframe navigation (401 JSON), shared `openApp._pairing` opening the wrong app, and parallel script fetches dropping a file through StickLink. |
| **Fix** | Per-id pair gate + await apps-session before iframe; iframe 401 retry; sequential minesweeper script loader with retry. Tracked in [docs/NEXT-0.8.5.md](docs/NEXT-0.8.5.md) carry-forward **MS1**. |
| **Resolution** | Shipped in v0.8.6 ISO.


## Closed (v0.8.5)

### ISS-038 — Agent Zero on v0.8.4: USB exec bits + first-boot online deps + false “Preload completed”
| | |
|---|---|
| **ID** | ISS-038 |
| **Date** | 2026-11-22 |
| **Mode** | Local / Agent Zero / USB docker graph |
| **Severity** | HIGH (A0 never binds `:5099` offline or after graph mode loss; lab “unstick” can leave UI stopped) |
| **Status** | Closed — **shipped in v0.8.5** |
| **Summary** | Three separate failures stacked on the v0.8.4 Lexar lab stick. (1) Exec bits were lost when the docker graph was written to USB (`/mnt/stickllm-data/stickllm-docker`); `run_ui` exited **126** until layer dirs were `chmod`’d. (2) `stickllm-agent run` does `docker rm -f` + `docker run` on every start, so A0 re-runs runtime installs each boot (`_05_framework_dependencies` → uv `filelock`/`fsspec` → “Restarting process…”, then Local TTS `en-core-web-sm` from GitHub, plus `/opt/venv-a0/bin/uv` symlink). Online ≈68 s to health 200; offline fails/hangs and **5099 never binds**. (3) “Preload completed” is from `preload.py` in parallel — **not** end of startup. Lab `_unstick_a0_hang.py` stopped `run_ui` (exit 241) and never restarted it; `supervisorctl start run_ui` brought it up in ~11 s; with deps already present, `docker restart` → health 200 in ~19 s. |
| **Notes** | Noise only: `the_listener` “No module named 'supervisor'”; searxng “dubious ownership”. **What fixed the running stick:** chmod on container/graph exec bits; one online first-start so downloads finished; `supervisorctl start run_ui` after the killed unstick. **v0.8.5 must:** (1) bake into the A0 image framework deps `_05` wants, `en_core_web_sm` 3.8.0, uv symlink, MiniLM/HF cache — then re-pin digest in image-ready; **or** make `_05` + Local TTS prep no-ops when offline; (2) preserve file modes when writing the docker graph to USB (`rsync -a` / `tar --same-permissions`) + build check `test -x /opt/pyenv/versions/3.12.4/bin/python3.12` inside the container; (3) run `the_listener` under `/usr/bin/python3` or install supervisor in its venv; (4) offline VM gate (no NIC): `/api/health` 200 within 60 s of sys. |
| **Resolution** | Shipped in v0.8.5 ISO (A0 exec bits + offline first-start).


### ISS-037 — Forgotten / corrupt vault passcode deadlocks first-boot setup (Delete vault + Skip) — **must ship in v0.8.5**
| | |
|---|---|
| **ID** | ISS-037 |
| **Date** | 2026-11-22 |
| **Mode** | Local / kiosk first-boot setup |
| **Severity** | HIGH (stick unusable until vault blob deleted by hand) |
| **Status** | Closed — **shipped in v0.8.5** |
| **Summary** | If the vault is corrupt/unreadable, or the password is wrong/forgotten, setup sticks on the vault screen with no way forward. Pre-hotfix UI hid Skip; “Skip” / “Full setup” still looped into unlock-only via `maybeOfferSetupOrUnlock` when `probe.found \|\| st.blob`. Operator needs an in-product **Delete vault and start fresh** path, then Create or Skip. |
| **Fix (v0.8.5)** | **(1) UI.** On vault unlock/setup, show **Delete vault and start fresh** when the vault won’t open (corrupt/unreadable), after a wrong password, and via a **Forgot password?** link next to the password field. **(2) Confirm.** Warning: “This permanently erases the vault and everything in it (chats, saved settings, keys). It can't be undone.” Checkbox “I understand this erases my vault”; **Delete** disabled until checked; **Cancel**. No typed confirmation words. **(3) Delete action.** Remove vault container, header and key files, and any mount/mapping. Stop dependent services cleanly first; show progress “Deleting vault…”. Leave models and the rest of the stick alone. **(4) After.** Setup continues with **Create new vault** or **Skip (no vault)**. Skip must finish setup without a vault (no re-entry into unlock-only). **(5) Audit.** Log delete time + reason (`corrupt` / `wrong_password` / `forgotten`); never log password or key material. |
| **VM gate** | Corrupt vault file → boot → Delete shows → delete → finish via **Create** and via **Skip**. Wrong password ×3 → Forgot password → Delete → setup finishes. Normal path: correct password still unlocks; Delete does not get in the way. |
| **Notes** | Repro (v0.8.4 Lexar lab, 2026-11-22): vault pointer at wiped MODELS USB; unlock failed forever; Skip returned to unlock gate. Lab escape was SSH delete of blob + pointers. In-tree start: `skipVaultSetupForNow`, `app.js?v=v084vaultskip` — must survive probe loop and ship with Delete. |
| **Resolution** | Shipped in v0.8.5 ISO (Delete vault + Skip in setup).


## Closed (v0.7.5)

### ISS-035 — v0.7.2 TEST ISO missing stickllm-sticklink-lab-grant (A0 never loads after Method C pair)
| | |
|---|---|
| **ID** | ISS-035 |
| **Date** | 2026-11-08 |
| **Mode** | StickLink Method C / lab-assisted |
| **Severity** | HIGH (pair can succeed; Agent Zero UI stays blank) |
| **Status** | Closed — **shipped in v0.7.5** |
| **Summary** | Gateway documents `/api/pair/sticklink-lab` + sudoers allow `stickllm-sticklink-lab-grant`, but the grant helper was absent from `overlay/usr/local/bin` on the v0.7.2 TEST ISO. Lab peer then dies after Noise when minting the A0 Bearer. |
| **Notes** | Script shipped under `overlay/usr/local/bin/stickllm-sticklink-lab-grant` in v0.7.5. Explains operator “paired but Agent Zero did not load” on earlier TEST ISOs. |
| **Resolution** | Shipped stickllm-sticklink-lab-grant in v0.7.5 bake.


## Closed (v0.7.1)

### ISS-032 — StickLink on stick: sticklinkd missing host Python deps
| | |
|---|---|
| **ID** | ISS-032 |
| **Date** | 2026-11-08 |
| **Mode** | Local / StickLink |
| **Severity** | HIGH (StickLink dead on v0.7.0 lab stick) |
| **Status** | Closed — **shipped in v0.7.1** |
| **Summary** | `sticklinkd` + `/etc/sticklink/sticklinkd.json` present on lab stick, but `sticklinkd --help` fails: `ModuleNotFoundError: No module named 'cryptography'`. Package list never included `python3-cryptography` / `python3-nacl` / `python3-websockets`. |
| **Notes** | Per product call: no in-place pip/hotfix chase — bake **v0.7.1** with those packages in `live-build/package-lists/stickllm.list.chroot`, flash, retry StickLink. |
| **Resolution** | Shipped python3-cryptography/nacl/websockets in v0.7.1 ISO.


## Closed (v0.3.9)

### ISS-020 — Next ISO: drop baked Qwen2.5-7B Q5_K_M (keep ~2 GB 3B)
| | |
|---|---|
| **ID** | ISS-020 |
| **Mode** | all / build |
| **Severity** | PRODUCT (P0 next ship after v0.3.8) |
| **Status** | Closed — **shipped in v0.3.9** |
| **Summary** | Next version: stop baking **Qwen2.5-7B Instruct Q5_K_M** (~5 GB split GGUF) into the ISO. Keep **Qwen2.5-3B Instruct Q4_K_M** (~2 GB) as the built-in test/default model. Users download 7B (and larger) via the hash-pinned catalog. |
| **Notes** | Touches when implementing (not now): `models/qwen2.5-7b-instruct-q5_k_m-*.gguf`, `scripts/download-model.sh`, `scripts/build.sh` + `scripts/lib/docker-build-live.sh` (`MODEL_SHARD*`), `config/models/catalog.toml` (`qwen25-7b-q5km` notes / bake wording — keep as **downloadable** pin), `config/profiles/amd-rtx3090.toml`, docs (`MODELS.md`, `BUILD.md`, `HARDWARE.md`). `overlay/etc/stickllm/default-model.env` already points at 3B. Leave shipping `out/v0.3.8/`, checksums, and Drive ISO alone. |
| **Resolution** | Done in v0.3.9: 3B baked; 7B Q5 download-only.


## Closed (v0.8.8 ISO — c5aa2305…)

### ISS-073 — Pipeline persist: async HF→RAM while USB drains, then RAM→GPU
| | |
|---|---|
| **ID** | ISS-073 |
| **Date** | 2026-11-23 |
| **Mode** | Models / Downloads / stage / NInfer |
| **Severity** | HIGH (USB serializes the whole pull; download end should ≈ USB caught up) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | Design agreed: during `land=ram+usb`, download HF→RAM at full speed while a **background drain mirrors to USB** so when the network finish lands, USB is (nearly) caught up — then RAM→GPU Load. Today persist is mostly post-download `persist_staged_to_usb` (second serial USB pass). Also block/warn high-ctx Load until headroom is safe (pairs with ISS-071/072 minimum guard). |
| **Fix (v0.8.8)** | Async USB mirror during ram+usb download (pipeline, not only after verify). Keep Load gated: refuse/warn while persist in flight or `MemAvailable < need + HEADROOM` for requested ctx. Do not redownload to prove; lab on existing stick. |

### ISS-072 — NInfer Advanced context slider stuck at 32K
| | |
|---|---|
| **ID** | ISS-072 |
| **Date** | 2026-11-23 |
| **Mode** | Models / Experimental / NInfer |
| **Severity** | MED (Context under Advanced cannot move; Load always 32K) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | ISS-058 showed Context + Advanced under NInfer and wired Load → `--max-context`/`--kv-capacity`, but `ninfer_catalog_rows` never set `ctx_max`. UI `syncModelActions` fell back to `32768`, so `#ctx.min === #ctx.max` and the slider could not move. llama.cpp VRAM/KV preset math also pinned NInfer presets at the floor on large packs. |
| **Fix (v0.8.8)** | Catalog/disk NInfer rows expose `ctx_max`/`max_context` **131072**. UI defaults NInfer missing max to 128K; NInfer presets use static 32K/64K/128K (no llama KV fit). Load still passes `ctx_size` (≥32K) into activate → `active-engine` / `model.env` → serve flags. Do **not** reopen ISS-058. **Minimum Load guard:** refuse activate while USB persist is in progress, or when `MemAvailable < KV(ctx)+HEADROOM` (plus file size if still USB-only). **Guard must prefer existing tmpfs stage** (`find_existing_staged`) so a USB `model_dir` hit does not add file size on top of MemAvailable that already reflects shm — otherwise 64K falsely refuses on a 62 GiB box with 27B already staged. |
| **Lab (2026-11-23)** | User Reload at **64K** coincided with hung `ninfer-serve` stop (SIGKILL after timeout), control/ui down (dead kiosk). **Model not lost:** USB `/mnt/stickllm-data/models/qwen3_6_27b.ninfer` and shm stage both **17495538688**. Orphan `/mnt/stickllm-data/qwen3_6_27b.ninfer.partial` deleted after size confirm. High-ctx Load guard landed in control (lab hotfix); full async pipeline → **ISS-073**. **Lab (same day, Load refuse):** activate 64K → exact error `Not enough free RAM for 65536 context (need ~37.2 GiB, MemAvailable 34.1 GiB)` with `already_ram: false` while 17 G lived in `/dev/shm` — **false positive** (USB path double-counted file size). After `_ninfer_resolve_ram_artifact`, need ≈ **20.9 GiB** vs MemAvailable **~34 GiB** → **64K should fit** on this 62 GiB + staged 27B box; Load 64K succeeded (`--max-context 65536`). User dropping to 32K also worked (true for that lower ctx). Refuse copy clarified: “Context NK is too large for free RAM… try 32K” (not vague stick-broken RAM failure). **VRAM ceiling (RTX 3090 24 GiB, qwen36-27b):** 64K ≈ **~20 GiB** VRAM works; **~96K** (`max-context 96256`) loads healthy at **~22.3 GiB** used; **128K fails** — weights ~15.3 GiB then engine exits (`runtime reservation requires ~8.5 GiB, only ~8.0 GiB available`); VRAM spikes then drops; host MemAvailable guard still **passes** 128K (system RAM ≠ VRAM). Optional bake: Advanced context warn near VRAM ceiling (host-RAM refuse copy alone is misleading). |

### ISS-071 — RAM-land download/Load: reserve + headroom + soft lock (spike guard)
| | |
|---|---|
| **ID** | ISS-071 |
| **Date** | 2026-11-23 |
| **Mode** | Models / Downloads / stage |
| **Severity** | HIGH (mid-download RAM spike can ENOSPC/OOM tmpfs `.part` before USB persist — lose progress) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | ISS-070 lands in tmpfs but only checks MemAvailable at start. A later RAM spike can fill `/dev/shm` or OOM curl; USB persist never runs; partial is volatile. Need a hold for the download/Load window, then release. |
| **Fix (v0.8.8)** | Keep **`HEADROOM_BYTES` (~10 GiB)** gate: only `ram+usb` / stage when `MemAvailable ≥ need + HEADROOM` **and** tmpfs free ≥ need. On accept: **`fallocate`/pre-size** the full artifact on the stage dir (reserve bytes so peers cannot steal them). Soft **RAM-busy lock** while `land=ram+usb` downloading or while a stage Load is in flight — refuse/queue other heavy stage/Load. On success: **persist USB ASAP**, then release lock + drop reservation extras; Unload still frees stage. Prefer reserve+soft-lock over whole-file `mlock` for the growing download; optional pin of the **completed** stage during Load only, unlock on Unload. |
| **Lab (2026-11-23)** | Proved why this matters: 64K NInfer Reload + desk left kiosk dead (control/ui stopped; exp-engine stop timeout SIGKILL). Fear was shm wipe before USB finish — **this time USB already complete** (`models/qwen3_6_27b.ninfer` = 17495538688, `land=ram+usb` state `done`). Still require **persist-asap + fsync before allowing heavy Load**, and soft-lock so a Load cannot race a mid-persist; leftover `qwen3_6_27b.ninfer.partial` (~15 GiB) under DATA root shows a prior incomplete write path. |

### ISS-070 — Download should land in free RAM and persist to USB (not USB twice)
| | |
|---|---|
| **ID** | ISS-070 |
| **Date** | 2026-11-23 |
| **Mode** | Models / Downloads / stage |
| **Severity** | HIGH (USB at 100% on download, then again on stage/Load — doubles flash bottleneck) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | Product intent: if you’re downloading a model you will Load it next. Today download writes only to USB, then ISS-053 stages USB→RAM — flash is the bottleneck twice. Wanted: when free RAM allows, **land the download in tmpfs and also persist to USB**; Load reads RAM. If RAM is tight, USB-only fallback. |
| **Fix (v0.8.8)** | `can_land_download` + GGUF `STICKLLM_DOWNLOAD_MIRROR`; NInfer `NINFER_MODEL_DIR`→tmpfs then `persist_staged_to_usb`. Load skips USB→RAM when already staged. Catalog/`find_ninfer_artifact` also scans tmpfs stage dirs so Models shows installed (Load) while USB persist is still copying; progress note **Saving to USB** (not a second Download). |

### ISS-069 — Models shows “Downloading Qwen2.5-7B” during NInfer pull
| | |
|---|---|
| **ID** | ISS-069 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models / Downloads |
| **Severity** | MED (wrong download name; looks like GGUF is pulling while NInfer is) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | Under NInfer, Models sticky/bar said **Downloading Qwen2.5-7B Instruct Q5_K_M** while the real job was `qwen36-27b` (~48%). Cause: leftover GGUF `*.partial` made `download_progress()` invent `state=downloading` (“partial on disk”) with no curl; status preferred that over live NInfer. |
| **Fix (v0.8.8)** | `download_progress`: idle when partial exists but curl is not running. Status prefers live NInfer bar when GGUF curl is not running. UI under NInfer labels from NInfer `download`/`queue` only — never a GGUF partial name. |

### ISS-068 — NInfer download queue missing Stop / Resume / Delete
| | |
|---|---|
| **ID** | ISS-068 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models / Downloads |
| **Severity** | MED (cannot pause a long NInfer profile pull; was present in prior hotfix) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | Downloads queue hid Stop/Start/Delete for NInfer (`queueable: false`). Engine UX parity: same pause/resume/remove as GGUF. |
| **Fix (v0.8.8)** | UI shows Stop / Resume / Delete for NInfer rows. `queue_stop`/`queue_start`/`queue_remove` kill/restart `download-model.sh` and persist `paused` in `ninfer-model-download.json` (wrapper must not flip Stop → failed). |



### ISS-067 — Desk shows wrong local time (Timezone stuck on Etc/UTC)
| | |
|---|---|
| **ID** | ISS-067 |
| **Date** | 2026-11-23 |
| **Mode** | Boot / desk / NTP |
| **Severity** | HIGH (looks like clock broken; TLS ok but desk/XFCE time wrong) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | After flash, NTP can sync while Timezone stays `Etc/UTC`, so the desk clock shows UTC instead of local. Must **not** hard-lock to Eastern or any single zone. |
| **Fix (v0.8.8)** | `stickllm-clock-sync`: on **first internet connect** while still UTC, set timezone from public-IP geolocation (ipapi / worldtimeapi / ipinfo), persist to `/var/lib/stickllm/timezone`. No `America/New_York` / `Etc/UTC` default. HTTP Date fallback for wall-clock when NTP unsynced or drift >90s. |



### ISS-066 — NInfer profile download does not pass saved HF token
| | |
|---|---|
| **ID** | ISS-066 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models / NInfer |
| **Severity** | MED (slower downloads; gated/uncensored HF repos fail without token) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | GGUF / shared Downloads queue exports `STICKLLM_HF_TOKEN` for curl. Official NInfer pins via `download-model.sh` did not — saved Models HF token was ignored. Token matters for **speed** (fast with token, slow without) and gated repos. UI wrongly said catalog downloads need no token. |
| **Fix (v0.8.8)** | Pass `HF_TOKEN` / hub / `STICKLLM_HF_TOKEN` into NInfer download wrapper. UI: hint + Test say token speeds downloads; Test calls `test_hf_token` (whoami); start-download note warns when no token saved. |



### ISS-065 — Switch to NInfer shows “loading Qwen2.5” while downloading .ninfer
| | |
|---|---|
| **ID** | ISS-065 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models / NInfer |
| **Severity** | MED (false status; looks like wrong model is loading) |
| **Status** | Closed — **shipped in v0.8.8 ISO** (`c5aa2305…`)|
| **Summary** | After Set default → NInfer, tray/status shows **loading Qwen2.5…** (parked GGUF `model.env`) while exp-engine activates or a `.ninfer` download runs. |
| **Fix** | Park GGUF `model.env` on NInfer Set-default (restore on llama.cpp). `active_model_identity` ignores GGUF leftovers when `model_key` empty. UI: under NInfer show download progress / “none”, never “loading” a GGUF name from unit busy. Related false **download** name → **ISS-069**. |

## Closed (v0.8.7 ISO — 5e554919…)

### ISS-064 — A0-created files not downloadable on phone over StickLink
| | |
|---|---|
| **ID** | ISS-064 |
| **Date** | 2026-11-23 |
| **Mode** | Agent Zero / StickLink |
| **Severity** | MED (PDF/Doc created on stick unreachable from phone) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Files Agent Zero creates (PDF, Doc, etc.) should be downloadable from A0’s UI through the paired StickLink session. Today the phone cannot pull those artifacts over the link. |
| **Fix (v0.8.7)** | Mux: 32 MiB body cap; never gzip attachments / `download_work_dir_file`; 300s bridge timeout; `x-sticklink-download` + Content-Disposition preserved. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-063 — Oversized phone images overflow vision context
| | |
|---|---|
| **ID** | ISS-063 |
| **Date** | 2026-11-23 |
| **Mode** | Agent Zero / StickLink / vision |
| **Severity** | HIGH (full-size photos blow context; OCR loop on failure) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Gateway should shrink oversized images before Agent Zero’s vision tool sees them. If vision still fails, A0 should report failure (prompt/settings) instead of looping on OCR. |
| **Fix (v0.8.7)** | StickLLM attach-images extension: PIL resize ≤1280 JPEG data URL before history inject. Profile prompt: say vision failed once — no OCR loop. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-062 — A0 syncStore handshake NO_HANDLERS over StickLink
| | |
|---|---|
| **ID** | ISS-062 |
| **Date** | 2026-11-23 |
| **Mode** | Agent Zero / StickLink |
| **Severity** | HIGH (red sync dot; falls back to slow polling) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Over the link, Agent Zero logs `[syncStore] handshake failed: state_request failed: NO_HANDLERS`. Red sync indicator stays on; polling fallback. |
| **Fix (v0.8.7)** | Gateway rewrites served sync/websocket JS: force `ws_webui` in auth.handlers, 20s `state_request` timeout, process `state_push` while DEGRADED. Do **not** patch Agent Zero upstream. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-061 — StickLink session drops ~every 90s under load
| | |
|---|---|
| **ID** | ISS-061 |
| **Date** | 2026-11-23 |
| **Mode** | StickLink |
| **Severity** | HIGH (phone sess lost; no pong path for 90s) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Under load, StickLink to phone goes quiet ~every 90s. Phone log: `sess lost: no pong path for 90s`; sometimes nothing received from stick. Repro window ~2026-11-23 17:29–17:32 ET — check stick link/relay logs. |
| **Fix (v0.8.7)** | `ingest_transport_wire` answers ping/pong immediately (before mux queue) so heavy Agent Zero loads cannot starve the phone’s 90s pong watchdog. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-060 — Sticky Load under NInfer calls llama activate → “unknown model”
| | |
|---|---|
| **ID** | ISS-060 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models / NInfer |
| **Severity** | HIGH (Load broken for every NInfer card) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | With NInfer selected, sticky **Load model** / card Load hit `#activate` → `model_activate` (llama catalog). HF / disk `.ninfer` ids (e.g. Inkling) fail with **unknown model**. |
| **Fix (v0.8.7)** | Card Load + `#activate` under `ninfer-all` call `loadNinferModel` → `experimental_ninfer_model_activate` (stage + serve). Do not route NInfer ids through llama `model_activate`. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-059 — NInfer Models search is only 3 pinned Qwen ids, not Hugging Face
| | |
|---|---|
| **ID** | ISS-059 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models / NInfer |
| **Severity** | MED (HF site shows dozens of `.ninfer`; StickLLM shows 3) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Under NInfer, Browse/search only filters `NINFER_MODEL_CATALOG` (qwen38-27b, qwen36-27b, qwen36-35b-a3b) — the ids NInfer’s `download-model.sh` knows. UI explicitly says “not HF”. Hugging Face search for “ninfer” returns many community `.ninfer` artifacts the stick never queries. |
| **Fix (v0.8.7)** | Engine-scoped HF search for `.ninfer` (same trust/fit filters as GGUF path). Keep the 3 official profiles pinned. Download → shared models dir via Downloads queue; Load via experimental serve (not only the 3 shell script ids). |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-058 — Models Context + Advanced hidden for non-llama engines
| | |
|---|---|
| **ID** | ISS-058 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models |
| **Severity** | MED (engine UX parity broken; ctx stuck at bake default) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | With NInfer (and any non-llama default), Models hides `#localTune`, so Context size, presets, KV, and Advanced disappear. llama.cpp shows them. Product: same config panel for every engine; grey only knobs that engine cannot honor. |
| **Fix (v0.8.7)** | Stop hiding the whole panel by engine. Show `#localTune` whenever a local/installed model is selected. Wire Context (≥32768 floor) into NInfer `--max-context`/`--kv-capacity` (model.env + active-engine). KV type greyed under NInfer. Chat sampling knobs still apply; A0 ctx follows live engine (≥32K). |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-057 — A0 vision forced true for every NInfer
| | |
|---|---|
| **ID** | ISS-057 |
| **Date** | 2026-11-23 |
| **Mode** | Agent Zero / NInfer |
| **Severity** | LOW (wrong modality; some models text-only) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Sync set vision=true for all NInfer loads; text-only profiles should follow `/v1/models` modalities. |
| **Fix (v0.8.7)** | `_model_vision` / sync reads modalities from engine `/v1/models` (and mmproj for llama). |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-056 — A0 LiteLLM fails on host.docker.internal
| | |
|---|---|
| **ID** | ISS-056 |
| **Date** | 2026-11-23 |
| **Mode** | Agent Zero / NInfer |
| **Severity** | HIGH (kiosk A0 chat broken after NInfer Load) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | A0 `model_providers.yaml` used `http://host.docker.internal:8080/v1`; LiteLLM could not resolve/reach it on StickLLM docker bridge → UI errors. |
| **Fix (v0.8.7)** | Patch api_base to `172.30.0.1:8080`; `stickllm-agent` `--add-host host.docker.internal:host-gateway`. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-055 — A0 model id mismatch vs NInfer `/v1/models`
| | |
|---|---|
| **ID** | ISS-055 |
| **Date** | 2026-11-23 |
| **Mode** | Agent Zero / NInfer |
| **Severity** | HIGH (404 / wrong model; chat naming and chat fail) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | StickLLM used `qwen36-27b` / leftover `stickllm` while NInfer advertises `qwen3.6-27b` (and similar). Sync did not normalize. |
| **Fix (v0.8.7)** | `_model_matches` collapses punctuation; sync util/chat to live `/v1/models` id. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-054 — NInfer bare serve 8K broke StickLLM/A0 32K floor
| | |
|---|---|
| **ID** | ISS-054 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / NInfer / Agent Zero |
| **Severity** | HIGH (LiteLLM `context_length_exceeded`; A0 unusable) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Product hard floor is 32K. Bare `ninfer-serve` defaulted `--max-context` 8192 while A0/presets used 32768 → engine rejected long prompts. |
| **Fix (v0.8.7)** | `stickllm-experimental-serve` always passes `--max-context` and `--kv-capacity` ≥32768; A0 sync keeps ctx 32768. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-053 — USB Load slow; stage to RAM then load (reclaimable)
| | |
|---|---|
| **ID** | ISS-053 |
| **Date** | 2026-11-23 |
| **Mode** | Models / Local / Experimental |
| **Severity** | MED (Load stuck ~90% for minutes on USB; looks hung) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Large GGUF/NInfer Load reads weights from USB flash; GPU idle until copy done. User asked USB→RAM then load; do not mlock; free when Unload/switch/pressure. Lab: Download staged Inkling to `/dev/shm`, then Load ignored it and re-copied USB→`/tmp` (stuck ~90%) so engine still read USB. |
| **Fix (v0.8.7)** | `stickllm_stage.py` + control hooks: stage to `/tmp` or `/dev/shm` (not tiny `/run`); gateway/UI status bar %; free_stage on unload; reclaim_if_low_ram. Apply on Load and after Download when RAM allows. **Reuse:** before any new copy, `find_existing_staged` across all stage dirs; drop orphan `.partial`s; never duplicate a complete RAM copy just because `/tmp` has more free than `/dev/shm`. **UI:** gateway `experimental_ninfer_model_activate` timeout 7200s (180s was clearing Loading mid-copy); status chip follows `health.stage` (“Copying from USB to RAM…”) even after activate returns. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-052 — NInfer HF search / pills show GGUF as NInfer
| | |
|---|---|
| **ID** | ISS-052 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models |
| **Severity** | MED (wrong artifact type; Inkling looked like NInfer) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | With NInfer default, search/pills labeled or queued GGUF/HF rows as NInfer (e.g. WaveCut Inkling). User: shouldn’t show GGUF when NInfer search; same experience + trust filters per engine. |
| **Fix (v0.8.7)** | Engine-scoped catalog + HF search; GGUF path when row is GGUF; NInfer `.ninfer` when NInfer. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-051 — “unknown NInfer model” blocked downloads (Inkling etc.)
| | |
|---|---|
| **ID** | ISS-051 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models |
| **Severity** | MED (hard refuse; user can't download) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | With NInfer default, Download for GGUF/HF names (e.g. Inkling) hit `unknown NInfer model` and stopped. |
| **Fix (v0.8.7)** | Soft gate: GGUF rows warn then queue as GGUF; unlisted NInfer ids warn then still call download-model.sh. Never hard-block. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-050 — Experimental settings lost on reboot (NInfer / GPU unlock)
| | |
|---|---|
| **ID** | ISS-050 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Local |
| **Severity** | HIGH (Set default + unlock vanish every reboot) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | NInfer default, GPU unlock, and engine state lived under `/var/lib/stickllm/experimental` on the live overlay → wiped on reboot. Models fell back to GGUF/llama.cpp. |
| **Fix (v0.8.7)** | `stickllm-experimental-host`: bind-mount DATA `experimental/lib` → `/var/lib/…/experimental`. **Same machine** keeps settings; **different machine** resets to llama.cpp + unlocks off (engines downloads kept). |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-049 — Setup “Open now” gives no feedback while model loads
| | |
|---|---|
| **ID** | ISS-049 |
| **Date** | 2026-11-23 |
| **Mode** | Local / first-boot setup |
| **Severity** | LOW (looks stuck; load still works) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | First-boot Open model → **Open now** sits idle until activate returns, then advances. No Loading… on the button. |
| **Fix (v0.8.7)** | Immediate **Loading…** + status line; disable button until activate settles or fails. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-048 — Power off OK popup hidden behind Browser
| | |
|---|---|
| **ID** | ISS-048 |
| **Date** | 2026-11-23 |
| **Mode** | Local / desk |
| **Severity** | MED (power off looks broken; confirm stuck behind) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Start → Power off used `window.confirm`. With Browser open, the OK dialog stayed on the desk Chromium window under the native X11 browser — user had to minimise to see it. |
| **Fix (v0.8.7)** | `yieldNative()` then in-desk `confirmBox` (expose on `stickApp`). |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-047 — Wrong wall clock after Wi‑Fi → TLS “could not connect”
| | |
|---|---|
| **ID** | ISS-047 |
| **Date** | 2026-11-23 |
| **Mode** | StickLink / Wi‑Fi / all |
| **Severity** | HIGH (TLS fails while clock is years off) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | Stick still has wrong time after Wi‑Fi; StickLink/HTTPS shows “could not connect to server.” `systemd-timesyncd` was After= masked `NetworkManager-wait-online`, so NTP often never ran when Wi‑Fi came up later. |
| **Fix (v0.8.7)** | Drop wait-online from timesyncd; `stickllm-clock-sync` on Wi‑Fi apply + NM dispatcher `99-stickllm-clock`; enable timesyncd in chroot hook. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-046 — Experimental engines must match llama.cpp Models UX
| | |
|---|---|
| **ID** | ISS-046 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / Models |
| **Severity** | MED (product consistency) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | NInfer/Strata should feel like llama.cpp on Models: same Download queue, **Load**/**Unload**, Loading % tray, A0 sync — not a separate “Activate” / silent USB wait path. |
| **Fix (v0.8.7)** | Parity pass: queue + Load wording + loading status + Unload stops exp-engine; Strata catalog later. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-045 — NInfer “Running” / “Open Model” / A0 “no model” while still loading
| | |
|---|---|
| **ID** | ISS-045 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / NInfer / Models / Agent Zero |
| **Severity** | MED (misleading status; A0 bridge until :8080 ready) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | After NInfer Load, card said **Running** as soon as `model_key` was set; tray stayed **Open Model**; A0 said no model. Reality: engine still loading weights from USB — `/health` not ok yet. Also used “Activate” instead of “Load”, and did not show GGUF-style Loading % (llama unit looked “dead”). |
| **Fix (v0.8.7)** | **Load** wording; `running` only when healthy; write `model.env` + A0 `sync-model`; tray Loading % / “Loading NInfer weights from USB…” via exp-engine unit + health poll. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


### ISS-044 — NInfer model downloads missing from Downloads queue
| | |
|---|---|
| **ID** | ISS-044 |
| **Date** | 2026-11-23 |
| **Mode** | Experimental / NInfer / Models |
| **Severity** | MED (download works; progress invisible in Downloads) |
| **Status** | Closed — **shipped in v0.8.7 ISO** (5e554919…) |
| **Summary** | On v0.8.6, Models → Download for a NInfer profile runs `download-model.sh` but never appears in the GGUF Downloads queue / progress bar. Users think nothing started. (Vision/mmproj chips stay llama.cpp-only — NInfer rows are `.ninfer`, not GGUF+mmproj.) |
| **Fix (v0.8.7)** | `ninfer_download_progress()` + merge into `status.download` / `status.download_queue`; UI polls and shows NInfer jobs on Downloads; keep NInfer catalog during poll. |
| **Resolution** | Shipped in StickLLM-v0.8.7.iso. Do not re-open; regressions get a new ISS id.


## Closed

### ISS-025 — Voice chat and load-meter hotfixes for v0.4.2
| | |
|---|---|
| **ID** | ISS-025 |
| **Mode** | Local / Server |
| **Severity** | PRODUCT |
| **Status** | Closed in v0.4.2 |
| **Summary** | Voice on/off with resident Whisper and Kitten, streaming speech, a stop button, a hidden brief prompt, an 80-token voice budget, thinking text skipped while Voice is on, and 1 second of silence auto-send after real speech. Vault chats can be deleted. Loading waits for a paired browser, and the meter does not jump to a fake 30%. |
| **Resolution** | In the v0.4.2 image. Speech files and `whisper-server` are baked. About and `stickllm.json` say v0.4.2. `out/v0.4.0` and `out/v0.4.1` were not changed. |

### ISS-024 — USB settings partition was left out of v0.4.1
| | |
|---|---|
| **ID** | ISS-024 |
| **Mode** | all / vault |
| **Severity** | PRODUCT |
| **Status** | Closed in v0.4.2. `out/v0.4.0` and `out/v0.4.1` were not changed |
| **Summary** | A ~256 MB settings partition on the boot USB, beside the live image, encrypted with the SSD vault passcode. Portable per-computer vault locations and portable secrets. Not a second password. |
| **Resolution** | The v0.4.2 image includes `stickllm-usb-claim` and `stickllm-usb-settings`. First boot reserves the partition raw on the boot USB and does not shrink an existing `STICKLLM-DATA`. The slot is LUKS-formatted with the vault passcode after the SSD vault accepts it, and the existing stick keyfile and recovery digest are added when those files are already present. Host `create-partition` stays disabled. The Hugging Face token is written on the settings partition once it is unlocked; chats stay in the SSD vault; voice weights stay in `/opt/stickllm/speech`. |
| **Notes** | Claim will not shrink a `STICKLLM-DATA` that already uses the whole stick. Encryption waits for vault setup/unlock (boot still must not ask for a passcode). The plaintext path hint on `STICKLLM-DATA` remains so Find existing vault works before settings is opened. There is no new UI for arbitrary secrets beyond the existing Hugging Face token field. `secret-set` is the command for other names. Machines with no DMI serial share one `unknown` location record. Opening an existing vault stays the steps in [docs/VAULT.md](docs/VAULT.md#opening-an-existing-vault). |

## Closed (v0.3.0)

### ISS-019 — GRUB theme selected entry invisible
| **Status** | Closed (v0.3) |
| **Resolution** | Removed empty `selected_item_pixmap_style`; set visible `selected_item_color = #7dffb3`. |

### ISS-018 — CPU fallback broken (no NVIDIA)
| **Status** | Closed (v0.3) |
| **Resolution** | Ship `llama-server-cpu`; `stickllm-llama-start` picks CUDA vs `-ngl 0`; no hard `/dev/nvidia*` unit deps; Running only after `/health`; RAM fits on CPU; gateway friendly errors. |
| **HW** | Validated on Asus laptop (no NVIDIA) with v0.3 apiready ISO. |

### ISS-011 — download-model sha256 only warned
| **Status** | Closed (v0.3) |
| **Resolution** | Missing/mismatched sha256 fatal; verify `.partial` before `mv`. |

### ISS-010 — Build cannot reproduce the working kiosk
| **Status** | Closed (v0.3) |
| **Resolution** | `docker-build-live.sh` copies `stickllm.list.chroot` (cage/chromium/seatd/libinput); kiosk script/unit in overlay + hook enable. |

### ISS-009 — Gateway pairing / token weaknesses
| **Status** | Closed (v0.3) |
| **Resolution** | Rate limit + code expiry; `hmac.compare_digest`; no plaintext pending token; CSP headers. |

### ISS-008 — sudoers NOPASSWD overly broad
| **Status** | Closed (v0.3) |
| **Resolution** | Narrow command list; remove sudo-group membership for `stickllm`/`user`. |

### ISS-007 — Hardcoded stickllm password + SSH password login
| **Status** | Closed (v0.3) |
| **Resolution** | Random per-boot SSH password via `stickllm-ssh-bootstrap`; shown on Term console. |

### ISS-006 — llama binds 0.0.0.0:8080 as root
| **Status** | Closed (v0.3) |
| **Resolution** | Bind `127.0.0.1` only; run as `stickllm-llama` (+ root ExecStartPre for modprobe). |

### ISS-005 — Server console download ETA stuck
| **Status** | Closed (v0.3) |
| **Resolution** | Stable ETA phase key + bytes-based ETA from `download-progress.json`. |

### ISS-003 — “API Key” naming confusing
| **Status** | Closed (v0.3) |
| **Resolution** | Removed API key copy/console hints (aligned with ISS-004). |

### ISS-002 — Server console refresh too aggressive
| **Status** | Closed (v0.3) |
| **Resolution** | bootstatus poll/repaint ~10s. |

### ISS-017 — Server/Term WiFi needs LAN browser (chicken-and-egg)
| **Status** | Closed (v0.3.1) |
| **Resolution** | Console `stickllm-wifi-setup` (tty2 / Term) writes same NM profile as Settings → Network; READY/motd document Local-first / Ethernet alternatives. Web Settings remains for when uplink already exists. Setup AP deferred. |

### ISS-001 — Web lookup broken on Local
| **Status** | Closed (v0.3) |
| **Resolution** | Local `ensure_network`; WiFi UI → NM profile on DATA; status `online` bit; Web needs uplink. |
| **HW** | Local WiFi validated on HW with v0.3 apiready ISO. |

### ISS-016 — Conflicting nvidia-drm modprobe confs
| **Status** | Closed (v0.3) |
| **Resolution** | Keep `stickllm-nvidia-drm.conf` only (v0.2 behavior); remove duplicate. |

### ISS-004 — Decide whether to keep/expose LAN OpenAI API
| **Status** | Closed (v0.3) |
| **Resolution** | External `/v1/chat/completions` returns 410 without StickLLM UI client header; UI uses `/api/chat`. |
