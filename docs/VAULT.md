# Encrypted SSD vault

**Creates a file in a folder you choose. Never formats your drive.**

Current ship: **v0.8.18** — see [RESTORE.md](RESTORE.md) / [README.md](../README.md).
USB layout (DATA + settings): [USB-LAYOUT.md](USB-LAYOUT.md).
**Do not flash v0.3.5** (truncated).

## Session mode (UI header)

| Mode | Behavior |
|---|---|
| **Ephemeral** (default) | No SSD/vault writes. StickLLM chats stay RAM/browser-only; Agent Zero chats bind `/run/stickllm/a0-chats` (tmpfs), not `<vault>/chats/agent-zero`. Desktop Browser opens **Incognito**. Downloads use USB DATA or baked RAM paths only. |
| **Vault** | User must switch consciously. Downloads/chats may use the encrypted blob after unlock/setup; A0 chats remount to the active encrypted store. Desktop Browser uses a normal (non-Incognito) window. |

Switching to Vault opens Settings unlock/setup if the vault is locked or absent. Switching back to Ephemeral stops new vault writes (does not auto-lock; use **Lock** / Ctrl+Shift+L to close LUKS). If Agent Zero is running, mode switch try-restarts it so the chats bind remounts — it does not stop llama or other add-ons.

**Boot:** no vault password/skip prompt. Session Mode stays **Ephemeral**; the vault stays locked until the user unlocks (or creates/attaches) in the UI. Headless Server/Local must not wait on tty for vault input. Chats APIs refuse to write unless Mode is Vault **and** the vault is mounted.

## Delete vault (Settings → Storage & Vault)

**Delete vault** permanently removes one StickLLM-owned vault blob. Control action: `vault_delete` → `stickllm-vault destroy`. Exact typed confirm: **`DELETE_VAULT`** (plus the vault passcode for a healthy LUKS blob). UI picks among locations StickLLM already knows (active meta, USB DATA pointer, host scan — labeled USB DATA / Host SSD / …). Damaged headers (`cryptsetup isLuks` fails) show as **(damaged header)** and need **`DELETE_VAULT` only** — no passcode (ISS-096).

**Setup → Delete vault and start fresh** uses `vault_erase_setup` → `erase-setup` (`ERASE_VAULT`, no passcode) and will auto-find a blob (including non-LUKS) when the path is unknown after reflash / `present-locked`.

Before destroy, StickLLM reuses the same clean lock teardown as **Lock vault** (stop Agent Zero / vault add-ons, umount LUKS) when that blob is open.

