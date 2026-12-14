# Production update-signing key (Nink only)

Every StickLLM update is signed. A stick installs an update only if its signature matches the **public** key baked into the stick. The **private** key signs updates, lives only with Nink, and is never held by an agent, the repo, OneDrive, email or chat. (Plan: `plans/v0.8.16-ab-layout-and-updates.md` section 9.2; follow-up ISS-184.)

## The production key (public half, recorded 2026-12-04)

Nink generated the production key offline with `scripts/make-update-key.py`. Only the public half is in the repo.

| | |
|---|---|
| Key id | `prod-2026-12` |
| Public key (base64, 32 bytes) | `Gbdqz/xFAtbDzpNo8D1B5/KroyvSRANj2Y8zRSGYucA=` |
| Fingerprint (SHA-256 of the public key, first 16 bytes) | `FFD9:3FE5:8FCC:C043:F3CA:7D99:A238:5452` |
| Ready file for the next bake | `docs/update-pubkey.prod-2026-12.json` (staged; **not yet baked**) |

The agent re-derived the fingerprint from the public key and it matches Nink's. The private seed was never seen, requested or stored by an agent.

**Status: baked.** The image carries `prod-2026-12` (verified in the v0.8.25 squashfs, 2026-12-10). The v0.8.16 lab image baked the **lab** key (`lab-2026-12`). The key a given image trusts is read from its squashfs at signing time; Update Admin refuses a seed that does not match it ([UPDATE-SHIP.md](UPDATE-SHIP.md), key guard).

### What a prod-key bake changes

1. One file in the OS: copy `docs/update-pubkey.prod-2026-12.json` over `overlay/usr/local/share/stickllm/update-pubkey.json` (key id, public key, note). Nothing else in the code changes; the updater already reads that path.
2. The squashfs, and so the image and ISO, get a new SHA-256 (new build, new checksum file; never reuse a shipped name). Rebake and re-verify per `docs/DEV-WORKFLOW.md`.
3. Trust flips: that stick accepts only manifests signed by `prod-2026-12`; lab-signed manifests are rejected ("could not be trusted"); production-signed ones are accepted. The lab seed can no longer update it.
4. Publishing: `scripts/publish-update.py` will allow `--channel stable` only for manifests that verify under this non-lab key (and with `--confirm-stable PUBLISH-STABLE`).
5. Test before shipping: prod-signed manifest on a prod-key lab stick is accepted; a lab-signed one is rejected; with no manifest the screen says "No update server is available yet."

### Moving a lab-key stick (v0.8.16) to the production key

This works by design with the existing updater, with one condition. A lab-key stick trusts lab-signed manifests, and the update it installs is a whole OS slot (kernel, initrd, squashfs), which contains `update-pubkey.json`. So: build the next OS slot with the production key file inside it, **sign that update with the lab seed**, publish it to the lab channel (or to stable once it is final; see the guard in `publish-update.py`), and let the stick install it. After the trial boot and commit, the stick runs the new OS and trusts only the production key. The condition: the lab seed must still exist and be used for exactly that one hand-over update, and `publish-update.py` refuses lab-signed manifests on `stable`, so the hand-over goes on a channel the lab sticks are pointed at (`update-url` / lab channel), not on stable. Sticks flashed straight from a prod-key image need no hand-over.

## 1. Create the key (once, offline)

Best on an offline PC, with a USB stick plugged in. From the repo folder:

```powershell
cd C:\Users\peter\stickllm-main-wt
C:\Python314\python.exe scripts\make-update-key.py
```

- It asks where to save the private key. Press Enter to use the USB drive (if exactly one is plugged in) or type a folder. It refuses OneDrive, other cloud-synced folders and the repo.
- It refuses to overwrite an existing key. Nothing is ever replaced or deleted.
- It writes a folder `stickllm-update-key-<key id>` containing `update-signing-seed.bin` (**private**) and `update-pubkey.json` (public).
- It prints only the **public key** and its **fingerprint**. The private key is never shown.

## 2. Protect it

