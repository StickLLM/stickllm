# v0.8.12 — punch list (post v0.8.11 ship)

## Truth (read this first)

| Where | Notes |
|-------|-------|
| **`StickLLM-v0.8.11.iso`** | SHIPPED (N). Does **not** contain anything below. |
| **Branch `cursor/vault-move-ssd-usb-b537`** | Vault move code + tests. Not merged, not tagged, no ISO built, never run against a real LUKS/rsync stack (tests use a fake host). |
| **Any stick** | Nothing from this file is lab-hotfixed anywhere yet. |
| **This file** | Must-bake list for **v0.8.12** |

## Must bake

| # | Item | Status | Notes |
|---|------|--------|-------|
| **VM1** | Move the vault to the SSD or to the USB (ISS-127) | In tree → bake v0.8.12 | Two choices only: Move vault to SSD, Move vault to USB. Logical copy (new LUKS blob + fresh ext4 + rsync, passphrase re-test) so exFAT is safe. Background job with progress + cancel (cancel refused once cutover starts). Atomic cutover with a journal; boot/unlock reconcile rolls back or finishes forward. Existing vault at the destination is renamed `.backup-<ts>` and replaced; old source blob kept as `.migrated-<ts>`. Never two live vaults. Passphrase on stdin only. USB-first creation untouched. Engine: `stickllm_vault_migrate.py`; tests: `tests/test_vault_migrate.py`. No sync / merge / delete handling (deferred). |

## Known limits (VM1)

- Models stored beside the vault (`<root>/models`) are not part of the blob and do not move.
- `.migrated-<ts>` and `.backup-<ts>` blobs are not deleted automatically; the user removes them after checking the moved vault.
- Needs a lab run on a real stick (SSD to USB, USB to SSD, existing destination, cancel, power-pull during copy) before it ships.

## Product rules

**Agreed fixes** → ISSUES + this file + CHANGELOG Unreleased same turn — `.cursor/rules/record-agreed-fixes.mdc`.
