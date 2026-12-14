## Unreleased (→ v0.8.29)

- **README + ship docs for v0.8.29 / `.img.xz`.** Front door, RESTORE N/N-1 (N=0.8.29, N-1=0.8.18), BOOT, docs index, and cursor ship rules point at `StickLLM-v0.8.29.img.xz` (64 GB+), OTA on stable, and StickLink transfer after reflash.
- **Upgrade / flash docs for `.img.xz` (64 GB+).** New [docs/UPGRADE.md](docs/UPGRADE.md): in-place About→Updates **or** reflash `StickLLM-vX.Y.Z.img.xz` (Rufus DD / Etcher / `xzcat|dd`) then StickLink register/transfer. [FLASH.md](docs/FLASH.md) rewritten for compressed consumer path; USB Upgrade Review v3 marked physically validated; FLASH-USB-RUNBOOK finding for Lexar Rufus PASS.
- **Stable OTA test PASS (0.8.25 → 0.8.29).** Nink production stick via stable channel; stayed on **0.8.29** (2026-12-14 America/Toronto). First Check showed Current Version only while vault was corrupt (no WiFi); after vault/WiFi restored, Check offered 0.8.29 and OTA completed.
- **Lab OTA test PASS (ISS-354 / LABURL1).** Stick `10.0.0.165`: **0.8.24 → 0.8.29** via lab channel; vault kept; Check → Current Version; model load + reboot stayed on 0.8.29 (2026-12-14 America/Toronto).
- **A0 step 6 after OTA with vault kept (ISS-356 / A0OTA6).** ~1 min “step 6” on first post-update boot then OK. Observe/decide only: step 6 is wait-for-`:5099` after `docker run` (not Data reinstall); A0PRE1 does not remove it — expected cold start unless quieter UX is wanted.
- **Reboot to update after OTA install (ISS-355 / UPREB1).** After the inactive slot is written (`trial` + `reboot_required`), About → Updates must clearly show **Reboot to update**, the waiting version, hide Install, and offer Reboot now; Check must not re-offer Install while a trial reboot is pending. Agreed → implement (next bake). Nink: lab stick after 0.8.29 install still showed 0.8.24 + Install with no reboot cue.
- **Lab update-url helper for older sticks (ISS-354 / LABURL1).** Host script `scripts/lab/stick-set-lab-update-url.ps1` (also `D:\stickllm-build\`): Show / SetLab / SetProd for Data `update-url` → `https://updates.stickllm.com/v1/lab/manifest.json`. ≤0.8.24 uses F10 password sudo; ≥0.8.25 uses break-glass grant. `-SelfTest` mock. No ISO bake. Nink: 0.8.24 stick SetLab → updating.
- **A0 qwengine OpenAI accept-set (ISS-353 / A0TOPK1) — CONFIRMED LIVE.** Lab twin 10:15pm ET (Nink “WORKED !!!”): A0 chat OK on qwengine after tip `39f9c990` via `a0-qwen-a0-capture.ps1`. Capture 10:10 rejected `reasoning_effort:false` (bool) → 400 `must be a string or null`. Relay sanitize: drop non-string `reasoning_effort`, int-clamp `top_k`≤20, `n`/`parallel_tool_calls`/tool_choice/strict/name/repetition_penalty accept-set; stop seeding `reasoning_effort` in kwargs/presets. Scripts: `a0-qwen-diag.ps1`, `a0-qwen-topk-override.ps1`, `a0-qwen-a0-capture.ps1`. Chat naming/utility not claimed. No rebake.
- **qwengine Reload no longer sticks at loading 1% (ISS-352 / QWLOAD1).** `loadFinishedOk` now clears the footer for qwengine the same way as NInfer (catalog id ≠ pin `model_id`); qwengine counted in expMode; Config Test Load uses `loadQwengineModel`. Earlier stuck-bar class: ISS-308/WARM1. No rebake.
- **Qwen Config/Advanced current values (ISS-350 / QWCFG1).** Config card fills empty fields from live ctx + Qwen4/qwengine defaults (`effective` / `effective_sources`); Advanced syncs when Config opens; KV labelled engine. No rebake.
- **Monitor ctx + tok/s under qwengine (ISS-351 / MONQWTOK1).** System Monitor falls back to `model.env` for context and gateway `last-engine-timings.json` for tok/s (OpenAI timings, else usage÷elapsed). MONQW1 was name-only. No rebake.
- **qwengine sticky Load/Reload (ISS-349 / QWMOD1).** Models footer `#activate` now calls `loadQwengineModel` (same as list Load / NInfer/Strata); Config Save syncs context into the Advanced slider. No rebake.
- **Agent Zero under qwengine (ISS-348 / A0QW1).** Models Load and Set-default (when weights exist) spawn `stickllm-agent sync-model` with the pin `model_id` (NInfer/Strata/GGUF parity). Under qwengine, A0 chat+util kwargs disable thinking so `content` is not empty (Direct Chat remaps via gateway; A0 hits `:8080` raw). Lab: `a0-qwen-diag.ps1` / `a0-qwen-hotfix.ps1`. No rebake.
- **qwengine weights via Models page only (ISS-347 / QWDEST1; items 51+53).** Download requires Models › Change… `dest` (never auto-writes / never invents a host SSD). Change… inventories runtime mounts (DATA, USB, SATA/NVMe, unmounted); DATA usable free subtracts 2 GiB A0 reserve; clear refuse if nothing fits. Experimental Model buttons redirect to Models. Set default without weights so Models lists Download rows. Pin `[model.*]` field **`engines`** (e.g. `engines = qwengine`) drives which catalog rows appear when qwengine is active — later compatible models are new pin entries only. Models page uses the same per-engine catalog swap as Strata/NInfer/llama (`applyActiveEngineCatalog` ← `status.*_catalog`). Lab-only pin script: `scripts/lab/qw-models-root-ssd.ps1`. No rebake.
- **A0 bake boot gate proposed (ISS-346 / A0BOOT1).** After staging the A0PRE1 seed, optional `a0_bake_boot_gate.sh` (enable `A0_BAKE_BOOT_GATE=1`) starts a temp dockerd on that data-root and refuses the bake unless `http://127.0.0.1:5099/` returns **200**. Default off until Nink GO. Chain RCA: `docs/A0-CHAIN-RCA-0.8.29.md`. No rebake.
- **A0 supervisord missing `/var/run` (ISS-345 / A0SUP1).** Lab 20:22: container exit=2 with `Error: The directory named as part of the path /var/run/supervisord.pid does not exist`. Entrypoint now ensures `/run`+`/var/run` (incl. under `/per`), sets `pidfile=/tmp/supervisord.pid`, and wraps `/usr/bin/supervisord` so mkdir runs immediately before the real binary. Lab start-only: `START_OK` / `a0_http=ok` (~20:27). No rebake.
- **A0 restart loop dumps container logs before exit (ISS-344 / A0EXIT1).** When the in-place restart loop gives up (or corrupt-graph break), `stickllm-agent` writes inspect + last 200 `docker logs` lines to the journal so post-mortem still has the traceback after the sock dies. Lab `a0-start-only.ps1` captures mid-wait `docker ps`/inspect/logs, dockerd journal, dmesg OOM, and RAM/engine processes. No rebake.
- **A0 free-space vs large DATA downloads (ISS-343 / A0SPACE1).** Before the Agent Zero free-space gate: delete `stickllm-docker.broken.*`; when the A0PRE1 seed is ready (`seed_ready()`), require 1 GiB headroom instead of the legacy 8 GiB unpack floor (hardlink attach, not install); error text points at pausing large downloads / Models › Change… to a host SSD (qwengine ~47 GB). No rebake.
- **qwengine Set-default misses already-downloaded weights (ISS-342 / QWLOC1).** Experimental model download now sticky-pins the models folder; Set-default / Load / status scan candidate roots (preferred, host SSD, DATA, last download dest) instead of only the current free-space pick. Low priority; no rebake.
- **A0 MiniLM absent on A/B IMG (ISS-341 / A0ML1).** Lab 17:26 `squashfs_minilm=NO` — A0PRE1 left MiniLM only on ISO9660. Lab repair ships bake-cache MiniLM (sha256-pinned) onto Data + `cache/hf`. Next bake: always squashfs+Data MiniLM; refuse if missing.
- **A0 smoke /bin/sh missing after reseed (ISS-340 / A0BIN1).** Diag 17:14 confirmed seed `diff_bin_symlink_to_dir=0` / `paths_bin_sh=0` with `usr/bin/sh→dash`. Lab repair restores usr-merge tops on seed then wipe graph; seed gate refuses missing `bin`→`usr/bin` (rebuild needs GO).
- **A0 post-reseed ready + lab diag (ISS-338 follow-on).** After corrupt-graph reseed, `a0_post_reseed_ready` re-runs ensure-seeded with dockerd up, waits for the local image tag, and **logs** smoke/`run_ref` failures (lab 16:53: reseed `ok:true` then quiet `exit 0`). Reseed JSON errors surfaced when stderr empty; wipe `volumes/` on in-place reseed; lab repair installs agent + wrapper, always wipes `stickllm-docker`. Read-only dump: `scripts/lab/a0-diag-readonly.ps1`.
- **Update Admin Break-glass panel (ISS-339 / UABG1).** Same confirmed USB seed path as update signing mints `grant.json` (actions + TTL), shows scp/`sudo -n … redeem` steps and the lab one-shot PS1, and appends a no-secrets grant log under `%LOCALAPPDATA%\StickLLM\`. Host tool only (no ISO bake).
- **Runtime A0 ensure/reseed recreates Docker device nodes (ISS-338 / A0DEV2).** `_copy_tree_small` no longer `copy2`s `volumes/backingFsBlockDev` / whiteouts (lab reseed `Errno 6` after A0SYM1). Uses `mknod` / `mkfifo` like bake A0DEV1.
- **A0 seed stage keeps overlay2/l shortlinks (ISS-337 / A0SYM1).** `copy_tree_preserving_hardlinks` now recreates symlink-to-dir entries that `os.walk` parks in `dirs` (Docker `overlay2/l/*`). Post-copy gate refuses empty/short `l/` vs source. Runtime `ensure_seeded` rebuilds missing shortlinks from each layer’s `link` file; empty `l/` counts as corrupt graph.
- **A0 seed stage recreates overlay whiteouts / block devices (ISS-336 / A0DEV1).** `copy_tree_preserving_hardlinks` no longer `copy2`s char/block nodes (bake 1/2 EPERM on `volumes/backingFsBlockDev` and overlay whiteouts). Uses `os.mknod` / `mkfifo`; A/B assemble docker run gets `--cap-add MKNOD`.
- **A0 seed stage preserves hardlinks (ISS-335 / A0HL1).** `a0_data_seed.stage` no longer uses `shutil.copytree` (which expanded overlay2 links ~8.6 GiB unique → ~55–59 GiB). Uses inode-map `os.link` copy + post-copy unique/path-sum gate; `build-ab-image.sh` re-checks. Units + Linux mke2fs proof script.
- **A0 pre-expanded on Data; 15 GiB budget; 32 GB min stick (ISS-330 / A0PRE1).** Assemble stages the fully expanded A0 seed tree (from pin squashfs `277fcf79…` / image `6eca4f31…`); refuse ceiling **15 GiB** (unique-inode bytes + manifest hash). When the expanded seed is present, the compressed `stickllm/agent-zero` tar.parts are **not** staged on Data (PREINSTALLED marker only). Boot binds `stickllm/a0-seed` and skips first-boot unpack/`docker load`. `DATA_FLASH_MIB` **14 GiB** (seed ~8.02 GiB + Spark ~4.08 GiB + ≥1 GiB headroom); IMG ~26.75 GiB. Bake/preflight refuse staged Data payload above Data−1 GiB. Flasher + firstboot refuse sticks under **32 GB**. Units: sizing, no-bundle-when-seed, seed 15 GiB+1 fail, flash min size.
- **Bake host preflight refuses missing cache (ISS-334 / PREFLIGHT1).** `scripts/preflight-bake.sh` checks Spark GGUF (Docker bind-mount, no junctions), Kokoro ONNX/voice cache, spaCy/whisper/minilm/agent-zero, A0 seed squashfs + `stickllm-a0-seed-work` volume, NVIDIA `.run` files with sha256 vs pin, Data flash ≥1 GiB headroom, free space, and (unless skipped) driver/add-on/A0 gates. Sets `MSYS_NO_PATHCONV` so Git Bash does not false-fail the Docker GGUF check. `build.sh` runs it first and refuses to start the container unless every line is green. Unit: `tests/test_preflight_bake.py`.
- **A0 Data seed reaches the A/B IMG (ISS-330 / A0PRE1 follow-through).** `build.sh` now forwards the bindable seed into the A/B assemble container (`A0_DATA_SEED_VOLUME` / `A0_DATA_SEED_DOCKER_PATH` for the ext4 Docker volume tree; host `$A0_DATA_SEED` still feeds the bake-host gate). Without this, the seed gate could pass while the IMG never staged `stickllm/a0-seed/`.
- **qwengine Models Download for missing weights (ISS-332 / QWLIST1, item 51).** When qwengine is default, Browse lists base and abliterated even if not installed (DFlash2 stays a sidecar, not a card). Download uses Models › Change… plus per-file free-space, then the regular `stickllm-download-model` path.
- **Engine Delete cleans models + .part (ISS-333 / QWENDEL1, item 55).** Confirm shows how much will be freed; Delete removes the engine install and `models/<engine>/` (including incomplete `.part` files).
- **R2 upload compression for A/B IMG (ISS-331 / UPLOADZ1).** `compress-image-for-upload.py` builds `.img.zst` + dual SHA256SUMS (decompressed flash digest + zst digest); `publish-downloads.py` uploads `.img.zst` / ISO only (never raw `.img`); `latest.json` carries `flash_digests`. Decompress on the PC before Rufus/`dd`.
- **Agent Zero pre-install on Data (ISS-330 / A0PRE1).** A0 on Data only (`STICKLLM_A0_SEED=0`). `build.sh` A0 Data-seed gate: pin `data_seed_sha256`/`bytes`/`url` must match the published blob; `$A0_DATA_SEED` tree `config_digest` must match the pin image id. Field Data packages signed with the **same Ed25519 update key** as OS updates (`a0_data_package_sign.py`). Seed build helper: `scripts/build-a0-data-seed.sh` (bake host / D:). Empty pin sha → bake refuse until seed is published.
- **Version stamp 0.8.29.** Default `STICKLLM_VERSION` / UI `stickllm.json` → 0.8.29; refuse list includes flashed v0.8.28 (do not overwrite).
- **Boot splash plain errors only (ISS-329 / BOOTCLEAN1, item 44).** Failed units map to short sentences (no `.service` names). NVIDIA line: ✓ + version when loaded; plain `! Graphics driver could not start` on real failure (no raw reason / Errno); silent when there is no NVIDIA PCI. No checkmark on not-loaded.
- **NVIDIA select no longer ETXTBSY-false-fails (ISS-328 / NVSEL1, item 43).** Activating stash modules skips identical `updates/dkms` .ko files and otherwise installs via sibling temp + atomic rename (unlink+rename if needed). `stickllm-nvidia-select.service` also runs Before=`systemd-udevd`.
- **qwengine Models entry + settings (ISS-327 / QWMOD1).** When qwengine is default, Models lists installed NVFP4 weights (`qwengine_catalog`); Load/Reload applies Context (`--ctx`, VRAM-capped); Advanced sampling + Config Thinking match other engines (top_k max 20).
- **Direct Chat top_k under qwengine (ISS-326 / QWTOPK1).** Gateway clamps UI `top_k` to qwengine’s [0,20] (default 40 was a 400 `invalid_request_error`).
- **System Monitor wrong name under qwengine (ISS-325 / MONQW1).** Set-default writes `model.env` with the pin label; monitor recognizes qwengine’s unit and never falls back to a leftover llama GGUF path for the Model card.
- **qwengine regular per-file download + stale .part heal (ISS-324 / QWDL1).** Model download uses `stickllm-download-model` per pinned file (safetensors/json/jinja, `HF_REVISION`, relative paths); drops the aggregate “need 46 GB” preflight; removes oversized legacy `.part` before retry.
- **qwengine download lockfile + running gate (ISS-323 / QWLOCK1).** Exclusive `/run/stickllm/qwengine-model-download.lock`; control sees `python3 …/stickllm-qwengine model-download` so a second kiosk/API start is refused.
- **Lab break-glass redeem over SSH (ISS-322 / BG2).** Test-mode sudoers (`stickllm.ssh` boots only) add NOPASSWD for `/usr/local/sbin/stickllm-break-glass` so `stickllm-test` can `sudo -n … redeem` a signed grant. Still no hotfix/ALL; release images still omit test-mode sudoers. In tree on `cursor/release-0.8.28` but **not in the flashed 0.8.28 lab ISO** until rebake/update.

## Unreleased (→ v0.8.28)

- **Lab break-glass redeem over SSH (ISS-322 / BG2).** Committed on release branch; bake target moved to v0.8.29 after 0.8.28 lab twin was already flashed (see Unreleased → v0.8.29).
- **Slow Agent Zero start no longer false-errors at health 94% (ISS-321 / A0SLOW1, item 38 A0).** Readiness default deadline 600 s; mid-watchdog attempt deadlines stay `starting` (retry message) instead of `error`; final error clears phase/progress. Startup-model wait soft 660 s / hard 900 s while the poller heartbeats, and ignores recoverable mid-watchdog error so restore does not record `a0_state=error` during a still-retrying start.
- **Legacy NVIDIA 580 autoselect (ISS-316 / LEG580, item 41).** Image bakes both 620.85.02 (R620, main; Turing+) and 580.119.02 (legacy; Maxwell/Pascal/Volta). Boot picks by PCI device id, falls back to the other set or CPU/Vulkan, and records `/run/stickllm/nvidia-driver.json`. About and bootstatus show which driver loaded. Freshness gate still enforces the main pin only; LEGACY_* is a recorded exception. Release notes: `docs/RELEASE-NOTES-0.8.28.md`. Not proven on Maxwell/Pascal/Volta hardware (lab: 3090 + RX 570). **Bake-1 fix:** drop unsupported `--library-path-prefix`; after dual install, snapshot/restore legacy prefix and reinstall main userspace so neither wipe wins; isolated proof `scripts/lib/nvidia-leg580-isolated-proof.sh`.
- **Break-glass signed grant (ISS-318 / BG1).** Nink can mint a short-lived Ed25519 token (`stickllm-break-glass-v1`) with the update signing seed; the stick verifies against baked `update-pubkey.json` (same canonical path as livepatch) and runs one allow-listed action: install `stickllm-qwengine.pin` (PINHF1 rules), run `stickllm-hotfix` from `/tmp/stickllm-hotfix`, or a time-boxed root shell (≤ remaining TTL, max 900 s). Lab ships empty `etc/stickllm/break-glass-enabled`; release default off (`stickllm.breakglass=1` or explicit flag). Helper `stickllm-break-glass`; signer `scripts/sign-break-glass.py --seed-file`. F10 unchanged. About shows `stick_id` (`/etc/machine-id`). See `docs/design/BREAK-GLASS-GRANT.md`.
- **stickllm-hotfix can install the qwengine pin (ISS-317 / PINHF1).** Staging `usr/local/lib/stickllm-qwengine.pin` under `/tmp/stickllm-hotfix/` now installs that file only (strict allow-list): backup under `/var/lib/stickllm/hotfix-pin-bak/<UTC>/`, content validation, atomic replace, sha256 check, printed rollback. Other `stickllm-*.pin` names and bad pin content are refused. Livepatch allow-list unchanged. **Baked into the next image — does not unlock already-flashed v0.8.27.** See `docs/QWENGINE.md`.
- **qwengine add-on pin filled + R2 published (ISS-313 / QW1 follow-through).** Per-arch tarballs on `updates.stickllm.com` with matching `bytes`/`sha256` in `stickllm-qwengine.pin` (local pin branch). Download still needs the filled pin in the running image.
- **Add-on publish gate (ADDON1).** `scripts/build.sh` fails the bake unless every engine/add-on pin artifact downloads and its sha256 matches the pin (empty sha256 = fail). Fixture tests: `tests/test_addon_publish_gate.py`.
- **llama.cpp pinned (LLAMA1).** `live-build/llama.cpp.pin` → commit `9a0a0c97b0614a1ac773eb3f7a5e36392bb3fea5`; CUDA/Vulkan/CPU clones check out that commit; stamp and `build-manifest.json` record `llama_cpp.commit`. Rebuild against CUDA 13.5.1 for driver 620.85.02.

## Unreleased (→ v0.8.27)

- **Known limits of v0.8.27 (release notes: `docs/RELEASE-NOTES-0.8.27.md`).** NVIDIA driver 620.85.02 drops Maxwell / Pascal / Volta GPUs (GTX 9xx / 10xx, TITAN V, V100); legacy 580 support is item 41 (ISS-316), later. The promote-to-prod ISO path is known-degraded and unproven (ISS-315); do not use it for stable. Removing old vault key files from an existing stick is opt-in (Secure my vaults, ISS-314); new vaults are clean by default.
- **Model-load bar no longer sticks after autoload (ISS-308 / WARM1, item 38).** The boot autoload killed its own warmup (oneshot unit cgroup), leaving `llama-warmup.json` at `waiting` and the footer at "Loading model…" forever. Warmup now runs as its own unit, polls llama `/health` up to 180 s (`STICKLLM_WARMUP_HEALTH_TIMEOUT`), then writes `ready`, or `error` with the reason. The model counts as loaded when `/health` is 200 and `/v1/models` lists it, whatever the warmup says; a warmup error is shown ("warmup failed" + toast), not a frozen bar.
- **NVIDIA driver 620.85.02 + CUDA 13.5 (ISS-309 / DRV1, item 37).** The bake pin moves from 575.57.08 to NVIDIA's current Linux production branch (R620, 620.85.02) and the llama.cpp CUDA build and its shipped `libcudart`/`libcublas` to CUDA 13.5.1 (image pinned by digest; a CUDA stamp forces a rebuild of old CUDA 12 libs). RX 570 / Vulkan and CPU paths unchanged. **620.85.02 drops Maxwell / Pascal / Volta NVIDIA GPUs (GTX 9xx / 10xx, TITAN V, V100):** NVIDIA keeps them on the legacy 580.xx branch, so on those boxes v0.8.27 loads no NVIDIA driver (Vulkan on another GPU or CPU only). Legacy 580 support is fix-list item 41 (ISS-316), in a later release. Not proven in a bake or on a stick yet.
- **Driver-freshness gate (ISS-310 / DRVGATE1, item 39).** `scripts/build.sh` refuses to start when the pinned driver is behind NVIDIA's latest Linux production branch, or when NVIDIA cannot be asked, unless `--allow-old-driver "<reason>"`; the result and reason ship in `etc/stickllm/build-manifest.json`. `--check-driver-only` for preflight. After the bake `scripts/check-nvidia-stamp.py` writes `bake-report.json` with driver/CUDA next to the IMG/ISO hashes. Update Admin shows the driver and refuses stable when it is behind without a reason. Self-test HW-10/HW-11 check nvidia-smi and the shipped CUDA runtime against the manifest.
- **qwengine, optional experimental engine (ISS-313 / QW1, item 40).** Settings → Experimental lists qwengine (CUDA 13, Qwen4-35B-A3B NVFP4) on NVIDIA sm_86 / sm_89 / sm_120a cards with ≥ 24 GB VRAM, driver ≥ 580 and ≥ 30 GiB RAM; otherwise greyed out with the reason. Add-on and weights are pinned by commit / revision and sha256 (`stickllm-qwengine.pin`), downloaded only on request, never in the base image; the user picks base or abliterated weights (~47 GB). The card is chosen in PCI bus order (`CUDA_DEVICE_ORDER=PCI_BUS_ID`). Any start or runtime failure switches back to llama.cpp and says so. `stickllm-qwengine selftest`. llama.cpp stays the default. Add-on tarball not published yet, so Download stays blocked. See `docs/QWENGINE.md`.
- **One passcode and one recovery phrase for every vault (ISS-311 / VKEY1, item 33).** Every vault carries a passcode slot and a phrase slot. New vaults get the existing phrase (no new phrase shown); v0.8.25 extra vaults gain the phrase slot after an unlock (add only; a v0.8.25 main vault asks for the phrase once). Settings → Recovery phrase: recover all vaults with the phrase and a new passcode, or make a new phrase; passcode change, recovery and new phrase change every vault or none, and a vault on an unplugged drive is finished when it is next attached. `stickllm-vaults recover | enroll-recovery | reset-phrase | migrate-recovery | verify-keys`, all with `--dry-run` where they change anything.
- **No vault key in plain text on the USB data partition (ISS-314 / VKEY2).** New vaults no longer write `vault.key` or `vault-meta/recovery.sha256` to STICKLLM-DATA; those files opened the main vault and the USB settings without the passcode. The USB settings partition takes the same recovery-phrase key as every vault, and Grow vault asks for the passcode. Older sticks change only when asked: Settings → Vault → **Secure my vaults** (shown after unlocking) checks first, confirms the passcode and the phrase open every vault, then removes the old key slots and deletes the two files, all or nothing. `stickllm-vaults secure-keys --dry-run`. Self-test VAULT-07/08/09.
- **Promote a tested lab image to the production key (ISS-312 / PROMO1, item 36).** `scripts/promote-to-prod.py` turns the exact hardware-tested lab bake into a production bake folder without a rebake: only `update-pubkey.json` (and for a release target the build-kind label and release marker) change, the squashfs is repacked with its own options, and file-by-file gates on the squashfs, ISO and IMG OS-A plus byte-identity outside OS-A refuse anything else. Offline container, no seed, no upload, no tag; signing stays in Update Admin. Runbook: `docs/UPDATE-SIGNING-KEY.md` section 8.
- **Promote: first real run fixes; ISO path fails safe (ISS-315 / PROMO2, item 36 follow-up).** The squashfs listing gate ignores directory sizes; `isolinux.bin` / `boot.cat` may change only in their LBA fields; a new ISO structure gate refuses a promoted ISO that lost Joliet, moved its session start, changed its GPT GUIDs or moved the EFI partition, which the xorriso replay repack does today, so every promotion is refused there until the ISO is rebuilt from the bake's recorded `mkisofs` command. `docs/UPDATE-SIGNING-KEY.md` section 8: ISO repack known-degraded and unproven, not for stable; input must be a lab-key image. Maintainer tooling only, no image change.

## Unreleased (→ v0.8.26; never baked — ships in v0.8.27)

- **Desktop Update Admin: Break-glass + Stick update channel (ISS-302 / UABG1 + LABURL1).** Break-glass panel mints grants with the same USB `read_seed` path as updates (`stickllm_break_glass` / `scripts/sign-break-glass.py`). Stick update channel panel runs `scripts/lab/stick-set-lab-update-url.ps1` (Show / Set lab / Set stable); F10 password typed in UI, temp file only, never logged. Host tool only (no ISO bake).
- **One update-signing process (ISS-297 / SIGN1).** Update Admin on `main` signs from the bake folder: ISO/IMG checked against `checksums/`, update slot taken from the ISO and required to equal OS-A of the IMG, seed required to be the key baked in the image, stable only for release builds, min-from always 0.8.16, signed bundle verified the way a stick does before any publish. The launcher runs its own checkout and refuses anything but a clean, current `main`. Docs: `docs/UPDATE-SHIP.md`, `docs/UPDATE-SIGNING-KEY.md`, `tools/update-admin/README.md`. A key file the page finds itself is shown and not read until the operator confirms that exact path.
- **Update Admin: live bake-folder check in step 2 (ISS-297 / UA4).** Step 2 now shows a live, read-only check of the entered bake folder (on load and whenever folder or version changes): green "Found: <IMG>, <ISO>" or a red line naming exactly what is missing; the old out/-tar error is gone from this flow. File existence only; no change to signing, guards, seed or network.
- **Seed copies wiped consistently (ISS-298 / SEEDWIPE1).** Agreed, not yet implemented: one zeroed buffer for the seed through signing; `/api/sign` stops keeping plain bytes.
- **Sign and publish progress (ISS-299 / SHIPPROG1).** Update Admin shows a progress bar and step list (bake check, build kind, sign, verify; upload tar with bytes sent, upload manifest, verify host) so a long upload does not look hung.
- **Build kind is explicit (ISS-302 / KIND1).** `scripts/build.sh --kind lab|release` is required (no default; the environment alone does not count) and goes into the build container; the bake prints the kind at start and end and fails unless the squashfs `etc/stickllm/build-kind` matches (`scripts/check-build-kind.py`). Update Admin shows the bake's kind and refuses stable unless it is `release`, on every signing path. v0.8.25 came out `lab` because the kind was never forwarded.
- **Bake container network (ISS-307 / NET1).** `STICKLLM_DOCKER_NETWORK=bridge` runs both bake containers on Docker's bridge network; default stays `host`; any other value is refused before docker runs. Added after the v0.8.26 lab-twin bake and its retry failed on Docker Desktop network timeouts.
- **publish-downloads guards (ISS-304 / DL2).** `--previous` required, only ISO + checksum files uploaded (an IMG fails before any upload), old versions pruned only with `--prune` after listing them and a typed `DELETE`.
- **F10 SSH dialog (ISS-305 / F10T1, item 35).** All three lines show (no blank line); title `stickllm-test@<LAN IP> SSH password`, or "no LAN IP yet".
- **First-boot black screen (ISS-306 / BOOT34, item 34).** UI reports boot only after a real paint; Agent Zero image load and dockerd run at idle IO priority after the desktop; Chromium restarts with `--disable-gpu` if the window has not painted 20 s after it appears; dark splash and loading page.
- **Lab stick 10.0.0.165 → lab update channel (stick config only, not an image change).** 2026-12-10 22:36 America/Toronto: stick on slot `a`, installed 0.8.18, trusts `prod-2026-12` (key bytes = `docs/update-pubkey.prod-2026-12.json`). Before: no active `update-url` (default stable; old `update-url.bak-lab-local-20261207062028` left untouched). Change: wrote `/mnt/stickllm-data/stickllm/update-url` = `https://updates.stickllm.com/v1/lab/manifest.json` (root, 0644). `stickllm-updater check` → available 0.8.25 (2983710720 bytes, "StickLLM 0.8.25 (lab)"); status still labels channel `stable` because the override is a URL, not `STICKLLM_UPDATE_CHANNEL`. Not installed; Nink starts the update test. Undo: remove that file.
- **Lab stick 10.0.0.165 is the designated lab test stick (Nink, 2026-12-10 22:59 America/Toronto).** Lab update 0.8.18 → 0.8.25 done from the kiosk: trial slot `b` 22:41, committed `b` 22:45 ("Update installed and confirmed"), still trusts `prod-2026-12`. The lab `update-url` override stays on purpose (no field way to clear it on 0.8.25: `stickllm-test` sudo is a fixed list and the kiosk Terminal has no sudo; attempted removal refused by sudo, nothing changed). The stick follows the lab channel until CHAN1 / ISS-300 ships.
- **Release tag rule (ISS-301 / TAG1).** Docs: tag only after the lab update test passes and Nink approves, on the commit stamped in the image (`stickllm.json` `commit`), after `git ls-remote --tags origin vX.Y.Z` is empty; never move or delete a pushed tag (RELEASE.md, BUILD-RUNBOOK.md, UPDATE-SHIP.md). `v0.8.25` stays on `c8c421b` (Nink). Guard script proposed, not written.
- **SSH user by version corrected:** `stickllm` up to v0.8.22, `stickllm-test` from v0.8.23 (UPDATE-SHIP.md, BOOT.md).
- **Update channel picker (ISS-300 / CHAN1).** Settings → Updates → Update channel (Production / Lab, lab asks to confirm). `stickllm-updater set-url --default | --channel lab|stable` writes one of two fixed URLs or removes the override; lab is refused on release builds unless booted in test mode. The kiosk switches through a fixed systemd unit (no sudo, no free-form URL); test-mode sudo gains the exact `channel` / `set-url` commands.

## Unreleased (→ v0.8.25)

Lab test bake on Nink's go (branch `cursor/v0825-vaults-boot-982b`; not main). Fix list items 24–32.

- **Several vaults, one passcode (ISS-288 / MVAULT1, item 24).** `stickllm-vaults`: add a vault as a LUKS2+ext4 file on a mounted drive you pick (typed ADD-VAULT), unlock/lock all together, per-vault wrong-passcode wipe, grow/move/delete, all-or-nothing passcode change across every vault and the USB settings (added key slots removed on any failure). Passcodes reach the tools on stdin or a pipe only; the `STICKLLM_VAULT_PASS` environment variable and the re-key temp file are gone.
- **Download or import into a vault (ISS-289 / VDL1, item 25).** Destination picker; `.partial` inside the vault then rename; locked vault = clear refusal, full vault = grow offer. GGUF import from a USB or folder; move-to-vault lists SSD and host models.
- **Big drives (ISS-290 / BIGDRV1, item 26).** Vault size capped by the host drive's free space (was 2000/500 GiB); STICKLLM-DATA grows only on the boot disk; a boot SSD over 512 GiB is accepted when the live medium names it.
- **MoE expert cache (ISS-291 / MOE1, item 27)** and **config card layout (ISS-292 / MCFG2, item 28).**
- **Boot regression (ISS-293 / BOOTREG1, item 29).** Non-blocking dialog close, KMS wait, software GL fallback, first-paint mark; `iommu=pt` / `amd_pstate=active` only on `tunetest`; Agent Zero starts after the desktop at idle I/O.
- **timesyncd ordering cycle (ISS-294 / TSYNC1, item 30).**
- **No blanket sudo (ISS-295 / SUDO10, item 31).**
- **Self-test gaps (ISS-296 / SELFTEST2, item 32).** New BOOT-07/08, KIOSK-07, UI-01/02, VAULT-01..03, DATA-01; fixed SUDO-06/09 and BOOT-03 judges.

## Unreleased (→ v0.8.24)

Lab test bake on Nink's go (PR #26 branch; not main). From the v0.8.23 stick tests and Nink's v0.8.24 fix list.

- **Test-mode sudo for the SSH user (ISS-272 / SUDO9, FIX 9).** Narrow NOPASSWD (systemctl restart/status `stickllm-*`, `stickllm-livepatch`) moves from kiosk `stickllm` to `stickllm-test` in `/etc/sudoers.d/stickllm-testmode` (sorts after `stickllm-ssh`); livepatch archives in `/home/stickllm-test/livepatch` (0700), opened without following symlinks.
- **F10 single dialog, no orphans (ISS-273 / F10LOCK, FIX 10).** Grant holds a non-blocking flock (second F10 focuses the open dialog); dialogs run in their own process group, killed on timeout/exit; `zenity --timeout=60`; desktop reload closes stray SSH dialogs.
- **F10 wording (ISS-274 / F10TXT, FIX 11).** Prompt field "Enter vault password"; result screen shows only the password, "Use within 5 minutes" and "SSH stays open 59 minutes".
- **A0 progress, not a false error (ISS-275 / A0PROG1, FIX 12).** "Status monitor stopped" only for a dead step-6 poller, never while an Agent Zero unit is activating; kiosk shows "Agent Zero installing…/starting… (step N of 6: name NN%)".
- **App agent on at boot (ISS-276 / AAGENT1, item 14; supersedes FIX 13).** Enabled by the bake hook; chat toggle still turns it off/on.
- **Measured speed in the health caption (ISS-277 / TOKS1, FIX 14).** "Prompt: ~X tok/s · Generation: ~Y tok/s" from the last real chat reply; the planner's "about N tok/s" guess is no longer shown there.
- **"Model defaults" button (ISS-278 / MDEF1).** Replaces "Qwen3.5 defaults"; fills sampling from the model file's own `general.sampling.*` values (Qwen3.5 recommendation for Qwen3.5 files without them; otherwise leaves the fields alone).
- **Loaded context on the Config card (ISS-279 / CTXSHOW1, item 12).** Requested vs loaded `n_ctx` from llama `/props`; `--fit` drop stated; `profile.toml` `ctx_size = 65536`.
- **Advanced panel merged (ISS-280 / ADVMERGE1, item 10).** Settings → Advanced removed; every setting on the Models page Model / GPUs / Config cards.
- **Sudoers hardening (ISS-281 / SUDOX1, security review).** Explicit unit list, no wildcards; kiosk `stickllm-hotfix` NOPASSWD removed.
- **Terminal-mode F10 + network (ISS-282 / TERMF10, item 13).** Line-mode TTY prompt under `bind -x`; `ssh stickllm-test@<LAN IP>` hint; `stickllm-net-up.service`.
- **Hidden GRUB self-test (ISS-283 / SELFTEST1, item 15).** GRUB `c` → `selftest`; baked `tools/selftest`; PASS/FAIL on screen, report on Data.
- **Safe mode removed (ISS-284 / NOSAFE1, item 16).**
- **Kernel parameters (ISS-285 / KPARAM1, items 17–18)** and **boot-time ttm sizing on AMD APUs (ISS-286 / TTM1).**
- **Livepatch integrity (ISS-287 / LPATCH2, items 2, 19–23).** sha256 + Ed25519 signature required; validate-first; create-only rollback; no stray backups; updater non-root error.

## Unreleased (→ v0.8.23 lab test bake)

Lab bake tip on `cursor/app-patches-dec8-gaps-982b` (Nink go 2026-12-10). `STICKLLM_BUILD_KIND=lab` — maintenance SSH / test-mode kept. Not a customer release image.

- **Dec 8 app-patch gaps (ISS-270 / APPATCH1).** Files delete `confirm:true`; Notepad `save_as` name string; Solitaire `none, so draw` + v8 new_game noop/`stuck`/worked example; CI `check_manual_refs` + `APP-PATCH-MANIFEST` bake gate; files-legacy adapter sync (no `window.confirm`); test-mode narrow NOPASSWD + `stickllm-livepatch` (`--list`/`--rollback`; Nink security sign-off 2026-12-10); F10 re-shows SSH password OSD above kiosk (60 s, never in API/logs).
- **ISS-099 gate false-positive after ISS-261 (ISS-271 / A0GATE1).** Pre-bake/smoke only forbid `local` inside the old background health subshell; no EOF scan when that subshell is gone.
- **Per-model config cards + hybrid KV planner (ISS-269 / MC1).** Hybrid attention KV + ctx-scaled buffer; mmproj VRAM only when GPU-offloaded. Models › Config: ctx/layers/KV/vision(CPU|GPU)/spec/sampling; persists in vault/USB `load-settings.json`; card › Advanced override › planner. Allowlist `--no-mmproj-offload` / sampling / ngram-mod; queue auto-advance; mmproj-F16 pairing; download name sanitize.
- **A0 startup hang failsafe (ISS-261–266).** Python readiness poller + ready unit (ISS-261 / closes root cause of ISS-199); watchdog retries (ISS-262); hang diagnostics + sitecustomize + local log-driver (ISS-263); offline HF env + cache mounts outside `/a0/usr` (ISS-264); F10/journal fixes (ISS-265); single clean start + prestart scan (ISS-266). Related: ISS-088, ISS-099.
- **F10 OSD via control API (ISS-267) + FIX 8 re-show.** Local `ssh_show_osd` (no secret in JSON); F10 / control re-shows above Chromium ~60 s; boot OSD kept.
- **Startup model after A0 (ISS-268).** Advanced Startup model + Load at startup; once per boot after A0 running.

## Unreleased (→ v0.8.22)

- **Maintenance SSH v5.2 follow-up (ISS-260).** Dedicated `stickllm-test` account; KexAlgorithms from `sshd -Q kex` (sntrup761 first on bookworm); PerSourceMaxStartups/NetBlockSize on; PerSourcePenalties if accepted.
- **Maintenance SSH v5.2 (ISS-260 / SSHv52).** No boot password; F10/console grant after vault passcode; EFF 5-word single-use grant; unified lock; release ignores stickllm.ssh. Acceptance matrix pending-on-stick.

- **A0 wipe parent gate first (ISS-259 / A0P1).** Parent-file status before any wipe; readable repos included; early full-wipe blocked; delete nothing on layer_parent_unreadable. Unit tests i–iii.

- **Lab bake+flash v0.8.22 (2026-12-09 America/Toronto).** Tip `79623f6` → ISO `89bcc16d…7508` / img `e907eb42…a353`; Lexar `21c4:0cd1` Disk 1 full readback OK. A/B stage hit transient Debian mirror timeout after green ISO; proved with `APT_MIRROR_OK` then finished A/B+CRED1 (no full bake 2). Stick software proof still pending.
- **Review of dda4346 (Grok).** L5-R: missing/empty/unreadable non-A0 layerdb `parent` → delete no A0 chains + `reflash_required:layer_parent_unreadable` (never fail open). No bake/flash/SSH redesign.
- **Review of 19bf111 (Grok).** L5 wipe keep is transitive (A0 ancestors of shared parents); clamp `0`→default 4096; Continue last-assistant proven under node. No bake/flash/SSH redesign.
- **Review of 2bf77b9 (Grok).** Wipe fail-safe L1–L5 (missing/empty/malformed repos, invalid non-A0 config/diff_ids, shared-parent keep); `reflash_required` via write-status; BUILD-RUNBOOK stale “proven” rows corrected; gateway `clamp_chat_max_tokens` shipped fn; Continue notice only on last assistant. No bake/flash/SSH redesign.
- **Review of 59f0301 (Grok).** Full A0 wipe keeps volumes/plugins; fail-safe wipe when repos/non-A0 config unreadable; bundle emits `diff_ids`; stick-proof plan in BUILD-RUNBOOK §12b (unit-proven, stick-unproven); chat default 4096 / clamp 8192 + `finish_reason=length` Continue notice. No bake/flash/SSH redesign.
- **Review of 51d6f65 (Grok).** SSH OSD stdin-only (no `/run/.../ssh-osd.msg`); install-lock before wipe on start/run; smoke-pending after load+sync (timeout never wipes next run); A0 wipe removes poisoned layerdb/overlay2 (full wipe if no non-A0); `Repositories` shape scrub; ui-boot.ready readiness F5; `a0_wipe_graph` releases dockerd holders (no `ensure_dockerd` in `||`); nits (dead `_ssh_password_local`, hide Copy/Paste, SHOWN only when dialog ran, `docker rm -f` between smoke retries). Behavioural tests; no bake/flash/SSH redesign.
- **Review of 7bafbb8 (Grok / TEST-RESULTS).** Keep A0 load marker through wipe+reload; check marker on `cmd_start`/`run`; fail overlay if any layer has 0-byte sh/bash/libc/ld; smoke uses `timeout env DOCKER_HOST="$(docker_bin)"` (not bash function); timeout retries without wipe; wipe A0 image only (not shared docker root / no `.broken` keep); restore dirty-page caps; on-screen do-not-unplug; F5 only if blank (never setup); SSH OSD via `--filename=` (no argv/env password), chmod 755, one launcher; strip Quantum unit BOM; disable SSH clipboard (screen only). Behavioural tests; no bake/flash.
- **v0.8.21 stick-test bugs (ISS-254–258 / A0L1, KIOSK1, SSHPW1, FBCH1, WIFI1).** A0 incomplete-load marker + graph wipe on interrupt/corrupt/smoke-fail, post-load `sync`/dirty_bytes, bake `a0_seed` nonempty `/bin/sh` gate; kiosk gateway wait + Chromium stderr log; SSH password removed from HTML/API inject (local OSD); FileBrowser Quantum no early `WorkingDirectory`; Wi-Fi psk confirmed vault + live NM only. Source only — no bake/flash.

## Unreleased (→ v0.8.20)

- **Remaining CHANGES (Nink 2026-12-08, America/Toronto).** StickLLM-owned Kokoro TTS on `127.0.0.1:8179` (ONNX, CPU; A0 Kokoro then Kitten as fallbacks); conversation/Talk mode re-arms mic after TTS; bottom-bar speaker picker (`wpctl` + settings persist); Quantum Files view-follow after agent acts; appagent bugs A–G (card repair, foundation/waste legality, multi-step refresh, empty refusal, last-result feedback); A0 pause cancels llama relay; vault/Documents mounted into A0; ONLYOFFICE `/oo/poll` bound to doc key. Aborted early bake-1 does **not** count toward the 2-bake budget.
- **Manuals + audio bake-in (Nink CHANGES-FOR-CURSOR, 2026-12-08).** PipeWire stack (`pipewire`/`pipewire-pulse`/`pipewire-alsa`/`wireplumber`/`alsa-utils`) with `stickllm-pipewire.service` before kiosk; WirePlumber priority rules; `~/.asoundrc` + pulse `client.conf`; browser-app `XDG_RUNTIME_DIR`; chat mic `deviceId` ideal (not exact). Whisper **ggml-base.en** (tiny kept as fallback). Kokoro-82M HF cache + spaCy `en_core_web_sm` wheel seeded from host cache (checksummed) into `/opt/stickllm/seed` and vault on A0 start. App manuals + solitaire/notepad/files adapters + A0 `SKILL.md`/`app_act` prompts baked; Files playable; A0 `max_tokens: 6144`; docs missing-image exits 0 + flock; vault design table 64→8/128→32/256→64/512→128. CRED1 cygpath (#20) + BUILD-RUNBOOK (#21) on tip.

## v0.8.19 — lab cycle (see Unreleased history below / NEXT-BAKE-FIXES)

Shipped lab bake artifacts under `E:\stickllm-v0819-out\v0.8.19\` (CRED1 host-path RCA accepted). Not a Drive golden rename.

## Prior unreleased notes rolled into v0.8.19 line

- **Bake gates after `.165` live-hotfix mistakes (ISS-250/IDX1, ISS-251/FBQ2, ISS-252/NVCP1).** (1) `check-desk-ui.sh` fails if `ui/index.html` is the Files page or lacks `app.js`/`desktop.js`. (2) `check-files-quantum.sh` requires Quantum binary + **enabled** `stickllm-filebrowser-quantum.service` + gateway `/apps/files`→`8088`; 0130 now `systemctl enable`s the unit. (3) `scripts/live-hotfix-stick.py` maps exact remote paths, sha-verifies after copy, optional served-title checks (no flat basename overwrite). (4) NVIDIA install skips self-`cp` when `.run` already in WORKDIR (bake1 failure). Wired into docker-build + smoke; unit tests cover pass/fail cases. Lab: desk index overwrite + Files without gateway/unit restored live on `.165`.
- **Strata context Reload actually changes --max-context (ISS-249 / CTX2).** Extends e043ca6 (Activate reload when the context slider changes) to Strata: same-model Load with a new ctx unloads and reloads with `context`/`contextChosen`, patches the run-config JSON, and writes both `STICKLLM_CTX` and `STICKLLM_CTX_SIZE`. Lab: slider/Load had only rewritten `model.env` while the engine stayed at 64K.
- **Strata download must not unload a running model (ISS-248 / SD1).** `experimental_strata_model_download` and activate’s register-via-install path refuse while any Strata instance is loaded (`unload_blocked`); switching models refuses unload during an in-flight generation; MTP Drafting reload defers until chat finishes. PLE/MTP badge downloads stay on HF enqueue (never Strata install). Lab: Compact install mid-Qwen4 chat ejected the model and blocked re-activate until the install job was cancelled.
- **Storage picker: hide StickLLM A/B system mounts + drop stale unplugs (ISS-246 / DRV1).** `vault_devices` no longer offers `STICKLLM-OSA`/`OSB`/`BT`/`SETTINGS`, `/var/lib/stickllm/*` (experimental bind), or ghost mounts under `/mnt/stickllm-host` whose `/dev/sdX` vanished; best-effort `umount -l` on stale host mounts. `mount-host` refuses those labels. UI filters the same. Lab repro: second stick + unplugged `sdc*` still listed as “Other mount”.
- **Storage targets + Files: hide StickLLM A/B mounts (ISS-246 / DRV1 follow-up).** `list_storage_targets` skipped only via vault `list_devices` earlier; wizard/API still listed `STICKLLM-OSA`/`OSB` under `/mnt/stickllm-host`. Filter those labels (and `/var/lib/stickllm/*`) in `storage_targets`; Files Quantum sources already skip the same. Lab `.167` hotfixed + control restarted. Sync `ui/app.js` ↔ overlay (MTP PLE) and UI picker belt filter.
- **Files / FileBrowser Quantum bake gate (ISS-247 / FBQ1).** v0.8.19 lab squash had **no** Quantum binary (`ConditionPathExists` skipped the unit → gateway `filebrowser_down`). Hook **fails** if pin missing; docker-build + smoke-iso require the binary; service accepts DATA hotfix copy; seed tolerates DATA-only; gateway retries connect ~4s while Quantum indexes; Files sources skip StickLLM OSA/OSB. Lab Lexar: binary hot-installed on `.167`.
- **NVIDIA bake gate: shipped-kernel module + Strata floor (ISS-245 / NVPIN1).** Bake fails unless `nvidia.ko` exists for the image’s shipped kernel **and** the installed/pinned driver is **≥ 575.51** (Strata cuda12). Hook, docker post-lb, and smoke-iso call `scripts/lib/nvidia_bake_gate.py`, which prints detected kernel + driver versions in the build log. Unit tests: pass at 575.57.08; fail at 550.x / missing module / missing version.
- **NVIDIA pin bake gate (ISS-245 / NVPIN1).** `live-build/nvidia-driver.pin` is committed; hook **fails the bake** if the pin is missing or `nvidia-smi` / `nvidia.ko` are absent after install; docker-build + smoke-iso verify the same. Lab **v0.8.19** flashed image had silently skipped the pin (`missing nvidia-driver.pin — leaving apt nvidia packages as-is`) and shipped **with no proprietary driver**.
- **KMS Local path (575).** Boot `nvidia-drm.modeset=1`; drop Debian `nvidia_drm→nvidia-current-drm` soft-aliases; never remount 0→1 under a painted console; fresh `modprobe` when the module is absent.
- **FileBrowser Quantum bake pin (Nink).** Fetch+verify upstream `v2.1.0-stable` (`linux-amd64-filebrowser`, sha256 `d63373fd…`) at bake time into `/usr/local/lib/stickllm/filebrowser-quantum/`; firstboot/seed copies to DATA; no fork/patch; Apache-2.0 NOTICE/LICENSE shipped beside the binary. HC1 trial-commit decision for this bake: **(1) leave as is** (model still required for `/health` 200; TRIAL1 kick stays).
- **PLE click also pulls MTP (Nink).** Strata Compact PLE badge one-click downloads PLE-Q8_0 (~20 GB) **and** `Qwen4-35B-A3B-MTP.strata` (~0.4 GB) to the same ML4 folder, combined free-space check, sequential queue labels, tooltip mentions both, and Drafting→MTP when the draft layer lands / on Load. llama.cpp GSQ ngram unchanged (draft-MTP uses the same ngram file — no separate companion). Download queue allows `.strata` companions. Lab-hotfixed on `10.0.0.165` (no bake).
- **PLE badge download (Nink).** No silent auto-download. Catalog `[[ple]]` flags Qwen4 GSQ ngram (~38 GB) and Strata Compact PLE-Q8_0 (~20 GB); Models list shows a **PLE** badge (vision-style). Click queues download to ML4 data location / beside weights with free-space check; Load refuses early with a plain message when flagged and missing. Unflagged models unchanged.
- **FileBrowser Quantum SSD browse + StickApp tunnel (Nink).** Not a deliberate deny: Quantum runs as root on rw exFAT; the toast `403: source name not found: SSD` was Quantum treating `/` in `SSD / Data drive` as a path split. Volume source is now `SSD Data drive` (slash-sanitized; hard excludes unchanged). Gateway decompresses Quantum gzip for StickApp mux, short-circuits `/api/events` SSE, and keeps `/apps/files` as the StickApp path (`/fb` alias). Lab-hotfixed on `10.0.0.165` (no bake).
- **FileBrowser Quantum at `/apps/files/` for StickApp (Nink).** StickApp hardcodes `/apps/files/` and only tunnels `/apps/*`. Quantum `baseURL` is `/apps/files`; gateway rewrites `/fb/` → `/apps/files`. Old UI at `/apps/files-legacy/`. Proxy user `stickllm` gets API/admin. Lab-hotfixed on `10.0.0.165` (no bake).
- **FileBrowser Quantum `/fb/` Host fix (Nink).** Gateway no longer sends `Host: 127.0.0.1:8088` to Quantum (that made og:url/cookies point at localhost and broke desktop/phone). Forwards the browser Host + `X-Forwarded-*`, strips Set-Cookie `Domain=`, and skips StickLLM CSP on Quantum HTML so Quantum's nonce CSP works. Lab-hotfixed on `10.0.0.165` (no bake).
- **FileBrowser Quantum pair-auth + dynamic sources (Nink).** No separate Quantum login: gateway checks StickLLM pair/apps-session, strips client `X-Forwarded-User`, sets it after auth, and proxies to Quantum on **127.0.0.1:8088** (password auth off; proxy auth on). Unpaired browser → redirect to `/` (pair/QR). Sources sync from ML4 data location + `/mnt/stickllm-host` USB mounts + **Vault when unlocked**. Unmodified upstream Quantum binary only (no fork/patches). Lab-hotfixed on `10.0.0.165` (no bake).
- **FileBrowser Quantum lab hot-test (Nink).** Hot-installed **v2.1.0-stable** on `10.0.0.165` (no bake, not in ISO yet): binary + config + DB under `/mnt/stickllm-data/stickllm/filebrowser-quantum/`. Earlier lab used LAN `:8088` + Quantum admin password — superseded by pair-auth above.
- **Files app manages SSD / Data location (Nink).** Drive switcher adds **Data models**, **Strata-data**, **Experimental**, **SSD / Data drive** (plus Agent Zero / Home / Vault / SSD apps). Browse with sizes; Delete with Yes/No confirm naming the item and size (no typed phrase). Vault / StickLink identity / settings / Docker / `/opt` / recycle-bin protected server-side. Gateway performs storage deletes as root (exFAT host mounts are not writable by `stickllm`). Settings › Storage keeps a thin **Open Files** pointer only. **Lab-hotfixed** on `10.0.0.165` (no bake).
- **Kiosk model loading (ISS-241 / ML1–ML7).** Exclude ngram/PLE from the picker; auto `--ple` on every load stage (incomplete `-00001-of-00002` OK with matching ngram); health/`model.env`/`argv_preview` show the real weights path; separate **data location** (downloads) from **model sources**; Strata downloads the `strata-q4-lite`/`strata-engine` CUDA pack + checksum, plain-words driver min (575.51), rebuild components from data location at boot; Advanced override allowlist + reset + auto-drop. **NVIDIA bake pin 575.57.08** (proprietary `.run` via `live-build/nvidia-driver.pin` + hook; meets Strata cuda12). **alesha-pro/Strata swap declined** — stay Niko1221 ([docs/STRATA-ALESHA-VS-NIKO.md](docs/STRATA-ALESHA-VS-NIKO.md)). Strata model download + install scratch (`Strata-data`) follow the ML4 data location (sibling folder); refuse with plain words if under ~22 GB free.
- **About false “Storage could not be expanded; Agent Zero not installed” (ISS-241 / FB1).** Sticky `grow.json` `failed` after retries stops re-checking even when DATA already fills the stick and Agent Zero is running; each boot republishes the About scare string. Queued for v0.8.19 (re-verify when already full; harden last-partition check). No stick hotfix yet.
- **Lab 128 GB stick: boot committed slot A (0.8.18 / prod-2026-12).** Was on slot B (SLOT-MANIFEST labelled 0.8.19, same squash); grubenv set to `slot=a`, lab local `update-url` moved aside, reboot verified. Both slots’ `update-pubkey.json` already `prod-2026-12` (lab-vs-prod key does not distinguish slots here).
- **One Check-for-updates place (ISS-242 / ULOC1).** Settings System and About both expose Check (same `updStart`). Recommend **About → Updates** as the only Check/Install/progress home; Settings → System keeps a link. Queued for v0.8.19.
- **Check result text (ISS-243 / USTAT1).** Replace idle “Current Version” with e.g. **`v0.8.18, up to date`**. Queued for v0.8.19.
- **Trial commit vs loaded model (ISS-240 / HC1) — open, awaiting Nink’s decision.** Facts: `os_commit` needs `/health` 200 (~8 min); gateway 503 without `llama_ok`; GRUB burns `tries_left` each trial boot then falls back to A. Options: leave as is / OS-services-only commit / keep model requirement but surface in UI. Do not implement until he chooses.
- **OS update progress bar stays live through Install (ISS-239 / UPB1).** In tree on `main` after #9; **not** in shipped v0.8.18 image — bake in v0.8.19.
- **Vault capacity-aware default (ISS-233 / VS3).** In tree on `main` after #9; **not** in shipped v0.8.18 image — bake in v0.8.19.

## v0.8.18 — 2026-12-07

Shipped bake commit **`71d8480`**. Download: `https://updates.stickllm.com/downloads/v0.8.18/StickLLM-v0.8.18-ab-source.iso` (sha **`4d44e3c2…b026`**); flash img sha **`859d2f47…`**. Tag `v0.8.18` on `71d8480`. **Not in this image:** VS3, UPB1 (later commits on `main`). Lab allow-relabel “0.8.19” was a **test only**.

- **v0.8.18 bake line.** Merged PR #9 to `main` (merge `2b65a93`); R2 `downloads/v0.8.18/` + `latest.json` published.
- **STG1 staging cleanup after Install (ISS-238).** `cleanup_staging()` removes `updates/staging/*.tar` after successful slot write.
- **SU2 Settings Install beside Check (ISS-230).** Settings → System shows **Download and install** when available/staged (same path as About).
- **VER2 refuse label≠squash at sign (ISS-231).** `make-update-bundle` / Update Admin / ship-update compare squash `stickllm.json` to signed version; lab `--allow-relabel` only.
- **Partial GPU offload + PLE/ngram + retry ladder (ISS-236 / PO1).** Probe ``-h`` for ``--fit`` → ``--fit on`` else planner ``-ngl``. Auto ``--ple`` + draft-MTP when ``ngram/*.gguf`` sits beside the model (Spark unchanged). Load-failure ladder + **full GPU** / **partial GPU** / **CPU** status.
- **Bake llama.cpp b13026+ (ISS-237 / LLAMA1).** Vulkan + CPU + CUDA overlay binaries from tag **b13026**; SONAME install copies newest three-part `.so` (avoids NTFS empty symlinks / stale `.1.0.0` GLIBC mismatch). Enables ``--fit on`` / ``--ple`` without Experimental hotfix.
- **Experimental llama.cpp Update did nothing (ISS-235 / LC2).** Lab: manual b13026 install path works; Update check/toast no-op still open (not blocking bake of LLAMA1).
- **Devices & Pairing cleanup (ISS-234 / DP1).** StickLink QR card at the top; LAN/Wi‑Fi pair card at the bottom. SSH password hidden until **View**; Settings font **13px**. Lab-hotfixed on `10.0.0.165`.
- **Vault recommend wording + capacity-aware default (ISS-233 / VS3).** Setup copy + USB Upgrade Review **v3** PDF: “Recommended Vault size to leave space for Models and Data.” Capacity default: **8 GiB** (USB ≤32 GiB), **16 GiB** (≤64 GiB), **32 GiB** (larger); picker stays 8/16/32. `storage_targets` exposes `stick_capacity_gb`. **Not in the already-flashed v0.8.18 image** — next bake / lab hotfix only.
- **OS slots 6 GiB each (ISS-232 / SLOT1).** `OS_MIB = 6 * 1024` in `stickllm_layout.py` (was 10 GiB). Flash image ~24.75 GiB. Existing 10 GiB sticks stay as-is; OTA cannot repartition. Bake in next image only.
- **ESP1 handoff for stock 0.8.17 (ISS-229).** Clean-boot proof: published 0.8.17 cannot finish Install (Errno 30 on ESP grubenv). Doc [docs/ESP1-HOTFIX-0.8.17.md](docs/ESP1-HOTFIX-0.8.17.md): one-time remount, 0.8.18 forward path, ISO/`downloads/` caveats, morning checklist. Fix in tree; **not** in published 0.8.17 tar.
- **Update Admin should refuse label≠OS content (ISS-231 / VER2).** Tooling next: before sign/publish, compare squash `stickllm.json` to the signed version (explicit lab relabel opt-in only). Read-only: lab 0.8.19 mismatch was SM1 retarget of 0.8.16-era bits, not UA3; stable 0.8.17 matches real bake (`932f541e…`).
- **ESP RO blocks trial grubenv after slot write (ISS-229 / ESP1).** `install()` remounts ESP `rw` when already mounted (in tree). Published stock 0.8.17 still broken until next update + one-time remount on the hop.
- **Roadmap: Settings Check vs About Install clarity (ISS-230 / SU2).** Docs only — one obvious Install where Check is / clear labels for next image.
- **SU1 hotfixed on lab stick 0.8.16 (ISS-224).** Enabled Settings → System Check for updates on `10.0.0.165` (overlay UI from `2e9eb03`); cleared stale lab update status so Check shows stable **0.8.17**.
- **Stick pointed at stable for UI update (ISS-220 / UPH1L).** Removed lab `update-url` on `10.0.0.165` (was running **0.8.16**); Check resolves stable **0.8.17** (sha `932f541e…`, prod-2026-12). Nink uses kiosk Check → Download and install; commit on healthy trial boot.
- **Update Admin override path updates step 2 banner (ISS-228 / UA3).** Advanced “Override update file path” re-inspects the tar (name/size/slot) or shows an error; Sign confirm shows source path + slot. Desktop relaunch picks up worktree fix.
- **Real 0.8.17 → stable via Update Admin (ISS-220 / UPH1L).** Prepared tar `E:\stickllm-v0817-out\update-0.8.17-unsigned\` (sha `c68d9416…`; Admin re-tars so published sha may differ). Nink prod-signs + publishes to **stable** in the panel; agent never touches seed. After publish: stick `10.0.0.165` → stable → check/install/trial/commit.
- **Roadmap (design only): version picker + GRUB brick risk (ISS-227 / VS1).** Future: let users choose which published version to install (incl. downgrade) via a channel versions list, signed per-version manifests, A/B one-slot install + fallback, min-from rules. Note: GRUB/ESP updates sit outside A/B protection — need verify-then-switch / fallback copy if ever done; reflash is last-resort recovery (data loss unless backed up), so GRUB changes should be rare and heavily tested. Docs only; not this bake.
- **Path L lab stick: Nink’s prod-signed labelled 0.8.19 via lab channel (ISS-220).** Restored his signed lab bundle; 0.8.17→labelled-0.8.19 install/trial/commit on `10.0.0.165` slot b; prod pubkey hotfixed after OS left lab key. Stable not published. **Hash/sig + mechanics PASS**; payload is the **0.8.16-era image he signed** (ISS-226), not a content upgrade.
- **No hardcoded/default passwords in shipped artefacts (ISS-225 / CRED1).** `scripts/check-release-creds.py` runs in `build.sh` (pre-bake overlay/GRUB + post-bake ISO). Per-boot Test/Terminal passwords OK; shipping menu 1 must not enable SSH.
- **Ship label vs OS content + trial model/health (ISS-226 / VER1 / TRIAL1).** Updater verifies signature + tar/slot hashes, not that squash `stickllm.json` matches the manifest label. Bake real **0.8.17** when shipping that version. Trial `os_commit` kicks Spark so `/health` can reach 200.
- **v0.8.17 bake (Nink-approved):** UPK1 prod key, SU1 Settings check (`2e9eb03`), STI-46 polish (WC1/VP1/CG1), PH1 BIP39 already in tree.
- **SSH test-password display (ISS-209 / PW1):** show exact `word1-…-word10` (lowercase BIP39, dashes, no spaces around them) at large kiosk font; READY/F10 match. Entropy unchanged (~110 bits); per-boot Test/Terminal only.
- **Settings → System Online check for updates works (ISS-224 / SU1).** Removed permanent Coming-soon stub on `#checkUpd`; same check path as About Updates (`2e9eb03`). Unrelated to lab `update-url` or an in-progress install.
- **Update Admin refuses stacked stale servers (ISS-223 / UA2).** Bat kills prior `:8765` listeners; server disables port reuse; UI explains a 404 as “old Update Admin still running.” Fixes Nink’s plain Python `http.server` 404 after the one-page UI landed.
- **Update Admin one-page ship UI (ISS-222 / UA1).** Default: auto-find USB key + newest OS tar, version must be higher than published, one **Sign and publish** with Yes/Cancel (stable). Lab channel hidden under Advanced. R2 multipart part retries (ConnectionReset/timeouts, 5 tries, 600s) in `scripts/lib/r2_s3.py`.
- **Existing-tar version bump rewrites SLOT-MANIFEST (ISS-221 / SM1).** Resign/copy no longer leaves SLOT-MANIFEST on the old version (stick install “different version” failure).
- **Lab update channel live + ship runbook (ISS-220 / UPH1L).** Lab-signed `0.8.17` on `https://updates.stickllm.com/v1/lab/`; `scripts/ship-update.py` + `docs/UPDATE-SHIP.md`; `publish-update.py --pubkey-file`. Lab stick Path L used `lab-2026-12` then returned to prod trust for USB signing tests. Stable still empty (needs Nink prod sign).
- **Remove `#wp1:` zero-identity Wi‑Fi pair (ISS-213 / WPX1).** Kiosk no longer mints WP1; `/api/lan-pair/offer` and `/claim` return 410 `wp1_removed`. StickLink `#sl1:` and F9 LAN code kept; device ID discovery kept. Lab stick hotfixed 2026-12-05.
- **Files open in a Browser window with URL bar; file read CSP allows same-origin framing (ISS-214 / FW1).** `files.js` uses `stickDesk.openBrowser` (app=false, same-origin `/api/files/read` or `/apps/docs/?open=`); gateway `frame-ancestors 'self'` on file read (fixes “127.0.0.1 refused to connect” from WinBox + `frame-ancestors 'none'`).
- **Welcome centre no longer dumps RX 580 / no-looping verified prose (ISS-215 / WC1).** Setup default-model card keeps Verified pill only.
- **Vault create progress includes keygen; 100% only when done (ISS-216 / VP1).** New `keygen` stage; percents rebalanced.
- **BIP39 vault phrases + SSH word phrase (ISS-217 / PH1).** BIP39 12-word recovery (~128-bit); Test-mode SSH uses 10 BIP39 words (~110-bit) with OCR fallback.
- **Production update public key baked + “Current Version” idle copy (ISS-218 / UPK1).** Overlay `prod-2026-12`; no-server / already-latest → Current Version.
- **Catalog pins audited + release-gate check (ISS-219 / CG1).** HF LFS 13/13 match; `scripts/check-catalog-pins.py`; release-key gate green.

## Unreleased notes carried from v0.8.16 (lab bake; not a public ship)

- **Lab bake 6 + Disk 3 flash (2026-12-05).** Lab-key `StickLLM-v0.8.16.img` SHA-256 `5aad02bc…9075` (commit `8cb9c69`); full write + SHA-256 read-back match on Lexar Disk 3 (…6940). Disk 2 (128 GB) untouched. Not a public ship (lab key; no R2/tag).
- **Test-mode SSH passwords are OCR-friendly (ISS-209 / PW1).** Lowercase alphabet without look-alikes; grouped `aaaa-bbbb-cccc-dddd`; READY/F10/kiosk show wide spaces for phone photos; copy keeps exact stored form.
- **Kiosk no longer sticks on “load failed” when llama actually loaded (ISS-211 / LF1).** Activate transport abort (BrokenPipe) no longer stamps sticky Load failed over a healthy Spark.
- **Public durable LAN device ID for `#wp1:` discovery (ISS-208 / DI1).** Stick mints `stk_…` once on DATA; public ping/info expose device id + LAN address; offer QR optional `D=` (V=1). Lab Phase1/2 + reboot accepted. iOS HTTPS→HTTP LAN failure tracked as ISS-207.
- **Planned next version (not this bake): Settings set-default + unlock autoload (ISS-212 / DM3, ISS-210 / DM2).** Design only.
- **Zero-identity StickApp Wi‑Fi pair via `#wp1:` (ISS-204 / WP1).** Kiosk **Wi‑Fi pair (no account)** mints a short-lived LAN offer; StickApp claims over HTTP with Chrome LNA (no StickLink identity/email/trial). Fixed kiosk validator that rejected valid `…/app/#wp1:C=…` URLs. Devices UI: one Wi‑Fi no-account button; StickLink internet pair is separate (ISS-200 `#sl1:` remint under StickLink). Kiosk states Wi‑Fi pairing is not encrypted and links to the free 30-day trial. StickApp parse still Nink. Spec `docs/WIFI-PAIR-WP1.md`.
- **A0 Office/Desktop canvas reaches container Xpra via host `/desktop/` (ISS-206 / VD1).** Gateway proxies `/desktop/*` (HTTP+WebSocket) to A0 `:5099` and skips embed HTML rewrite on virtual-desktop pages so the kiosk iframe no longer hits host `127.0.0.1` refuse/404.
- **A0 Office PPTX canvas + plugin-reload toast (ISS-205 / OF1).** Workdir Office docs default `0644`; desktop open skips Escape-after-fit; plugin reload toast no longer sticky-loops on `_office`/`_desktop` watchdog noise. Lab stick hotfixed (bind-mounts).
- **Settings System GPU driver is vendor-aware (ISS-202 / GL1).** AMD hosts no longer show raw `NVIDIA-SMI has failed…` as the driver string; use amdgpu/sysfs (or rocm-smi) and only accept version-shaped NVIDIA output.
- **Settings About llama.cpp build shows tag, commit, and backend (ISS-203 / LV1).** Loads the Experimental version source via file import (bare import failed on the stick), includes the baked commit, appends `· Vulkan`/`CUDA`/`CPU` from the running server breadcrumb.
- **Qwen3.5-4B Q4_K_M catalog SHA-256 pin updated to current Hugging Face LFS (ISS-201 / MH1).** Download hit hash mismatch because unsloth re-pushed the GGUF; pin `25082a7d…` → `00fe7986…`.
- **StickApp Wi‑Fi/LAN pair QR (ISS-200 / LP1, corrected).** Devices → **Pair phone (Wi‑Fi only)** mints the StickApp join URL (`stickllm.com/app/#sl1:…`), not a `#lanpair=` browser hash (StickApp rejects that). Remint still works after free-trial expiry for same-network direct pairing. StickApp unchanged.
- **Setup Load default model no longer blocks the wizard (ISS-195 / ML1).** Activate runs in the background so later steps continue while the model loads.
- **Stick DATA vault default is 8 GiB with an 8/16/32 picker (ISS-196 / VS2).** Matches CLI/PDF; host SSD stays 32 GiB sparse default.
- **Vault recovery phrase is not dropped when unlock races create (ISS-197 / VR1).** UI awaits the full setup RPC; control keeps a one-shot phrase for `setup_status`.
- **System monitor USB free prefers STICKLLM-DATA (ISS-198 / MON1).** No longer sums boot medium + Data + settings into a misleading "~27 GB free".
- **A/B partition image, first-boot Data grow, free-space gate, os-commit (ISS-181 / AB-LAYOUT).** New partitioned UEFI image `StickLLM-v0.8.16.img` (BOOT ESP, OS slots A and B, 256 MiB settings slot, Data grown once on first boot); GRUB slot/trial state machine; Agent Zero and Spark live in Data, loaded only after a verified grow and a passing free-space gate. Build: `STICKLLM_LAYOUT=ab` plus `scripts/lib/build-ab-image.sh`. Hybrid-ISO paths unchanged.
- **Real UEFI USB GRUB: empty `($osroot)` became "no server is specified" / "load the kernel first" (ISS-191 / USB1).** Menuentries must not call `linux`/`initrd` with an empty device; embedded GRUB retries the ESP file search. Lab stick follow-up in ISS-192.
- **GRUB finds the OS slot by `search --file /live/vmlinuz` only, not `search --label` (ISS-192 / USB2).** Label lookup misses GPT PARTLABELs and fails on late USB; relative `linux`/`initrd` like v0.8.15. Drive F rewritten from bake-5 with full read-back, then ESP hotfixed.
- **Lab flash must full SHA-256 read-back the written image range (ISS-193 / FLV1).** Layout-only checks missed corrupt OSA/DATA on Drive F. `flash-image-win.py` refuses `--no-verify`; runbook updated.
- **GRUB no longer `insmod sleep` on the ESP config (ISS-194 / USB3).** Bake-5 BOOTX64 omitted sleep; the failed insmod paused with "Press any key" and ate the menu timeout. Visible `timeout=10` menu; retries are repeated file search. Lab stick ESP hotfixed.
- **ISO downloads move to R2 (`updates.stickllm.com/downloads/`), N and N-1 only (ISS-190 / DL1).** `scripts/publish-downloads.py` publishes verified artefacts + `SHA256SUMS`, writes `downloads/latest.json`, verifies, then prunes older than N-1. Token path (not the secret): `C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt`. GitHub/website link swaps wait for Nink's ISO confirmation.
- **QEMU found one more first-boot grow fix before any flash: on a larger disk, preflight must not trust the stale GPT `lastlba` before `sgdisk -e` (ISS-189 / GRW2).** The grow decision now uses the real disk size from `lsblk`, so a 61.9 GB stick whose GPT header still reports the old 35.17 GB image end is grown instead of being mis-classified as already full. Unit test added for the stale-header-on-larger-disk case.
- **Rebake fixes found in QEMU/OVMF on the first v0.8.16 image (superseded, never flashed).** ISS-185: the FAT boot label `STICKLLM-BOOT` was truncated to 11 characters so GRUB could not find the boot partition; now `STICKLLM-BT`, GRUB searches by file, label limits are tested and read back at build time. ISS-186: the first-boot grow crashed on sfdisk's stderr warnings so Data never grew and Agent Zero never loaded; the parse now ignores tool chatter and fails cleanly. ISS-187: the setup wizard no longer shows a false "Not verified in the manifest." while the catalog loads. ISS-188: build gate, customer-bound images need `STICKLLM_BUILD_KIND=release` and the production update key; a lab-key bake needs `STICKLLM_ALLOW_LAB_KEY=1`.- **Check-for-updates with signed manifest, staged download, inactive-slot install, trial boot and rollback (ISS-183 / UPD1).** Ed25519, https only, user-initiated, About Updates block; lab public key only (D4 escalated).
- **Check-for-updates with signed manifest, staged download, inactive-slot install, trial boot and rollback (ISS-183 / UPD1).** Ed25519, https only, user-initiated, About Updates block; lab public key only (D4 escalated).
- **Finding (ISS-182 / UI1): the `ui/` twin lacked the ISS-179 context toast.** Twins restored and identical.
- **Update host is planned, not live: the updater says "No update server is available yet." (ISS-183 / UPD1, ISS-184 / UPH1).** Unreachable host, missing manifest or a non-manifest answer is idle (not an error), one attempt with a 60 s cooldown, never in the boot/grow/load path; the manifest URL is a single config value (env, `Data/stickllm/update-url`, baked `update-config.json`). Standing up `updates.stickllm.com` is an open follow-up outside this bake.
- **Production update public key recorded, NOT yet baked (ISS-184 / UPH1):** key id `prod-2026-12`, fingerprint `FFD9:3FE5:8FCC:C043:F3CA:7D99:A238:5452`, staged at `docs/update-pubkey.prod-2026-12.json`; the v0.8.16 build keeps the lab key until Nink approves a prod-key bake. Docs only; not in the ISO.
- **Production update-signing key tooling (ISS-184 / UPH1):** `scripts/make-update-key.py` generates the Ed25519 keypair offline (private seed to a folder Nink picks, never repo/OneDrive; prints only public key + fingerprint; refuses overwrite) and `docs/UPDATE-SIGNING-KEY.md` gives the steps (backup twice, baking the public key, rotation, lab key stays lab-only). Tooling only; not in the ISO.
- **ISS-180 / MTP1 is out of scope for v0.8.16.** The v0.8.15 git tag is local only and obsolete; do not push it.

- **Backlog, not v0.8.16 (ISS-180 / MTP1): Spark X2.6 MTP (multi-token prediction) custom llama.cpp build.** Logged for a later test only; MTP stays off and stock llama.cpp stays. Records the risks (separate binary, version pinning, About llama.cpp row, planner/KV assumptions) and a test plan (tokens/s vs stock on 8 GB and 24 GB, stability, Agent Zero loop test). Source of the custom build unconfirmed. Docs only.
- **Selected context is honoured whenever it fits the GPU; Vulkan cards are planned correctly (ISS-179 / CTX1).** A selected 44K loaded as 32K on an 8 GB RX 580: the slider offered a value the launcher always capped, Activate was blind on Vulkan, and the KV estimate for the sliding-window Spark X2.6 was 3.6x too high (measured 20.7 KB/token; 64K, 96K and 128K all fit). Now: Activate and the launcher plan on the Vulkan card, slider max equals the planner max, the effective context is written to `model.env`, and Activate returns requested vs applied with a reason (kiosk toast). Still capped when it genuinely does not fit. In tree + lab stick (runtime patch, not in any ISO).
- **v0.8.16 minimum stick size 64 GB with a pre-load free-space gate (ISS-178 / MIN1).** After the verified Data grow and before `docker load`, free Data space is checked against 11.4 GiB (loaded Agent Zero 8.01 GiB x 1.10 + 0.5 GiB runtime + 2 GiB headroom + model copy 0). If short, nothing is loaded, formatted or modified and the kiosk says the stick is too small, 32 GB is unsupported, 64 GB is the minimum, and how many GiB are missing. Docs only.
- **v0.8.16 sizing corrected to verified numbers (ISS-178 / SZ1).** The earlier "~11 GB Agent Zero Docker store" was the uncompressed size of the seed inside the OS squashfs, not USB usage. Measured on the lab stick: DATA 0.48 GiB used / 44.56 GiB free; Docker image 8.601 GB, container layer 443 MB; models 4.68 GB. 12 GiB is the flash-time Data size only: as flashed it holds the model plus the compressed Agent Zero seed (3.2 GB) plus overhead (about 7.6 GiB), which fits. First boot grows Data to the full stick, verifies the grow, and only then loads Agent Zero (8.6 GB loaded; 64 GB leaves about 18 GiB free). Acceptance is a boot test of that enforced ordering with hard failure or bounded retry if the grow fails. Remaining risk: ordering / grow failure on some sticks and the first-start load time. Docs only; unmeasured items listed in ISS-178.
- **Spark X2.6 4B Q8_0 is the new default model, replacing Qwen2.5-7B Instruct (ISS-177 / DM1).** Qwen2.5-7B looped in Agent Zero on 2026-12-04 (14+ browser tool calls, about 93% of context, no response). Spark X2.6 4B Q8_0 (`XHToken/Spark-X2.6-4B-GGUF`, Apache-2.0, 4.375 GB) passed Nink's tests on the 8 GB RX 580 and the 24 GB RTX 3090 (no Agent Zero looping, tool use and chat OK), so it is now the baked default and Qwen2.5-7B becomes an optional download. First-run setup now asks whether to load the model (name, size, **Verified** with what was verified, a note that it can be changed later in Settings; Skip or Load it). The Verified label shows in setup, the Models catalog, Settings and About and is driven by `verified*` fields in the model manifest, not hard coded; the ISO build fails if the default model is not verified. Runbook for future default changes: `docs/CHANGE-DEFAULT-MODEL.md`. Nink's decisions (2026-12-04): the baked Spark is offered on every card (larger tier model stays an optional download); **default and setup context is now 64K** (the ISS-179 planner still caps it: full 64K on 8 GB and up, capped to 32K on 4 and 6 GB, CPU-only default stays 32K); **Apache-2.0 attribution**: the verbatim licence text and a source note ship next to the model and in the UI (`THIRD_PARTY_NOTICES.md` has a Spark section, README and an About link point to it; the ISO build checks the licence hash); CPU fallback with this model runs very slowly and is not tested (known limitation). In tree, commit only; **not in any ISO, nothing flashed, lab stick unchanged**. Agent Zero loop guards / prompt limits: still not decided.
- **About's llama.cpp row shows "—" instead of the llama.cpp version (ISS-176 / AB1).** Found 2026-12-04 on the flashed v0.8.15 stick: Settings > Experimental shows `b12617`, About shows nothing. About runs `llama-server-cpu --version` without `LD_LIBRARY_PATH` and expects `version: <n> (<hash>)`; the CPU binary cannot load its library and prints a different format. Fix to bake: read the version from the same source as Experimental. Agreed, not implemented.
- **Stale resume token shows "phone reconnecting" with no QR after an identity change (ISS-174 / SR1).** Found 2026-12-04 on the lab to production switch: the peer treated the old session's `/run/stickllm/sticklink-resume.token` as a paired phone for the brand-new identity, registered it as a resume offer on production, and the kiosk showed "phone reconnecting" instead of a QR. Fix to bake: clear (or key to the device id) the resume token, bearer and join/remint state in `/run/stickllm` when the device identity changes or is newly enrolled.
- **v0.8.16 plan written (design only).** [`plans/v0.8.16-ab-layout-and-updates.md`](plans/v0.8.16-ab-layout-and-updates.md): A/B OS slots with a shared data partition, check-for-updates, and the queued fixes. No implementation or build until Nink approves.

Records (no ISO change):

- **Full production customer flow passed on the flashed v0.8.15 ISO (verification record, ISS-175 / PF1).** 2026-12-04 about 12:24 EST, stick `10.0.0.165` running `StickLLM-v0.8.15.iso` (kiosk Settings > About shows "StickLLM v0.8.15 (f4f7b0e)" from `/stickllm.json`, build `2026-12-04T07:44:59Z`; SHA-256 `2b355350…ab326b`) against production (`link.stickllm.com`, production StickApp, Worker `ea3b34c5`): email OTP, trial, QR, pairing, Work chat and Direct chat with voice and text all worked on the phone.
- **Lab stick 10.0.0.165 switched from the lab StickLink to production (ops change, no ISO, no code; ISS-173 / SW1).** 2026-12-04 12:13 EST. Lab identity/config backed up first (PC `out/backups/lab-identity-20261204T171152Z/` and `/var/lib/sticklink-backups/lab-20261204T171152Z/` on the stick, SHA-256 verified), then the lab endpoint file and the identity/trial/pairing files were moved aside from **both** `/var/lib/sticklink` and the USB data-partition mirrors (`/mnt/stickllm-data/sticklink-identity`, `/mnt/stickllm-data/sticklink`; the peer otherwise restores them on start). `methodc-peer` now resolves `https://link.stickllm.com` and waits for the kiosk email trial.
- **Lab StickApp: relay allowance explained, resume paused until reset (ISS-165 / RC1).** When the free-trial relay cap fires, the phone said only "Connection interrupted" and retried forever. The lab StickApp now explains it with the local reset time and a Try again button, and stops auto-retrying until the reset. Lab StickApp preview only (`lab/email-trial-stickapp` `c57a139`); not in any ISO and not in production StickApp.

## 0.8.15 — shipped (tag `v0.8.15` on `f4f7b0e`; `StickLLM-v0.8.15.iso`, SHA-256 `2b355350…ab326b`)

Flashed and read back OK 2026-12-04 03:28 ET; kiosk verified; full production customer flow passed 2026-12-04 (ISS-175).

- **Trial code email: Junk-folder hint (ISS-164 / TR4).** The code screen now says to check Junk or Spam if the email has not arrived within a minute, and that it comes from no-reply@mail.stickllm.com; the new-code message repeats it. In tree + lab stick -> bake (second stick only; no ISO).
- **Trial code email hint wording (ISS-164 / TR4 follow-up).** The code screen and the new-code message now say "Check your spam or junk folder ... then mark the email “Not junk”" and still name no-reply@mail.stickllm.com. In tree; not in any ISO, not yet on the lab stick.
- **Agent Zero repairs a missing `numpy` on start (ISS-158 follow-up).** The earlier offline-start guard only stopped `numpy` being removed; a stick that had already lost it stayed broken (`No module named 'numpy'`). Agent Zero now reinstalls it at start when the internet is reachable and says so in the log when it is not. In tree + lab stick -> bake (second stick repaired by hand; no ISO).
- **Wi-Fi is kept only in the vault (ISS-163 / WF2).** Before a vault exists the Wi-Fi name and password stay in memory only; when the vault is created or unlocked they move into it and are restored automatically after a reflash. Nothing is written to the USB data partition any more (old copies are moved into the vault and wiped). After unlocking with no network and no saved Wi-Fi, the normal Wi-Fi entry in Settings opens and saves into the vault.
- **Free trial by verified email replaces the USB-serial trial (ISS-162 / TR3).** "Start free 30-day trial" asks for an email, checks a 6-digit code and shows the normal StickLink QR. A trial survives dropped replies, reboots and reflashes, keeps its original end date, and shows clear messages for wrong or locked codes, cooldowns, the transfer limit and the remote data limit (direct connections keep working). The USB serial is no longer read. The StickLink service address is a config file on the stick (production by default; the lab Worker for testing, shown on screen as "Test service"). In tree → bake (offline tests pass; not on any stick yet; no ISO).
- **Lab sticks and the ISO carry the same fixes (ISS-161 / PX1).** The in-place patches made on the lab stick after `v0.8.13` are listed in ISSUES.md and reapplied to every lab stick, so nothing that fixed a problem exists only on one stick. The Wi-Fi-after-unlock report is checked in ISS-155: the saved-Wi-Fi fix is not in the `v0.8.13` ISO and needs one saved profile in the vault before it can restore. Agreed → implement.
- **Start a free 30-day trial with one click (ISS-159 / TR1).** The StickLink setup screen has a "Start free 30-day trial" button: it activates the trial for this USB stick and shows the normal StickLink QR. If the stick's serial cannot be read, nothing is sent and the screen says so; it also explains a trial already used, a trial that has ended, being offline (it starts by itself once online) and rate limiting. When the trial ends, remote access stops and the screen says "Free trial ended". In tree → next bake (version number open; not in the v0.8.14 lab ISO).
- **Free trial survives reboot and reflash (ISS-160 / TR2).** The StickLink identity (and trial) is kept on the USB data partition and restored on boot, so a reboot no longer loses the trial. Reflashing the same USB and starting the trial again takes the existing trial over without extending it; the screen says your trial is back and the phone scans the new QR. If the service asks us to wait, the stick retries by itself. In tree -> next bake (version number open).

## 0.8.15 — shipped (cont.): items first listed under Unreleased → v0.8.15

- **Agent Zero starts after the vault unlock, not at boot (ISS-170 / A0S1).** The unit is no longer enabled; unlock, Retry and the Ephemeral choice start it. Interim for ISS-167.
- **A reformat of an existing data partition can no longer happen at boot (ISS-171 / DA1).** `stickllm-usb-claim` leaves an unmountable `STICKLLM-DATA` alone and says so.
- **Agent Zero keys and tokens never touch the plain USB data partition (ISS-172 / A0K1).** The A0 container keeps no log on DATA, stray `.env`/`secrets.env`/`settings.json` in container layers are scrubbed before each start, and the persisted journal redacts API keys, tokens and Bearer values.

## 0.8.15 — shipped (cont.): carried from v0.8.14 (lab ISO v0.8.14 never flashed)

All of this shipped in `StickLLM-v0.8.15.iso`. (The lab ISO `StickLLM-v0.8.14.iso`, built from `f88f8a8`, SHA-256 `6e1b8c55…`, was never flashed; it superseded the unshipped `v0.8.13` lab ISO `89695700…`.) See [docs/NEXT-0.8.14.md](docs/NEXT-0.8.14.md), [docs/STICKAPP-MODE-KEYS-CONTRACT.md](docs/STICKAPP-MODE-KEYS-CONTRACT.md), and [docs/STICKAPP-STICK-CONTRACT.md](docs/STICKAPP-STICK-CONTRACT.md).
- **SECURITY: the saved Wi-Fi password was kept in plaintext on the USB data partition (ISS-166 / WF3).** In v0.8.13 and earlier the Wi-Fi name and password were written to `STICKLLM-DATA/network/` and restored at boot before the vault was unlocked. The fix is ISS-163 / WF2 (vault only; old copies moved into the vault and shredded); remaining gaps (scrub on lock, no password in command lines or the persisted journal) are listed in ISS-166. The v0.8.14 lab ISO built from `f88f8a8` does not contain WF2. Lab Test A (stock reboot) and Test B (hotfix reapplication) on `10.0.0.165` are recorded in the NEXT truth table. In tree → bake.
 **Gap closure after WF2 (source only):** the Wi-Fi password is passed to stickllm-wifi-apply over stdin (--pass-stdin), never in argv, and the 
mcli ... password fallback is removed; stickllm-journal-persist redacts Wi-Fi secrets before writing logs to the USB; a legacy plaintext copy on the data partition is moved to RAM and shredded at boot (stickllm-vault wifi-quarantine-legacy) instead of waiting for a vault unlock. Scrub-on-lock of the RAM profile is not implemented (open decision). The WF1 line below saying it restores into STICKLLM-DATA/network/ is superseded. **Must ship.**
- **NetworkManager no longer detaches Agent Zero's container network bridge on offline boots (ISS-157 / NM3).** Marked Docker/container virtual interfaces (`veth*`, `docker*`, `stickllm-a0`, `br-*`, `virbr*`, `cni*`, `podman*`) unmanaged in NetworkManager and restricted `stickllm-bootstatus` Ethernet auto-connect to physical NICs (`/sys/class/net/<dev>/device`), preventing `stickllm-ethernet` from hijacking Agent Zero's `veth` and dropping `:5099` (`503` / dead input). In tree → bake v0.8.14.
- **Design decision: Wi-Fi stays up when the vault is locked; credentials are RAM-only (ISS-166 / ISS-163 / WF2).** The Wi-Fi password lives only in RAM while the stick is powered (and in the encrypted vault once saved), never on the USB, and is gone at power-off. Locking the vault does not scrub the RAM NM profile or drop Wi-Fi; only a deliberate disable/forget removes it. Docs only. In tree → bake v0.8.14.
- **Wi-Fi keeps every saved network in the vault (ISS-168 / WF4).** One profile per network name, so connecting to another network adds a profile instead of replacing the only one; the same name updates its own profile. Live profiles stay RAM-only, nothing outside the vault, Wi-Fi stays up when locked. There is deliberately no forget/disable button (Nink: do it from the terminal). In tree (`5ad6900`) -> bake.
- **A wrong Wi-Fi password no longer wipes the working network (ISS-169 / WF5).** The new network is only saved to the vault after it connects; on failure the previous profile and the vault copy stay and the old network is brought back. A passphrase that is not 8-63 characters (or 64 hex digits) is refused before anything changes. Found when a wrong password took the lab stick offline. In tree (`5ad6900`) -> bake.
- **A0 container writable layer is on the unencrypted USB data partition (ISS-167 / A0W1, Medium hardening).** Lab audit found app code and metadata only, no user data; fix (read-only container or layer in the vault) and a re-audit after the first chat/tool run are queued. Not implemented. Agreed → implement.
- **Offline Agent Zero boot no longer strips `numpy` from `/opt/venv-a0` (ISS-158 / A0N1).** `stickllm-agent-entrypoint` now downloads the replacement `numpy` wheel before uninstalling existing versions, keeping `numpy` intact when offline. In tree → bake v0.8.14.
- **Wi-Fi credentials now persist in the encrypted vault and auto-restore on vault unlock after USB reflashes (ISS-155 / WF1).** `stickllm-wifi-apply` mirrors `stickllm-wifi.nmconnection` (0600) into `/var/lib/stickllm/vault/settings/network/` when unlocked, and `stickllm-vault` restores saved vault Wi-Fi profiles into NetworkManager + `STICKLLM-DATA/network/` and connects automatically on unlock (or backs up a manually entered pre-unlock profile without clobbering it). In tree → bake v0.8.14.
- **Agent Zero entrypoint SearXNG patch uses `$A0_PY` non-fatally (ISS-156 / A0E1).** Replaced bare `python3` under `set -eu` in `stickllm-agent-entrypoint` with `"$A0_PY" ... || true` so SearXNG engine patching can never abort container startup before `initialize.sh`. In tree → bake v0.8.14.
- **Direct Chat web search quality, hard timeouts, observability, and `<tool_call>` guard (ISS-154 / WS2).** Disabled `seznam` and `yahoo`, enabled `safe_search: 1`, and tightened SearXNG `request_timeout: 3.5` (`stickllm-agent-entrypoint`), enforced hard per-backend (4s) and total search+fetch budget (8s) timeouts in `stickllm-gateway`, added adult/off-language domain filtering across all backends and `fetch_url()`, added conversational query cleanup (normalizing iPhone curly apostrophes `’` and ASCII `'`, preserving contractions so `"What's"` strips cleanly instead of becoming `"What s"`, and stripping `[[...]]` client wrappers) + subject-swap follow-ups (`what about ottawa`) + Bing off-topic detection cascading to Bing News RSS and DuckDuckGo Lite + live Open-Meteo weather supplement and direct fallback, honored `stream_events: true` for SSE/`chat_meta` streaming, added a structured one-line per-search gateway journal summary (`query`, `engine`, `results`, `domains`, `fetch`, `search_ms`, `fetch_ms`, `ms`), upgraded the kiosk UI sources chip to show titles + URLs and an explicit `"Web search failed / no results"` notice, and added no-tools system-prompt discipline plus streaming/non-streaming `<tool_call>` intercept, one-shot search retry, and clean stripping. In tree → bake v0.8.14.
- **StickLink `StickWS.req()` preserves live `sess.frame` during WSS resume-token rotation (ISS-153 / SL3).** Prevents interleaved phone session frames from being dropped while `methodc_peer.py` waits on a control/resume reply on the signalling WebSocket. In tree → bake v0.8.14.
- **StickLink mux now logs every request it receives, including refused paths (ISS-152 / MX1).** `app_mux_bridge.py` logged nothing for a forbidden path (instant `403 forbidden path`) or a request that never finished, so Sun's "http timeout" could not be traced. Each `http_req` now logs `id`, method and path (no query) on arrival, forbidden paths log `-> 403`, and the reply lines carry the same `id=` plus status and milliseconds. Diagnostics only. In tree → bake v0.8.14.
- **Pairing QR is much easier for older phone cameras to read (ISS-151 / QR2).** The kiosk QR encoded a 215-char `?ws=&qr=` URL at ECC M (61 modules in 200 px, fractional pixels, thin margin). It now encodes `https://stickllm.com/app/#sl1:…` (153 chars, no `ws=`/percent-encoding; the deployed StickApp already reads it), drawn at ECC L with whole-pixel modules and a 4-module quiet zone (49 modules at 5 px). `SL_JOIN_QR_FORMAT=query` keeps the legacy form for older apps. Opt-in `SL_JOIN_QR_FORMAT=short` shows only `…/app/#p=<token>` (29 modules at 8 px) with the payload sealed on the signalling service; it needs worker CORS and a StickApp redeem (spec `docs/sticklink/SHORT-JOIN-LINK.md`) and stays off until both ship. In tree → bake v0.8.13.
- **Direct Chat web search works again (ISS-150 / WS1).** The old DuckDuckGo scrape got an HTTP 202 bot challenge, read it as "no results", and (with the Web chip forced On) rewrote the system prompt and user message on every turn. Search now tries Agent Zero's SearXNG first, then Bing, then DuckDuckGo; a DDG bot challenge is an explicit failure and every backend failure is journaled. Web mode `none` makes no request and `tor` routes through Tor. When search is unavailable the prompt and message are sent unchanged with `web: {used:false, unavailable:true, reason}`. The Web chip is now Auto / On / Off and defaults to Auto, so plain chat never searches. In tree + lab stick → bake v0.8.13 (not in the flashed `c1570328…` ISO).
- **"Create join key" no longer hangs when StickLink identity was never registered (ISS-149 / JK1).** `stickllm-sticklink-ensure-identity` hit its start limit while the Wi-Fi-only PC was still offline (limit made effective by ISS-137), leaving no `device.ids.json`; the peer crash-looped and Generate spun forever. The unit now retries indefinitely (`StartLimitIntervalSec=0`, `RestartSec=15`), the gateway kicks registration and reports "connect to the internet", the peer waits for identity, and the UI shows that message. Lab stick `10.0.0.165` was unstuck manually (reset-failed + restart); code not in the flashed `c1570328…` ISO.
- **Models list now refreshes itself after vault unlock, SSD select and setup (ISS-148 / MR1).** Previously the list stayed empty until "Refresh models" was clicked: the UI used a non-fresh refresh and `stickllm-control` only invalidated its 20 s GGUF index at the start of unlock / mode-switch actions (never for mounts). Control now invalidates before and after storage actions (plus `vault_mount` / `mount_host_partition`); the UI forces a fresh refresh at every such point. Not in the flashed `c1570328…` ISO.
- **RELEASE-BLOCKING: Setup Wizard missed an existing vault and offered a new 4 GiB one (ISS-147 / VF1).** `probeBootVault`, the storage step and the vault step read only the legacy `hits`/`exists` fields; `find-vault` answers `{ best, candidates }`. They now read `best`/`candidates` through shared `vaultFindList`/`vaultFindMatch` helpers (as Settings/Delete/Erase did in ISS-096), so an existing SSD vault routes to unlock. Not in the flashed `c1570328…` ISO.
- **RELEASE-BLOCKING: A0 never starts after a locked-vault boot (ISS-136 / BT1).** `prepare-portable` and `sync-model` use the ephemeral portable root while the vault is locked (no more crash-loop into systemd `start-limit-hit`); `stickllm-agent start` now runs `reset-failed` + `start` with a bounded retry so vault unlock always starts A0. A0 not starting has recurred across versions; new regression tests plus a hardware gate (locked boot, unlock after 60+ s, A0 healthy).
- **`stickllm-exp-engine` no longer crash-loops without a model; StartLimit moved to `[Unit]` (ISS-137 / BT2).** Serve exits 78 (clean stop) when no NInfer model exists; `StartLimit*` fixed in exp-engine and sticklink-ensure-identity (were ignored in `[Service]`).
- **A0 start-failure quick wins (ISS-139 … ISS-145 / BT4–BT10).** Locked boot assembles plugins and the open-app token from the ephemeral roots (no `vault locked` exit); vault unlock restarts an A0 running the ephemeral profile onto the vault profile; gateway/UI no longer gate A0 restart/install/open-app on vault state; Vault → Ephemeral locks the vault synchronously (without halting dockerd) before restarting A0; `stickllm-agent.service` is `Restart=on-failure`; `agent-status.json` is written atomically and gateway uses HTTP readiness instead of raw TCP `:5099`; overlay +x repair is sentinel-gated instead of a full walk each start. No supervisor redesign.
- **Strata flat engine tarball (ISS-146 / ST2).** Set default / component install now find Strata v0.2.24+ (engine 0.1.72) packs that extract flat into `extracted/`, as well as the old `strata-engine-*/` layout. Hotfixed on the lab stick 2026-12-03; not yet in an ISO.
- **Cheaper A0 start (ISS-138 / BT3).** `ensure_seeded()` no-ops when seed layers are already bound, chmod skips RO bind-mounts, `stickllm-agent.service` ordered after `stickllm-usb.service`.
- **Direct Chat restore + StickApp streaming/error contract (ISS-131 / DC1).** Restored Direct Chat on kiosk and StickLink (`stick_event` + chunked SSE); stick selects configured model; typed `unsupported` (501), `busy` (409), and `engine_unavailable` (503) errors; local-only Vault/Ephemeral with zero cloud fallback; mid-reply mode/lock cancellation + `session_mode` refresh; added `scripts/test-direct-chat-stream-lab.py`.
- **Mode state, Public confirmation, and Vault lock revocation (ISS-132 / SM5).** `/api/session-mode` and `stick_event` `session_mode` expose `state` (`pending`/`confirmed`), `allowed_transitions`, and `can_request_vault_unlock`; Public entry requires `confirm_public: true` (`409 confirmation_required`) and starts a fresh chat; LLM key validation blocked outside Public (`403 cloud_blocked_in_mode`); Vault lock cancels active Direct Chat, revokes issued attachments, and emits `stick_event` `vault_locked`.
- **Structured Agent Zero attachments + Range downloads (ISS-133 / AT1).** Agent Zero poll/chat responses and `/api/docs` register allowlisted generated files (`png`, `jpg`, `pdf`, `pptx`, `xlsx`, `csv`) with `file_id`, `display_name`, `file_type`, and `size`; `/api/files/attachments/<id>[/content]` serves chunked downloads and HTTP `Range` (`206`/`416`) with open-time mode and Vault-lock enforcement (`423`/`403`).
- **Read-only `/api/update/status` contract stub (ISS-134 / UP1).** `/api/pair/status` exposes `stick_version` and `api_capabilities`; `GET`/`HEAD /api/update/status` returns idle stub state and `UpdateStatusWatcher` emits `stick_event` `update_status`; write `/api/update/*` calls stay blocked over StickLink (`403 update_write_blocked`).
- **Move the vault to the SSD or the USB (ISS-130 / VM1).** Two choices only, run as a background job with progress and cancel. Logical copy with a passphrase re-test, atomic cutover with a crash-safe journal, existing destination vault backed up first, old blob kept as `.migrated-<ts>`. Passphrase on stdin only. No sync/merge/delete handling yet.
- **One mode control + popup; Ephemeral locks the vault (ISS-127 / MP1).** The status bar shows the active mode as one item; clicking opens one popup with Ephemeral / Vault / Public. Outside Public hosted keys are removed from Agent Zero and more cloud hosts are blocked at egress.
- **Settings > API keys, one central key store (ISS-128 / KY1).** Hosted-provider keys and tokens (xAI, Gemini, Claude, OpenAI, others, Hugging Face, GitHub, search) live in the vault only. The HF token field leaves the Models page; downloads, NInfer, Strata and Agent Zero read the same store.
- **Remote write-only keys + two-way mode sync (ISS-129 / KY2).** A paired phone or browser can set, replace or delete keys and sees only masked status; full values are kiosk-only. `stick_event` `session_mode` gains `vault_unlocked` and `source`; Vault requested while locked prompts the kiosk.

## 0.8.11 - hardware-confirmed (first-run setup completed, Agent Zero opened)

Must-bake from [docs/NEXT-0.8.11.md](docs/NEXT-0.8.11.md). **ISO** `ca22585b…` ([checksums/v0.8.11.sha256](checksums/v0.8.11.sha256)). Tag `v0.8.11` on `afd4ee8`.
- **Public / Vault / Ephemeral hardening (ISS-125 / PM2).** Single status-bar selector; UI shows the backend-confirmed mode; Public starts a fresh chat; cloud key controls only in Public; stick-side control + Agent Zero proxy refuse cloud key / validate / provider changes in Vault and Ephemeral (saved keys preserved).
- **Remote mode switching over StickLink (ISS-126 / RM1).** Paired phones can read/switch session mode via the mux (/api/session-mode) and receive Noise `stick_event` `session_mode` frames when the mode changes.
- **Pairing QR opens StickApp (ISS-124 / QR1).** The kiosk QR now encodes `https://stickllm.com/app/?ws=…&qr=sl1:…` (payload intact) instead of the legacy `link.stickllm.com/browser/agent_join.html` page.

- **HF token never echoed (ISS-123 / HF1).** The Models box is no longer pre-filled; `status` returns only whether a token is saved.
- **Strata/Ornith hidden under llama.cpp (ISS-122 / MS2).** Detection by path segment, family name and GGUF metadata, not just a `strata` folder.
- **Vault creation has hard deadlines (ISS-121 / VT3).** LUKS, mkfs and settings helpers time out; control kills the process group, removes the half-built blob and reports an error.
- **Wi‑Fi step advances after Join (ISS-120 / NM4).** Enter on a secured SSID goes to the password box; an online Join continues automatically without re-joining.
- **No Docker/virtual IP from fallbacks (ISS-119 / NM5).** `hostname -I` fallbacks removed; physical interfaces only.
- **Docker bridge no longer looks like a LAN cable (ISS-110 / NM2).** First-boot setup could say “Connected via Ethernet · 172.17.0.1” when there was no LAN because `docker0` was treated as the first global/Ethernet address. Network and LAN-IP detection now use physical interfaces only; Ethernet requires carrier.
- **Enter continues from the Wi‑Fi fields (ISS-111 / NM3).** Pressing Enter in the setup wizard Wi‑Fi SSID/password now clicks **Continue**; in Settings → Network it clicks **Join Wi‑Fi**.
- **Vault creation detects target filesystem, offers 4–8 GiB on exFAT, and shows live stage/progress (ISS-112 / VT2).** Detects `exfat`/`vfat`/non-sparse drives before allocating a vault blob so exFAT defaults to 4 GiB (with 4–8 GiB choice; 3 GiB max on FAT32) instead of forcing a 12–30+ minute 32 GiB physical zero-fill. Uses `mkfs.ext4 -E nodiscard,lazy_itable_init=1,lazy_journal_init=1`, reports live size/stage/byte progress without blocking kiosk polling, and surfaces clear errors with cleanup on failure.
- **System monitor live tok/s on llama.cpp b12617+ (ISS-118 / SM4).** llama.cpp `b12617` resets `/metrics` rate buckets on every scrape and only flushes `predicted_tokens_seconds` after a slot resets, causing System monitor to show `0 tok/s gen` while running models like Bonsai Q2_0. `stickllm_system.llama_live()` now computes live tok/s from active `/slots` `n_decoded` deltas during generation (with `n_decode_total` and cumulative counter fallbacks, plus `n_prompt_tokens` context usage), omits `0` rates when idle while keeping `last_gen_tok_s`, and `monitor.js` shows `Generating…` or `Idle · last X tok/s` / `Idle · — tok/s` instead of `0 tok/s`.
- **System monitor stays responsive during model downloads (ISS-117 / SM3).** `/api/system` now serves a non-blocking background `cached_snapshot()` with bounded-timeout TTL-cached `statvfs` and parallelized collectors so USB/SSD writeback cannot stall monitor polls; `monitor.js` uses single-flight chained `setTimeout` polling and preserves rendered cards across brief blips; `stickllm-download-model` runs `curl` under `ionice -c 2 -n 7` when available.
- **Models app auto-refreshes on download completion (ISS-116 / DL1).** Completed or failed downloads now immediately invalidate `stickllm-control`'s 20 s `gguf_index` cache (`status {refresh: true}` + automatic terminal invalidation), preserve `"moving"` progress, use single-flight download polling, force a fresh catalog fetch + re-render in both `app.js` copies, and match HF Browse hits to newly discovered local GGUF rows by filename.
- **Stale model-load error cleared on new Activate (ISS-115 / LE1).** Clicking another model after a failed load no longer keeps the old "GPU load failed" pill and toast. Activate clears the previous failure and `reset-failed`s the unit, failures are tied to the model that failed, and `ggml_cuda_init: found …` info lines are never shown as errors.
- **Experimental llama.cpp row: Update and Set default (ISS-114 / LC1).** Shows the baked build pin (b12617, 44c20b1c0, 2026-11-21) and the latest release; Update installs verified builds (CUDA + CPU fallback) and restarts `stickllm-llama`; no Delete.
- **Models list fixes (ISS-113 / MS1).** Strata hidden under llama.cpp, VRAM fit uses total VRAM, dense partial offload works, KV default q8_0, only PrismML PQ2_0 (not stock Q2_0/Q1_0 such as Bonsai Q2_0) and dflash stay cant_load, 4K/8K models are cant_load with a context reason, no 12 s `LD_PRELOAD` overhead, RAM staging for baked USB models.

## Unreleased (→ v0.8.10)

- **Failed Strata downloads can be deleted from the queue (ISS-109 / SG5).** A finished Inkling error stayed in the queue because Strata kept the job and Delete only cancelled a job that was still running.
- **Inkling download no longer unloads the loaded model (ISS-108 / SG4).** StickLLM refuses the download when the Inkling engine pack is not installed, instead of asking Strata to stop the model that is already running.
- **System monitor Strata tok/s (ISS-107 / SM2).** The 60 s spark reads Strata’s JSON `live.tok_s` instead of staying at peak 0 tok/s.
- **System monitor Strata service (ISS-106 / SM1).** The model card reads the engine that is actually serving :8080. Strata no longer shows “Service inactive” from the parked llama.cpp unit.
- **Experimental engine Delete and Update (ISS-105 / EU1).** Each engine row is Download, Set default, Update, and Delete. Delete requires typing `DELETE_ENGINE` and removes that engine (active engine falls back to llama.cpp). Update checks the latest GitHub release and downloads it when newer.
- **Strata Models list is Strata-only (ISS-104 / SG3).** With Strata active, Models shows only Strata catalog rows on this machine and Hugging Face hits for Ornith, Inkling, and Qwen3.6. Other GGUF stays under llama.cpp. Banner matches the NInfer notice.
- **System monitor network block (ISS-103 / NM1).** `/api/system` gains a `network` section and the monitor shows one tile per real interface: Wi-Fi signal (dBm / link quality), link state, IPv4, live down/up throughput with a 60 s sparkline, and error/drop counters.
- **Disable PCIe ASPM / PCI runtime PM at boot (ISS-102 / PM1).** All GRUB/ISOLINUX boot entries now add `pcie_aspm=off`; new early-boot helper `stickllm-pcie-pm` (`pcie_aspm policy=performance`, `mt7921e disable_aspm=Y`, `power/control=on` for all PCI + net devices) and `modprobe.d` (`options pcie_aspm policy=performance`, `options mt7921e disable_aspm=1`) harden MediaTek MT7921K / RZ608 power management on AMD 500-series boards (not yet proven to fix the hard lockups seen under sustained model downloads; ISS-102 stays open).
- **Strata Models tab wired to the Strata host (ISS-101 / SG2).** Models › Download / Load / Unload / Delete / progress now drive Strata's local host (`:47831`, `/api/native`) when Strata is the active engine; downloads land on the SSD `models/strata`; `:8080` health is honest (`no_model` / `loading` / `error`) with no stale-GGUF fallback. Strata only loads its own catalog models (not generic llama.cpp GGUFs); live Load/Unload E2E still to confirm before ship.
- **StickApp Open browser page (ISS-100 / BP1).** Kiosk keeps `/browser-pages/<token>/`; StickApp opens the exact `vault/Programs` file via `/api/files/read` (Programs saves chowned to `stickllm` so the files helper can read; no double `.html` on titled files). Vault locked → clear message; never invent a path.
- **A0 shebang BOM + health poller + ISO build/smoke gate (ISS-099 / AZ4).** Strip UTF-8 BOM from `stickllm-agent` (and hotfix bin installs) so systemd `ExecCondition=… image-ready` can exec; drop invalid `local` in the step-6 health subshell so status flips to `running` when `:5099` answers; add hard pre-bake (`docker-build-live.sh`) and post-build squashfs (`smoke-iso-verify.sh`) BOM/CRLF/shebang/`bash -n`/`py_compile`/A0 startup gates plus `tests/test_overlay_integrity_099.py` so Agent Zero startup regressions fail the build before any ISO is cut.
- **Vault create gateway timeout (ISS-098 / VT1).** Gateway `/api/control` budgets for `vault_setup` / `vault_create_file` / `vault_grow` / `vault_unlock` / `vault_attach` / `vault_use` raised to **1800s** (was default 180s); control setup/grow **1800s** (was 600s). Stops false UI “control error timed out” / BrokenPipe after a healthy LUKS create.
- **Vault create shrink + A0 SSD free-space (ISS-097 / VS1, AZS1).** Create size shrinks to free − reserve when under the 32 GiB default (hard refuse only when too small for a usable vault); no auto SPACE-OK past shortage. Move Agent Zero to SSD refuses up front when free space is insufficient.
- **Delete corrupt / present-locked vault (ISS-096).** `find-vault` lists non-LUKS `stickllm-vault.img`; Settings destroy + Setup erase can wipe damaged headers without passcode; healthy LUKS still requires pass + `DELETE_VAULT` / `ERASE_VAULT`. Bake in **v0.8.10** (v0.8.9 lab ISO already cut — not in that flash without rebuild).

## Unreleased (→ v0.8.9)

Must-bake checklist: [docs/NEXT-0.8.9.md](docs/NEXT-0.8.9.md).

- **Vault lock is ephemeral, not an A0/core hard gate (ISS-076).** StickLLM + Agent Zero run when the vault is locked (`/run/stickllm/a0-ephemeral`); unlock enables vault save, HF in settings, durable A0 chats. Removed `docker_may_start`/systemd ConditionPath/UI unlock hard gates.
- **Dual-USB A0 gate (ISS-074).** Boot stick + second-slot DATA/settings: vault unlock opens `STICKLLM-SETTINGS` on the DATA disk; UI honest when `settings_missing`.
- **Corrupt USB A0 graph (ISS-075).** Detect broken `stickllm-docker` on DATA (`/bin/bash` missing, dangling overlay links, create-shim); quarantine + reseed from ISO seed; smoke before run; UI “Agent image on DATA is damaged — repairing…”.
- **A0 step 6 hang (ISS-088).** Do not arm “step 6 of 6 / waiting for Agent Zero” until `docker run` succeeds; if `:5099` never answers, flip to honest `error` (not endless starting).
- **NInfer VRAM-ceiling warn (TU3 / follow-on ISS-072).** Activate returns `vram_warn` when NInfer ctx estimate is near GPU VRAM; UI toasts (host MemAvailable can still pass 128K while 3090/27B fails).
- **NInfer fit labels (ISS-082).** Models `fitOf()` no longer uses dense GGUF size+KV math for `.ninfer` rows — false **Partial** at 32K/64K on 3090 while 96K Load uses ~22.5 GB VRAM; show **Fits in VRAM** when the NInfer estimate fits.
- **About engine lines (ISS-083).** Settings → About shows **Default engine** (active on `:8080`) and **llama.cpp build** pin — no “Supported engines” list (Experimental must not look product-supported).
- **Model Info card (ISS-084).** Models rows get **Info** → popup with catalog/NInfer notes, fit/size/format, HF repo link when present, and Download or Load.
- **Retire golden v0.2.0.** Early/broken-days baseline is no longer “golden forever.” Rolling window is **N** = v0.8.8 / **N-1** = v0.8.7 only; remove `checksums/v0.2.sha256` and Drive golden ISO when present; docs/rules updated.
- **Docs currency (post-v0.8.8).** Front-door stamps aligned to **N=v0.8.8 / N-1=v0.8.7 / next=v0.8.9** (`BOOT`, `DEV-WORKFLOW`, `BUILD`, `DEBIAN13-EXPERIMENTAL`, `CONTRIBUTING`, `MODELS`, `APPS`, `FEATURES`, `MAINTAINER`); added `docs/README.md` index; marked `HOTFIX-AFTER-STICK-SWAP` historical.
- **Docs guides.** Added [docs/NINFER.md](docs/NINFER.md) (Set default → download → Load), [docs/USB-LAYOUT.md](docs/USB-LAYOUT.md) (one stick vs dual USB / ISS-074), [docs/RELEASE.md](docs/RELEASE.md) (ship cut checklist); fixed `VAULT.md` ship stamp.
- **Multi-device pairing roadmap (ISS-077).** Capture: up to **8** concurrent paired clients on one stick (phone / browser / AIKVM / speaker-mic; LAN + StickLink). Phase 1 = shared vault; Phase 2 = admin/roles / separate vaults (open). Not a v0.8.9 must-bake — FEATURES + NEXT Later.
- **Phone Chat / Work / A0 (ISS-078).** Chat = old StickLLM `/api/chat` UI; Work = today’s simplified A0 “Chat” renamed; A0 = full agent. **Chat can hand off to A0** (explicit Work/A0 / send-to-agent; soft suggest OK; silent auto-escalate later). Not a v0.8.9 must-bake.
- **Phone web client roadmap (ISS-079).** https://stickllm.com/app/ as StickDroid APK alternative (QR → connect → site); connection/timeout issues still open in lab.
- **Experimental future: Maya + Inkling 2 Mini (ISS-080).** Primary ref [alesha-pro/maya-inkling-mini](https://github.com/alesha-pro/maya-inkling-mini); engine [mw00/project-maya](https://github.com/mw00/project-maya) `maya-ik2` on **RTX 3090** (~125 plain / ~200 DSpark). Keep NInfer; Maya = Inkling-fast later. Not sfnx. Not a v0.8.9 must-bake.
- **Strata engine components + A0 :8080 bridge (ISS-092).** Set default installs/links the CUDA `strata-engine-*` pack into `/root/.local/share/strata/components` (pin) and starts **`stickllm-strata-openai`**, which publishes Strata’s private OpenAI port (often `:18500` + API key) on StickLLM `127.0.0.1:8080` so Agent Zero can list/chat after a model is loaded in the Strata UI. Honest Models Load refuse under Strata until full catalog parity.
- **Strata Models › Load when Strata is active (ISS-081).** Models Load / catalog activate under Strata → `experimental_strata_model_activate` (`--model-path` + exp-engine restart + existing `:8080` bridge). Builds on ISS-092 glue.
- **Remote App store (ISS-085).** Future: signed remote catalog so Apps can be added/removed/updated without rebake; baked seed + blocklist stay fail-closed. Today remains local HTML + pins. Not a v0.8.9 must-bake.
- **NInfer ram+usb double-write (ISS-086).** Stop fallocate of a StickLLM `{id}.ninfer.partial` beside NInfer’s real download (was ~2× size / ENOSPC / “32 GB of 16 GB”); progress uses max file size; USB drain prefers real `.ninfer` over stubs.
- **A0 first-start soft-fail survives initialize.sh (ISS-087).** Entrypoint patches framework deps + Local TTS soft-fails on **both** `/a0` and `/git/agent-zero` so the git→a0 copy cannot restore stock `uv pip` / spaCy network installs (was ~2×60s timeouts; not RAM/numpy). TTS marker is a Python comment; do not rewrite `plugins/**/hooks.py` (bare marker SyntaxError’d kokoro); stub `*tts*dependencies*` migrations. Soft-fail marker is a `#` comment; do not rewrite `plugins/*/hooks.py` (bare marker SyntaxError’d kokoro).
- **HF/community .ninfer ram+usb lock leftover (ISS-089).** `stickllm-download-model` accepts StickLLM ram stage dests; EXIT trap + Stop always release ISS-071 ram-busy; stale locks reclaim when the downloader is dead; no HF fallocate stub beside curl; USB drain ignores `*.stickllm.json` sidecars (was copying 368-byte fakes).
- **Orphan usb-drain blocks Load (ISS-090).** Stop/delete left `usb-drain.json` at `draining` with a dead pid so Load forever said wait until Saving to USB; reclaim stale drain, force-cancel on Stop, worker writes `cancelled` and never promotes incomplete `*.partial` to final.
- **Public mode + BYO keys (ISS-091).** Session mode **Public**; Vault/Ephemeral local-only with A0 provider force + egress cloud-LLM block; keys preserved in sidecar across switches; Public = fresh chat + pre-send cloud disclosure.
- **A0 open_file HTML JS (ISS-093).** `/browser-pages/` no longer appends StickLLM’s default `script-src 'self'` CSP on top of `BROWSER_PAGE_CSP` (intersected policies blocked inline scripts — Space Invaders painted but did not run). Lab hotfix on stick.
- **RAM download/cache opt-in (ISS-094).** ram+usb download landing and USB→RAM Load stage are **off by default** (SSD does not need them); Models settings checkbox to enable; **Clear RAM cache** frees unused `/dev/shm`/`/tmp` stage while keeping an actively loaded staged model.
- **StickApp secure file downloads (ISS-095 / FD1).** StickLink mux allowlists `/api/files` and treats `/api/files/read` like attachments (identity body, long timeout). StickApp turns A0 Markdown file links into clickable authenticated downloads (extends Closed ISS-064; does not reopen it).

## 0.8.8 - NInfer status/queue + RAM land + async USB + context guard

Must-bake from [docs/NEXT-0.8.8.md](docs/NEXT-0.8.8.md). **ISO** `c5aa2305…`.

- **NInfer false “loading Qwen2.5” (ISS-065).** Set default → NInfer no longer paints parked GGUF as loading; tray shows download or none until a `.ninfer` is Loaded.
- **NInfer false “Downloading Qwen2.5” (ISS-069).** Leftover GGUF `*.partial` no longer invents an active download over a live NInfer pull; Models shows the real NInfer job name.
- **Download to free RAM + USB persist (ISS-070).** When RAM allows, land downloads in tmpfs and keep a durable USB copy — avoid USB-at-100% on download then again on stage/Load. After RAM verify, Models treats the staged `.ninfer` as installed (Load) while USB copy finishes; UI says Saving to USB, not Download.
- **RAM spike guard (ISS-071).** After headroom check (`need + ~10 GiB`), reserve full tmpfs size (`fallocate`), soft-lock other heavy Load/stage during ram+usb download/Load, persist USB ASAP, then release.
- **Pipeline persist (ISS-073).** Async USB mirror during ram+usb download so HF→RAM runs full speed while USB drains in the background; download end ≈ USB caught up, then RAM→GPU. High-ctx Load stays blocked/warned until headroom is safe.
- **NInfer HF token (ISS-066).** Official NInfer profile downloads export the saved Models HF token (`HF_TOKEN` / hub / StickLLM) for **speed** and gated repos; UI no longer says catalog downloads need no token; Test verifies whoami.
- **Local timezone on first internet (ISS-067).** Clock sync leaves `Etc/UTC` by geolocating public IP on first uplink (persists IANA zone) — not hard-locked to Eastern or UTC; HTTP Date fallback if drift is large.
- **NInfer download Stop / Resume (ISS-068).** Downloads queue Stop / Resume / Delete work for NInfer profile pulls (same as GGUF); pause keeps the partial.
- **NInfer Context slider + Load guard (ISS-072).** Advanced Context under NInfer can move again (catalog `ctx_max` 128K); Load applies `--max-context`/`--kv-capacity` (≥32K). Presets no longer use llama KV VRAM fit for NInfer. Activate refuses while USB persist is busy or MemAvailable cannot cover KV(ctx)+headroom. Guard prefers an existing tmpfs stage so a USB `model_dir` hit does not double-count the file against MemAvailable (fixes false 64K refuse when 27B is already in `/dev/shm`). Refuse copy names **context too large** / try 32K — not a vague “not enough RAM” that sounds like Load is broken.

## 0.8.7 - USB→RAM stage + NInfer Load/HF + clock NTP

Must-bake from [docs/NEXT-0.8.7.md](docs/NEXT-0.8.7.md).

- **NTP on Wi‑Fi (ISS-047).** Wrong wall clock broke TLS (“could not connect to server”). `stickllm-clock-sync` runs after Wi‑Fi apply and on NetworkManager up; timesyncd no longer waits on masked `NetworkManager-wait-online`.
- **Power off confirm (ISS-048).** Start → Power off minimises native Browser/Terminal first and uses the in-desk confirm — `window.confirm` was hidden behind an open browser.
- **Setup Open now (ISS-049).** First-boot model step shows **Loading…** immediately instead of sitting idle until activate returns.
- **Experimental host persist (ISS-050).** NInfer / unlock prefs live on STICKLLM-DATA; same computer keeps them across reboot, a different computer gets llama.cpp defaults.
- **Downloads soft gate (ISS-051).** Under NInfer, GGUF/HF names (e.g. Inkling) and unlisted NInfer ids warn and continue — no hard `unknown NInfer model` refuse.
- **NInfer queue + Load parity (ISS-044/045/046).** Downloads queue shows NInfer jobs; **Load** wording; Running only when healthy; tray Loading %; A0 sync.
- **StickLink Pairing phone… (SL1).** QR gap no longer flashes “StickLink unavailable.”
- **Engine-scoped HF search (ISS-052).** NInfer search/pills do not present GGUF as NInfer.
- **USB→RAM stage (ISS-053).** Stage weights to `/tmp` or `/dev/shm` before Load (and after Download when RAM allows); status bar %; reclaim on Unload/pressure; never mlock. Reuse a complete staged copy in any tmpfs instead of starting a second USB copy.
- **NInfer 32K floor (ISS-054).** Serve `--max-context/--kv-capacity ≥32768`; A0 ctx 32768 (no silent 8K).
- **A0 id match (ISS-055).** Normalize `qwen36` ↔ `qwen3.6`; sync to live `/v1/models` id.
- **A0 LiteLLM bridge (ISS-056).** `172.30.0.1` + `--add-host host.docker.internal:host-gateway`.
- **A0 vision modalities (ISS-057).** Vision from `/v1/models`, not forced for every NInfer.
- **Context + Advanced for every engine (ISS-058).** Same Models tune panel under NInfer; Context → `--max-context`/`--kv-capacity` (≥32K); KV type greyed (llama-only); Chat sampling still applies; A0 follows live engine ctx.
- **NInfer HF search (ISS-059).** Browse searches Hugging Face for `.ninfer` (not only the 3 pinned Qwen download-model.sh ids); same trust/fit filters; Download + Load into shared models dir.
- **NInfer sticky Load (ISS-060).** Under NInfer, card Load / sticky Load call `experimental_ninfer_model_activate` (not llama `model_activate` → “unknown model”).
- **StickLink keepalive under load (ISS-061).** Method C ingest answers ping/pong immediately so heavy A0 page loads cannot starve the phone’s 90s pong watchdog (`sess lost: no pong path`).
- **A0 sync over StickLink (ISS-062).** Gateway rewrites served A0 sync/websocket JS: force `ws_webui` handlers, 20s handshake, process pushes while DEGRADED — no `NO_HANDLERS` / red sync. Not A0 fork.
- **Vision image shrink (ISS-063).** Attach-images extension downscales phone photos to JPEG ≤1280 before history inject; profile prompt: report vision failure once (no OCR loop).
- **A0 files on phone (ISS-064).** StickLink mux keeps attachment downloads identity-encoded (no gzip), 32 MiB body, 300s timeout for `download_work_dir_file`.

## 0.8.6 - Minesweeper open + A0 work Files + NInfer Models

Must-bake from [docs/NEXT-0.8.6.md](docs/NEXT-0.8.6.md) / carry from [docs/NEXT-0.8.5.md](docs/NEXT-0.8.5.md).

- **ISS-039:** Minesweeper / apps LAN open — per-id pair gate, apps-session await, iframe 401 retry, sequential script loader, `__stickllmMsReady` before onload.
- **ISS-040:** Files **Agent Zero** root → `vault/addons/agent-zero/work` (same as `/a0/usr/workdir`); default when vault unlocked.
- **ISS-041:** NInfer Set-default copy (download compatible model from Models; no hard-coded auto weight). Models catalog filters by active engine; `.ninfer` downloads land in the **same models dir** as GGUF; Activate selects the profile.
- **ISS-042:** `STICKLLM_ACTIVE_ENGINE_FILE` for active-engine.json path (env id no longer collides with path).
- **ISS-043:** Agent Zero utility naming — top-level `enable_thinking: false` for NInfer empty-content fix.
- Longer Experimental Set-default toast; toast duration floor for long notes.

## 0.8.5 - Vault erase + Agent Zero offline first-start

Must-bake from [docs/NEXT-0.8.5.md](docs/NEXT-0.8.5.md). Checklist: `C:\Users\peter\stickllm-hotfix-checklist-2026-11-22.md` §33–38 + prior punch list already in v0.8.4 tree.

- **ISS-037 Delete vault in setup.** Unlock/setup shows **Delete vault and start fresh** (corrupt/unreadable, after wrong password, and **Forgot password?**). Confirm checkbox only (no typed words). `vault_erase_setup` / `erase-setup` removes blob + header + `vault.key` + pointers after stopping dependents; logs reason (`corrupt` / `wrong_password` / `forgotten`) never passcodes. Then Create or **Skip**; `vault_skipped` stops unlock-only re-entry.
- **ISS-038 Agent Zero exec bits + offline start.** Chroot hook no longer `chmod 644` under `/opt/stickllm/docker` (that stripped overlay `+x` → exit 126). Re-assert seed `+x` + pyenv python check at bake. Entrypoint: bulk restore `+x`, framework deps warn-and-continue (no uv / no `restart_process`), Local TTS soft-fail, `the_listener` under `/usr/bin/python3`. `ensure_seeded` chmods DATA overlay2 after bind.
- Includes prior v0.8.4 batch (CUDA boot sonames, Method C keepalive, StickLink large-body mux, Terminal/vision/SSH/setup USB items from the stick-swap checklist).

## 0.8.4 - CUDA boot + Method C keepalive + mux

- **CUDA sonames at boot.** `ensure_cuda_sonames` in `stickllm-pick-gpus` so NVIDIA stays CUDA after flash.
- **Method C peer + keepalive** (`methodc-noise-keep-20261121.3`).
- **StickLink app-mux large POST bodies** (~250 KiB phone photos).

## 0.8.3 - Stick-swap punch list baked

See [docs/NEXT-0.8.3.md](docs/NEXT-0.8.3.md).  
**Stick-swap hotfix punch list:** [docs/HOTFIX-AFTER-STICK-SWAP.md](docs/HOTFIX-AFTER-STICK-SWAP.md)
(re-apply live-only fixes after flashing a clean v0.8.2 stick; these rows are in the v0.8.3 ISO).

- **Apps desk Terminal icon.** Desk/Apps icon next to Files opens a real Linux
  terminal on the stick (`stickllm-control terminal_open`: xfce4-terminal →
  kitty → xterm). Bake packages `xfce4-terminal` + `xterm`. Loopback UI only.
- **Terminal minimises to StickLLM bar.** Desk Terminal windows are tracked like
  Browser (`terminal_status` / `terminal_window`, WM_CLASS `stickllm-terminal-<id>`)
  so the StickLLM taskbar can minimise, restore, maximise, and close them.
- **XFCE Desktop Terminal launcher.** Trusted `~/Desktop/Terminal.desktop` for
  the kiosk user (planted by `stickllm-kiosk` / `stickllm-xfce-session` from
  `usr/local/share/stickllm/desktop/`). StickLLM web desk remains the on-screen
  desktop (no xfdesktop); the launcher is for Files / Desktop folder use.

- **`find_mmproj` family-name match.** Prefer mmproj whose family matches the model weights (Qwen3VL-8B ↔ matching projector). Stop picking the largest leftover VL-3B mmproj in the same folder. Qwen3-VL mmproj download fallback repos. Lab-hotfixed; needs bake confirmation.
- **Agent Zero `vision` follows active mmproj.** `stickllm_agent` was hardcoding `chat_model_vision: false` / preset `vision: false`, so A0 never sent images even when StickLLM chat + llama-server multimodal worked. Sync now reads `STICKLLM_MMPROJ` / `model.env` via `_model_vision()` / `_mmproj_path()` into `model_settings`, `preset_text`, and plugin `config.json`. Lab-hotfixed; needs bake confirmation.
- **Agent Zero auto-embeds phone/image attachments.** A0 kept uploads (e.g. StickDroid `39.jpg`) as filename-only attachments and answered “can’t analyze images” even with chat `vision: true`. `stickllm_apps` monologue_start hook `_20_stickllm_attach_images` injects `image_url` parts into history before the first LLM call so the VL llama endpoint sees the pixels.
- **Chat vision attach budget.** Fixed `IMAGE_TOKEN_ESTIMATE` so real photos are not dropped as oversized text tokens. Lab-hotfixed; needs bake confirmation.
- **Experimental UI copy cleanup.** Remove “3 November 2026” / Debian-13 scare wording from Experimental tab and offer notes; keep OS-major gating without scare copy. Lab: `out/_hotfix_exp_copy.py`.
- **SSH password paste into Terminal.** Devices / F10 **Copy** bridges the per-boot password onto stick X11 CLIPBOARD + PRIMARY (`xclip`). **Paste into Terminal** is one-click: same clipboard bridge, re-focus Terminal (browser click steals focus), **Ctrl+Shift+V**, then **Enter** — not `xdotool type --window` (VTE ignores XSendEvent). Clipboard path verifies the selection (do not treat a killed/timed-out `xclip` as success — that caused sudo **Sorry, try again.**). Paste prefers an existing/orphan Terminal after control restart. Desk WinBox focus yields native Terminal (`yieldNative`) because the kiosk window is `_NET_WM_STATE_BELOW`. Test/Terminal boots also get password-required `stickllm ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/stickllm-ssh` from bootstrap; helpers stay NOPASSWD). Bake `xclip`. Lab: `out/_hotfix_terminal_paste.py`.
- **Setup Storage: USB HDD / Choose a different drive.** First-boot `storage_targets` no longer skips `RM`/`HOTPLUG` disks, so external USB hard drives (lab Seagate / `STICKLLM-EXT`) appear as Mount targets alongside internal SSDs. Clearer labels, Refresh, Mount stays on the Storage step, vault step has **Choose a different drive**. Never formats. Lab: `out/_hotfix_setup_usb_storage.py`.
- **LAN browser desk open (A0 / Minesweeper).** Paired LAN clients single-click wall icons into WinBox on **that** browser (`needsLanPair` + `ensurePaired` / `primeAppsSession`); unpaired clicks toast pair instead of a blank 401 iframe. Cache-bust `?v=v083browser`. After flash: hard-refresh + pair. Lab: `out/_hotfix_browser_open_apps.py`.
- **Agent Zero first-start looked hung.** Fresh stick spent ~3 minutes before the Agent UI answered: entrypoint crash-looped on `/usr/bin/python3: Permission denied` while overlay/+x settled (bash was already executable so seed chmod was skipped), then first-run framework + spaCy downloads via egress before uvicorn. Entrypoint prefers `/opt/venv-a0/bin/python` with a short wait; seed exec check includes python; health step shows `a0-init.log` progress. Second open is fast. Lab: `out/_hotfix_a0_startup.py`.

