# Flashing StickLLM to USB

**Warning:** Flashing a hybrid ISO **erases** the target USB. Confirm the device
node / disk number before writing.

## Get the ISO

| Image | Where | Checksum |
|---|---|---|
| **Current** v0.8.18 | R2 `downloads/v0.8.18/` (`StickLLM-v0.8.18-ab-source.iso` + prefer `.img` for A/B) | [`checksums/v0.8.18.sha256`](../checksums/v0.8.18.sha256) → ISO `4d44e3c2…` / img `859d2f47…` |
| **N-1** v0.8.15 | listed in `https://updates.stickllm.com/downloads/latest.json` | [`checksums/v0.8.15.sha256`](../checksums/v0.8.15.sha256) |

**Hash of record is in this repo.** Verify the download against that digest. Listing: `https://updates.stickllm.com/downloads/latest.json`. Never overwrite shipping names with different contents. Rolling window: **N** = v0.8.18, **N-1** = v0.8.15 — see [RESTORE.md](RESTORE.md).

**Shipped v0.8.18 does not include VS3/UPB1** (queued for v0.8.19).

## v0.8.16 and later: partitioned A/B image (`StickLLM-vX.Y.Z.img`)

From v0.8.16 the product is a raw partitioned disk image, not a hybrid ISO. Write the **whole** image to a
**32 GB or larger** USB stick (v0.8.29+; flasher refuses smaller targets in plain language). On first boot the
Data partition grows to the end of the stick. From v0.8.29 Agent Zero is **pre-expanded on Data** at bake time —
boot uses that tree directly (no long first-boot `docker load` / unpack). Windows: Rufus **DD Image** mode
(`.img` or `.img.xz`), or the maintainer tool `scripts/flash-image-win.py`. Linux: `dd` / `xzcat | dd`.
UEFI only (no legacy BIOS, no Secure Boot). A v0.8.15 stick is reflashed once (re-pair the phone); after that
updates are in place from About > Updates.

**Required after every lab flash (ISS-193):** full SHA-256 read-back of the **written image byte range** against
the source `.img` (not partition layout alone). `scripts/flash-image-win.py` always does this and refuses
`--no-verify`. Layout-only checks missed a corrupt OSA on Drive F. Watch the log for mid-stream `FAIL WriteFile` /
short write / `WARN slow write` (USB stall). Linux: `cmp -n "$(stat -c%s IMAGE)" IMAGE /dev/sdX` after `dd`.

## Verify SHA-256

```powershell
(Get-FileHash .\StickLLM-v0.8.18-ab-source.iso -Algorithm SHA256).Hash
```

```bash
sha256sum StickLLM-v0.8.18-ab-source.iso
```

## Windows

1. Download [Rufus](https://rufus.ie/).
2. Select the verified ISO.
3. Choose **DD Image** mode (not ISO mode).
4. Write to the USB stick.
5. **Full readback (required for v0.8.0+):** compare the written ISO byte length back from the USB to the source ISO (byte-for-byte). Fail the flash if they differ. Maintainer lab: elevated `out/safe-flash-lexar-auth.py` (or Samsung script) now does write + readback.

After an isohybrid flash, Windows often shows **no drive letter**. The disk is
still there — confirm with disk number / size / bus (Get-Disk), not Explorer.

Avoid naive PowerShell `FileStream` raw write (Access Denied even when elevated).

## Linux

```bash
lsblk -d -o NAME,SIZE,MODEL,TRAN
# REPLACE sdX with your USB device
sudo wipefs -a /dev/sdX
sudo dd if=StickLLM-v0.8.18.img \
  of=/dev/sdX bs=4M status=progress oflag=sync
# Full readback (required for v0.8.0+)
sudo cmp -n "$(stat -c%s StickLLM-v0.8.18.img)" StickLLM-v0.8.18.img /dev/sdX
sudo eject /dev/sdX
```

Optional helper (same `dd` path; ISO name still works for hybrid restores):

```bash
ISO=StickLLM-v0.8.18.img ./scripts/flash-linux.sh /dev/sdX
```

## macOS

```bash
diskutil list
ISO=StickLLM-v0.8.18.img ./scripts/flash-macos.sh /dev/diskN
```

## After flash

1. Eject the stick.
2. Follow [BOOT.md](BOOT.md).
3. First boot can claim free space as `STICKLLM-DATA` for durable model downloads,
   and reserve about 256 MB beside the live image for the encrypted settings
   partition (same vault passcode; not a file inside the ISO). Until DATA
   exists, models live in RAM and are lost on reboot. Preferred layout vs dual USB:
   [USB-LAYOUT.md](USB-LAYOUT.md).
4. Confirm Debian 13: `grep VERSION_ID /etc/os-release` should show `13`.

## Debian 13 line — **v0.8.18**

NInfer-all Linux builds need **Debian 13**. Current artifact:
`StickLLM-v0.8.18-ab-source.iso` / `.img` under R2 `downloads/v0.8.18/` (fresh image, not an in-place dist-upgrade),
flashed then verified with a **full readback** of the written bytes. See
[DEBIAN13-EXPERIMENTAL.md](DEBIAN13-EXPERIMENTAL.md). Never overwrite shipping names
(`v0.8.18`, `v0.8.15`, older `v0.8.x` if still published).