1. Copy the whole `stickllm-update-key-...` folder to a **second** USB stick or offline disk. Two copies, kept in different places.
2. Never email it, upload it, paste it into chat, or put it in the repo or OneDrive.
3. If both copies are lost, no new update can be signed for sticks that trust this key (they would have to be reflashed). That is why there are two.

## 3. Hand over only the public half

Tell the agent the public key and the fingerprint (or the `update-pubkey.json` file). The agent compares the fingerprint with you before using it.

## 4. How the public key gets baked in

1. Replace `overlay/usr/local/share/stickllm/update-pubkey.json` with the generated `update-pubkey.json` (commit it).
2. Rebake the image (new version, new SHA-256). Before shipping, test with a lab stick that has the production key: a production-signed manifest is accepted, a lab-signed one is rejected, and with no server the screen says "No update server is available yet."
3. Sign and publish with **Update Admin** from the `main` worktree, exactly as in [UPDATE-SHIP.md](UPDATE-SHIP.md) (the only signing process). With the USB attached it checks the bake (ISO/IMG hashes; slot from the ISO equals OS-A of the IMG), refuses a seed that is not the key baked in the image, signs with min-from 0.8.16, verifies the signed bundle the way a stick does, and uploads only after Nink confirms. Publishing refuses a manifest signed by the lab key on stable, and never overwrites an existing update file.

## 5. Rotating the key

A new key needs a transition, because a stick only trusts the one key baked into it:

1. Make a new key (step 1, a new key id).
2. Build a new OS image that contains the **new** `update-pubkey.json`, and sign that update with the **old** key. Sticks accept it (old key still trusted), reboot into it, and from then on trust only the new key. The key guard refuses this unless the old key's public file is named as the hand-over signer (`handover_pubkey`; see UPDATE-SHIP.md, key hand-over).
3. Sign later updates with the new key. Keep the old key until no stick still runs the old public key.
4. If the old key is lost or leaked, existing sticks cannot be moved by an update. Reflash them. Treat a leaked private key as urgent: stop publishing updates signed by it.

## 6. Release gate: which key may go into which image

`scripts/build.sh` runs `scripts/check-release-key.py` before the bake (tests: `tests/test_release_key_gate.py`):

| Build | Command | Lab key baked | Production key baked |
|---|---|---|---|
| **Customer-bound release** | `STICKLLM_BUILD_KIND=release ./scripts/build.sh` | **Build fails** | Allowed only if it equals the staged `docs/update-pubkey.prod-*.json` |
| Lab / test image (default kind) | `STICKLLM_BUILD_KIND=lab STICKLLM_ALLOW_LAB_KEY=1 ./scripts/build.sh` | Allowed with a loud "LAB-KEY IMAGE, NOT FOR CUSTOMERS" banner; without `STICKLLM_ALLOW_LAB_KEY=1` the build fails | Allowed |

Every customer-bound image must be baked with the production key `prod-2026-12`. v0.8.16 for Drive F and the update test is a deliberate lab-key bake (Nink, 2026-12-04) and is not for customers. **Keep the lab signing seed** until every lab stick has been moved to the production key through a lab-signed update (section 5, rotation); only then retire it.

## 7. The lab key is lab-only

The tree currently bakes the **lab** public key (`lab-2026-12`). Its private seed sits outside the repo on the maintainer PC. Sticks with the lab key accept manifests signed by the lab seed from any host, and reject production-signed ones. Lab-signed test updates may only be published to the `v1/lab/` path, never to `v1/stable/`. Retire the lab seed once no lab-key stick still needs updating.

## 8. Promote a tested lab image to the production key (no rebake)

ISS-312 / PROMO1 (FIX-LIST item 36). v0.8.25 was baked and hardware-tested with `lab-2026-12`, then fully rebaked with `prod-2026-12` to ship. `scripts/promote-to-prod.py` instead turns the **exact tested lab bake** into a production bake folder and proves that nothing else changed. It is a step **before** the one signing process, not a second one: it never reads a seed, signs, uploads or tags. Tests: `tests/test_promote_to_prod.py`.

