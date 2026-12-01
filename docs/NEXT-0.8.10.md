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

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
