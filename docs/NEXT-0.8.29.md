# NEXT — v0.8.29

**Status:** Open — bake/test **PASS** (lab+prod OTA; new-stick Rufus `.img.xz`). **GO-4** R2 upload of `.img.xz` + **GO-3** tag still pending Nink when credentials/website are ready. Do not mark SHIPPED until tag + R2 objects exist.

## Must bake

| ID | Item | Status |
|----|------|--------|
| A0PRE1 | Pre-expanded A0 on **Data** (ISS-330). Stage expanded tree (≤15 GiB unique); **no** compressed bundle when seed present; boot skips unpack/`docker load`; `DATA_FLASH_MIB=14 GiB` (≥1 GiB headroom); IMG ~26.75 GiB; min stick 32 GB; pin squashfs `277fcf79…` | In tree → bake v0.8.29 |
| A0HL1 | Preserve overlay2 hardlinks when staging A0 seed (ISS-335). `copy_tree_preserving_hardlinks` + post-copy unique/path-sum gate; GO4 lab 1/2 stopped after `copytree` expansion | In tree → bake v0.8.29 (GO-1 given 2026-12-13) |
| A0DEV1 | Recreate overlay whiteouts + `backingFsBlockDev` via `mknod` during seed stage; assemble `--cap-add MKNOD` (ISS-336). Lab bake 1/2 ISO OK, IMG failed EPERM | In tree + lab stick → bake release (lab IMG flashed; release needs new GO) |
| A0SYM1 | Preserve Docker `overlay2/l` symlink-to-dir shortlinks in seed stage + gate empty `l/`; runtime rebuild from layer `link` files (ISS-337). Lab twin A0 dead: `agent image is not installed`, `LCOUNT=0` | In tree + lab seed_l=23 → bake next (A0 still down; blocked on A0DEV2 stick pass; no rebake without new GO) |
| A0DEV2 | Runtime `_copy_tree_small` must mknod `backingFsBlockDev` / whiteouts during ensure/reseed (ISS-338). Lab: 16:53 reseed `ok:true` then quiet post-reseed exit; `a0_post_reseed_ready` + kiosk-first lab one-shot | In tree → bake next (needs fresh break-glass on lab stick) |
| UPLOADZ1 | zstd-compress flash IMG for R2; dual sha256 (raw + `.img.zst`); publish allows `.img.zst` only (ISS-331) | In tree → bake v0.8.29 |
| BG2 | Lab test-mode sudoers NOPASSWD for `stickllm-break-glass` only (ISS-322). Already in `cursor/release-0.8.28` (`d34c0d3a`); **not in flashed 0.8.28 lab ISO** until rebake/update | In tree → bake v0.8.29 (or rebake 0.8.28 if Nink chooses) |
| QWLOCK1 | qwengine model-download exclusive lockfile + running-gate that sees `python3 …/stickllm-qwengine model-download` so kiosk+API cannot double-start (ISS-323) | In tree → bake v0.8.29 |
| QWDL1 | Generic compatible-model download: per-file `stickllm-download-model` (safetensors/json/jinja + `HF_REVISION` + relative paths); drop qwengine aggregate 46 GB free-space preflight; drop oversized legacy `.part` before retry (ISS-324) | In tree → bake v0.8.29 |
| MONQW1 | System Monitor Model card shows leftover llama GGUF name under qwengine (ISS-325): write `model.env` on Set-default; recognize qwengine engine/unit; never invent name from `llama-runtime.env` | In tree → bake v0.8.29 |
| QWTOPK1 | Direct Chat under qwengine: UI default `top_k=40` → 400 `top_k must be in [0,20]` (ISS-326); gateway clamps for qwengine | In tree → bake v0.8.29 |
| QWMOD1 | qwengine Models list empty / no settings (ISS-327): `qwengine_catalog` row + Load `--ctx` + Advanced/Config sampling & thinking | In tree → bake v0.8.29 |
| QWLIST1 | Models Download lists uninstalled qwengine NVFP4 rows (hide DFlash2); location picker + per-file free-space (item 51 / ISS-332) | In tree → bake v0.8.29 |
| QWENDEL1 | Engine Delete also removes models + `.part`; confirm shows size freed (item 55 / ISS-333) | In tree → bake v0.8.29 |
| NVSEL1 | False “NVIDIA driver not loaded” from ETXTBSY overwrite of mapped `updates/dkms` .ko (ISS-328, item 43): skip identical; temp+atomic rename; select Before=udevd | In tree → bake v0.8.29 |
| BOOTCLEAN1 | Boot splash: only real errors in plain words — no unit names, no raw NVIDIA reasons, no ✓ on not-loaded (ISS-329, item 44) | In tree → bake v0.8.29 |
| PREFLIGHT1 | Permanent bake-host preflight: `scripts/preflight-bake.sh` + `build.sh` refuse before container start; unit test (ISS-334) | In tree → bake v0.8.29 |
| UABG1 | Update Admin Break-glass panel: mint grant with same USB `read_seed` as updates; show redeem steps; log grants without secrets (ISS-339) | In tree → no ISO bake (host tool) |
| A0BIN1 | Smoke after reseed: `/bin/sh` missing (ISS-340). **Confirmed** seed `diff_bin_symlink_to_dir=0` / `paths_bin_sh=0` while `usr/bin/sh→dash`. Live: repair creates bin→usr/bin then wipe graph; proper: rebuild seed + gate (needs GO) | In tree → lab hotfix; bake next needs GO |
| A0ML1 | A0 starts then exits: MiniLM absent on A/B IMG (ISS-341). Live: PC bake-cache → Data + HF seed; bake: squashfs+Data MiniLM + refuse if missing | In tree → lab hotfix; bake next (no GO) |
| QWLOC1 | qwengine Set-default “model not downloaded” after download (ISS-342): sticky-pin models root on download; scan candidate roots on Set-default/Load (low priority; no rebake) | In tree → bake next |
| A0SPACE1 | A0 free-space refuse while qwengine fills DATA (ISS-343): drop `.broken.*` before check; 1 GiB need whenever `seed_ready()` (A0PRE1 hardlink, not unpack); message points to host SSD for ~47 GB downloads (no rebake) | In tree → bake next |
| A0EXIT1 | A0 restart loop gives up without journal dump of container logs (ISS-344). Dump inspect+200 log lines on loop stop; lab start-only mid-wait capture (no rebake) | In tree → bake next |
| A0SUP1 | A0 exit=2: supervisord `/var/run/supervisord.pid` parent missing (ISS-345). Entrypoint mkdir (+/per) + pidfile=/tmp + /usr/bin supervisord wrap (no rebake) | In tree + lab START_OK → bake next |
| A0BOOT1 | Bake sandbox must start A0 from staged seed and require `:5099` HTTP 200 (ISS-346). `a0_bake_boot_gate.sh` + `A0_BAKE_BOOT_GATE=1` in build-ab (default off until GO; no bake now) | In tree → bake next (opt-in) |
| QWDEST1 | Qwen weights via Models page + Change… dest (items 51+53); runtime drive inventory; A0 reserve on DATA; Experimental redirects; pin `[model.*]` `engines = qwengine` data-driven filter (ISS-347). Lab-only pin script (no rebake) | In tree → bake next |
| A0QW1 | A0 broken under qwengine while Direct Chat works (ISS-348): sync-model on Load/Set-default; thinking-off on A0 chat+util (empty content); diag+hotfix scripts (no rebake) | In tree → bake next |
| QWMOD1 | Sticky `#activate` Load/Reload under qwengine (ISS-349); Config Save syncs ctx → Advanced (no rebake) | In tree → bake next |
| QWCFG1 | Qwen Config/Advanced show current effective values (ctx/temp/top_p/top_k/rep/max/thinking/KV) from live+defaults (ISS-350); blanks labelled (no rebake) | In tree → bake next |
| MONQWTOK1 | System Monitor under qwengine shows ctx + tok/s via model.env + gateway timings/usage (ISS-351); MONQW1 was name-only (no rebake) | In tree → bake next |
| QWLOAD1 | qwengine Reload left footer at “loading 1%” (ISS-352); `loadFinishedOk` NInfer-parity + expMode (earlier stuck-bar: ISS-308/WARM1 `3226d350`, `7fe7b915`) (no rebake) | In tree → bake next |
| A0TOPK1 | A0 → qwengine 400 (ISS-353); live wire `reasoning_effort:false` → 400 “must be a string or null”; relay sanitize (RE bool drop + top_k int + accept-set). **CONFIRMED LIVE** Nink 10:15pm “WORKED !!!” on lab twin via capture hotfix (no rebake) | In tree + lab stick → bake next |
| LABURL1 | Host script to point older sticks at lab update-url (ISS-354): Show/SetLab/SetProd; PasswordSudo ≤0.8.24 / BreakGlass ≥0.8.25; SelfTest (no rebake) | In tree → no ISO bake (host). **Lab OTA PASS** 10.0.0.165: 0.8.24→0.8.29. **Stable OTA PASS** prod stick: 0.8.25→0.8.29 (stayed 0.8.29; first Check Current Version was vault/no-WiFi) |
| UPREB1 | After OTA slot write, Updates must show **Reboot to update** + waiting version, hide Install, Reboot now (ISS-355). Covers `trial`+`reboot_required`; Check must not re-offer Install over pending trial | Agreed → implement → bake next |
| A0OTA6 | Post-OTA A0 showed step 6 ~1 min with vault kept (ISS-356). Code: step 6 = wait for `:5099` after `docker run`, not Data unpack; A0PRE1 does not remove this. **Expected** unless Nink wants quieter/faster start UX | Open — observe / decide |

