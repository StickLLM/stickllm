# v0.8.16 — NEXT (in tree; not shipped)

Follows **v0.8.15 (SHIPPED 2026-12-04)**: `StickLLM-v0.8.15.iso`, tag `v0.8.15` on `f4f7b0e`, SHA-256 `2b355350…ab326b` ([`checksums/v0.8.15.sha256`](../checksums/v0.8.15.sha256)). Design: [plans/v0.8.16-ab-layout-and-updates.md](../plans/v0.8.16-ab-layout-and-updates.md). **No implementation, build or flash until Nink approves the plan.**

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.15.iso`** | SHIPPED (N). Does **not** contain anything below. |
| **`StickLLM-v0.8.11.iso`** | N-1 restore slot. |
| **Branch `cursor/v0.8.12-integration`** | Holds the v0.8.15 history plus the v0.8.16 code (phases A to D). Nothing here is in a shipped ISO. The v0.8.15 git tag is local only and obsolete: **do not push it** (Nink). |
| **Bake 5 on Drive F** | Rewritten 2026-12-04 with full SHA-256 read-back match (`6323d04c…`); ESP ISS-192 grub hotfix `FE89FE18…3E79`. Awaiting Nink hardware retest. **No bake 6. Do not publish bake 5 to R2.** |
| **Plan** | [plans/v0.8.16-ab-layout-and-updates.md](../plans/v0.8.16-ab-layout-and-updates.md): A/B layout, check-for-updates, queued fixes, risks, test plan, rollback, decisions D1 to D10. |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **SR1** | Stale `/run/stickllm` resume token no longer shows "phone reconnecting" with no QR after an identity change (ISS-174) | In tree → bake v0.8.16 | Not in the v0.8.15 ISO or any ISO. |
| **AB1** | About's llama.cpp row reads the same source as Experimental (b12617) instead of showing "—" (ISS-176) | In tree → bake v0.8.16 | Fix: `stickllm_experimental.llama_cpp_current_tag()` plus the baked commit. Offline test. |
| **DM1** | **Spark X2.6 4B Q8_0 becomes the default model** (replaces Qwen2.5-7B); first-run setup asks whether to load it (name, size, **Verified** with what was verified, note it can be changed in Settings; Skip / Load it); Verified label in setup, Models, Settings and About, driven by the `verified*` fields in `catalog.toml`; ISO build fails unless the default is verified (ISS-177) | In tree → bake v0.8.16 | Nink's 8 GB RX 580 and 24 GB RTX 3090 tests passed (no Agent Zero looping, tool use and chat OK). Runbook [CHANGE-DEFAULT-MODEL.md](CHANGE-DEFAULT-MODEL.md); evidence [evidence/default-model-spark-x26.md](evidence/default-model-spark-x26.md). Not in any ISO; nothing flashed; lab stick unchanged. **Decided (Nink 2026-12-04):** baked Spark on every card incl. 24 GB+ (larger tier model optional download); default/setup context **64K** (planner still caps: honoured on 8 GB+, capped to 32K on 4/6 GB, CPU-only default stays 32K); **Apache-2.0 attribution shipped** (licence text and source note next to the model and in the UI, `THIRD_PARTY_NOTICES.md`, README, About link; ISO build checks the hash); CPU fallback **runs, very slow, not tested** (known limitation). **Still open for Nink:** `quality_rank` 47, HF sidecar size gap, untested Q4_K_M sibling, archived transcripts, CPU-only lighter model or 16K exception; ISS-177 lists all. Agent Zero loop guards: not decided. After the ISO is built: stick test list in the runbook (Activate, n_ctx, VRAM, PHONE OK x3, tokens/s). |
| **SZ1** | Plan sizing uses verified numbers only; the "~11 GB Agent Zero store" was the uncompressed seed in the squashfs (ISS-178) | Docs corrected; **unmeasured items remain** (A0 compressed size in the squashfs, OS-only size, 2.9 GB seed-vs-Docker gap, first-start docker load time, grow success on every stick model) | Measured 2026-12-04: DATA 0.48 GiB used / 44.56 GiB free; Docker image 8.601 GB; models 4.68 GB. **12 GiB is the flash-time size only**: as flashed Data holds the model plus the compressed A0 seed (3.2 GB) plus overhead, about 7.6 GiB, which fits. First boot grows Data first, then loads A0 (8.6 GB loaded); 64 GB leaves about 18 GiB free. **Acceptance: boot test with enforced grow, verify, then docker load ordering**; hard failure or bounded retry if the grow fails. The one real risk is ordering / grow failure on some sticks and the first-start load time. |
| **MIN1** | Minimum stick size 64 GB; pre-load free-space gate after the verified grow and before `docker load` (threshold 11.4 GiB today = A0 loaded 8.01 GiB x 1.10 + 0.5 + 2 + model copy 0); clear on-screen "stick too small, 32 GB unsupported, 64 GB minimum, X GiB missing" message, nothing loaded or modified (ISS-178, plan section 2, D7 resolved) | In tree → bake v0.8.16 | Acceptance test: gate table offline (done, `tests/test_firstboot_grow.py`), VM 36 GiB fail / 64 GiB pass, real 32 GB stick only with Nink's go; no writes to Drives D or F without his say-so. Margin and headroom are proposed, unmeasured. No separate device-size floor (Nink, 2026-12-04). |
| **CTX1** | Selected context loads smaller than chosen on an 8 GB Vulkan card with no message: slider max, Activate pre-check and launch planner disagreed (ISS-179) | In tree + lab stick → bake v0.8.16 | Selected 45056 / launched 32768. Measured KV 20.7 KB/token (planner assumed 73.7 KB): 64K, 96K, 128K all full-fit (7337 MiB peak at 128K), 25-33 tok/s regardless of ctx. Fix: Vulkan-aware `planning_gpu_rows`, SWA KV calibration (`spark2_5`), slider max = planner max, `ctx_requested`/`ctx_applied`/`ctx_note` + toast. Lab stick runtime patch verified via real Activate (n_ctx 65536); diff `docs/hotfix-iss179-ctx.diff`. Not in any ISO. |
| **AB-LAYOUT** | A/B OS slots, shared Data, models and Agent Zero outside the OS image, first-boot Data growth (plan sections 2, 3, 5) | In tree → bake v0.8.16 (ISS-181; offline-tested + image dry run; D1-D10 answered in plan 9.1) | Image `StickLLM-v0.8.16.img` + OS-only `-ab-source.iso` (D6). Grow-then-load ordering gate and free-space gate included. **Unverified until booted:** live-media from a partition, GRUB save_env on the FAT ESP, grow of the mounted Data fs, Agent Zero load time after grow, UEFI on the kiosk PC. |
| **UPD1** | Check-for-updates: signed manifest, staged verified download, inactive-slot write, trial boot, commit or rollback (plan section 4) | In tree → bake v0.8.16 (ISS-183; offline-tested) | Kiosk-only control; StickLink writes stay blocked. **D4 RESOLVED (Nink 2026-12-04): host `https://updates.stickllm.com/v1/stable/manifest.json`, Nink holds the offline Ed25519 key.** **Open: Nink generates the production key; its public half is swapped into `update-pubkey.json` and the image rebaked before any public ship.** Tree and the lab bake carry the **lab key** only (accepts lab-signed manifests, rejects production-signed ones): lab/test only, not publishable. Runbook: plan 9.2. **Update host not live yet:** unreachable host or missing manifest shows "No update server is available yet." (idle, not an error, 60 s cooldown, never touches boot/grow/load); manifest URL is one value (env, `Data/stickllm/update-url`, baked `update-config.json`, default documented as planned). |
| **BTL1** | FAT-safe boot label `STICKLLM-BT` (11 chars); GRUB finds the boot partition by file; updater `blkid -L` on the new label (ISS-185) | In tree → bake v0.8.16 | First bake superseded: it dropped to `grub>` in QEMU/OVMF. Label length tests and a build read-back check. |
| **GRW1** | First-boot grow no longer dies on sfdisk's stderr warnings (ISS-186) | In tree → bake v0.8.16 | Real defect: first image never grew Data ("4.4 GB free") and never loaded Agent Zero. Verified on the rebake in QEMU. |
| **GRW2** | First-boot grow no longer trusts the stale GPT `lastlba` on a larger disk before `sgdisk -e` (ISS-189) | In tree → bake v0.8.16 | Rebake 4 still skipped the grow in QEMU because preflight decided `already_full` from the old 35.17 GB image-end GPT header. Fix: use the real disk size from `lsblk` for the decision; unit test simulates the larger-disk stale-header case. |
| **WIZ1** | Setup wizard re-reads the catalog and no longer shows a false "Not verified in the manifest." (ISS-187) | In tree → bake v0.8.16 | Confirm on the rebake in QEMU. |
| **KEYG1** | Build gate: release images need the production key; lab-key bake needs `STICKLLM_ALLOW_LAB_KEY=1` (ISS-188) | In tree → bake v0.8.16 | Build-time only. |
| **USB1** | Real UEFI USB: never `linux`/`initrd` with empty `($osroot)` — re-probe in each menuentry + file fallback; `set root` + relative paths like v0.8.15; embed.cfg retries ESP search (ISS-191) | In tree + lab stick → bake next image | Superseded on stick by USB2 rewrite; keep in next bake. |
| **USB2** | GRUB finds OS by `search --file /live/vmlinuz` only (no `search --label`); retries; relative linux/initrd (ISS-192) | In tree + lab stick → bake next image | Label search fails when only GPT PARTLABEL exists or USB is late. |
| **FLV1** | Flash must full SHA-256 read-back the written range; layout-only verify is not enough (ISS-193) | In tree → operate | Bake-5 first flash left corrupt OSA/DATA on Drive F; caught on inspect. |
| **USB3** | No `insmod sleep` in ESP grub.cfg (not in bake BOOTX64); visible menu `timeout=10` (ISS-194) | In tree → apply ESP when F returns; bake next image | Failed insmod caused "Press any key" and ate the menu delay. Source SHA `490C57B5…D7F8`. ISS-191/192 confirmed on hardware (Debian after Test). ESP write still waits on F returning to the desktop. |
| **ML1** | Setup Load default model continues in parallel (does not block wizard) (ISS-195) | In tree + lab stick → bake v0.8.16 | Nink had to Skip while Spark loaded. |
| **VS2** | Stick DATA vault default 8 GiB (PDF/CLI); size picker 8/16/32 (ISS-196) | In tree + lab stick → bake v0.8.16 | Lab stick already has 19 GiB vault from prior 32→shrink; left alone. |
| **VR1** | Recovery phrase always reaches the setup screen after create (ISS-197) | In tree + lab stick → bake v0.8.16 | Await full vault_setup + one-shot phrase file. |
| **MON1** | Monitor USB free = DATA free, not boot+Data+settings sum (ISS-198) | In tree + lab stick → bake v0.8.16 | Was ~27 GB aggregated; Data alone ~20 GB free. |
| **LP1** | StickApp Wi‑Fi/LAN pair QR (same `#sl1:` join) after trial / without re-registration UI (ISS-200) | In tree + lab stick → bake v0.8.16 | Corrected: not `#lanpair=`; StickApp parse verified; remint allowed when trial expired. |
| **MH1** | Qwen3.5-4B Q4_K_M catalog SHA pin matches current HF LFS (ISS-201) | In tree + lab stick → bake v0.8.16 | Stale pin `25082a7d…` → `00fe7986…`; size ~2.74 GB. |
| **GL1** | Settings System GPU driver never shows raw nvidia-smi errors on AMD (ISS-202) | In tree + lab stick → bake v0.8.16 | amdgpu/sysfs/rocm-smi; version-shaped NVIDIA only. |
| **LV1** | Settings About llama.cpp build shows tag+commit+backend (ISS-203) | In tree + lab stick → bake v0.8.16 | `_experimental_mod()` load; `b12617 (44c20b1) · Vulkan` on lab stick. |
| **OF1** | A0 Office/Impress canvas opens PPTX; no looping plugin-reload toast (ISS-205) | In tree + lab stick → bake v0.8.16 — **Nink confirmed** | Hotfix bind-mounts: docs `0644`, no Escape on open, skip `_office`/`_desktop` sticky reload toast. |
| **VD1** | A0 Office/Desktop canvas `/desktop/session` works on host (no 127.0.0.1 refuse) (ISS-206) | In tree + lab stick → bake v0.8.16 — **Nink confirmed** | Gateway proxies `/desktop/*`→`:5099` + skip embed rewrite on Xpra HTML. |
| **WP1** | Zero-identity StickApp Wi‑Fi pair `#wp1:` (no StickLink/email/trial) (ISS-204) | In tree + lab stick → bake v0.8.16 — StickApp still Nink | Gateway `/api/lan-pair/*` + kiosk **Wi‑Fi pair (no account)**; fixed `#wp1:C=` URL validator; UI split from StickLink `#sl1:`; encryption notice + trial link. StickApp parse/claim RO. Spec [WIFI-PAIR-WP1.md](WIFI-PAIR-WP1.md). |
| **DI1** | Public durable LAN device ID + discovery fields on `#wp1:` (ISS-208) | In tree + lab stick → bake v0.8.16 — Phase1/2 + reboot accepted | `lan-device-id.json` on DATA; public ping/info; optional `D=` in QR (V=1); claim soft-bind. Branch `cursor/wifi-pair-device-id-2433`. |
| **LF1** | Kiosk “load failed” while GPU/model show Spark running (ISS-211) | In tree → bake v0.8.16 — **Nink: no stick hotfix; bake only** (`b2eba67`) | Branch `cursor/model-load-false-fail-2433`. |
| **A0W1** | Read-only Agent Zero container (remainder of ISS-167) | **Deferred (not in v0.8.16)**; bake in a later version | v0.8.15 shipped the interim (ISS-170 / ISS-172). |