## 0.8.2 - Experimental engines wired (NInfer / Strata Set default)
- **Set default / Use wired.** Confirm switches StickLLM chat, `/health`, and Agent Zero off llama.cpp onto downloaded **NInfer-all** or **Strata** on `127.0.0.1:8080` (`stickllm-exp-engine.service` + `stickllm-experimental-serve`). Extract multipart NInfer / AppImage Strata on switch. **Use llama.cpp** restores llama-server. Active engine persisted under `/var/lib/stickllm/experimental/active-engine.json`.
- **Installed engine detection.** Experimental status scans `/var/lib/stickllm/experimental/engines/<engine>/<tag>/` and marks offers Installed; UI shows Installed + Re-download + Set default.
- **Generic Experimental engine progress.** Strata / NInfer / future engines share one download progress path: background helper, `/run/stickllm/experimental-download.json`, shared progress bar.
- **Strata CUDA pack by driver.** Driver &lt; 580.65 → CUDA 12 engine; ≥ 580.65 → CUDA 13.
- **NInfer SHA family match.** Checksums bind to the selected archive family (sm70…), not the dual `12.9-13.4` SHA256SUMS file.
- **GPU unlock without git.** `clone_or_update` falls back to GitHub tarball via curl/tar; clear JSON errors. Bake adds `git`.
- **Vision catalog: drop weak VL-3B.** Removed `qwen25-vl-3b-q4km` (poor quality). Pin `qwen25-vl-7b-q4km` (Qwen2.5-VL-7B Instruct Q4_K_M + mmproj Q8_0) for ≥12 GB; 8 GB has no quality vision recommend @ 32K.
- **Prior hotfixes in bake.** CUDA soname/.so.1 links, experimental snapshot (no master_unlocks crash), email Network fields, Minesweeper board-tile + skin, A0 `/agent-zero/` + `setupBlocksAgent` + embed CSS, unlock UI errors, HF typo search, 32K floor refuse-if-unfit, download override policy, llama b12617/mmproj, firmware-mediatek.

