"""A0PRE1 helpers: size math for pre-installing Agent Zero on the Data partition.

Nink decision (2026-12-12, final for this design):

* A0 lives on **Data**, not in the A/B OS slots.
* Do **not** put A0 in the OS squashfs; do **not** re-enable ``STICKLLM_A0_SEED``
  for ``ab`` (tip keeps ``STICKLLM_A0_SEED=0``).
* Fresh flash: pre-load ≤ ~**5 GiB** A0 on Data (compressed bundle or bindable
  seed — not the expanded ~8.6 GB overlay2) so first boot skips slow
  ``docker load`` on USB 2.
* Field sticks: OS A/B OTA stays OS-only; A0 changes need a **separate Data-side
  package** (stage / verify / switch). OS OTA never rewrites Data.
* UPLOADZ1: zstd-compress the flash IMG for R2 (unchanged).

Model (~4.07 GiB) + 5 GiB A0 + ~0.5 GiB FS ≈ 9.6 GiB → **fits** today's 12 GiB
Data flash; IMG stays ~26.58 GB. Expanded Docker graph (~8.6 GB) + model does
**not** fit 12 GiB — do not bake expanded overlay2 as the flash payload.

See Project store ``internal/a0-preinstall-design.md``.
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

# Nink preferred A0 flash budget on Data (≤ ~5 GiB shipped form).
A0_FLASH_ALLOC_MIB = 5 * 1024
A0_FLASH_ALLOC_BYTES = A0_FLASH_ALLOC_MIB * MIB
# Aliases kept for callers that used the brief "preferred" name during the
# obsolete slot-seed pass.
A0_PREFERRED_ALLOC_MIB = A0_FLASH_ALLOC_MIB
A0_PREFERRED_ALLOC_BYTES = A0_FLASH_ALLOC_BYTES

# Layout (Confirmed stickllm_layout / ISS-232).
OS_SLOT_MIB_NEW = 6 * 1024
OS_SLOT_MIB_LEGACY = 10 * 1024
CURRENT_DATA_FLASH_MIB = 12 * 1024
# FS overhead allowance inside Data for ext4 metadata around model + A0.
DATA_FS_OVERHEAD_MIB = 512

# Free-space gates on Data.
LOAD_GATE_FIXED_MIB = int(0.5 * 1024)
LOAD_GATE_HEADROOM_MIB = 2 * 1024
PREINSTALL_GATE_WRITABLE_MIB = int(0.5 * 1024)
PREINSTALL_GATE_HEADROOM_MIB = 2 * 1024


def _ceil_tenth_gib(raw_bytes: int) -> int:
    tenths = math.ceil(raw_bytes / GIB * 10 - 1e-9)
    return int(round(tenths * GIB / 10))


def data_payload_bytes(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = A0_FLASH_ALLOC_BYTES,
    overhead_mib: int = DATA_FS_OVERHEAD_MIB,
) -> int:
    """Bytes needed inside Data for model + A0 flash form + FS overhead."""
    return int(model_bytes) + int(a0_bytes) + int(overhead_mib) * MIB


def a0_fits_data_flash(
    a0_bytes: int = A0_FLASH_ALLOC_BYTES,
    *,
    data_flash_mib: int = CURRENT_DATA_FLASH_MIB,
    model_bytes: int = DEFAULT_MODEL_BYTES,
) -> bool:
    return data_payload_bytes(model_bytes=model_bytes, a0_bytes=a0_bytes) <= int(
        data_flash_mib
    ) * MIB


def recommend_data_flash_mib(
    *,
    a0_bytes: int = A0_FLASH_ALLOC_BYTES,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    current_mib: int = CURRENT_DATA_FLASH_MIB,
    step_mib: int = 1024,
) -> int:
    """Smallest Data flash MiB (stepped) that holds model + A0; never shrink."""
    need = data_payload_bytes(model_bytes=model_bytes, a0_bytes=a0_bytes)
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
    preferred_ok = a0_fits_data_flash(A0_FLASH_ALLOC_BYTES)
    gzip_ok = a0_fits_data_flash(AGENT_ZERO_BUNDLE_BYTES)
    expanded_ok = expanded_graph_fits_data()
    rec = recommend_data_flash_mib()
    return {
        "delivery": "data-partition-preload",
        "field_constraint": (
            "OTA updates OS slots only; A0 changes need a separate Data-side "
            "package (stage/verify/switch). Do not put A0 in OS squashfs."
        ),
        "os_slot_mib_new": OS_SLOT_MIB_NEW,
        "os_slot_mib_legacy": OS_SLOT_MIB_LEGACY,
        "a0_flash_alloc_bytes": A0_FLASH_ALLOC_BYTES,
        "a0_preferred_5gib_fits_12gib_data": preferred_ok,
        "gzip_bundle_fits_12gib_data": gzip_ok,
        "expanded_8_6gb_fits_12gib_data": expanded_ok,
        "data_flash_mib_current": CURRENT_DATA_FLASH_MIB,
        "data_flash_mib_recommended": rec,
        "data_flash_raise_needed": rec > CURRENT_DATA_FLASH_MIB,
        "model_on_data_bytes": DEFAULT_MODEL_BYTES,
        "data_payload_with_5gib_a0": data_payload_bytes(),
        "current_image_bytes": image_bytes_for_data_mib(CURRENT_DATA_FLASH_MIB),
        "recommended_image_bytes": image_bytes_for_data_mib(rec),
        "load_gate_required_bytes": load_gate_required_bytes(),
        "preinstall_gate_required_bytes": preinstall_gate_required_bytes(),
        "bundle_bytes_compressed_ref": AGENT_ZERO_BUNDLE_BYTES,
        "docker_loaded_bytes_historical": AGENT_ZERO_LOADED_BYTES,
        "os_seed_reenable": False,
        "flags": [
            "5 GiB preferred A0 + model fits 12 GiB Data; IMG stays ~26.58 GB",
            "expanded 8.6 GB Docker graph + model does not fit 12 GiB Data",
            "do not re-enable STICKLLM_A0_SEED for ab — A0 stays on Data",
            "field A0 upgrades need Data-side package, not OS slot payload",
        ],
        "note": (
            "Fresh flash: pre-load ≤5 GiB A0 on Data (compressed/bindable form). "
            "Keep OS slots OS-only. Field: stage/verify/switch a Data A0 package "
            "when the OS pin disagrees with on-disk A0; vault/chats untouched."
        ),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(size_report(), indent=2))