> **Status (ISS-315 / PROMO2, 2026-12-11): the ISO repack path is known-degraded and UNPROVEN. Do not use promote for a stable release** until the ISO rebuild below is fixed and a promoted image has passed a boot test on a lab stick.
>
> - **First real run** (v0.8.26 lab twin, Docker, offline container, 18.5 min): squashfs and IMG OS-A changed exactly as intended (only `build-kind` + the release marker; IMG byte-identical outside OS-A; `check-release-key.py` and `check-build-kind.py --expect release` PASS). But the `xorriso -indev … -outdev … -boot_image any replay` ISO repack **dropped the Joliet tree, moved the session start from LBA 0 to 48, replaced the bake's date-derived GPT GUIDs with random ones and moved the EFI partition (LBA 820 → 752)**. None of that shows in a file list. The **ISO structure gate** now compares xorriso's El Torito / system-area / TOC report of the lab and promoted ISO and refuses on any of these (or on an unreadable report), so the replay path cannot pass silently: today every promotion is REFUSED at that gate.
> - **Follow-up (proper fix, not done):** rebuild the promoted ISO the way the bake made it: the bake's own recorded command in `.disk/mkisofs` (live-build `xorriso -as mkisofs …`), with `SOURCE_DATE_EPOCH` set to the lab ISO's `--modification-date`, hard links restored (files sharing one data extent in the lab ISO, e.g. `live/initrd.img` ↔ `live/initrd.img-<kver>`, `live/vmlinuz` ↔ `live/vmlinuz-<kver>`) and the extracted tree's mtimes kept. A partial trial reproduced the lab ISO's size and system area (MBR/GPT) exactly; only directory timestamps were still off when it stopped. Byte-identity is not proven.
> - **Input must be a lab-key image.** The tool promotes an image that trusts `lab-2026-12`. The v0.8.26 lab twin already trusts `prod-2026-12` (it differs from release by `build-kind` and lab-only py-spy/pip files), so promote refuses it ("nothing to promote"); the v0.8.25 lab-key bake no longer exists (overwritten by its prod rebake). A real promotion needs a fresh lab bake with `lab-2026-12`.
> - Also fixed by the first run: the `unsquashfs -lln` gate no longer compares directory sizes (an added inode shifts directory tables), and `isolinux/isolinux.bin` / `isolinux/boot.cat` may change only in their LBA fields (boot-info table bytes 8–15; boot-catalog load RBA), byte-checked from copies in `proof/iso-boot/`.

**What changes, and nothing else** (the gates refuse the promotion on any other difference):

| Where | Allowed difference |
|---|---|
| squashfs | `usr/local/share/stickllm/update-pubkey.json` = the production key file (content only; mode, owner, mtime kept) |
| squashfs, `--target-kind release` only | `etc/stickllm/build-kind` `lab` → `release`; `etc/stickllm/release-no-maintenance-ssh` added (empty, same mode/owner/mtime as `build-kind`). This is exactly what `build.sh --kind release` writes, so stable's release-only rule (KIND1) holds. |
| ISO | `live/filesystem.squashfs`, and the squashfs line of `md5sum.txt`/`sha*sum.txt` if the ISO has them; `isolinux/isolinux.bin` and `isolinux/boot.cat` in their LBA fields only. ISO structure (Joliet/Rock Ridge trees, session start, partition offset, GPT GUIDs, EFI partition LBA) must equal the lab ISO's |
| IMG | OS-A (`STICKLLM-OSA`): `live/filesystem.squashfs` + `SLOT-MANIFEST`; same partition offset, size, label and filesystem UUID. Every byte outside OS-A (GPT, boot, OS-B, settings, Data) identical; vmlinuz and initrd identical. |

The squashfs is repacked with the lab squashfs's own options (compressor, block size, compressor options, flags, mkfs time), read from its superblock. The initrd is never rewritten: if it carries the update key the tool refuses and you rebake. `opt/stickllm/ui/stickllm.json` (version, `commit`, `build_time`) stays byte-identical, so the stamp commit is still the lab bake's commit.