## 0.8.1 - Experimental engines + model/load fixes
- **Agent Zero open on LAN / StickLink.** Paired desktop and StickLink clients open same-origin `/agent-zero/` (gateway → loopback `:5099`). Stop minting a `:5443` handoff on every Agent click — that port is not StickLink-muxed and needs a second cert trust on LAN. Desk “Open in new tab” stays on `/agent-zero/` too. Kiosk start path unchanged (seed/`docker-cli`/`+x`, MiniLM scipy skip, auto-start after vault unlock).
- **Paired desktop Open Agent Zero.** `afterPairSuccess` refreshes setup state; `setupBlocksAgent` allows A0 when vault is already open even if this browser never ran the wizard locally.
- **Minesweeper agent adapter.** `app_act` waits for the board lock, returns bounds/game-over/flag-before-start errors, supports `new_game` (beginner), and richer `app_state` (width/height/mines).
- **Delete vault → no stale unlock.** After vault delete (and on Settings reopen), UI re-probes for a real `stickllm-vault.img`; orphan `setup_complete` / localStorage no longer shows “A vault was found — enter passcode”. No blob → full setup automatically. Control `setup_status` only reports configured when the blob exists (or vault is unlocked); destroy clears orphan setup markers.
- **Experimental tab works for real (Cancel/Continue).** Strata + NInfer-all download via `stickllm-experimental-engine` (GitHub latest, SHA-256 verify, no default-engine swap). CMP unlock via cmpunlocker + RTX 3090 via Zagitta gpu-unlock 2.0 in `stickllm-experimental-unlock` (clone on-device; stock module backup/rollback; GRUB cmdline preserved except `gpu_unlock.targets=` / missing iommu). Per-card off-by-default; **no master unlock toggle**. No NVIDIA blobs in git.
- **GPU offer gating.** Detect PCI IDs; offer engines only for supported cards; locked CMP blocks engine offers until unlocked; NInfer Linux requires Debian 13; Windows asset plans catalogued.
- **llama.cpp b12617 + mmproj.** Bake ships upstream b12617 CUDA llama-server (vision/mmproj path); CUDA register shim rebuilt.
- **Vision override policy.** mmproj download may use `accept_unverified` (mmproj is never on the verified GGUF list); auto-trust companion when the parent GGUF is already on disk.
- **VL-3B catalog.** Optional `qwen25-vl-3b-q4km` (Qwen2.5-VL-3B Instruct Q4_K_M + mmproj Q8_0) for 8 GB @ 32K; not Open/probe default.
- **MoE / 32K floor.** Activate refuses instead of silently shrinking below the 32K context floor when VRAM cannot hold ≥32K + usable offload; MoE uses `-ngl 99` + `--n-cpu-moe` spill.
- **HF typo search.** Catalog / search-within fuzzy match (e.g. `lnkling` → Inkling) before and alongside HF results.
- **Download → Installed refresh.** After a successful download, Installed / Load lists refresh so the new GGUF appears without a reboot.
- **Free-space UI.** Settings shows DATA / host free space honestly (`data_free_gb`).
- **firmware-mediatek.** Explicit package for mt7921/mt7922/mt7925 Wi-Fi + BT on Debian 13.
- **A0 MiniLM skip.** One-shot embed preload probes scipy ABI first; skips cleanly when broken so boot does not hang on “memory model (MiniLM)” (entrypoint repairs before UI).
- **Still blocked for full CMP unlock on this bake:** proprietary `nvidia-kernel-dkms` (CMP needs nvidia-open + allowlisted driver). Live mixed-host unlock verify remains lab follow-up.