## Truth table

| Item | Proven | Needs Nink / a stick |
|------|--------|----------------------|
| A0PRE1 | Unit: sizing, seed/package, **seed gate pass+fail**, Ed25519 package sign/verify; seed build script exits 2 without Docker here | Bake host Docker seed ≤5 GiB → R2 `downloads/a0-data-seed/v2.15/` → fill pin → `$A0_DATA_SEED` → bake |
| A0HL1 | Unit: hardlink stage unique==source; gate catches copytree; build-ab mentions A0HL1; Linux prove script for mke2fs -d | Nink OK → next lab bake only (GO4 1/2 already used) |
| A0DEV1 | Unit: mknod whiteout+blockdev; build.sh `--cap-add MKNOD`; Docker proof vs real seed volume | Lab bake 2 from tip with fix; release needs new GO after bake 1 EPERM |
| UPLOADZ1 | Unit: zstd round-trip; dual SHA256SUMS; publish uploads `.img.zst`, refuses raw `.img`, `flash_digests` in latest | GO-4 dry-run with a real compressed IMG; PC decompress → flash verify |
| BG2 | Unit: lab sudoers contain break-glass; hotfix/ALL absent; `_sudo_decision` NOPASSWD for redeem | Image with new bootstrap; `sudo -n stickllm-break-glass redeem` on lab SSH |
| QWLOCK1 | Source/unit: lock path + gate scans argv for qwengine model-download | Two rapid Download presses must refuse the second |
| QWDL1 | Source/unit: no aggregate `need = Σ−have+2GiB`; download-model allows safetensors; oversize `.part` dropped | Download on host with <46 GB free but enough for one shard; corrupt `.part` self-heals |
| MONQW1 | Unit: monitor ignores stale GGUF path; Set-default writes `STICKLLM_ENGINE=qwengine` + pin label | After hotfix/bake: Monitor shows `Qwen4-35B-A3B-NVFP4-Abliterated` / pin label, not prior GGUF |
| QWTOPK1 | Stick loopback: top_k=40 → 400; top_k≤20 → 200. Unit: clamp helper | After hotfix/bake: Direct Chat “hello” without Model error |
| QWMOD1 | Unit: `catalog_rows` + activate writes CTX; UI wires `qwengine_catalog` / Load / thinking key | After hotfix/bake: Models shows Qwen4 card; Context slider + Load changes `--ctx`; Config Thinking persists |
| QWLIST1 | Unit: uninstalled rows + no DFlash2 id; dest + free-space refuse; UI Download → `qwengine_model_download` | After bake: Browse shows Download for missing base/abliterated; Change… dest used; tight disk refuses |
| QWENDEL1 | Unit: preview bytes; Delete removes `models/<engine>/` + `.part` + engine tree; UI shows GB freed | After bake: Delete qwengine frees models; confirm text includes size |
| NVSEL1 | Unit: skip-identical + temp/`os.replace` (no open-dst-for-write); unit Before=udevd; select bin uses helper | NVIDIA boot: no false “not loaded” when modules already mapped; Maxwell/Pascal still unproven |
| BOOTCLEAN1 | Unit/bash: `ok|`/`err|` NVIDIA lines; `plain_failed_unit`; no `.service` / Errno on splash | HDMI splash after bake: only plain `!` lines for real faults |
| PREFLIGHT1 | Unit: fail on missing Spark/Kokoro/NVIDIA sha mismatch; pass fixture tree; `build.sh` invokes script | Host: `./scripts/preflight-bake.sh` all green before bake |
| A0BIN1 | Diag 17:14 seed usr-merge dump; repair creates bin→usr/bin; seed gate in tree | Live repair + seed rebuild (GO) |
| A0ML1 | Lab 17:26 squashfs MiniLM absent; bake-cache sha pinned; repair scp `.tar` + remote sha256 (no PS binary pipe) | After repair: A0 stays up offline; next bake refuses missing MiniLM |
| QWLOC1 | Unit: Set-default recovers weights on other root + re-pins; download without dest pins preferred | After bake/hotfix: Set-default finds prior download without re-fetch |
| A0SPACE1 | Unit: need=1 GiB when seed ready (even empty graph); deletes `.broken.*`; message mentions qwengine/host SSD | After bake: A0 starts with healthy seed under 8 GiB free; DATA+qwengine race called out |
| A0EXIT1 | Source: `a0_dump_container_exit` on restart-loop stop; lab start-only mid-wait docker logs | Stick: `a0-start-output.txt` shows ExitCode + traceback before sock dies |
| A0SUP1 | Lab 20:22 dump + 20:27 `START_OK` / `a0_http=ok` after entrypoint install | Next bake ships entrypoint in ISO |
| A0BOOT1 | Script + opt-in wire + RCA doc in tree | Nink GO → set `A0_BAKE_BOOT_GATE=1` on next bake |
| QWDEST1 | Unit: list targets; require dest; Experimental → Models; `engines` pin field + second-entry test; shared `applyActiveEngineCatalog` (same as Strata/NInfer) | After bake: Set default → qwengine → Models shows qwengine rows only; Change… then Download |
| A0QW1 | Unit: sync-model Popen; qwengine thinking-off in merge/preset. Diag 21:37: container NONE + empty content + stick markers False | Lab: `a0-qwen-hotfix.ps1` must print `HOTFIX_OK` |
| QWMOD1 | UI: sticky `#activate` → `loadQwengineModel`; Config Save ctx→`#ctx` | After bake: Reload with these settings restarts qwengine with Advanced ctx |
| QWCFG1 | Unit: `effective_load_settings` + ctx_status model.env fallback; UI fills `j.effective` | After bake: open Config on loaded Qwen — fields show live ctx / defaults, not empty |
| MONQWTOK1 | Unit: `apply_engine_live_fallback` n_ctx + last_gen_tok_s; gateway `gateway_usage` contract | After bake + one chat turn: Monitor shows Context size + Last N tok/s (derived if no engine timings) |
| QWLOAD1 | Unit/UI: `test_iss352_qwengine_load_bar.js` loadFinishedOk clears after settle | After bake: ctx change → Models Load → footer clears when :8080 healthy (not stuck at 1%) |
| A0TOPK1 | Unit + live: capture 10:10 RE bool 400; Nink 10:15 “WORKED !!!” after tip `39f9c990` via `a0-qwen-a0-capture.ps1` | **CONFIRMED LIVE** A0 chat. Naming/utility not claimed. Bake next ISO |
