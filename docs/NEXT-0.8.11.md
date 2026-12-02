# v0.8.11 — RELEASED (SHIPPED)

Post–**v0.8.10 lab flash** punch list, now shipped as **v0.8.11**
(hardware-confirmed: first-run setup completed, Agent Zero opened).
`StickLLM-v0.8.11.iso` sha256 `ca22585b…` in `checksums/v0.8.11.sha256`;
tag `v0.8.11` on merge commit `afd4ee8` (branch
`cursor/model-load-llama-controls` merged into `main`).

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **Local bake `StickLLM-v0.8.10.iso`** | Already built and lab-flashed; not to be overwritten or rebuilt under the same name |
| **Local bake `StickLLM-v0.8.11.iso`** | Built 2026-12-02 (`out/v0.8.11/`, sha256 `ca22585b…`, `checksums/v0.8.11.sha256`). **SHIPPED**: hardware-confirmed (first-run setup completed, Agent Zero opened), tagged `v0.8.11` on `afd4ee8`. Contains every row below marked In tree. |
| **This file** | **SHIPPED** historical punch list for **v0.8.11** |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **NM2** | Docker bridge must not look like a LAN cable (ISS-110) | Closed — shipped in v0.8.11 ISO | `net_info()` and LAN-IP detection now ignore `docker0` and other virtual interfaces. Ethernet is reported only for a physical interface with carrier (or IP/carrier in the UI). |
| **NM3** | Enter continues from the Wi‑Fi fields (ISS-111) | Closed — shipped in v0.8.11 ISO | Enter in the setup wizard SSID/password clicks **Continue**; Enter in Settings → Network SSID/password clicks **Join Wi‑Fi**. |
| **VT2** | Detect target FS before vault create; 4–8 GiB on exFAT + live stage/progress (ISS-112) | Closed — shipped in v0.8.11 ISO | Detects target FS (`exfat`/`vfat`/sparse) before create; offers 4–8 GiB on exFAT (4 GiB recommended, 3 GiB max on FAT32, no expansion promise); uses `mkfs.ext4 -E nodiscard,lazy_itable_init=1,lazy_journal_init=1`; shows live size, stage, and progress while keeping kiosk responsive; clear error + cleanup on failure. Baked-ISO verification (create, unlock, save test file, reopen after reboot) required before shipping v0.8.11. |
| **MS1** | Models list correctness + faster llama start (ISS-113 / STI-8) | Closed — shipped in v0.8.11 ISO | Strata hidden under llama.cpp; total-VRAM fit; dense partial offload; KV q8_0 default; PQ2_0 + dflash stay cant_load (PQ2_0 needs the Prism llama.cpp fork); 4K/8K cant_load with native-context reason; no `LD_PRELOAD` in `cuda.env`; RAM staging for baked USB models. |
| **LC1** | Experimental llama.cpp row: Update + Set default, no Delete (ISS-114) | Closed — shipped in v0.8.11 ISO | Shows build pin b12617 / 44c20b1c0 / 2026-11-21 and latest; Update installs verified builds + CPU fallback via `llama-engine.env`; baked build is rollback. Live Update on a stick still to exercise. |
| **LE1** | Stale load error cleared on new Activate (ISS-115) | Closed — shipped in v0.8.11 ISO | `model_activate` clears fail state + `reset-failed`; errors attributed to the failing model; info banners never shown as errors; pill/toast reflect only the current attempt. Not on any stick yet. |
| **DL1** | Models list auto-refreshes when download completes (ISS-116) | Closed — shipped in v0.8.11 ISO | `stickllm-control` invalidates `gguf_index` on terminal download / `_drop_finished` / `status {refresh:true}` and keeps `"moving"` active; `app.js` (both copies identical) uses single-flight `startDlPoll`, forces fresh fetch + re-render on success or failure, and matches HF rows by filename. |
| **SM3** | System monitor stays responsive during downloads (ISS-117) | Closed — shipped in v0.8.11 ISO | `stickllm_system.py` adds non-blocking `cached_snapshot()` + bounded-timeout TTL-cached `statvfs` + concurrent collectors; gateway uses `cached_snapshot()`; `monitor.js` uses single-flight `setTimeout` polling with transient-error tolerance; `stickllm-download-model` uses `ionice -c 2 -n 7`. |
| **SM4** | System monitor live tok/s on llama.cpp b12617+ (ISS-118) | Closed — shipped in v0.8.11 ISO | Lab-hotfixed on 10.0.0.165 (v0.8.10 stick) only, not in an ISO. `stickllm_system.llama_live()` derives live tok/s from active `/slots` `n_decoded` deltas during generation (plus `/metrics` completion gauges, cumulative counters, `n_decode_total` fallback, and `n_prompt_tokens` `ctx_used`), omits bogus `0` when idle while tracking `last_gen_tok_s`, and `monitor.js` renders live rates / `Generating…` / `Idle · last …` or `Idle · — tok/s`. |
| **QR1** | Pairing QR opens StickApp (ISS-124) | Closed — shipped in v0.8.11 ISO | `SL_APP_JOIN_URL` (default `https://stickllm.com/app/`) drives the kiosk QR; relay origin / durable resume URL unchanged. StickApp parser already accepts it. |
| **PM2** | Public/Vault/Ephemeral hardening (ISS-125) | Closed — shipped in v0.8.11 ISO | One tray selector; backend-confirmed mode; Public = fresh chat; cloud key panel only in Public; control cloud_config_* + agent gent_cloud_denied block cloud key/validate/provider changes outside Public; keys preserved. |
| **RM1** | Remote mode read/switch + push (ISS-126) | Closed — shipped in v0.8.11 ISO | Mux allows /api/session-mode; Noise stick_event session_mode frames via SessionModeWatcher; response carries mode + fresh chat_id. StickApp not edited. |
| **NM5** | No Docker/virtual IP from fallback paths (ISS-119) | Closed — shipped in v0.8.11 ISO | wifi-setup / status / bootstatus fallbacks physical-only; `_NET_SKIP` extended. Nink's v0.8.10 stick predates ISS-110. |
| **NM4** | Wi‑Fi step advances without an extra Continue (ISS-120) | Closed — shipped in v0.8.11 ISO | Enter→password for secured SSID; online Join auto-advances; no re-join. |
| **VT3** | Vault create cannot hang forever (ISS-121) | Closed — shipped in v0.8.11 ISO | LUKS/mkfs/settings timeouts; control kills process group at 1740 s, cleans blob + mapper, terminal error progress. |
| **MS2** | Strata/Ornith never in llama.cpp list (ISS-122) | Closed — shipped in v0.8.11 ISO | `is_strata_gguf()` (path, name, metadata) + `strata_only` flag + `isStrataModel()`. |
| **HF1** | HF token never echoed into the Models box (ISS-123) | Closed — shipped in v0.8.11 ISO | `status` returns `hf_token_saved` only; box stays empty with a “Saved” placeholder. |

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