| Deleted | Survives |
|---|---|
| That location’s `stickllm-vault.img` (LUKS header + file) — chats, vault-side settings, Agent Zero memory inside the blob | Sibling `<root>/models/` beside the blob (product keeps models outside LUKS) |
| `vault-meta` for that blob; `stickllm-vault-location.json` / `stickllm-setup.json` when they pointed here (wizard/create can run again) | STICKLLM-DATA models; USB settings LUKS (`/mnt/stickllm-settings` — pairing hints, portable secrets, per-computer path hints); a `vault.key` left on DATA by a stick set up before v0.8.27 ([Secure my vaults](#secure-my-vaults-vkey2-iss-314)) |
| — | Host disks / partitions — **never** formatted; refuse `/dev/sd*` and other block devices |

Wrong passcode (healthy LUKS) or missing `DELETE_VAULT` → no disk changes. Never prints the passcode.

## Lock while using the computer

**Product rule (ISS-076):** StickLLM and Agent Zero **must work when the vault is locked.** Lock only means no durable chat/secrets persistence (ephemeral). Unlock enables save to vault / HF in settings / durable A0 chats — not a hard gate that blocks A0 or core StickLLM.

**Lock vault** (taskbar Vault → Lock, or Ctrl+Shift+L) closes the LUKS blob so chats, secrets, and vault-backed Agent Zero memory are encrypted again. Vault-backed add-ons that bind under the mount must stop or remount before umount. After lock, session mode is Ephemeral: StickLLM stays usable; Agent Zero may run again with tmpfs chats (`/run/stickllm/a0-chats`) and without durable vault/settings writes until unlock.

Intended UX:

1. **Close vault-backed UI first.** Desktop blanks/closes vault app windows (and any live A0 iframe bound to vault state) so nothing keeps talking through a dying LUKS mount.
2. **Stop or remount vault-backed services**, then umount/lock LUKS (`vault_lock` via control → `stickllm-vault lock`). Connection-refused toasts are suppressed during this intentional stop.
3. **After lock:** session mode is Ephemeral. Desktop + core StickLLM stay usable (browser, models still in RAM if loaded, Settings). Chat history that lived only on the vault is cleared from the screen. Agent Zero is allowed in ephemeral mode — do **not** require unlock to open/start A0.
4. **Unlock:** opens the vault and USB settings; enables durable A0 chats, vault save, and HF token persistence in settings. Does **not** force-open Agent Zero.

**Ephemeral vs Vault vs Public:** Ephemeral never writes StickLLM or Agent Zero chats to the SSD blob (A0 uses tmpfs under `/run`). Vault saves encrypted. **Public** (ISS-091) allows BYO cloud keys; Vault/Ephemeral stay local-only with backend enforcement. Switching Ephemeral ↔ Vault alone does not lock or unlock LUKS — only **Lock** / **Unlock** does. **ISS-076 (in tree for v0.8.9):** vault lock no longer hard-gates A0/dockerd — locked mode uses `/run/stickllm/a0-ephemeral`. Dual-USB settings discovery is **ISS-074**; corrupt USB docker graph is **ISS-075**.

## Safety (fail-closed)

Encoded from product docs and shipping rules:

| Rule | Source |
|---|---|
| Never auto-touch internal disks; USB claim = boot stick only | [MODELS.md](MODELS.md), [THREAT-MODEL.md](THREAT-MODEL.md) |
| Host internal disks must not be written by default | [THREAT-MODEL.md](THREAT-MODEL.md), [HARDWARE.md](HARDWARE.md) |
| SSD path = user-chosen **file** only; refuse EFI/system/BitLocker | [MODELS.md](MODELS.md) |
| Wipe-after-N **default off**; typed confirm if enabled | [MODELS.md](MODELS.md), `catalog.toml` `[vault]` |
| Never auto-format; never partition for vault | FEATURES + this branch |

**v0.3.6 posture:**

1. **Encrypted host volume** (BitLocker, host LUKS, etc.) → do not unlock, reformat, or re-encrypt. User unlocks/mounts in the **host OS** first.
2. **Unknown / RAID / LVM / exotic / ambiguous** partition layout → refuse; do not offer as a write target.
3. **Only** act on a clearly **mounted, writable, ordinary** filesystem: create a directory (if needed) + a **new sparse LUKS2 file blob** after typed `CREATE-VAULT`.
4. **Never** `cryptsetup luksFormat` / wipefs / partition against a block device (`/dev/sd*`, `nvme*`, …).
5. **Never** rewrite partition tables for any reason in v0.3.6.
6. Disk listing is a **read-only** probe. Raw devices are never vault targets.
7. Existing files in a selected `models/` folder are **kept**; move into vault only via explicit `MOVE-MODEL`.
8. Blob create: wizard default **8 GiB on StickLLM DATA** (CLI `stickllm-vault setup`; size picker 8/16/32 — copy says “Recommended Vault size to leave space for Models and Data,” not a hard 8 GiB recommendation; ISS-233 / VS3), **32 GiB on a host SSD**; shrinks to free − reserve when the target has less room; hard refuse only when free is too small for a usable vault (ISS-097 / VS1, ISS-196). Blob growth also checks free space and keeps a reserve. Wipe-after-N destroys **only** the blob’s LUKS header when user enabled it (default off).

## Wi-Fi credentials

The Wi-Fi name and password are not stored on the USB data partition. They live in RAM while the stick is powered (and stay up when the vault is locked: Nink 2026-12-04) and in the vault at `settings/network/` once it is unlocked; one profile per network name; a failed connect never overwrites a saved profile (ISS-168, ISS-169). See [ARCHITECTURE-AGENTZERO.md](ARCHITECTURE-AGENTZERO.md) (Wi-Fi credentials) and ISS-166.

## Layout

```text
<user-chosen-dir>/
  models/                 # create if missing; existing files untouched
  stickllm-vault.img      # sparse expandable LUKS2 + ext4 (chats/settings/…)
```

When unlocked, blob mounts at `/var/lib/stickllm/vault` (`models/`, `chats/`, `settings/`).

## Opening an existing vault

The vault file (`stickllm-vault.img`) is already on the SSD. These steps opened that file from a new stick. Creating a vault is a different action, below. You can also open the same file from **Open an existing vault** on that screen, or with `stickllm-vault attach`.

1. Select Storage and Vault
2. Mount SSD
3. Search for Vault
4. Attach vault
5. Unlock vault

A new USB boot creates a raw ~256 MB settings partition and does not format it. The stick does not already know the vault passcode. Formatting happens when that existing vault is unlocked with the passcode. After unlock, Storage & Vault shows the vault unlocked and `/mnt/stickllm-settings` mounted (about 252 MB free). That area remembers this computer's SSD vault location. Voice model files stay in `/opt/stickllm/speech`.

## Creating a new vault

**Create a new vault file** on the Storage & Vault screen, or `stickllm-vault setup` under Commands, makes a new `stickllm-vault.img` in a folder you choose. Setup refuses if that file is already there and never overwrites it. The SSD is not formatted.

**First-boot Storage step:** pick any mounted drive, or **Mount** an internal SSD
or external USB hard drive (e.g. lab `STICKLLM-EXT`) under `/mnt/stickllm-host/` —
never formats. On the vault passcode step, **Choose a different drive** returns
to Storage. Settings → Storage uses the same Mount path if you skipped the wizard.

## Commands (SSH)

```bash
sudo stickllm-vault list-disks          # read-only
sudo stickllm-vault setup /mnt/host/StickLLM 32   # NEW blob only
# After reflash (meta wiped, blob still on SSD) — attach without format:
sudo stickllm-vault attach /mnt/stickllm-host/<ssd-mount>/models
# (aliases: use | setup --existing)
sudo stickllm-vault unlock
sudo stickllm-vault lock
# Destroy ONE blob file (never formats disks). Passcode on stdin (v0.8.25+), never env/argv:
# STICKLLM_VAULT_CONFIRM=DELETE_VAULT sudo -E stickllm-vault destroy [/path/to/dir|stickllm-vault.img]
sudo stickllm-vault grow 16          # asks for the passcode (v0.8.27: never vault.key)
sudo stickllm-vault move-model /path/model.gguf
```

## Several vaults, one passcode (v0.8.25)

Settings → Storage & Vault lists every vault: location, size, role, state
(unlocked / locked / missing / wiped). The first vault is the **primary**
(`stickllm-vault.img`, recovery phrase lives here). **Add vault** creates
`stickllm-vault-<id>.img` as a LUKS2 + ext4 *file* in a folder on an already
mounted drive you pick, after you type `ADD-VAULT` and the main passcode.
Nothing is partitioned or formatted on the drive. Size is capped by the drive's
free space minus a reserve (FAT32: 3 GiB per file; exFAT starts at 4 GiB and
grows). A 20 TB drive can hold a vault of almost its whole free space.

- **Unlock / lock** opens or closes every vault together. A vault on an unplugged
  drive shows **missing** and does not block the others.
- **Wrong passcode** counts per vault; the wipe limit erases only that vault's header.
- **Change passcode** updates every vault and the USB settings partition, or none:
  if any step fails, new key slots are removed and the old passcode keeps working.
  A vault on an unplugged drive that already has the recovery phrase is flagged
  and changed when it is next attached (item 33); otherwise connect it first.
- Every vault carries the **same recovery phrase** (item 33, below).
- **Downloads and imports** can target an unlocked vault: the file is written as
  `.partial` inside the vault, then renamed. Locked vault = refusal; full vault =
  a grow offer.

CLI (root; passcode lines on stdin, prints one JSON line):

```bash
sudo stickllm-vaults list
sudo stickllm-vaults unlock-all    # reads one passcode line from stdin
sudo stickllm-vaults rekey         # old passcode line, then new passcode line
```

Passcodes never travel in the environment, argv, files or logs: stdin, or a pipe
file descriptor to `cryptsetup`. `STICKLLM_VAULT_PASS_STDIN=1` is only a marker.

## One passcode, one recovery phrase (item 33, ISS-311)

Every vault has two LUKS2 key slots: the shared passcode and the shared recovery
phrase. The phrase's slot key is `sha256(phrase)` (12 words, lower case, single
spaces), the slot `stickllm-vault setup` has always given the main vault.

- **Where the phrase key lives:** inside the main vault, `.stickllm-keys/recovery.json`
  (root, 0600; folder 0700). Never on STICKLLM-DATA or the USB settings. It is read
  only while the main vault is unlocked.
- **New vaults** get the phrase slot at creation; no new phrase is shown. Added while
  the main vault is locked: marked pending and added at the next unlock.
- **Vaults from v0.8.25:** after each unlock, a vault that opened with the passcode and
  lacks the phrase slot gets it **added**. Nothing is removed, changed or formatted; a
  wrong passcode adds nothing; an interrupted add is picked up next time without a
  second slot. A v0.8.25 main vault never stored the phrase key, so Settings → Vault →
  **Recovery phrase** asks for the phrase once (**Add phrase to all vaults**).
- **Forgot the passcode:** **Recover all vaults** with the phrase and a new passcode.
  Every vault (and the USB settings) gets the new passcode or none does; the old
  passcode slot is removed only when it is the one slot that is neither the phrase
  nor the stick key file, otherwise it is kept and a warning says so. A vault with no
  phrase slot yet blocks recovery (nothing changes) unless `--skip-unrecoverable`.
- **New recovery phrase:** needs the passcode; every vault gets the new phrase or
  none does, the new phrase is shown once, the old one stops working.
- **Unplugged drive** during a passcode change, recovery or new phrase: that vault is
  flagged and finished when next attached (through the stored phrase key). While
  flagged it never counts a wrong passcode and is never wiped.

```bash
sudo stickllm-vaults recover [--dry-run]           # phrase line, then new passcode line
sudo stickllm-vaults enroll-recovery [--dry-run]   # phrase line, then passcode line
sudo stickllm-vaults migrate-recovery [--dry-run]  # passcode line
sudo stickllm-vaults reset-phrase --confirm NEW-PHRASE [--dry-run]   # passcode line
sudo stickllm-vaults rekey [--dry-run]             # old, then new passcode line
sudo stickllm-vaults verify-keys --no-secrets      # self-test VAULT-04 (stored key only)
```

The USB settings partition's phrase slot is the same `sha256(phrase)` as every vault
(v0.8.27). Sticks set up earlier have `sha256(phrase + newline)` there, the value in
`vault-meta/recovery.sha256`; recovery, new phrase and `verify-keys` handle both forms,
and **New recovery phrase** moves the settings partition to the vault form without
writing a new `recovery.sha256`.

## Secure my vaults (VKEY2, ISS-314)

Sticks set up before v0.8.27 keep two small key files in plain text on STICKLLM-DATA:

| File | What it opens |
|---|---|
| `vault.key` (64 random bytes) | A full key slot on the main vault and on the USB settings partition |
| `vault-meta/recovery.sha256` | The USB settings partition's phrase slot (`sha256(phrase + newline)`) |

Anyone who copies the DATA partition can use them without the passcode. **New vaults
never create either file**, and nothing key-equivalent is written to DATA: setup adds the
phrase slot through a pipe (no temp file), a newly formatted USB settings partition takes
the phrase key from inside the unlocked main vault (never `vault.key`), **Grow vault**
asks for the passcode, and a migrated vault never gets a `vault.key` slot. No unlock or
boot flow uses `vault.key`; unlock is the passcode, recovery is the phrase.

**Existing sticks change only when you ask.** Settings → Vault → **Secure my vaults**
appears only while the vaults are unlocked and the old files exist:

1. **Check (changes nothing)** — the passcode must open every vault and the USB settings;
   the stored phrase key must open every vault. Lists the key slots it will remove and
   the two files. Every vault drive must be connected.
2. **Secure my vaults…** — type `SECURE-KEYS`. Refused unless a check ran in the last
   hour and nothing changed since. Order: add the phrase slot to the USB settings if it
   only had the old digest; confirm the passcode and the phrase open every volume; kill
   only the slots `vault.key` or `recovery.sha256` open (never a passcode or phrase
   slot; unknown slots are kept); check again that the passcode and phrase open
   everything and the old files open nothing; only then overwrite and delete the two
   files.

All or nothing: if any step before the files are deleted fails, every removed slot is
put back from the still-present files and the added phrase slot is removed (the same
keys open the same volumes; slot numbers may differ). Never formats, never touches
vault contents. Interrupted (power cut): the passcode and phrase were already verified
on every volume, so nothing is locked out; run the check again and it finishes the rest.
Already secured: the check says so and nothing is written. Wrong passcode: refused,
nothing written, no wrong-passcode count.

```bash
sudo stickllm-vaults secure-keys --dry-run                 # passcode line on stdin
sudo stickllm-vaults secure-keys --confirm SECURE-KEYS     # passcode line on stdin
```

Self-test: VAULT-07 (no plain-text key on DATA), VAULT-08 (Secure my vaults on an old
stick), VAULT-09 (a new vault makes none).

## Big boot drive (v0.8.25)

On the A/B image, first boot grows **STICKLLM-DATA** once to the end of the disk it
booted from (1 TB SSD → ~1 TB DATA). Only the DATA partition on the boot disk is
touched; a DATA partition on any other disk is never grown.

### Reflash / “no vault configured”

USB reflash clears ephemeral `/run` + ISO overlay. The LUKS file
`stickllm-vault.img` on the host SSD is untouched. Do **not** Create vault again
in that folder (setup refuses if the blob exists; never overwrites).

**USB DATA pointer (survives ISO reflash if Claim kept `STICKLLM-DATA`):**
after successful setup/attach, StickLLM writes
`/mnt/stickllm-data/stickllm-vault-location.json` with blob path + disk hints
only — **never** the passcode. **Find existing vault** reads that pointer, else
scans `/mnt/stickllm-host` for `stickllm-vault.img`, then attaches + prompts Unlock.

**Current UI:** [Opening an existing vault](#opening-an-existing-vault).

**UI on shipping v0.3.6:** Find/Open existing vault + attach are included. CREATE-VAULT
does **not** attach an existing blob (refuses if img exists). Paste SSH password
from Settings → System (Test/Term, on-stick) for hot-deploy on older sticks.

## USB settings partition (~256 MB)

This is **not** inside the ISO and **not** the SSD vault file. On a stick with
free space beside the live image, `stickllm-usb-claim` reserves about **256 MB**
as its own partition. `STICKLLM-DATA` (models) stays a separate partition.
Claim does **not** shrink a `STICKLLM-DATA` that already goes to the end of the stick.

The partition stays raw until the SSD vault passcode is accepted. Then
`stickllm-usb-settings` formats it LUKS2 Argon2id with **that same passcode**.
There is no second password. The recovery phrase's slot is added from the key
stored inside the unlocked main vault. Only when a pre-v0.8.27 main vault never
stored that key is the old `vault-meta/recovery.sha256` used instead. `vault.key`
never becomes a slot here (VKEY2).
Boot does not prompt and does not unlock it (`stickllm-vault-boot` is unchanged).

Mounted at `/mnt/stickllm-settings` while the vault is unlocked:

| Path | Contents |
|---|---|
| `computers/<machine-id>.json` | This computer's SSD vault location. Path hints only |
| `secrets/` | Portable secrets (API keys, passwords). The Hugging Face token is stored here |

Voice weights stay in `/opt/stickllm/speech`. Chats stay in the SSD vault blob.

`stickllm-vault-location.json` on `STICKLLM-DATA` is still written. It has no
passcode. Find existing vault can use it **before** the settings partition is
opened. After unlock, the per-computer file inside settings is preferred.

Host disks are unchanged: `stickllm-vault create-partition` stays disabled, and
the settings script refuses any partition that is not the ~256 MB slot on the
boot USB.

## Agent Zero API keys (v0.8.15, ISS-172)

Keys typed into Agent Zero (Settings > Models > API keys, Secrets) are stored in `.env` / `secrets.env` on the encrypted settings partition or vault, or in RAM while locked, never on the plain data partition. StickLLM Settings > API KEYS stay in the same encrypted keystore; they reach A0 only in Public mode. See [ARCHITECTURE-AGENTZERO.md](ARCHITECTURE-AGENTZERO.md).
## Workflow

SSH-test on a running stick first when iterating. Do not touch older `out/v0.3.*/`
dirs or rewrite published shipping tags/checksums.

### Hot-deploy (running stick, menu 2/3)

Password is **random per boot** (READY screen) — do not invent it.

```bash
# from feature/encrypted-ssd-vault worktree
scp overlay/usr/local/bin/stickllm-vault \
    overlay/usr/local/bin/stickllm-vault-boot \
    overlay/usr/local/bin/stickllm-kiosk \
    overlay/usr/local/bin/stickllm-control \
    stickllm@<ip>:/tmp/
scp ui/app.js ui/index.html ui/style.css stickllm@<ip>:/tmp/stickllm-ui/
ssh stickllm@<ip> 'sudo install -m 755 /tmp/stickllm-vault /tmp/stickllm-vault-boot /tmp/stickllm-kiosk /usr/local/bin/ && sudo install -m 755 /tmp/stickllm-control /usr/local/bin/ && sudo cp /tmp/stickllm-ui/* /opt/stickllm/ui/ && sudo systemctl restart stickllm-control stickllm-ui stickllm-kiosk'
ssh stickllm@<ip> 'sudo stickllm-vault list-disks | tail -c 2000'
# Only setup inside a throwaway *mounted* folder — never /dev/sdX:
# sudo stickllm-vault setup /mnt/somewhere/StickLLM 4
```

### QEMU second disk (no host partitions)

```powershell
# Creates out/_qemu-vault/vault-testdisk.img (ext4 FILE). Leaves out/v0.3.2 alone.
.\scripts\qemu-vault-disk.ps1 -SizeGb 8
```

Attach that image as a virtio disk (`-cpu host` preferred). In-guest mount the
ext4 volume to e.g. `/mnt/vault-test`, then `stickllm-vault setup …`. Do **not**
use the Windows host’s real disks as QEMU drives for vault experiments.