## 0.8.0 - Debian 13 + Experimental tab scaffolding
- **Debian 13 (trixie) fresh image.** Live-build targets `trixie` (not an in-place dist-upgrade). NInfer-all Linux packages need glibc 2.41 / Debian 13. Flash requires **full readback**.
- **Experimental tab (scaffolding).** Settings → Experimental: detect NVIDIA cards, offer Strata / NInfer-all when the card matches, CMP 170HX (`10de:20c2` 8 GB + `10de:2082` 10 GB) and RTX 3090 (`10de:2204`) unlock UI stubs with Cancel/Continue. No auto-install; unlock/download actions were stubs. No NVIDIA firmware / `.run` / patched `nvidia.ko` in the public tree.
- **NVIDIA driver.** Bake `nvidia-kernel-dkms` + userspace (trixie 550.x). Prefer open modules later — `nvidia-open-kernel-dkms` failed DKMS compile in the live-build chroot against 6.12.117+deb13.
- **Model load.** Baked default path is Qwen2.5-7B Instruct under `/opt/stickllm/models/appagent` (world-readable); fix `default-model.env` away from missing Qwen3.5-4B; `stickllm-pick-gpus` no longer captures CUDA/mktemp stderr into `cuda.env` filenames; ensure `stickllm-cuda-register.so` is mode 755. App-agent Advanced copy matches real autoload (7B, not 4B).
- **Wi-Fi wizard.** Setup wizard shows **Connected to …** (or waiting for uplink) after Join.
- **Outbound email help.** Clearer copy: turn on the toggle to show Email / Password (passkey) fields.
- **StickLink bake gaps (from live 0.7.8 Lexar).** Ship `stickllm-sticklink-enable` / `stop` / `pair-force` (sudoers had aliases, binaries missing). Method C peer: drop `Requires=` on ensure-identity oneshot; force multi-user wants symlink in chroot so the unit is not enabled-but-never-started. UI/gateway: if remint waits while peer is dead, clear stuck `remint.req` and show an error (no infinite Create-new-Key hang).
- **StickLink Always-On.** Method C peer / closed StickLink overlay from the 0.7.8 line remains in the bake (cp313 wheels for Python 3.13). StickDroid keep-pins APK and StickLink Worker cloud are **not** in the ISO.

