"""A0PRE1 helpers: size math for pre-installing Agent Zero on the Data partition.

Nink decision (2026-12-12, revised for v0.8.29):

* A0 lives on **Data**, not in the A/B OS slots.
* Do **not** put A0 in the OS squashfs; do **not** re-enable ``STICKLLM_A0_SEED``
  for ``ab`` (tip keeps ``STICKLLM_A0_SEED=0``).
* Fresh flash: stage the **fully expanded** bindable seed tree on Data (from the
  pinned squashfs). Refuse ceiling **15 GiB**. Boot uses the tree directly —
  no first-boot unpack / ``docker load`` when ``PREINSTALLED`` + ``a0-seed`` exist.
* Minimum stick **32 GB** (~29.8 GiB usable). Data flash **14 GiB**: expanded A0
  (~8.02 GiB unique) + Spark (~4.08 GiB) with ≥1 GiB headroom; compressed
  ``agent-zero`` bundle is **not** staged when the expanded seed is present.
  OS slots stay 6+6 GiB. IMG ~26.75 GiB.
* Field sticks: OS A/B OTA stays OS-only; A0 changes need a **separate Data-side
  package** (stage / verify / switch). OS OTA never rewrites Data.
"""
from __future__ import annotations

import math

MIB = 1 << 20
GIB = 1 << 30

# From overlay/usr/local/share/stickllm/release-manifest.json (Confirmed historical).
AGENT_ZERO_LOADED_BYTES = 8_601_000_000
# Spark X2.6 4B Q8_0 (Confirmed) — lives on Data with A0.
DEFAULT_MODEL_BYTES = 4_375_021_824
# Registry gzip layer total cited in the A/B plan (Confirmed doc).
AGENT_ZERO_BUNDLE_BYTES = 3_196_968_960
# Historical squashfs seed du upper bound (Confirmed plan; unreconciled vs Docker).
AGENT_ZERO_SEED_DU_UPPER_BYTES = 11_527_998_367
# Published v2.15 expanded tree (unique content; MANIFEST expanded_tree_bytes).
A0_EXPANDED_TREE_BYTES_V215 = 8_615_315_487

# Nink 2026-12-12: refuse ceiling for staged expanded seed on Data.
A0_FLASH_ALLOC_MIB = 15 * 1024
A0_FLASH_ALLOC_BYTES = A0_FLASH_ALLOC_MIB * MIB  # 16106127360
# Layout sizes Data for typical expanded graph + model (not the full 15 GiB ceiling).
A0_LAYOUT_BYTES = AGENT_ZERO_LOADED_BYTES
# Aliases kept for callers that used the brief "preferred" name.
A0_PREFERRED_ALLOC_MIB = A0_FLASH_ALLOC_MIB
A0_PREFERRED_ALLOC_BYTES = A0_FLASH_ALLOC_BYTES

# Layout (Confirmed stickllm_layout / ISS-232; Data raised for expanded A0 + 32 GB sticks).
OS_SLOT_MIB_NEW = 6 * 1024
OS_SLOT_MIB_LEGACY = 10 * 1024
CURRENT_DATA_FLASH_MIB = 14 * 1024  # expanded A0 + Spark + ≥1 GiB headroom (no compressed bundle)
# FS overhead allowance inside Data for ext4 metadata around model + A0.
DATA_FS_OVERHEAD_MIB = 512
# Bake/preflight: staged Data payload must leave at least this much free in the flash Data size.
DATA_FLASH_HEADROOM_MIB = 1024
DATA_FLASH_HEADROOM_BYTES = DATA_FLASH_HEADROOM_MIB * MIB

# Free-space gates on Data.
LOAD_GATE_FIXED_MIB = int(0.5 * 1024)
LOAD_GATE_HEADROOM_MIB = 2 * 1024
PREINSTALL_GATE_WRITABLE_MIB = int(0.5 * 1024)
PREINSTALL_GATE_HEADROOM_MIB = 2 * 1024

# Flasher / firstboot: supported minimum stick capacity (decimal GB marketing size).
MIN_STICK_BYTES = 32 * (1000**3)  # 32_000_000_000


def _ceil_tenth_gib(raw_bytes: int) -> int:
    tenths = math.ceil(raw_bytes / GIB * 10 - 1e-9)
    return int(round(tenths * GIB / 10))


def data_payload_bytes(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = A0_LAYOUT_BYTES,
    overhead_mib: int = DATA_FS_OVERHEAD_MIB,
) -> int:
    """Bytes needed inside Data for model + typical expanded A0 + FS overhead."""
    return int(model_bytes) + int(a0_bytes) + int(overhead_mib) * MIB


def data_flash_usable_bytes(data_flash_mib: int = CURRENT_DATA_FLASH_MIB) -> int:
    """Bytes available for staged payload after reserved headroom."""
    return int(data_flash_mib) * MIB - DATA_FLASH_HEADROOM_BYTES


def staged_data_fits(
    payload_bytes: int,
    *,
    data_flash_mib: int = CURRENT_DATA_FLASH_MIB,
) -> bool:
    return int(payload_bytes) <= data_flash_usable_bytes(data_flash_mib)


def a0_fits_data_flash(
    a0_bytes: int = A0_LAYOUT_BYTES,
    *,
    data_flash_mib: int = CURRENT_DATA_FLASH_MIB,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    require_headroom: bool = True,
) -> bool:
    payload = data_payload_bytes(model_bytes=model_bytes, a0_bytes=a0_bytes)
    if require_headroom:
        return staged_data_fits(payload, data_flash_mib=data_flash_mib)
    return payload <= int(data_flash_mib) * MIB


