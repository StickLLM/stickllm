# Flashing StickLLM to USB

**Warning:** Flashing **erases** the target USB. Confirm the device
node / disk number before writing.

## Prefer in-place update when you can

Sticks already on the A/B layout (**v0.8.16+**) update from **About → Updates → Check**
(stable by default). That keeps the vault and StickLink identity. Reflash only for a
**new stick**, a damaged OS, or when Nink asks for a clean image test.

## Get the image (v0.8.29+)

| Artifact | Where | Notes |
|---|---|---|
| **Consumer flash file** | R2 / downloads: `StickLLM-vX.Y.Z.img.xz` | Preferred. Rufus and balenaEtcher flash **without unpacking**. |
| **Raw IMG** (lab / verify) | bake out folder `StickLLM-vX.Y.Z.img` | Same bytes as the decompressed `.xz`. |
| **Dual digests** | publish folder `SHA256SUMS` | Lists raw `.img` **and** `.img.xz` hashes. |
| **Repo hash of record** | [`checksums/vX.Y.Z.sha256`](../checksums/) | Uncompressed `.img` (and ISO when published). |

Listing: `https://updates.stickllm.com/downloads/latest.json`. Never overwrite shipping names with different contents. Rolling window: see [RESTORE.md](RESTORE.md).

**Current public N** remains **v0.8.18** until GO-4 uploads v0.8.29; lab/release bake artifacts for **v0.8.29** live under the bake out dir (e.g. `D:\stickllm-build\outs\v0.8.29\`).

## Stick size and layout (v0.8.16+)

Write the **whole** partitioned disk image to a **64 GB or larger** USB stick.
**32 GB sticks are unsupported** (the ~26.75 GiB image may physically fit; do not sell or document them as supported).

On first boot the Data partition grows to the end of the stick. From **v0.8.29** Agent Zero is
**pre-expanded on Data** at bake time — first boot uses that tree (no long `docker load` / unpack).
UEFI only (no legacy BIOS, no Secure Boot).

**Required after every lab flash (ISS-193):** full SHA-256 read-back of the **written image byte range**
against the source raw `.img` (not partition layout alone). `scripts/flash-image-win.py` always does
this and refuses `--no-verify`. For a consumer Rufus `.img.xz` flash, confirm GPT layout + written
size matches the raw IMG length (see Findings). Linux lab: `cmp` after decompress or against a
kept raw `.img`.

## Windows — consumer path (proven v0.8.29)

1. Download `StickLLM-vX.Y.Z.img.xz` (or use the verified lab publish folder copy).
2. (Recommended) Check the `.xz` sha256 against the downloads / publish `SHA256SUMS`.
3. Open [Rufus](https://rufus.ie/) **4.x**.
4. Select the USB (**64 GB or larger**). Confirm disk number / size / bus with `Get-Disk` if unsure.
5. Select **`StickLLM-vX.Y.Z.img.xz`** as the boot image.
6. Choose **DD Image** mode when Rufus asks (not ISO mode). Write.
7. Alternate: **balenaEtcher** → select the same `.img.xz` → flash.
8. When Rufus shows **READY**, eject and boot. Windows often shows **no drive letter** — that is normal; confirm with `Get-Disk`, not Explorer.

Avoid naive PowerShell `FileStream` raw write (Access Denied even when elevated). Maintainer lab raw-IMG path: elevated `scripts/flash-image-win.py` / Lexar safe-flash scripts — [FLASH-USB-RUNBOOK.md](FLASH-USB-RUNBOOK.md), [MAINTAINER.md](MAINTAINER.md).

## Linux

```bash
lsblk -d -o NAME,SIZE,MODEL,TRAN
# REPLACE sdX with your USB device (64 GB+)
xz -t StickLLM-vX.Y.Z.img.xz
xzcat StickLLM-vX.Y.Z.img.xz | sudo dd of=/dev/sdX bs=16M status=progress conv=fsync
sudo eject /dev/sdX
```

Or decompress then `dd` the raw `.img`, or flash the `.img.xz` in Etcher. Optional helpers still accept a raw `.img`:

```bash
ISO=StickLLM-vX.Y.Z.img ./scripts/flash-linux.sh /dev/sdX
```

## macOS

```bash
diskutil list
# prefer: xzcat … | sudo dd …   or decompress then:
ISO=StickLLM-vX.Y.Z.img ./scripts/flash-macos.sh /dev/diskN
```

## After flash (new stick)

1. Eject the stick; boot USB first (UEFI; Secure Boot off) — [BOOT.md](BOOT.md).
2. Complete vault / Wi‑Fi setup when prompted. **Without a working vault/Wi‑Fi, About → Updates shows “Current Version” even when a newer release exists** (host unreachable).
3. Confirm About shows the expected version (e.g. **v0.8.29**).
4. **Agent Zero** should open from the pre-expanded Data seed (may show a short readiness “step 6” wait on first start — expected cold start, not a reinstall).
5. **StickLink:** register or **transfer your existing account** onto this stick, then pair the phone again (reflash clears on-stick StickLink identity; entitlement follows the account).
6. Load a model and smoke-test chat if that is in scope for the test.

Preferred layout vs dual USB: [USB-LAYOUT.md](USB-LAYOUT.md). Vault after reflash: [VAULT.md](VAULT.md).

## Verify SHA-256 (raw IMG)

```powershell
(Get-FileHash .\StickLLM-v0.8.29.img -Algorithm SHA256).Hash
```

```bash
sha256sum StickLLM-v0.8.29.img
# or stream from xz:
xz -dc StickLLM-v0.8.29.img.xz | sha256sum
```

## Findings (append)

### 2026-12-14 — v0.8.29 `.img.xz` Rufus DD (Lexar 64 GB) — PASS

| | |
|---|---|
| File | `D:\stickllm-build\outs\v0.8.29\publish-img-xz\StickLLM-v0.8.29.img.xz` |
| xz sha256 | `e820604162e64212251a9f850448a3da4ec781bc21e8a47275e9baac9292b543` (~9.33 GiB) |
| Raw IMG sha256 | `fc337f0bb9c4c58736fde4fbb8ab8f816fe78248fd76940005c551080abe4470` (28 724 690 944 B) |
| Tool | Rufus 4.16, **DD Image**, ~16.5 min → READY |
| Target | Disk 2 Lexar USB, ~61.9 GB (`61865984000`), **64 GB class** |
| Post-flash | GPT 5 partitions (ESP 512 MiB + 2×6 GiB OS + 256 MiB + 14 GiB Data); `AllocatedSize` = raw IMG size; no drive letters (expected) |
| First boot | **v0.8.29**; Agent Zero opened; StickLink register / **transfer account**; test **PASS** |

Rufus may still display MBR/FAT32 fields in the UI after a DD write — trust `Get-Disk` GPT layout, not those labels.
