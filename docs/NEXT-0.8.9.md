# Pending for v0.8.9

Post-**v0.8.8** punch list. Shipping tag/ISO must be a **new** name
(`v0.8.9` / `StickLLM-v0.8.9.iso`) — never overwrite `v0.8.8`
(`c5aa2305…`).

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.8.iso`** | Contains ISS-065 … ISS-073 · checksum `c5aa2305…` (unchanged) |
| **Local bake `StickLLM-v0.8.9.iso`** | `out/v0.8.9/StickLLM-v0.8.9.iso` · `47d2d510055af7a5ffa3e6e068a2d0b5e2bbdab82c3854703e164fae4ac77e2a` (`checksums/v0.8.9.sha256`) · **not SHIPPED** until HW gate confirm + tag + Drive (see RELEASE.md) |
| **Lab stick (Lexar Disk 2)** | Flashed 2026-12-01 with elevated `safe-flash-lexar-auth.py` + **full readback OK** (retry after first attempt readback mismatch; automount disabled). Still **not SHIPPED** — lab flash ≠ tag/Drive cut. |
| **Git tree (Unreleased → v0.8.9)** | Must-bake rows below are in the bake tree; ISS remain Open until full cut |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **VL1** | Vault locked ≠ block A0 / core StickLLM (ISS-076) | In tree → bake v0.8.9 | Lock = ephemeral only (`/run/stickllm/a0-ephemeral`); removed vault `ConditionPath` / `docker_may_start` / UI unlock hard gates. Unlock = vault save / HF / durable A0. Separate from DU1/AZ1. |
| **DU1** | Dual-USB vault unlock → A0 `settings_missing` (ISS-074) | In tree → bake v0.8.9 | `find_settings_part` / classify accept `STICKLLM-SETTINGS` on DATA disk; honest UI when `settings_missing`. |
| **AZ1** | Corrupt USB A0 docker graph `/bin/bash` missing (ISS-075) | In tree → bake v0.8.9 | `graph_corrupt_reason` + `reseed_corrupt_graph` + smoke/reseed-once in `stickllm-agent`; UI “damaged — repairing…”. Lab quarantine still needed on flaky DATA; product path in tree. |
| **AZ3** | Endless step 6 of 6 when A0 never answers (ISS-088) | In tree → bake v0.8.9 | Arm step 6 only after `docker run` ok; health timeout → `error`; do not overwrite error with waiting. Stacked with AZ1. |
| **TU3** | Optional Advanced VRAM-ceiling warn for NInfer high ctx (follow-on from ISS-072 lab) | In tree → bake v0.8.9 | Activate returns `vram_warn` when NInfer ctx estimate ≥ ~92% of GPU VRAM; UI toasts. Host-RAM refuse unchanged. |
| **NF1** | NInfer fit labels use GGUF math (ISS-082) | In tree → bake v0.8.9 | `fitOf()` false **Partial** at 32K/64K for qwen36-27b; lab Load 96K ≈ 22.5 GB. NInfer-specific VRAM estimate. |
| **AB1** | About page engine copy (ISS-083) | In tree → bake v0.8.9 | **Default engine** (active) + llama.cpp build pin; no “Supported engines” list. |
| **MC1** | Model Info card popup (ISS-084) | In tree → bake v0.8.9 | Info on each Models row → modal with notes / HF link / Download or Load. |
| **RD1** | NInfer ram+usb double-size fail (ISS-086) | In tree → bake v0.8.9 | No StickLLM fallocate stub; progress max-not-sum; drain prefers real `.ninfer`. |
| **AZ2** | A0 first-start soft-fail wiped by initialize.sh (ISS-087) | In tree + lab stick → bake v0.8.9 | Patch `/a0` **and** `/git/agent-zero` framework + Local TTS soft-fails; marker is `#` comment; skip `plugins/*/hooks.py`. Lab: reseed ISS-075 + hotfix → `:5099` 200. |
| **RD2** | HF/community .ninfer ram+usb stuck “RAM busy” (ISS-089) | In tree + lab stick → bake v0.8.9 | Allow `/tmp`+`/dev/shm` stage dest; always release lock on fail/stop; reclaim dead download locks; no HF fallocate stub; drain skips sidecars. Lab: Ternary lock cleared; bonsai Load unblocked. |
| **RD3** | Orphan usb-drain blocks Load after cancel (ISS-090) | In tree + lab stick → bake v0.8.9 | Reclaim dead `usb-drain` starting/draining; Stop/delete force-cancel state; worker writes cancelled; no incomplete `.partial`→final rename. Lab: Inkling Load unblocked after clear. |
| **PM1** | Public mode + BYO keys: cloud only in Public (ISS-091) | In tree → bake v0.8.9 | Session mode **Public**; Vault/Ephemeral local-only with A0 provider force + egress cloud-LLM block; keys preserved in sidecar; Public = fresh chat + pre-send disclosure. |
| **SG1** | Strata engine → components + :8080 glue (ISS-092) | In tree + lab stick → bake v0.8.9 | Install/link `strata-engine-*` into components + pin; **`stickllm-strata-openai`** bridges Strata’s private port/API-key OpenAI onto StickLLM `:8080` for A0 (desktop defaults 18500+, not 8080). Prerequisite for **ST1** Models Load. Lab: engine 0.1.70 + Ornith on 192.168.72.50. |
| **ST1** | Strata: Models › Load works when Strata is active (ISS-081) | In tree → bake v0.8.9 | Models › Load / activate under Strata → `experimental_strata_model_activate` (`--model-path` + exp-engine restart + `:8080` bridge). |
| **AJ1** | A0 open_file HTML JS blocked (ISS-093) | In tree + lab stick → bake v0.8.9 | `/browser-pages/` dual CSP (`unsafe-inline` + StickLLM `script-src 'self'`) intersected → inline games dead. Skip default CSP on that path; HEAD too. Lab hotfix on 192.168.72.50; **user verified** Space Invaders JS works (2026-11-30). |
| **RC1** | RAM download/cache opt-in default off (ISS-094) | In tree → bake v0.8.9 | Disable ram+usb download land + USB→RAM Load stage by default; Models settings checkbox to enable; Clear RAM cache frees unused stage (keeps actively loaded shm model). ISS-090 drain reclaim unchanged when RAM mode on. |
| **FD1** | StickApp secure file downloads (ISS-095) | In tree → bake v0.8.9 | Mux allowlist `/api/files` + identity `/api/files/read` (extends ISS-064; do not reopen). StickApp markdown → clickable download chips via authenticated StickLink; inline images preserved. Client in `stickapp/` (build bump). Min ship = save original file to device. |

