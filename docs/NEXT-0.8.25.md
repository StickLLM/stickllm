# NEXT — v0.8.25 (lab test bake)

**Status:** Lab bake from `cursor/v0825-vaults-boot-982b` (from `f7cd5a2`), merged to `main` and tagged `v0.8.25` (2026-12-10). Lab only; not a public release.

**Lab bake (2 of 2, tip `7ff7e50`):** `E:\stickllm-v0820-out\v0.8.25\` — IMG `bde3e6cd022480f2ecdc898939ae837f8d1dc6278a9de316af5742f13b949cb5`, ISO `32720ade3b6c1da1673606fc0741dfa3a43eb245f18881bd2c415c57454b8bb0` (`checksums/v0.8.25.sha256`). Lab build — not a shipping release.

**Merged + tagged:** PRs #26 (`4282000`) and #27 (`c8c421b`) on `main`; annotated tag `v0.8.25` on `c8c421b` (differs from the baked tip `7ff7e50` only by `checksums/v0.8.25.sha256` and two docs files). **Lab update (2026-12-10):** signed by Nink in Update Admin (prod-2026-12), published to `v1/lab/` only; lab test stick 10.0.0.165 updated 0.8.18 → 0.8.25 and committed slot b — **passed**. See [UPDATE-SHIP.md](UPDATE-SHIP.md#history).

Source: `E:\stickllm-manuals\FIX-LIST-next-version.md` items 24–32 and `TEST-RESULTS-v0.8.24-selftest-run1-2026-12-10.md`.

## Must bake

| ID | Item | Status |
|----|------|--------|
| MVAULT1 | Item 24: several vaults, one passcode; unlock/lock all; per-vault wrong-PIN wipe; all-or-nothing re-key with slot rollback; registry migration (ISS-288) | In tree → bake v0.8.25 |
| VDL1 | Item 25: download/import into a vault (`.partial` inside the vault); move-to-vault lists SSD/host models (ISS-289) | In tree → bake v0.8.25 |
| BIGDRV1 | Item 26: vault cap = host free space; STICKLLM-DATA grows on the boot disk only; >512 GiB boot SSD accepted when the live medium names it (ISS-290) | In tree → bake v0.8.25 |
| MOE1 | Item 27: MoE expert-cache flags + card section + per-GPU `model-defaults.toml` (ISS-291) | In tree → bake v0.8.25 |
| MCFG2 | Item 28: config card layout (column, 90vh, scrolling body, pinned actions) (ISS-292) | In tree → bake v0.8.25 |
| BOOTREG1 | Item 29: boot regression — non-blocking close-dialogs, KMS bind wait, software GL fallback, first-paint mark, iommu=pt/amd_pstate gated to `tunetest`, A0 after desktop at idle I/O (ISS-293) | In tree → bake v0.8.25 (boot timing needs Nink at the stick) |
| TSYNC1 | Item 30: timesyncd ordering cycle drop-in removed (ISS-294) | In tree → bake v0.8.25 |
| SUDO10 | Item 31: no `(ALL:ALL) ALL` for `stickllm-test`/`stickllm`; log groups on test boots only (ISS-295) | In tree → bake v0.8.25 |
| SELFTEST2 | Item 32: SUDO-06/09, BOOT-03/07/08, KIOSK-07, UI-01/02, VAULT-01..03, DATA-01 (ISS-296) | In tree → bake v0.8.25 |

## Truth table

| Item | Proven in this run | Needs the stick |
|------|--------------------|-----------------|
| 24–26 | Unit tests (fake runner) + real LUKS2 on loop ext4/NTFS (2.55 TiB sparse blobs) and exFAT; real re-key of main + extra vault | VAULT-03 (kiosk add / download / re-key), DATA-01 |
| 29 | Unit/source tests only | GRUB → UI time, `tunetest` variants, no white page |

## Acceptance

Self-test `tools/selftest/run-selftest.py` with the v0.8.25 YAML; VAULT-03 and boot timing by Nink.