**Inputs:** the lab bake folder (`StickLLM-vX.Y.Z.img`, `StickLLM-vX.Y.Z-ab-source.iso`) whose sha256 equal the hashes recorded when it was flashed and tested (`--lab-sums`, sha256sum format), and the public `docs/update-pubkey.prod-2026-12.json`. The key file must hold only the public fields, its fingerprint must equal the recorded `FFD9:3FE5:8FCC:C043:F3CA:7D99:A238:5452`, and it must be the staged prod file. The lab image must really be a lab build (lab key, `build-kind` lab, no release marker, version X.Y.Z, a stamped commit).

**Run** (Windows, from a local-disk worktree on `main`; Docker Desktop running; never OneDrive):

```powershell
# once, with network: the offline tools image (debian:bookworm, same base as the bake)
C:\Python314\python.exe scripts\promote-to-prod.py tools-image
# inputs only, writes nothing
C:\Python314\python.exe scripts\promote-to-prod.py promote --dry-run --lab-dir E:\bake\v0.8.26-lab `
  --version 0.8.26 --lab-sums E:\bake\v0.8.26-lab\SHA256SUMS `
  --prod-pubkey docs\update-pubkey.prod-2026-12.json --target-kind release --out-dir E:\bake\v0.8.26
# the promotion (container runs with --network none; output folder must not exist)
C:\Python314\python.exe scripts\promote-to-prod.py promote --lab-dir E:\bake\v0.8.26-lab `
  --version 0.8.26 --lab-sums E:\bake\v0.8.26-lab\SHA256SUMS `
  --prod-pubkey docs\update-pubkey.prod-2026-12.json --target-kind release --out-dir E:\bake\v0.8.26 `
  [--lab-signed-manifest <lab-signed manifest.json>] [--prod-signed-manifest <prod-signed manifest.json>]
```

It refuses when the output folder exists, when `checksums/vX.Y.Z.sha256` already exists (that version is recorded and immutable), or on a OneDrive path. Scratch: the Docker volume `stickllm-promote-work` (unpacked rootfs, about twice the squashfs size) and `--host-tmp` for 7-Zip reads.

**Proof** (all must PASS, else `PROMOTE-PROOF.json` says `REFUSED` and no `SHA256SUMS` is written): file manifests (content, mode, owner, mtime, xattrs) and `unsquashfs -lln` listings of the lab vs promoted squashfs; ISO file list; OS-A file list; superblock options; IMG bytes outside OS-A; slot guard (ISO `live/*` = IMG OS-A `SLOT-MANIFEST`); an independent host read of the promoted squashfs (`check-release-key.py` and `check-build-kind.py` for the target kind, version stamp unchanged); trust self-test with public material only (a manifest signed by any other key is rejected by the promoted image key; optional real lab-signed manifest rejected and prod-signed manifest accepted). Output folder: `StickLLM-vX.Y.Z.img`, `StickLLM-vX.Y.Z-ab-source.iso`, `SHA256SUMS`, `PROMOTE-PROOF.json` (lab and promoted hashes, key ids and fingerprints, stamp commit, every diff), `PROMOTE-DIFF.txt`, `proof/`.

**After the proof, the normal release process, unchanged:**

1. Add `SHA256SUMS` as the new file `checksums/vX.Y.Z.sha256` on `main` (never edit an existing one). `promote-to-prod.py verify --out-dir <folder>` re-hashes the files against the proof and that checksum file.
2. Hardware smoke of the promoted IMG (new bytes; a release target also turns maintenance SSH off): flash a lab stick ([FLASH.md](FLASH.md)), boot to the kiosk, About shows X.Y.Z, SEC-08 (release marker present, no test-mode sudo). A promoted image is not tested until this is done.
3. Sign and verify in **Update Admin** ([UPDATE-SHIP.md](UPDATE-SHIP.md)) with the promoted folder as the bake folder: checksums, slot guard, build kind (stable needs `release`), key guard (the prod seed must match the promoted image key), sign, post-sign verify (prod-signed accepted by the image key, the lab key does not accept it). The seed is read only there, by path.
4. Lab update test, then Nink's go; tag per the [RELEASE.md](RELEASE.md#release-tag-rule-iss-301--tag1) tag rule on the stamped commit printed in the proof.
5. Downloads: `scripts/publish-downloads.py` uploads the ISO and checksum files only; the IMG is never uploaded.