## 0.7.8 - StickLink first-boot cloud provision + email vault creds
- **Peer never re-dialled a dead signalling WSS.** An Always-On session outlives its DataChannel, so after the phone dropped nothing read the stick's Worker socket. When that socket died (`ConnectionClosedError`, no close frame) the reader task ended unnoticed and the live-session loop spun on 1s timeouts **forever** — 2h with no reconnect attempt, kiosk and phone both stuck on *Reconnecting*, while the Worker had already retired the home. `StickWS.dead()` is now checked from every wait loop (mint, awaiting peer join, live session) and ends the session so the outer loop reconnects; the reader no longer swallows its close exception. The old check only ran when the WSS mux was active — i.e. never in this failure.
- **Silent resume offers now renew themselves.** The offer mailbox was 120s while its `resume.put` join URL lived 10 min, so a phone that woke late joined a dead mailbox; worse, on lapse the peer parked on "tap Refresh StickLink QR" (no QR is on screen) and Always-On could only recover via Generate. Mailbox and join URL now share 10 min (Worker `MBX_RESUME_EXP_S` 120→600, peer `METHODC_RESUME_EXP_SEC`), and lapse re-mints instead of parking. Resume opens skip the `pair.open` rate lock, so this costs no QR quota.
- **Build stamp was a lie.** `/etc/stickllm/methodc-build.env` had a UTF-8 BOM, so systemd dropped `METHODC_BUILD_STAMP` and the peer logged its in-code default. BOM stripped in the tree; `stickllm-hotfix` now installs `/etc/stickllm/*.env` and strips BOM/CRLF.
- **NTP.** Bake `systemd-timesyncd` + `network-online` drop-in — live images had no timesyncd (`NTP service: n/a`), so wall clock never synced after Wi-Fi.
- **4403 on stick WSS drop (Worker).** `onGone(stick)` was closing phone Always-On sockets with **4403 revoked**. Product rule is Disconnect/Generate/revoke only — transient stick offline now closes with **4001 stick-offline** (phone can resume). Peer: clear zombie/false-connected; stale `connected:true` after restart → resume mode.
- **Zombie WSS / false-connected.** After A0 plugin-install load the phone mux WSS can die (`SSL bad_record_mac` / `ConnectionClosed`) while the peer kept logging `keepalive: no pong` + `sess.frame idle` and left kiosk `connected:true`. Keepalive/send failures now `publish_reconnecting` and end the live session **without** `sess.revoke`, so Always-On resume can recover. Joining-until-DC gate remains.
- **Root cause (0.7.7).** Bake enabled `methodc-peer` with `SL_JOIN_PUBLIC_BASE` but never created `/var/lib/sticklink` device identity or registered `ak` in D1 — first Generate hit WSS/device **404**. A local-only `bootstrap-ids` hotfix made it worse (minted `dev`/`home` without cloud register).
- **First-boot.** `stickllm-sticklink-ensure-identity` (methodc-venv shebang) generates Ed25519 auth key and POSTs `ak` to `https://link.stickllm.com/v1/lab/device-provision` (Bearer `STICKLINK_LAB_PROVISION_TOKEN` from bake env → `/etc/stickllm/sticklink-factory.env`), then writes `device.ids.json` + seed before `methodc-peer` starts.
- **Bake.** Set `STICKLINK_LAB_PROVISION_TOKEN` on the build host; chroot hook 0110 writes factory env and enables the oneshot.
- **Remint storm.** Phone **scan/join must not mint**. Rate-limit path clears `remint.req`, sleeps the Worker `retry` (default 600s if `code:rate` omits it), then waits for Generate — no remint-during-backoff, no gateway queue of remint.req while locked. Resume reconnect backs off 2…30s (not 0.5s). `StickWS.req` raises `RateLimited` on err `code:rate`. Lab helper `stickllm-methodc-remint` (clear|status|wait-remint). Hotfix can stage `sticklink-factory.env`.

