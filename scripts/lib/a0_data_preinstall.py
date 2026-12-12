"""A0PRE1 helpers: size math for pre-installing Agent Zero via A/B OS slots.

Nink constraints (2026-12-12):

* Field sticks **never** rewrite or resize Data; they only take A/B **OS slot**
  OTAs (Update Admin). A0 pre-install must therefore be deliverable **inside the
  OS slot image** (squashfs seed), not by rewriting Data.
* Budget about **5 GiB** for A0 — but that budget is against **slot capacity**,
  not Data flash MiB. Data stays 12 GiB flash; model stays on Data.

Confirmed layout: new images use **6 GiB** OS slots (ISS-232 / SLOT1); older
sticks may still have **10 GiB** slots. OTA cannot repartition.

Typical OS-only slot payload ~2.17 GiB (ISS-232). Remaining in a 6 GiB slot is
only ~3.5–3.8 GiB after FS overhead — a full **5 GiB** A0 package **does not
fit** 6 GiB field slots. Compress A0 in squashfs (registry gzip ~3.2 GB class)
or accept that 6 GiB sticks cannot take a 5 GiB A0 via OTA without reflash to
larger slots.

Historical expanded Docker graph (~8.6 GB) / seed du (~11.5 GB) never fit a
6 GiB slot as overlay2; use compressed/bindable seed in squashfs + RO binds
onto Data writable root (0.6.3 pattern).

See Project store ``internal/a0-preinstall-design.md``.
"""
from __future__ import annotations

import math

MIB = 1 << 20
GIB = 1 << 30

# From overlay/usr/local/share/stickllm/release-manifest.json (Confirmed historical).
AGENT_ZERO_LOADED_BYTES = 8_601_000_000
# Spark X2.6 4B Q8_0 (Confirmed) — lives on Data, not in the OS slot.
DEFAULT_MODEL_BYTES = 4_375_021_824
# Registry gzip layer total cited in the A/B plan (Confirmed doc).
AGENT_ZERO_BUNDLE_BYTES = 3_196_968_960
# Historical squashfs seed du upper bound (Confirmed plan; unreconciled vs Docker).
AGENT_ZERO_SEED_DU_UPPER_BYTES = 11_527_998_367

# Nink preferred A0 budget (applied to slot content, not Data).
A0_PREFERRED_ALLOC_MIB = 5 * 1024
A0_PREFERRED_ALLOC_BYTES = A0_PREFERRED_ALLOC_MIB * MIB

# Slot sizes (Confirmed stickllm_layout / ISS-232).
OS_SLOT_MIB_NEW = 6 * 1024  # current flash default
OS_SLOT_MIB_LEGACY = 10 * 1024  # older field sticks; OTA cannot shrink/grow
# Measured OS-only use in a 10→6 decision (ISS-232).
OS_ONLY_SQUASH_BYTES = int(2.17 * GIB)
# Leave a little free in the ext4 slot around squashfs + kernel/initrd.
SLOT_FS_OVERHEAD_MIB = 256
# kernel+initrd+manifest in the slot outside squashfs (order-of-magnitude).
SLOT_BOOT_FILES_MIB = 64

# Data flash (unchanged; model + user data; not where OTA delivers A0).
CURRENT_DATA_FLASH_MIB = 12 * 1024

# Free-space gates on Data (writable growth / legacy load path).
LOAD_GATE_FIXED_MIB = int(0.5 * 1024)
LOAD_GATE_HEADROOM_MIB = 2 * 1024
PREINSTALL_GATE_WRITABLE_MIB = int(0.5 * 1024)
PREINSTALL_GATE_HEADROOM_MIB = 2 * 1024


def slot_remaining_bytes(
    slot_mib: int = OS_SLOT_MIB_NEW,
    *,
    os_only_bytes: int = OS_ONLY_SQUASH_BYTES,
    overhead_mib: int = SLOT_FS_OVERHEAD_MIB + SLOT_BOOT_FILES_MIB,
) -> int:
    """Bytes left in an OS slot after today's OS-only payload + overhead."""
    return int(slot_mib) * MIB - int(os_only_bytes) - int(overhead_mib) * MIB


def a0_fits_slot(
    a0_bytes: int,
    slot_mib: int = OS_SLOT_MIB_NEW,
    *,
    os_only_bytes: int = OS_ONLY_SQUASH_BYTES,
) -> bool:
    return int(a0_bytes) <= slot_remaining_bytes(slot_mib, os_only_bytes=os_only_bytes)


def max_a0_in_slot(
    slot_mib: int = OS_SLOT_MIB_NEW,
    *,
    os_only_bytes: int = OS_ONLY_SQUASH_BYTES,
) -> int:
    return max(0, slot_remaining_bytes(slot_mib, os_only_bytes=os_only_bytes))


def slot_payload_bytes(
    *,
    os_only_bytes: int = OS_ONLY_SQUASH_BYTES,
    a0_bytes: int = A0_PREFERRED_ALLOC_BYTES,
) -> int:
    """Approximate squashfs+A0 content size (before slot FS overhead)."""
    return int(os_only_bytes) + int(a0_bytes)


