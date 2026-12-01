# Pending for v0.8.10

Post–**v0.8.9 lab flash** punch list. Shipping tag/ISO must be a **new** name
(`v0.8.10` / `StickLLM-v0.8.10.iso`) — never overwrite `v0.8.9` lab ISO
(`47d2d510…`) or shipped `v0.8.8` (`c5aa2305…`).

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.8.iso`** | N (shipped) · checksum `c5aa2305…` |
| **Local bake `StickLLM-v0.8.9.iso`** | Lab-flashed Lexar 2026-12-01 · `47d2d510…` · **not SHIPPED** (no tag/Drive cut yet) |
| **This file** | New product fixes after the v0.8.9 lab ISO — do **not** pretend they are in that ISO without rebuild |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **VD1** | Delete corrupt / present-locked vault (ISS-096) | In tree + lab stick → bake v0.8.10 | find-vault lists non-LUKS; destroy/erase-setup + Settings/Setup UI can wipe damaged `stickllm-vault.img` without passcode; LUKS still requires pass. Lab Lexar @ 10.0.0.165 hotfixed 2026-12-01 (synthetic corrupt blob delete kept sibling `models/`). |
| **VS1** | Vault create shrink to free space (ISS-097) | In tree + lab stick → bake v0.8.10 | Default 32 GiB; if free &lt; requested, shrink to free − reserve; hard refuse only when too small for usable vault. No auto SPACE-OK past shortage. Lab Lexar hotfixed 2026-12-01. |
| **AZS1** | Move A0 to SSD free-space precheck (ISS-097) | In tree + lab stick → bake v0.8.10 | Refuse move before copy when SSD free &lt; seed need + headroom; clear UI error. Lab Lexar hotfixed 2026-12-01 (agent.py). |
| **VT1** | Vault create control timeout (ISS-098) | In tree + lab stick → bake v0.8.10 | Gateway `vault_setup`/`vault_create_file`/`vault_grow` 180→**1800 s**; control setup/grow subprocess 600→**1800 s**. Lab: 16 GiB create ≈337 s on host SSD exceeded old 180 s UI budget. |
| **VT1** | Vault create control timeout too short (ISS-098) | In tree → bake v0.8.10 | Gateway default 180s + control setup 600s were too short; raised `vault_setup`/`vault_create_file`/`vault_grow` to **1800s** (lab 16 GiB ~337s @ 10.0.0.165). |

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
