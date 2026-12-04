# Production update-signing key (Nink only)

Every StickLLM update is signed. A stick installs an update only if its signature matches the **public** key baked into the stick. The **private** key signs updates, lives only with Nink, and is never held by an agent, the repo, OneDrive, email or chat. (Plan: `plans/v0.8.16-ab-layout-and-updates.md` section 9.2; follow-up ISS-184.)

## 1. Create the key (once, offline)

Best on an offline PC, with a USB stick plugged in. From the repo folder:

```powershell
cd C:\Users\peter\stickllm-v0812-int-wt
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
3. Sign with `scripts/make-update-bundle.py --seed-file <path to update-signing-seed.bin> ...` (signing runs on the offline PC with the USB attached), then publish the bundle with `scripts/publish-update.py --bundle-dir <folder> --channel stable --confirm-stable PUBLISH-STABLE`. The publish script refuses a manifest signed by the lab key, and never overwrites an existing update file.

## 5. Rotating the key

A new key needs a transition, because a stick only trusts the one key baked into it:

1. Make a new key (step 1, a new key id).
2. Build a new OS image that contains the **new** `update-pubkey.json`, and sign that update with the **old** key. Sticks accept it (old key still trusted), reboot into it, and from then on trust only the new key.
3. Sign later updates with the new key. Keep the old key until no stick still runs the old public key.
4. If the old key is lost or leaked, existing sticks cannot be moved by an update. Reflash them. Treat a leaked private key as urgent: stop publishing updates signed by it.

## 6. The lab key is lab-only

The tree currently bakes the **lab** public key (`lab-2026-12`). Its private seed sits outside the repo on the maintainer PC. Sticks with the lab key accept manifests signed by the lab seed from any host, and reject production-signed ones. Lab-signed test updates may only be published to the `v1/lab/` path, never to `v1/stable/`. Retire the lab seed once no lab-key stick still needs updating.
