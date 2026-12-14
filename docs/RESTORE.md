# Restore policy (N / N-1)

Keep the **last two recoverable product ships** (**N** and **N-1**).
Be honest about what a stranger can download vs what only maintainers have locally.

## Public artifacts

| Slot | Tag | What strangers can get | Checksum |
|------|-----|------------------------|----------|
| **N** (current) | `v0.8.29` | R2 `downloads/v0.8.29/` — prefer **`StickLLM-v0.8.29.img.xz`** (Rufus/Etcher / `xzcat\|dd`) | `checksums/v0.8.29.sha256` → img `fc337f0b…` / ISO `d468ebb7…`; publish `SHA256SUMS` also lists xz `e8206041…` |
| **N-1** | `v0.8.18` | R2 `downloads/v0.8.18/` (`StickLLM-v0.8.18-ab-source.iso` + `.img`) | `checksums/v0.8.18.sha256` → ISO `4d44e3c2…` / img `859d2f47…` |
| Older public | earlier `v0.8.x` | optional retention under original names | matching `checksums/v0.*.sha256` |

Listing: https://updates.stickllm.com/downloads/latest.json  

**Public current ship: v0.8.29** (flash `.img.xz`; OTA on stable). Ships older than N-1 may leave the rolling window.

**USB minimum: 64 GB or larger** (32 GB unsupported).

**Do not flash `v0.3.5`** — truncated/broken. Prefer **v0.8.29** (or **v0.8.18** as restore).

**Hash of record is on GitHub** (`checksums/v0.8.29.sha256` for raw img/ISO). Verify the download against that digest (or the publish `SHA256SUMS` for the `.xz`).

## Maintainer / local-only

| Slot | Tag | Typical local path | Checksum in git |
|------|-----|--------------------|-----------------|
| N local | `v0.8.29` | bake out / `out/v0.8.29/` / `D:\stickllm-build\outs\v0.8.29\` | `checksums/v0.8.29.sha256` |
| N-1 local | `v0.8.18` | `out/v0.8.18/` | `checksums/v0.8.18.sha256` |
| Older local | earlier `v0.8.x` | `out/v0.8.x/` | matching `checksums/v0.*.sha256` |

Older tags and `out/` dirs remain recoverable locally when kept; they are outside the rolling N/N-1 window. Local cleanup of slots older than N-1 is allowed after N advances.

## ISO naming (future N)

- **Through v0.3.6:** historical filenames (`stickllm-amd-rtx3090-v….hybrid.iso`) — do not rename.
- **v0.3.7 and later:** exactly `StickLLM-vX.Y.Z.iso` under `out/vX.Y.Z/` (see [BUILD.md](BUILD.md)). From **v0.8.16** the flashable product is also a partitioned `.img`. From **v0.8.29** the consumer download is **`StickLLM-vX.Y.Z.img.xz`**.

## Rules

- When cutting the next ship: keep **N** and **N-1** tags and local `out/` dirs; do not delete or overwrite them.
- Current **v0.8.29** / **v0.8.18** on R2 — never overwrite under the same path with a different digest.
- Older `v0.8.x` objects (R2 or leftover Drive) — do not overwrite under the same name with a different digest if still published.
- Ships older than N-1 may leave the rolling window — removable from R2/local; do not reuse the name for different bits.
- New ships get new tag names, new `out/<version>/` dirs, new artifact filenames, and new `checksums/<version>.sha256` files.

## Restore N (v0.8.29) — public

```text
Flash:    R2 downloads/v0.8.29/StickLLM-v0.8.29.img.xz
Checksum: publish SHA256SUMS (xz e8206041…) + checksums/v0.8.29.sha256 (raw img fc337f0b…)
```

Flash with Rufus **DD Image** / Etcher / `xzcat | dd` — [FLASH.md](FLASH.md). Upgrade notes: [UPGRADE.md](UPGRADE.md).

## Restore N-1 (v0.8.18) — public

```text
ISO/img:  R2 downloads/v0.8.18/ (prefer .img for A/B) / local out/v0.8.18/
Checksum: checksums/v0.8.18.sha256 → ISO 4d44e3c2… / img 859d2f47…
```

Flash with Rufus DD or `dd`, then **full readback** — [FLASH.md](FLASH.md).
