# Upgrading StickLLM

Two paths. Prefer **in-place update** when the stick already runs the A/B layout (**v0.8.16+**).
Use a **full reflash** for a new stick or a clean image test.

## A. In-place update (About → Updates)

1. Unlock the vault and connect to the network (Wi‑Fi or Ethernet).  
   If the vault is broken or there is no network, Check shows **Current Version** even when a
   newer release is published (the update host is unreachable).
2. Open **About → Updates → Check** (default channel: **stable**).
3. When an update is offered, **Install**, then **reboot** when asked so the trial slot can commit.
   (If Install finished but the UI still shows the old version + Install with no reboot cue, that is
   a known gap — ISS-355 / UPREB1 — reboot anyway.)
4. After reboot, Confirm About shows the new version; Check should report up to date / Current Version.

**Proven (2026-12-14, America/Toronto):** production stick **0.8.25 → 0.8.29** via stable; stayed on 0.8.29.
Lab stick **0.8.24 → 0.8.29** via lab channel (LABURL1) also PASS — see [UPDATE-SHIP.md](UPDATE-SHIP.md).

## B. Reflash from compressed image (new stick / clean flash)

Consumer file: **`StickLLM-vX.Y.Z.img.xz`**. Stick: **64 GB or larger** (32 GB unsupported).

1. Flash with **Rufus DD Image** (or balenaEtcher) from the `.img.xz`, or Linux `xzcat | dd` — full steps in [FLASH.md](FLASH.md).
2. Boot USB first (UEFI; Secure Boot off) — [BOOT.md](BOOT.md).
3. Complete vault + Wi‑Fi setup.
4. Confirm About shows the flashed version (e.g. **v0.8.29**).
5. Open **Agent Zero** (pre-expanded on Data from v0.8.29; short first-start wait is normal).
6. **StickLink:** register or **transfer your existing account** to this stick, then pair the phone again.

**Proven (2026-12-14, America/Toronto):** Rufus DD of `StickLLM-v0.8.29.img.xz` → Lexar 64 GB → boot **v0.8.29**, Agent Zero opened, StickLink account transfer, test **PASS**.

## Related

| Doc | Role |
|---|---|
| [FLASH.md](FLASH.md) | Flash how-to, digests, Windows/Linux/macOS |
| [UPDATE-SHIP.md](UPDATE-SHIP.md) | Signing / lab vs stable publish history |
| [RESTORE.md](RESTORE.md) | N / N-1 restore window |
| [StickLLM-USB-Upgrade-Review-v3.pdf](StickLLM-USB-Upgrade-Review-v3.pdf) | Engineering layout review deck |
