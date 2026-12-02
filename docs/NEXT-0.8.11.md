# Pending for v0.8.11

Post–**v0.8.10 lab flash** punch list. The local
`StickLLM-v0.8.10.iso` is already built, so fixes made after that cut cannot
be folded back into the same name. This file is the carry-forward list for
the next build.

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **Local bake `StickLLM-v0.8.10.iso`** | Already built and lab-flashed; not to be overwritten or rebuilt under the same name |
| **This file** | New fixes after the v0.8.10 cut bake in **v0.8.11** |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **NM2** | Docker bridge must not look like a LAN cable (ISS-110) | In tree → bake v0.8.11 | `net_info()` and LAN-IP detection now ignore `docker0` and other virtual interfaces. Ethernet is reported only for a physical interface with carrier (or IP/carrier in the UI). |
| **NM3** | Enter continues from the Wi‑Fi fields (ISS-111) | In tree → bake v0.8.11 | Enter in the setup wizard SSID/password clicks **Continue**; Enter in Settings → Network SSID/password clicks **Join Wi‑Fi**. |
| **VT2** | Detect target FS before vault create; 4–8 GiB on exFAT + live stage/progress (ISS-112) | In tree → bake v0.8.11 | Detects target FS (`exfat`/`vfat`/sparse) before create; offers 4–8 GiB on exFAT (4 GiB recommended, 3 GiB max on FAT32, no expansion promise); uses `mkfs.ext4 -E nodiscard,lazy_itable_init=1,lazy_journal_init=1`; shows live size, stage, and progress while keeping kiosk responsive; clear error + cleanup on failure. Baked-ISO verification (create, unlock, save test file, reopen after reboot) required before shipping v0.8.11. |

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