## 0.7.7 - StickLink remint UX + false-connected fix
- **Remint UX.** Closing / minting phases with short 2.5s session close; reconnecting state while phone sleeps.
- **Peer connected gate.** Defer "connected" until DataChannel is live; handshake timeout returns to reconnecting (not false-connected).
- **Always-On docs.** Worker/peer PSK v2 path documented in closed StickLink repo; ISO bakes matching peer overlay at build time.

## 0.7.2 - TEST (lab-assisted Method C preview; shipping tag pending HW)
- **Devices & Pairing StickLink QR.** Kiosk shows the StickLink phone join QR
  (cellular → Agent Zero), not the LAN address. Gateway
  `GET /api/pair/sticklink-join` + remint; `stickllm-sticklink-join-publish` writes
  `/run/stickllm/sticklink-join.json`.
- **Method C lab-assisted preview.** Rendezvous → WebRTC → Noise → app-mux DC.
  Join peer + trusted-approval lab grants remain on the lab host (not Phase 2).
  Known-good tag: `methodc-lte-accept-20261108.1`.
- **SearXNG.** Prefer Bing/Yahoo/Seznam/Wikipedia when Google/DDG/Brave CAPTCHA
  on shared egress.
- **Known / deferred:** ISS-033 LAN/desktop pairing broken (not fixed);
  ISS-034 lab repeated-Send automation timeout. No shipping tag until HW accept.