## Open follow-up (outside this bake)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **UPH1** | Stand up the update host `updates.stickllm.com` (DNS, hosting such as Cloudflare R2/Pages, signed manifest publishing, production key from Nink) (ISS-184) | Open — follow-up, not in the bake | R2 bucket + custom domain exist; `scripts/publish-update.py` and `scripts/make-update-key.py` in tree. Still open: lab-stick end-to-end update test, flip `host_status`. |
| **DL1** | Customer ISO/image downloads on R2 under `downloads/` with N and N-1 retention (ISS-190) | In tree → operate | `scripts/publish-downloads.py`; token path `C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt` (env `STICKLLM_R2_TOKEN_FILE`). Do not change GitHub/website links until Nink confirms the ISO. |
| **IOS1** | iOS Safari HTTPS page → HTTP private IP fails for WP1 ping (ISS-207) | Open — options doc; await Nink pick | Store `docs/wifi-pairing-iphone-transport-options.md`. Recommend native cleartext (B) + stick-origin page (A); defer public certs (C). |
| **DM2** | Autoload default/last model at vault unlock (ISS-210) | **Agreed → design only** (next version; no code yet) | Unlock currently skips `--restore-last-model` by design. Branch `cursor/default-model-plan-2433`. |
| **DM3** | Settings set-default model control; persist on Data/settings across update (ISS-212) | **Agreed → design only** (next version; no code yet) | No `set_default_model` today. Design with DM2. |

