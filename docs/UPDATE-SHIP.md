# Ship an OS update to a stick

Repeatable Path L / Path P runbook. Host: `https://updates.stickllm.com` (Cloudflare R2 bucket `stickllm-updates`). No ISO required to *publish* an update once you have a slot directory (`live/vmlinuz`, `live/initrd.img`, `live/filesystem.squashfs`).

**Hard rules**

- Never put the Ed25519 seed or R2 secrets in the repo, chat, or ISO.
- Lab-signed manifests go only to `v1/lab/`. Stable refuses lab keys.
- Do not publish to `v1/stable/` without Nink’s explicit go + `--confirm-stable PUBLISH-STABLE`.
- StickApp is read-only for this flow.

## Trust matrix

| Stick pubkey (`update-pubkey.json`) | Accepts |
|-------------------------------------|---------|
| `lab-2026-12` | Lab-signed `v1/lab/` (or lab-signed anywhere it can fetch) |
| `prod-2026-12` | Prod-signed only |

Public keys in tree: `docs/update-pubkey.lab-2026-12.json`, `docs/update-pubkey.prod-2026-12.json`.

## Lab ship (maintainer PC)

1. **Slot** — from a live stick: copy `/run/live/medium/live/{vmlinuz,initrd.img,filesystem.squashfs}` into `slot/live/`, **or** use bake outputs after Nink says build.
2. **Create + sign**
   ```text
   C:\Python314\python.exe scripts\ship-update.py create ^
     --slot-dir <slot> --version <X.Y.Z> --channel lab ^
     --seed-file C:\Users\peter\sticklink-secrets\update-signing-lab\seed.bin ^
     --pubkey-file docs\update-pubkey.lab-2026-12.json ^
     --min-from <installed> --notes "LAB …"
   ```
3. **Publish** (uses `C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt` by default)
   ```text
   C:\Python314\python.exe scripts\ship-update.py publish ^
     --bundle-dir out\update-<X.Y.Z>-lab --channel lab ^
     --pubkey-file docs\update-pubkey.lab-2026-12.json
   ```
4. **Point the lab stick** (Data survives OS slot swaps)
   ```text
   echo https://updates.stickllm.com/v1/lab/manifest.json > /mnt/stickllm-data/stickllm/update-url
   ```
   Stick must trust `lab-2026-12`.
5. **On the stick**
   ```text
   stickllm-updater check      # expect available
   stickllm-updater install    # download, verify, write inactive slot, trial
   reboot
   # after boot: /health must be 200 (model loaded) before commit finishes
   stickllm-updater commit     # or wait for boot commit service
   stickllm-updater check      # already latest → idle
   ```

## Stable ship (Nink)

1. Build a real next OS slot when Nink says **build** (prod pubkey baked; `STICKLLM_BUILD_KIND=release` + `scripts/check-release-key.py` green).
2. **Offline**, with the prod seed USB only:
   ```text
   C:\Python314\python.exe scripts\make-update-bundle.py ^
     --slot-dir <slot> --version <X.Y.Z> ^
     --url https://updates.stickllm.com/v1/stable/StickLLM-os-<X.Y.Z>.tar ^
     --seed-file <prod-seed-path>\update-signing-seed.bin ^
     --out-dir out\update-<X.Y.Z>-prod --min-from <N>
   ```
3. Copy **only** `out/update-<ver>-prod/` (tar + `manifest.json`) to the maintainer PC — never the seed.
4. Publish:
   ```text
   C:\Python314\python.exe scripts\ship-update.py publish ^
     --bundle-dir out\update-<X.Y.Z>-prod --channel stable ^
     --pubkey-file docs\update-pubkey.prod-2026-12.json ^
     --confirm-stable PUBLISH-STABLE
   ```
5. Shipped sticks (default channel `stable`) Check with no `update-url` override.

## Stick helpers

| File | Purpose |
|------|---------|
| `/mnt/stickllm-data/stickllm/update-url` | Full manifest URL override (survives updates) |
| `/usr/local/share/stickllm/update-pubkey.json` | Trusted public key |
| `/run/stickllm/update.json` | Live updater status |

**Commit health note:** `stickllm-updater` treats `/health` HTTP 200 as UI/gateway OK. On this product `/health` stays **503 until a model is loaded**, so trial commit waits (or needs `model_activate` then `stickllm-updater commit`). Services can be “active” while `/health` is still 503.

**ESP1 (stock 0.8.17):** published stable Install can fail with Errno 30 on ESP `grubenv.tmp` (ESP mounted ro). Fix in tree for the **next** update; handoff + one-time remount + morning checklist: [ESP1-HOTFIX-0.8.17.md](ESP1-HOTFIX-0.8.17.md).

## Verify without publishing

```text
C:\Python314\python.exe scripts\ship-update.py verify --channel lab --expect-version 0.8.17
C:\Python314\python.exe scripts\publish-update.py --bundle-dir out\update-… --channel lab --dry-run --pubkey-file docs\update-pubkey.lab-2026-12.json
```