## 0.7.1 - StickLink deps bake
- **StickLink host deps.** Bake `python3-cryptography`, `python3-nacl`, and
  `python3-websockets` so `sticklinkd` can start. v0.7.0 shipped the StickLink
  overlay/config but the host Python was missing cryptography (`ModuleNotFoundError`
  on lab stick). Do not overwrite `StickLLM-v0.7.0.iso`.

## 0.6.12 - WIP (tree only — not baked/flashed)
- **Official Agent Zero logo.** Desktop / nav icon uses the Agent Zero A0 mark
  (from agent0ai/agent-zero); Discord approval from Jan Tomášek is filed at
  [docs/legal/AGENT-ZERO-LOGO.md](docs/legal/AGENT-ZERO-LOGO.md).
- **Browser home page.** Opening the desktop Browser lands on a local
  `http://127.0.0.1/browser-home.html` with the StickLLM logo and live Web mode
  (Internet / Tor / No internet) from `/api/web-mode`.
- **Tor no longer traps Wi-Fi / mode switching.** Tor used to set a system-wide
  Chromium SOCKS policy, so StickLLM Settings / Wi-Fi looked dead. Tor mode now
  installs a Chromium **PAC** (LAN/loopback DIRECT, else SOCKS5) because managed
  `ProxyMode=direct` overrode Browser `--proxy-server` and “what’s my IP” showed
  the real address. No-internet allowlist still includes private LAN StickLLM.
  Mode changes do not restart kiosk. `tor_ready` requires check.torproject.org
  `"IsTor": true`. Toggling Tor closes desktop Browser windows. Docs:
  [docs/WEB-MODE.md](docs/WEB-MODE.md).
- **Delete vault in Settings → Storage & Vault.** Pick a known location (SSD / USB
  DATA / …), enter the vault passcode, type **`DELETE_VAULT`**. Strong warning:
  erases your data with no backup. Reuses Lock teardown (stop A0, umount) then
  destroys only that `stickllm-vault.img` (never whole disks). Sibling `models/`,
  DATA models, USB settings LUKS / pairing survive; setup markers clear so
  create/attach can run again. Control: `vault_delete` → `stickllm-vault destroy`.
  Docs: [docs/VAULT.md](docs/VAULT.md).
- **Ephemeral Agent Zero chats stay off the vault.** `a0_chats_dir` / `stickllm-agent`
  previously bind-mounted `<vault>/chats/agent-zero` whenever a store was open,
  even with session mode Ephemeral (gateway StickLLM chat APIs already gated).
  Ephemeral now mounts `/run/stickllm/a0-chats` (tmpfs); Vault mode mounts the
  encrypted store. Mode switch try-restarts A0 to remount; Lock vault still stops
  A0 cleanly. Docs: [docs/CHATS.md](docs/CHATS.md), [docs/VAULT.md](docs/VAULT.md).

## 0.6.11 - 2026-11-07
- **Kiosk mic/camera: no Allow prompt.** Stick Chromium enterprise policy
  `AudioCaptureAllowedUrls` / `VideoCaptureAllowedUrls` (`stickllm-media.json`,
  refreshed at kiosk start for loopback + this stick’s LAN/pair IPs) auto-grants
  capture for StickLLM origins. Remote phone/PC browsers still need HTTPS + a
  normal user Allow. Docs: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).
  `stickllm-hotfix` now installs `etc/chromium/policies/managed/stickllm-*.json`.
- **Web mode (Internet / Tor / No internet) for the stick browser.** Taskbar **Web** (next to Vault) and Settings → Network choose the mode. **Internet** = normal Chromium uplink; **Tor** starts on-demand `tor.service` and points stick Chromium at `socks5://127.0.0.1:9050`; **No internet** URL-blocklists the public web while loopback StickLLM still works. Mode persists under `/var/lib/stickllm/web-mode.json` (and the USB settings partition when mounted); `stickllm-web-mode.service` reapplies at boot.
- **Honest remote-client scope.** Web/Tor/No-internet applies to the **stick kiosk browser** and stick-local Chromium (plus stick-origin web lookup/fetch). Paired LAN browsers keep their own network — the UI says so; StickLLM does not pretend to Tor-proxy a phone or PC browser.
- Package `tor` on the image; Tor is disabled at boot and only started while Web mode is Tor. CLI: `stickllm-web-mode status|set|apply`. Docs: [docs/WEB-MODE.md](docs/WEB-MODE.md).

## 0.6.10 - 2026-11-07
- **Root-cause fix for “Agent Zero shows 127.0.0.1 refused to connect” on first open.** `/api/agent/status` derived `running` from a bare TCP connect to `127.0.0.1:5099`. The container publishes that port through `docker-proxy`, which binds and accepts it the moment the container is created — about **55 s** before Agent Zero itself starts answering. For that whole window the gateway reported `state=running, running=true` while `/agent-zero/` returned 502 and `http://127.0.0.1:5099/` reset the connection, so the UI said “Agent Zero is ready”, embedded a dead endpoint, and Chromium painted the refused-to-connect page until the user reloaded the desktop. `running` now requires a real HTTP reply from A0 (`_agent_http_ready`, short-cached); the `/agent-zero/` proxy uses the same gate and returns a clean 503 “Agent Zero is not running yet” while starting. Measured in QEMU `E:\stickllm-vm\v068`: 52 contradictory samples before, **0 after**; the panel now shows “Agent Zero is starting…” and swaps itself to the live embed.
- **USB settings could deadlock Agent Zero permanently.** `stickllm-usb-settings open` / `open-or-init` assumed the LUKS mapper was closed. After an interrupted unlock the mapping survives with nothing mounted, so every retry died on “Device stickllm-settings already exists” and the agent sat at `settings_missing` with no way back short of a manual `cryptsetup close`. The open paths now adopt a live mapping that already backs the same partition (and drop one that backs a different partition). `open-or-init` also finishes an init where `luksFormat` succeeded but `mkfs` never ran — previously an unrecoverable “bad superblock” on every unlock. Formatting still requires `STICKLLM_SETTINGS_INIT=1`, i.e. the vault already accepted the passcode.
- **A truncated docker reference store no longer bricks Agent Zero for good.** An unclean power-off — the stick pulled, or the host cut mid-write — can leave `image/overlay2/repositories.json` at zero bytes. `dockerd` then failed every single start with `invalid image <digest>, failed to verify` and `Couldn't create reference store repository: EOF`, so A0 never came up again on any later boot and nothing retried it. `ensure-seeded` now restores that file from the read-only seed when it is missing or empty; it is only a small tag→digest index, and layer content is never touched. Previously `image/` was refreshed only when absent entirely, so a *damaged* one was left in place forever.
- **`stickllm-agent.service` restart limits never applied.** `StartLimitIntervalSec` / `StartLimitBurst` were in `[Service]`, where systemd logs `Unknown key … ignoring` and drops them, so `Restart=always` retried a broken dependency indefinitely (observed at 16 consecutive restarts). Moved to `[Unit]`, where they take effect.
- Disposable QEMU harness `E:\stickllm-vm\v068` is reliable again: one-command `up` (boot → HTTP → SSH key → tunnels, ~60 s), `prep` (SSD, vault, USB settings, docker seed), `a0start` / `a0stop` / `a0wait`, `a0` status, `netdiag`. Agent Zero is started through `stickllm-agent.service` instead of a backgrounded `stickllm-agent start`, which systemd killed with the oneshot unit's cgroup — the old reason A0 never left `locked` and CSRF stayed 503 forever.
- Dropped a stray `stickllm-gateway.bak-pre-urlprefix` from `overlay/usr/local/bin/`, which would have shipped inside the ISO.
- Build refuses `VERSION=0.6.9` now that it is a published ship. UI cache bust `v0610`.
- **Test/Terminal SSH password minting restored** (tree): random per-boot password again on READY / F10. The empty-password + `PermitEmptyPasswords` WIP for VM OCR is reverted — not flashed / not baked unless asked.

## 0.6.9 - 2026-11-06
- **Reboot-loop fix (v069i/v069j):** ephemeral↔vault must not spawn `stickllm-vault ensure-addons` / model restore (OOM / kiosk blink). Gateway only flips `session-mode.json`. Vault: no UI `try-restart`, no `--restore-last-model` from unlock add-on start; already-mounted unlock is view-only. Verified in QEMU `E:\stickllm-vm\v068` (8 toggles, `addons_restart=false`).
- *(superseded in tree)* Test/Terminal empty SSH was briefly tried for VM OCR; **0.6.10 tree restores random mint + splash** — see above.
- Vault wizard: after first successful create → enter vault mode → recovery phrase → **System ready**; never re-paint or re-run Vault create (`vaultDone` short-circuits; blob/exists forces unlock).
- Vault wizard unstick: if create Continue hangs after the blob is already unlocked/created, rescue to vault mode or unlock-only (never leave a disabled Continue on the create passcode page); re-detect existing `stickllm-vault.img` before create; poll during long USB create.
- Fresh setup starts at **Open model** (no welcome gate). Returning boots with a vault still unlock-only.
- Welcome wizard intro: drop “when you want” from the offline tagline.
- Open A0 debounce / no auto-open; Enter unlocks like Continue; honest load chip (“first reply takes a long time”).
- **Post-ship hotfix (v069k, tree / stick hotfix — does not rewrite the v0.6.9 ISO):** first Open Agent Zero waits for `/agent-zero/api/csrf_token` only (no force-embed on `running`); embed shim keeps loopback `:5099` under `/agent-zero/`; README + Troubleshooting tip: if Chromium shows 127.0.0.1 refused, Reload desktop then Open Agent Zero again.
- UI cache bust `v069k`.

## 0.6.8 - 2026-11-06
- Agent Zero open sequencing: never open Chat/A0 during first-boot wizard or mid vault-create; open once after System ready / wizard dismiss or vault unlock on returning boot (`stickllm:vault-unlocked`).
- First load without error: show Install/Waiting panel and poll until `/agent-zero/` HTTP is up (`agentHttpReady`) before setting the iframe — never navigate to a dead port (no 127.0.0.1 refused-to-connect on first paint).
- Hard-reload harden: `agentHttpReady` requires `/agent-zero/api/csrf_token` (not HEAD alone); single-flight panel→iframe upgrade; detect splash “Unable to load” / “could not get data” for in-place reload; UI cache bust `v068a`.
- Cap blank/`pair_required` iframe recovery to in-place reloads (max 3); no close+reopen loops.
- Keep prior fix: no vault-mode toast spam from the health poll (`setSessionMode` idempotent / `unchanged`).
- Auto llama warmup: after Activate and after vault unlock restore, fire a real `/v1/chat/completions` ping (no llama remint) so the first Agent Zero message is not stuck on “Calling LLM”; write `llama-warmup.json` with `ready=true` (666 under `/run`, `/tmp` fallback when stickllm cannot create in root:stickllm-llama 775); UI chip shows “Warming up…” while queued/waiting/running.
- Preparing-agent toast removed — caused Agent Zero embed failure (bad screen). No StickLLM “Preparing agent…” UI, no embed `stickllm-a0` prompt postMessage, no gateway `AGENT_PROMPT_BUSY` hooks (`agent_prompt` health field left as unused stub).
- Default llama `ctx_size` raised to **32768** (32K floor) in the baked profile.
- Desktop: boot splash block logo as a quiet deskMode backdrop; Settings hamburger driven by panel width (`.setShell.setNarrow`) rather than viewport alone.

### Later
- Generate splash / SSH test-mode passwords (`stickllm-ssh-bootstrap`) with a stricter OCR-friendly charset (avoid O/0, S/5, I/l/1, B/8, Z/2, etc.); keep length / entropy adequate.
- Optimize entire desktop UI for phones — taskbar, windows, launcher and icons currently do not render well on small viewports. See `docs/UI-PHONE.md`.

## 0.6.7 - 2026-11-06
- Default baked model: **Qwen2.5-7B Instruct Q4_K_M** (~4.4 GB split GGUF on the stick) replaces Qwen3.5-4B; Open model / catalog `base_model_id` / probe default follow it. Q5_K_M stays an optional download (min 10 GB VRAM for 32K headroom). Qwen3.5-4B remains an optional catalog download (not Open default, not baked).
- VRAM tier recommends (one each): **8 GB** baked 7B Q4 · **12 GB** 14B Q4 · **16 GB** 32B Q3 · **24 GB** 27B Q4 · **32 GB** 32B Q4 · **Dual 24 GB** 72B Q3 (CUDA tensor-split; probe sums NVIDIA VRAM). See `docs/MODELS.md`.
- First-boot order: mount SSD and look for an existing vault first; if found, ask passcode only and reuse vault settings (no full re-setup).
- Fresh stick (no vault): first screen is **Open model** with the on-stick base model (Continue loads it, Skip defers); then Network → Storage → Vault → System ready.
- Vault create: enter Vault mode immediately after create; show recovery phrase with checkbox + Continue only (Cancel removed); then System ready — no second passcode prompt / “vault already exists” loop.
- Reboot unlock: busy overlay says **Opening vault** (not “Creating vault”); Creating only for first-time create.
- Vault passcode fields: block browser password-manager save prompts (`autocomplete=off`, readonly-until-focus, masked text inputs).
- Agent Zero: after reboot unlock, clear stale Open / Retry / Open App Store CTAs, start A0, and upgrade the panel to the embed when running (`stickllm:vault-unlocked`); Open Agent Zero waits until running on the first click.
- Remote pair: after a successful pair code, show desktop / Agent Zero without a manual refresh (post-pair status + `startChatAgentPoll` upgrades the Install/Unlock panel to the A0 embed; reload a blank/`pair_required` iframe).
- Desktop icons: click an already-open app (Agent Zero, starters, catalog, panels) to bring its WinBox to the front; restore if minimised — same focus path as the taskbar open-apps bar (no minimise toggle).
- Quiet Agent Zero Chat “Disconnected” / “Reconnected” (and WS polling-fallback) toasts in the `/agent-zero/` embed shim — those are Socket.IO sync churn, including on kiosk loopback; StickLLM’s own toast coalesce never saw them.
- Settings → Devices: remove one-click **Copy password** for SSH (password stays selectable/highlightable).
- Settings: ↑/↓ move between sections; on phone/narrow viewports the section list is a hamburger drawer (not a permanent side list).
- Boot logo: ignore / reset-failed `stickllm-gpu-skip.service` in `stickllm-bootstatus` so intentional skip never paints “! Problem:”.
- `stickllm-gpu-skip`: never fail the systemd unit on empty greps (silences Failed on the StickLLM boot logo).
- Microphone (kiosk + HTTPS): retry getUserMedia a few times on NotAllowed/dismissed prompt; Voice on asks for mic; Voice click or mic button re-triggers Allow; toast site-settings reset when Chromium has Blocked the origin.
- Docs: advertise minimum hardware **16 GB** system RAM + **8 GB** GPU (do not market 4 GB).
- Docs: GPU backends — **AMD:** ROCm and Vulkan; **NVIDIA:** CUDA; **Intel GPU:** Vulkan.
- Docs: Tested hardware — NVIDIA single/dual RTX 3090; AMD single RX 570 / RX 580.