def recommend_a0_slot_bytes(
    slot_mib: int = OS_SLOT_MIB_NEW,
    *,
    preferred_bytes: int = A0_PREFERRED_ALLOC_BYTES,
    os_only_bytes: int = OS_ONLY_SQUASH_BYTES,
) -> dict:
    """Clamp the preferred 5 GiB A0 budget to what the slot can actually hold."""
    remaining = max_a0_in_slot(slot_mib, os_only_bytes=os_only_bytes)
    preferred = int(preferred_bytes)
    fits_preferred = preferred <= remaining
    return {
        "slot_mib": int(slot_mib),
        "os_only_bytes": int(os_only_bytes),
        "remaining_bytes": remaining,
        "preferred_a0_bytes": preferred,
        "fits_preferred_5gib": fits_preferred,
        "recommended_a0_bytes": preferred if fits_preferred else remaining,
        "too_large_for_slot": not fits_preferred,
    }


def image_bytes_for_data_mib(data_flash_mib: int) -> int:
    """Same formula as stickllm_layout.image_bytes with a substituted Data size."""
    esp = 512
    os_mib = OS_SLOT_MIB_NEW
    settings = 256
    first = 1
    tail = 1
    end_mib = first + esp + os_mib + os_mib + settings + int(data_flash_mib) + tail
    return end_mib * MIB


def image_bytes_for_slots(*, os_mib: int = OS_SLOT_MIB_NEW, data_mib: int = CURRENT_DATA_FLASH_MIB) -> int:
    esp = 512
    settings = 256
    first = 1
    tail = 1
    end_mib = first + esp + int(os_mib) + int(os_mib) + settings + int(data_mib) + tail
    return end_mib * MIB


def _ceil_tenth_gib(raw_bytes: int) -> int:
    tenths = math.ceil(raw_bytes / GIB * 10 - 1e-9)
    return int(round(tenths * GIB / 10))


def load_gate_required_bytes(a0_loaded_bytes: int = AGENT_ZERO_LOADED_BYTES) -> int:
    """Today's firstboot formula (Data docker-load path), for comparison."""
    raw = int(a0_loaded_bytes) * 1.10 + (LOAD_GATE_FIXED_MIB + LOAD_GATE_HEADROOM_MIB) * MIB
    return _ceil_tenth_gib(int(raw))


def preinstall_gate_required_bytes(
    *,
    writable_mib: int = PREINSTALL_GATE_WRITABLE_MIB,
    headroom_mib: int = PREINSTALL_GATE_HEADROOM_MIB,
) -> int:
    """Data free-space once A0 seed is in the OS slot (writable layer on Data only)."""
    return _ceil_tenth_gib((int(writable_mib) + int(headroom_mib)) * MIB)


def expanded_graph_fits_slot(
    a0_bytes: int = AGENT_ZERO_LOADED_BYTES,
    slot_mib: int = OS_SLOT_MIB_NEW,
) -> bool:
    return a0_fits_slot(a0_bytes, slot_mib)


def size_report() -> dict:
    """JSON-serialisable sizing snapshot for design / dry runs."""
    new6 = recommend_a0_slot_bytes(OS_SLOT_MIB_NEW)
    legacy10 = recommend_a0_slot_bytes(OS_SLOT_MIB_LEGACY)
    gzip_ok_6 = a0_fits_slot(AGENT_ZERO_BUNDLE_BYTES, OS_SLOT_MIB_NEW)
    return {
        "delivery": "os-slot-squashfs-seed",
        "field_constraint": "OTA updates OS slots only; Data never rewritten on field sticks",
        "os_slot_mib_new": OS_SLOT_MIB_NEW,
        "os_slot_mib_legacy": OS_SLOT_MIB_LEGACY,
        "os_only_squash_bytes": OS_ONLY_SQUASH_BYTES,
        "a0_preferred_alloc_bytes": A0_PREFERRED_ALLOC_BYTES,
        "slot_6gib": new6,
        "slot_10gib_legacy": legacy10,
        "gzip_bundle_fits_6gib_slot": gzip_ok_6,
        "expanded_8_6gb_fits_6gib_slot": expanded_graph_fits_slot(),
        "expanded_8_6gb_fits_10gib_slot": expanded_graph_fits_slot(slot_mib=OS_SLOT_MIB_LEGACY),
        "data_flash_mib_unchanged": CURRENT_DATA_FLASH_MIB,
        "model_on_data_bytes": DEFAULT_MODEL_BYTES,
        "current_image_bytes": image_bytes_for_slots(),
        "load_gate_required_bytes": load_gate_required_bytes(),
        "preinstall_gate_required_bytes": preinstall_gate_required_bytes(),
        "bundle_bytes_compressed_ref": AGENT_ZERO_BUNDLE_BYTES,
        "docker_loaded_bytes_historical": AGENT_ZERO_LOADED_BYTES,
        "flags": [
            "5 GiB preferred A0 does not fit 6 GiB OS slots with ~2.17 GiB OS",
            "expanded 8.6 GB graph fits neither 6 nor 10 GiB slots",
            "compressed ~3.2 GB A0 may fit 6 GiB slots with little headroom — measure",
            "legacy 10 GiB slots can hold preferred 5 GiB A0 + OS",
        ],
        "note": (
            "Deliver A0 inside the OS squashfs (re-enable seed for ab) so slot OTA "
            "carries it. RO-bind onto Data; writable state stays on Data across "
            "slot upgrades/rollbacks. Do not plan on rewriting Data for field sticks."
        ),
    }


# Back-compat aliases used by older tests / callers briefly.
A0_FLASH_ALLOC_MIB = A0_PREFERRED_ALLOC_MIB
A0_FLASH_ALLOC_BYTES = A0_PREFERRED_ALLOC_BYTES


if __name__ == "__main__":
    import json

    print(json.dumps(size_report(), indent=2))