def recommend_data_flash_mib(
    *,
    a0_bytes: int = A0_LAYOUT_BYTES,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    current_mib: int = CURRENT_DATA_FLASH_MIB,
    step_mib: int = 1024,
) -> int:
    """Smallest Data flash MiB (stepped) that holds model + A0 + 1 GiB headroom."""
    need = data_payload_bytes(model_bytes=model_bytes, a0_bytes=a0_bytes) + DATA_FLASH_HEADROOM_BYTES
    need_mib = math.ceil(need / MIB)
    stepped = int(math.ceil(need_mib / step_mib) * step_mib)
    return max(int(current_mib), stepped)


def image_bytes_for_data_mib(data_flash_mib: int) -> int:
    """Same formula as stickllm_layout.image_bytes with a substituted Data size."""
    esp = 512
    os_mib = OS_SLOT_MIB_NEW
    settings = 256
    first = 1
    tail = 1
    end_mib = first + esp + os_mib + os_mib + settings + int(data_flash_mib) + tail
    return end_mib * MIB


def load_gate_required_bytes(a0_loaded_bytes: int = AGENT_ZERO_LOADED_BYTES) -> int:
    """Today's firstboot formula (Data docker-load path), for comparison."""
    raw = int(a0_loaded_bytes) * 1.10 + (LOAD_GATE_FIXED_MIB + LOAD_GATE_HEADROOM_MIB) * MIB
    return _ceil_tenth_gib(int(raw))


def preinstall_gate_required_bytes(
    *,
    writable_mib: int = PREINSTALL_GATE_WRITABLE_MIB,
    headroom_mib: int = PREINSTALL_GATE_HEADROOM_MIB,
) -> int:
    """Data free-space once A0 is already on Data (no first-boot docker load)."""
    return _ceil_tenth_gib((int(writable_mib) + int(headroom_mib)) * MIB)


def expanded_graph_fits_data(
    a0_bytes: int = AGENT_ZERO_LOADED_BYTES,
    *,
    data_flash_mib: int = CURRENT_DATA_FLASH_MIB,
) -> bool:
    return a0_fits_data_flash(a0_bytes, data_flash_mib=data_flash_mib)


def size_report() -> dict:
    """JSON-serialisable sizing snapshot for design / dry runs."""
    layout_ok = a0_fits_data_flash(A0_LAYOUT_BYTES)
    gzip_ok = a0_fits_data_flash(AGENT_ZERO_BUNDLE_BYTES)
    expanded_ok = expanded_graph_fits_data()
    ceiling_ok = a0_fits_data_flash(A0_FLASH_ALLOC_BYTES)  # 15 GiB + model may not fit
    rec = recommend_data_flash_mib()
    return {
        "delivery": "data-partition-preload-expanded",
        "field_constraint": (
            "OTA updates OS slots only; A0 changes need a separate Data-side "
            "package (stage/verify/switch). Do not put A0 in OS squashfs. "
            "Boot uses pre-expanded a0-seed; no first-boot docker load when present."
        ),
        "os_slot_mib_new": OS_SLOT_MIB_NEW,
        "os_slot_mib_legacy": OS_SLOT_MIB_LEGACY,
        "a0_flash_alloc_bytes": A0_FLASH_ALLOC_BYTES,
        "a0_layout_bytes": A0_LAYOUT_BYTES,
        "a0_expanded_fits_14gib_data": expanded_ok,
        "a0_15gib_ceiling_plus_model_fits_data": ceiling_ok,
        "gzip_bundle_fits_data": gzip_ok,
        "layout_typical_fits_data": layout_ok,
        "data_flash_mib_current": CURRENT_DATA_FLASH_MIB,
        "data_flash_mib_recommended": rec,
        "data_flash_raise_needed": rec > CURRENT_DATA_FLASH_MIB,
        "data_flash_headroom_bytes": DATA_FLASH_HEADROOM_BYTES,
        "model_on_data_bytes": DEFAULT_MODEL_BYTES,
        "data_payload_with_layout_a0": data_payload_bytes(),
        "current_image_bytes": image_bytes_for_data_mib(CURRENT_DATA_FLASH_MIB),
        "recommended_image_bytes": image_bytes_for_data_mib(rec),
        "min_stick_bytes": MIN_STICK_BYTES,
        "load_gate_required_bytes": load_gate_required_bytes(),
        "preinstall_gate_required_bytes": preinstall_gate_required_bytes(),
        "bundle_bytes_compressed_ref": AGENT_ZERO_BUNDLE_BYTES,
        "docker_loaded_bytes_historical": AGENT_ZERO_LOADED_BYTES,
        "os_seed_reenable": False,
        "flags": [
            "15 GiB refuse ceiling for expanded seed; stage seed+model only (no compressed bundle) into 14 GiB Data",
            "IMG ~26.75 GiB; minimum stick 32 GB; ≥1 GiB Data headroom required at bake",
            "do not re-enable STICKLLM_A0_SEED for ab — A0 stays on Data pre-expanded",
            "field A0 upgrades need Data-side package, not OS slot payload",
        ],
        "note": (
            "Fresh flash: stage expanded A0 seed tree on Data (≤15 GiB); omit compressed "
            "agent-zero bundle when seed is present. Boot binds a0-seed; skip docker load."
        ),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(size_report(), indent=2))