## 0.6.6 - 2026-11-06
- Retire StickLLM Chat chrome and desktop Chat icon; Agent Zero is the only chat window (never mount `#app` into WinBox).
- `/agent-zero/` embed records LAN prompts so open_app (solitaire, calculator, …) opens on the requesting client, not always the kiosk.
- Microphone: remote HTTP→HTTPS redirect when TLS is up; no red embed banner; `Permissions-Policy: microphone=*`; iframe `allow=microphone`; quiet secure-context toast; stickllm/kiosk in `audio` group; VAD via MediaStreamDestination.
- Settings → Devices: SSH user/host/password under the pair code on GRUB Test/Terminal boots (stick screen only).
- Model presets: Minimum 32k / Balanced 64k / Long 128k; fit-check default and context floor 32k (Agent Zero).
- Remote client: coalesce disconnect/pair toasts; slower EventSource backoff; no `window.alert("pair_required")`; EventSource stops when unpaired/hidden.
- First-boot wizard: scrollable Wi‑Fi scan + `wifi_connect` (not `wifi_join`); Continue joins before advance; vault create/unlock flow; starter-model step removed.
- Reboot after setup: detect prior setup via `stickllm-setup.json` / vault location on STICKLLM-DATA (not Chromium localStorage); ask for vault passcode only and restore from vault — do not re-run the full wizard.
- Kiosk Chromium: `--use-angle=gl` on Xfce/X11 (SwiftShader only via `STICKLLM_KIOSK_SW_GL=1`); WinBox inactive filter removed (compositor flicker).
- Agent Zero chat auto-rename: defer from `monologue_start` to `monologue_end` with backoff so utility naming no longer races the busy llama slot (“Utility Model was not reachable”); utility preset disables Qwen thinking (`enable_thinking: false`) so naming gets `content` not empty `reasoning_content`.

## 0.6.4 - 2026-11-05
- Paired LAN Chat embeds Agent Zero same-origin at `/agent-zero/` (thin gateway: HTML/CSS path prefix, splash boot rewrite, fetch/XHR/WS shim; JS bodies untouched).
- Chat iframe uses `/agent-zero/`; pop-out / handoff still uses `:5443` after the stick cert is trusted.
- ETag/`no-store` on rewritten embed responses; loopback Origin on HTTP+WS relay so upstream accepts paired clients.

## 0.6.3 - 2026-11-05
- Agent Zero is an OS-installed docker graph at /opt/stickllm/docker (in filesystem.squashfs); no ISO tar installer; DATA attaches RO layer diffs (no first-boot bulk copy)
- Agent Zero runnable endpoint: RO-bind squashfs layer diffs into DATA docker root (no first-boot full seed copy); Move to SSD materializes explicitly

- First-time setup wizard (network, storage, vault, starter model, tour); re-runnable from Settings.
- STICKLLM-DATA vault first-class; storage_targets + mount unmounted host partitions (never format).
- Downloads prefer SSD models folder; space check before enqueue; failed queue items kept with reason; Stop/Delete soft; partial cleanup.
- Agent Zero ships preinstalled on the stick (docker-seed in squashfs); runs from USB by default with no Install step.
- Agent Zero docker-seed uses overlay2 (not vfs) so the squashfs seed stays ~image-sized; refuse seeds >20GB
- a0_seed builds overlay2 data-root on the live-build volume (/work), not /tmp (Docker Desktop nested overlay fails on /tmp)
- a0_seed must not system-prune the loaded image; refuse seeds <1GB or empty overlay2
- Optional one-time "Move Agent Zero to SSD (faster)" in Settings and first-time setup (progress bar; reversible "Run from stick").
- Agent Zero is the main Chat window; StickLLM thread/composer UI hidden (Models / System / Settings / apps kept).
- Cheap `status_light` / cached model enrich for System monitor.
- Persist journal + dmesg snapshots to STICKLLM-DATA; skip GPUs whose amdgpu init fails (best effort).
- Models list groups non-loadable entries under "Can't load on this system".
- Control hardened against EIO on flaky DATA (discovery + do_POST).
# Changelog

## 0.6.2 (2026-11-05)

Agent Zero reliability first, plus model, GPU and desktop fixes from the 0.6.1
hardware test.

- Agent Zero: install and start no longer hang (bind retry without a DNS
  lookup, MiniLM embedding bundled on the ISO and seeded offline, start order
  fixed); install progress shows real stages; the agent window opens once it
  answers; the agent preset follows the model you activate and waits for it;
  chat spots a reply loop and suggests a bigger model. No typed confirmation
  words anywhere (buttons; a checkbox plus a button for wipes).
- Models: downloads resolve catalog files properly, fail clearly when nothing
  resolves, keep "done" with the real size and show a moving step; split GGUFs
  activate from part 00001; models with an experimental architecture are
  labelled; a crash while loading names the architecture instead of a bare
  exit code.
- GPUs: among Vulkan cards with about the same free VRAM the PCIe x16 card
  wins over an x1 riser; a card can be pinned by PCI address; the context is
  shrunk before a partial offload; cards are named by PCI slot, size and link;
  NVIDIA prep is skipped on machines without NVIDIA cards.
- Boot: the Safe boot entry (GRUB and BIOS/isolinux menu) turns the AMD IOMMU
  off for boards whose USB stops working with it on.
- Desktop: toasts stack with a close button and never replace an error; app
  windows come in front of the Chrome browser window; neutral GPU wording for
  AMD/Intel; the SSH line says "Not connected" until there is a LAN IP.

## 0.6.1 (2026-11-04)

Fixes from the 0.6.0 hardware test.

- Boot: BIOS GRUB uses a text menu (no "insufficient memory") and has a Safe
  boot entry; terminal mode logs in on its own (root console); F10 shows the SSH password and F9 a new pair code (the
  boot screen shows a password only in Test); the SSH line shows the real LAN
  IP in a centred box; a USB 2 port gets a warning.
- Desktop: xfwm4 maximises without a title bar, frame log path fixed, no
  restart loop; the kiosk Power menu powers off after a confirm; the context
  slider no longer draws a white/checkered box.
- Network: the IP shows right after joining Wi-Fi; the Wi-Fi list rescans and
  takes a hidden SSID.
- Storage: the vault can live on STICKLLM-DATA (warning + confirm);
  stickllm-persist accepts USB-transport drives; "Use free stick space" acts or
  says why not; single-drive machines fall back to STICKLLM-DATA with clear
  messages; `stickllm-update` stages a verified ISO (A/B, UEFI boot entries).
- Models: presets follow the VRAM (32K/64K defaults), a fit check before
  loading offers a smaller KV cache or context, one GPU only when the model
  fits with a 10% margin, models on the USB stick sort last with a red
  "Slow USB load" label, and the list refreshes when a vault or drive changes.
- Agent Zero: "open <app>" opens at once from chat; the stickllm-apps skill
  lists every app (add-ons and the browser); new open_url / open_file tools
  show pages in the user's browser; an Agent Zero button next to Web hands the
  message to Agent Zero; the chat model knows whether Agent Zero is there; the
  Agent window offers "Open Agent Zero in a new tab"; Settings > Agent Zero has
  "Unlock all plugins" (on by default, as in 0.5.9) and example tasks.
- Apps: Notepad opens the folder it saved to; Office opens a file from this
  computer right after copying it to vault/Documents.

## 0.6.0 (2026-11-04)

Agent Zero is the one agent stack: the StickLLM chat is the simple view, the
Agent Zero window is the advanced view of the same chats and model.

- Agent Zero image on the ISO (A1): the pinned v2.15 amd64 image is packed at
  build time from sha256-checked registry blobs into a docker-archive split in
  1 GiB parts (`/stickllm/agent-zero` on the ISO, outside the squashfs).
  Install loads it offline (`docker load`, then the config digest is checked
  against the pin); no network is needed. `STICKLLM_A0_BUNDLE=0` builds without
  it, and the stick then downloads it on Install as in 0.5.x.
- Shared chats (A2): Agent Zero's chats live in the active chat store (USB or
  SSD vault) and show in the StickLLM chat list; StickLLM chats open in Agent
  Zero. 0.5.x Agent Zero chats are moved there once.
- Speech (A3): the microphone and read-aloud use Agent Zero's Whisper and
  Kokoro while Agent Zero runs, else the built-in whisper.cpp and KittenTTS.
- Model (A4): Agent Zero's preset follows the model loaded in StickLLM.
- Status (A5): the Agent link shows the phase and progress (loading from the
  stick, downloading, checking, installing, starting).
- Install apps from Agent Zero (A6): "install Node-RED" in Agent Zero installs
  the StickLLM add-on with the same installer as the Apps page (icon, window,
  progress), through the existing desktop bridge; catalog ids only, never
  inside the Agent Zero container. Verified add-ons start at once;
  ONLYOFFICE, ComfyUI and changed or unverified apps still ask on screen. Agent Zero's own
  plugins still install inside Agent Zero.
- Ephemeral/Vault (B3-B5): switching only changes where chats go; it no
  longer stops the model, add-ons, Agent Zero or Docker. Add-ons that need the
  vault start again on return to Vault, and the launcher starts a stopped
  add-on with progress. Chats reappear after Vault -> Ephemeral -> Vault.
  vault-boot.txt follows the real vault state.
- Chat storage (B9/B10): chats in the USB settings vault or the SSD vault
  (both encrypted), with optional newest-wins sync between them.
- Progress (B8): actions that take over 1 s show a progress toast.
- Terminal mode (B1): no desktop or X on tty1 (live-config's startx hook and
  autologin are off), no wait on services before the login prompt, and the
  console shows the real LAN IP (refreshed when DHCP finishes) instead of
  127.0.0.1.
- Displays (B2): with an RX 570 and an NVIDIA card, a monitor on the NVIDIA
  card is found even when simpledrm is present; the Radeon firmware is always
  in the image; Xorg never binds the second card.
- Desktop (B6): the StickLLM desktop window stays borderless on Xfce (the
  frame is removed after Chromium's own state changes and again if it comes
  back).
- Desktop start (B7): a failing Xorg driver no longer costs 30 s before the
  next one is tried; each start phase is timed in /run/stickllm/kiosk.log
  (`STICKLLM_KIOSK_T`).
- Build: the ISO is about 3.2 GB larger (Agent Zero bundle; 16 GB stick or
  larger). The build machine needs ~50 GB free and network once for the
  Agent Zero blobs (cached in `out/cache/agent-zero`).

## 0.5.9 (2026-11-04)

- Agent Zero: upgraded from v2.14 to v2.15 (latest stable, 2026-11-01; tag
  commit ba9b67df0f54; manifest sha256:05d6ab34…28bd8, amd64
  sha256:fb62c7f0…6cde2). An SSD that still has v2.14 shows "Agent Zero is not
  installed yet" until v2.15 is pulled (Install). Ports, the service and the
  llama_cpp provider pointing at the local llama-server are unchanged.
- Agent Zero plugins: all of them are unlocked (the v0.5.4 ban and allowlist
  lock are lifted). The plugin dir is writable and kept across restarts, the
  built-in installer, scanner, validator and plugin skills stay, and the Agent
  proxy no longer refuses plugin APIs.
- Desktop (Xorg): NVIDIA ModulePath conf so the nvidia driver loads; if it
  fails, retry the same card with modesetting. Fallback only picks cards with a
  connected monitor and prefers boot_vga.
- Console font: banner check marks render (no missing glyphs in Terminus).
- Web desktop: Chromium window is borderless with no minimize/close; the Chat
  window has a cyan ghost frame.
- GPUs: a model that fits on one card loads on one card (most free VRAM); it is
  split only when needed (STICKLLM_GPU_SPLIT=always restores the old split).
- Monitor: every GPU (NVIDIA, AMD via sysfs, onboard) with real lspci names,
  VRAM, temp, load, power vs limit, fan, clocks, PCIe and which card holds the
  model; CPU model, threads, uptime; status line; live tok/s and context used.
- Settings > Advanced: allowed GPUs, pin to one GPU, power presets
  (eco / long job / default / boost, reset on reboot) through a narrow sudo
  helper (stickllm-gpu-power); per-model load settings (ctx, -ngl, parallel,
  -ctk/-ctv, --override-tensor, mmap, mlock, GPU pin).
- App agent is off by default and moved to Settings > Advanced (experimental);
  turning it on with no model loaded loads the baked-in Qwen3.5-4B. Solitaire's
  "Back to Apps" link is gone.
- Browser: fixed "[Errno 2] ... runuser" when the vault is locked.
- Settings > Network shows the real IP, interface type and LAN URL (Copy uses
  it); the SSID box is empty unless a network is saved. Settings > System and
  About show live GPU/driver/RAM/storage/llama.cpp values instead of samples.
- Unchanged from 0.5.8: Terminal mode, Test - SSH Enabled password, F10/F9,
  no sway, cage browser fallback.

## 0.5.8 (2026-11-03)

- Boot: fixed tty1 staying on the loading timer. Chat/Local no longer wait on a
  model-download phase, and a `.partial` model file untouched for 5 minutes is
  treated as a dead download in every mode.
- Boot: the loading screen gives up after 2 minutes and prints the old plain
  text output (ready info, URL, SSH password when SSH is on); Chat then opens
  the desktop anyway.
- Terminal mode no longer depends on the loading screen, kiosk, Xorg, gateway
  or llama: SSH info goes into the login banner and tty1 gets a login prompt.
- Test - SSH Enabled (menu 3) shows the SSH password on screen again.
- Loading screen: StickLLM block banner, tagline, version, mm:ss timer, real
  status lines and the F10 / F9 hint; Terminus console font (ASCII fallback).
- Desktop: the full-screen browser kiosk (cage) is back as the fallback when
  Xfce fails; sway stays removed.

## 0.5.7 (2026-11-03)

- Manuals: every App Agent manual (`stickllm_appagent/manuals/`) ships in the ISO.
- Xfce start fixed: Xorg now logs to `/run/stickllm/xorg/stickllm-xorg.log`
  (a kiosk-owned run dir, rotated by StickLLM before each start) instead of
  `/var/log/stickllm-xorg.log`, which an earlier root Xorg left behind and the
  next start could not move. Stale Xorg servers on :0 are killed before a
  start and when the console is restored. Only the chosen GPU is in the Xorg
  config (AutoAddGPU false), AMD-only path unchanged.
- sway, cage and weston are removed (packages, config, session, fallback
  ladder). Xfce is the only desktop; if it cannot start, the console says so
  and shows where the logs are.
- The Xfce desktop now looks like 0.5.6's sway desktop: the StickLLM desktop
  page (bottom bar with vault and model, launcher, Agent, settings windows)
  fills the screen; no Xfce panel or desktop icons. Browser windows are moved,
  sized, minimised and maximised through wmctrl/xdotool.
- Cleaner boot screen: version, elapsed timer and only real status lines. The
  model line shows only while llama is really loading or ready. No pair code
  or passwords at boot on desktop modes (F10 / F9 on the desktop).
- Version 0.5.7 (health endpoint, About, ISO name).

## 0.5.6 (2026-11-03)

Desktop (stick screen)
- The stick's own screen (and PCs booted from the stick) now opens a stock
  Xfce desktop: the Debian Xfce 4.18 packages on Xorg, unmodified and set up
  only through Xfce settings. A bottom taskbar has StickLLM, Browser and the
  StickLLM apps that are installed, plus the window list and clock, on a
  StickLLM wallpaper. StickLLM and each app open in their own windows, all in
  one browser profile, so the app agent can still drive them. It is locked
  down: no terminal, application menu, desktop menu or log-out button; the
  panel, desktop and session cannot be changed or saved.
- If Xfce cannot start, the screen falls back to the sway desktop, then cage
  or weston. `stickllm.compositor=sway|cage|weston` on the boot line skips Xfce.
- Phones and other PCs keep the browser UI (the classic and phone layouts,
  and the in-page desktop below) unchanged.
- No monitor connected: the kiosk waits quietly instead of restarting in a loop.

App agent
- One Qwen3.5-4B serves chat and app control (no second llama-server and no
  hidden helper model). Load or unload the app agent and models yourself in
  Models; there is no 3B, and the recommender suggests the 4B for cards with
  6 GB or more.
- New knowledge packs: Notepad, Calculator and Solitaire (in-browser apps,
  driven over the page's app bridge). Slide pack updated to the 7f3b75e pack.
- No app picker: requests go to the focused or last-used app, to the app you
  name ("... in Notepad"), or a router picks among the installed apps.
- Only installed apps are listed. The app agent helper detects AMD/Vulkan.
- The 4B's thinking is hidden in chat; only the answer shows.
- Node-RED: the editor reloads by itself after the agent deploys or undoes
  (a StickLLM page script set in our Node-RED settings file; Node-RED itself
  is unchanged). New HTTP-in nodes never use "/" as their path.

Vault
- The vault remembers which computer it lives on. On another computer unlock
  fails fast with "Vault is on another computer", with Search for vault and
  Pick drive buttons, instead of probing drives for a long time. Host mounts
  time out after 25 s.

Models
- Models page fixes, including an Unload button for the loaded model.

In-page desktop (browser UI)
- The Chat window is chat only. Settings, Models (with Downloads), App Store
  and Agent (Agent Zero) are desktop apps with icons and Start entries.
- Taskbar: Ephemeral/Vault switch (unlock the vault from its popover; 0.5.5
  unlock/lock fixes kept) and a model button that opens Models, or reads
  "Open Model" when none is loaded.
- Installed catalog apps get a desktop icon and Start entry and open in a
  window; the gateway relay lets only StickLLM's own pages frame them. Apps
  that cannot be framed pop out into a Chromium window.
- Browser opens a real Chromium window on the stick's screen (own RAM profile,
  downloads only into the unlocked vault, blocked while locked).
- The stick's screen now runs a real floating desktop. The kiosk uses the
  stock Debian sway compositor (MIT, unmodified, our own config only) and
  falls back to cage. The StickLLM desktop is full screen with no browser
  chrome. Browser and app pop-out windows float above it at the size the
  desktop asks for: move, resize, minimise to the taskbar, restore, maximise
  and close (taskbar click or right-click, Super+Down/Up, Alt+F4). There is no
  terminal, menu or exit binding.
- Classic and phone layouts are unchanged.

## 0.5.5 (2026-10-30)

App agent
- Chat can drive ONLYOFFICE slides and Node-RED through the app agent
  (stickllm-appagent: request -> checked plan -> actions, with Undo). It uses a
  dedicated Qwen3.5-4B llama-server on 127.0.0.1:8796; the 4B Q4_K_M model is
  baked into the image at /opt/stickllm/models/appagent. The Qwen2.5-3B stays the
  default small chat model. ONLYOFFICE's Plugins tab is hidden.
- Node-RED: the agent never shadows the editor's own routes, reloads the open
  editor tab after a deploy and checks the real HTTP endpoint (hello world -> /hello).

Desktop
- New desktop layout (Auto/Desktop/Classic) with WinBox 0.2.82 windows, a start
  menu, taskbar and status tray; narrow windows keep the tabbed layout.
- Minesweeper starts as a game (solver overlay off); Files follows the StickLLM
  theme; Notepad's Back to Apps link tidied.

Models
- The baked Qwen3.5-4B shows as installed in Models, loads and chats, and cannot
  be deleted. Load works for Hugging Face hits already on disk; installed models
  sort first in search.
- Model probe no longer leaves "Recommended" blank on a machine with nvidia-smi
  but no GPU/driver.

Chat and vault
- A thinking model's reasoning is hidden (Show reasoning, collapsed).
- No more "No vault set up" / Ephemeral flash right after unlock, and the Vault
  tab no longer stays lit after lock. /api/health reports the USB settings as
  present-locked for a vault that is not yet bound.

## 0.5.4 (rc2, 2026-10-28)

Chat and vault (rc2)
- The Ephemeral/Vault tabs follow the vault: Ephemeral is highlighted whenever the
  vault is locked (first load included), Vault only after a successful unlock, and
  Ephemeral again on lock. /api/health reports "ephemeral" while the vault is locked.
- Lock (Ctrl+Shift+L, the lock buttons, switching to Ephemeral, or a lock from
  anywhere else seen by the status poll) clears the screen: transcript, chat list,
  saved-chat titles, drafts, attachments, in-memory history and the app tabs this
  page opened. Ephemeral chats are cleared too. Any reply in progress is stopped.

## 0.5.4 (rc1, 2026-10-28)

Apps
- Catalog shows each app's real name with its short tile name in a bright colour
  (for example **ONLYOFFICE** · Office, **Tasks.md** · Tasks, **Paisa** · Budget,
  **Trilium** · Notes), hidden apps included. ComfyUI and Node-RED keep their own names.
- Removed Radicale. Vikunja replaced by Tasks.md 3.3.0 (Markdown kanban, built once
  offline at install); Actual Budget replaced by Paisa v0.7.8. Old data folders are
  not migrated.
- Installing Tasks.md or Paisa no longer loops on "Pool overlaps": an unused
  network left by a retired app on the same subnet is removed first (only empty
  stickllm-* networks on that exact subnet).
- Trilium opens with no login (gateway pairing and the vault are the lock) and sets
  itself up automatically on first start.
- ComfyUI is installable. It uses the NVIDIA GPU when present (warns below 6 GB free
  VRAM) and otherwise runs on the CPU.

Office (ONLYOFFICE)
- New asks for a file name, defaulting to "Document/Spreadsheet/Presentation YYYY-MM-DD".
- Rename from the file list or from the editor title (open editors keep saving to the
  renamed file); Save copy as from the list or the editor's File menu.
- Downloads panel lists the vault Downloads folder with "Open in Office" (imports a copy).

Agent Zero
- Third-party plugins removed on every path, kiosk console included: empty allowlist
  enforced by the ISO build, plugin installer/scanner/validator deleted in the container,
  plugin badges removed. `verified.json` lists no plugins.
- Chat shows a friendly "No AI model is loaded yet" message instead of a connection
  error, in both the StickLLM chat and the Agent Zero chat.
- The llama relay no longer drops slow responses after 10 s (the connect timeout used
  to stay on the open socket).

System
- Missing AVX and low VRAM are warnings (Monitor card plus a one-time notice), not failures.
- Vault unlock: no brief "no vault set up" flash before the status loads; if the unlock
  form cannot be shown, an inline error says why. Switching to Vault mode on a locked
  vault asks for the passcode instead of saying "No vault yet".
- Text to speech falls back to a one-shot load when the resident voice cannot start.
- Build: `STICKLLM_OUT_DIR` may be an absolute path (for example `/e/stickllm-build/out`)
  so the ISO can be written to another local drive when C: is short on space.