## Later (not must-bake for v0.8.9)

| # | Item | Status | Notes |
|---|------|--------|-------|
| **MD1** | Multi-device pairing up to 8 on one stick / shared vault (ISS-077) | Agreed → plan / implement post-0.8.9 | Phase 1: concurrent LAN + StickLink sessions, one vault. Phase 2: admin/roles / separate vaults — open. |
| **CW1** | Phone Chat / Work / A0 (ISS-078) | Agreed → plan / implement post-0.8.9 | Chat = `/api/chat` (old UI); Work = simplified A0; A0 = full. **Explicit Chat→A0 handoff** (send to agent / mode switch; soft suggest OK; auto-escalate later). StickDroid + web client. |
| **WA1** | Phone web client stickllm.com/app (ISS-079) | Agreed → roadmap post-0.8.9 | APK alternative; QR → connect → site. Fix connection/timeouts before calling it shipping. |
| **MY1** | Experimental Maya + Inkling 2 Mini (ISS-080) | Agreed → future (after ST1) | [alesha-pro/maya-inkling-mini](https://github.com/alesha-pro/maya-inkling-mini): **3090** ~125 / ~200 DSpark. Keep NInfer; Maya = Inkling-fast. Not sfnx. |
| **AS1** | Remote App store catalog (ISS-085) | Agreed → future post-0.8.9 | Signed remote list to add/remove/update Apps rows without rebake; ISO seed + blocklist stay local/fail-closed. |

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.

**After v0.8.9 ships:** move rows to Closed; start `docs/NEXT-0.8.10.md`.