## Deferred / out of scope for v0.8.16

- A0W1 read-only Agent Zero container; D9b Agent Zero loop guards (untested); ISS-180 MTP (out of scope); StickApp (read-only here); production update signing key (D4: host and holder decided; Nink still has to generate the key and the public half must be swapped in, plan 9.2); vault inside Data (D3); identity mirror into LUKS (D8); GRUB theme on the A/B boot partition (plain menu for now).
- Added by the build: **UI1** (ISS-182) twin-divergence finding; **ISS-183** updates; **ISS-181** layout.

## Backlog (explicitly NOT v0.8.16 scope)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **MTP1** | Spark X2.6 MTP (multi-token prediction) via a custom llama.cpp build (ISS-180) | Open — backlog, later test; **MTP stays OFF, stock llama.cpp stays** | Custom-build source unconfirmed (Nink to supply). Risks: separate binary, version pinning, About llama.cpp row (ISS-176), planner/KV assumptions. Test plan: tokens/s vs stock on 8 GB and 24 GB, stability soak, Agent Zero loop test. No code, build or download. |

## Carried open (not ISO work, or needs a decision)

| Item | State |
|------|-------|
| ISS-166 WF3 | RAM NM Wi-Fi profile is not scrubbed on lock (by decision); hardware checklist remainder to confirm on the v0.8.15 stick. |
| ISS-160 TR2 | Production backend rebind: confirm deployed before the A/B reflash step relies on it. |
| ISS-161 PX1 | Superseded by flashing v0.8.15; close. |
| ISS-165 RC1 | Lab StickApp only; production StickApp separate (untouched here). |
| Peer flips connected/reconnecting every few minutes when idle | Observation; no fix agreed. |
| Older Open rows in ISSUES (0.8.9-era) | Need a triage pass; statuses are stale. |

## Rules

Record every newly agreed fix here, in ISSUES.md and in CHANGELOG Unreleased in the same turn. v0.8.15 and v0.8.11 are immutable (N and N-1).
