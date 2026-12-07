# End-to-end update test on the lab stick (lab key, `lab` channel only)

Prepared, not run. Run only after v0.8.16 is flashed and booted, and only after Nink says the lab stick may be touched. Everything here is lab-signed and published under `v1/lab/`. Nothing goes to `v1/stable/`, so no production stick or default check ever sees it. (ISS-184, ISS-183.)

## Prerequisites

- Stick runs v0.8.16 in A/B mode (slot A active), Data grown, About shows the version.
- Lab seed present locally: `C:\Users\peter\sticklink-secrets\update-signing-lab\seed.bin` (never printed or copied into the repo).
- R2 token file readable locally (read at run time by `scripts/publish-update.py`, never printed).
- `updates.stickllm.com` resolves from this PC (if the local resolver still caches the failure, `ipconfig /flushdns`) and from the stick's network.

## Steps

1. **Slot contents.** Take the running OS slot files (`live/vmlinuz`, `live/initrd.img`, `live/filesystem.squashfs`) from the baked image's slot A into a scratch folder. Same OS content under a higher version is enough to test the mechanism.
2. **Build the signed bundle (lab seed, version 0.8.17 test):**
   `C:\Python314\python.exe scripts\make-update-bundle.py --slot-dir <scratch> --version 0.8.17 --url https://updates.stickllm.com/v1/lab/StickLLM-os-0.8.17.tar --seed-file C:\Users\peter\sticklink-secrets\update-signing-lab\seed.bin --out-dir out\update-0.8.17-lab --min-from 0.8.16 --notes "LAB TEST ONLY"`
3. **Dry run, then publish to the lab channel:**
   `C:\Python314\python.exe scripts\publish-update.py --bundle-dir out\update-0.8.17-lab --channel lab --dry-run`, then the same without `--dry-run`.
4. **Point only the lab stick at the lab channel** (no rebuild): write one line to `/mnt/stickllm-data/stickllm/update-url`:
   `https://updates.stickllm.com/v1/lab/manifest.json` (it is a full URL; the channel is not substituted). Alternative: `STICKLLM_UPDATE_CHANNEL=lab` in the updater service environment.
5. **Check** (About > Updates > Check, or `stickllm-updater check`): expect state `available`, version 0.8.17, notes "LAB TEST ONLY". Before step 3 the same click must say "No update server is available yet." or the manifest-missing equivalent.
6. **Download + verify**: install; watch `/run/stickllm/update.json` go `downloading` (kill the network briefly to prove Range resume), `verifying` (tar SHA-256 equals the manifest, SLOT-MANIFEST read-back), `staged`, `installing`.
7. **B-slot write**: confirm only slot B (`STICKLLM-OSB`) changed (slot A hashes identical to before), `grubenv` shows trial slot B, tries left 3.
8. **Trial boot and commit**: reboot; stick boots slot B; health check passes; `stickllm-os-commit` makes B the committed slot. Then force a failing trial (tamper the next test bundle) to prove rollback to A after tries run out.
9. **Negative tests**: a manifest signed by a random key shows "could not be trusted"; a manifest whose tar hash is wrong is rejected before any slot write; with the update-url file removed, the lab stick returns to the default (planned host).
10. **Cleanup**: `scripts\publish-update.py --unpublish-lab 0.8.17`; remove `/mnt/stickllm-data/stickllm/update-url`; record results in ISS-184 / ISS-183.

## Guard rails

- The lab key is trusted by every v0.8.16 stick, so a lab-signed manifest on `v1/stable/` would be a real update to them. `publish-update.py` refuses that and refuses any tar overwrite.
- Do not run this against the real lab stick (10.0.0.165) without Nink's go and a fresh identity backup (`docs/SWITCH-STICK-TO-PRODUCTION.md`).
