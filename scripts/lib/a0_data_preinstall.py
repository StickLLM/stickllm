"""A0PRE1 helpers: size math for pre-installing Agent Zero into A/B Data.

Nink decision (2026-12-12): budget about **5 GiB** of flash-time Data for the
pre-loaded A0 payload — do **not** grow Data to 14–18 GiB. A0 may use more
space later on the *grown* Data partition; flash stays near today's 12 GiB.

Historical Docker-reported loaded size (~8.6 GB) and squashfs seed du (~11.5 GB)
do **not** fit in a 5 GiB flash budget as a fully expanded overlay2 graph.
Packaging for A0PRE1 must therefore keep the flash payload ≤ ~5 GiB (e.g.
compressed layers / RO-bind seed on Data, same idea as 0.6.3 binds), with any
large writable growth happening after first-boot Data grow.

Layout rule: keep ``STICKLLM_A0_SEED=0`` for A/B (OS-only squashfs); put the
A0 payload on Data at assemble time. See Project store
``internal/a0-preinstall-design.md``.
"""
from __future__ import annotations

import math

MIB = 1 << 20
GIB = 1 << 30

# From overlay/usr/local/share/stickllm/release-manifest.json (Confirmed historical).
AGENT_ZERO_LOADED_BYTES = 8_601_000_000
# Spark X2.6 4B Q8_0 (Confirmed build.sh / plan).
DEFAULT_MODEL_BYTES = 4_375_021_824
# Registry gzip layer total cited in the A/B plan (Confirmed doc).
AGENT_ZERO_BUNDLE_BYTES = 3_196_968_960
# Historical squashfs seed du upper bound (Confirmed plan; unreconciled vs Docker).
AGENT_ZERO_SEED_DU_UPPER_BYTES = 11_527_998_367

# Nink 2026-12-12: flash-time A0 allocation ≈ 5 GiB (grows later on expanded Data).
A0_FLASH_ALLOC_MIB = 5 * 1024
A0_FLASH_ALLOC_BYTES = A0_FLASH_ALLOC_MIB * MIB

# Current flash Data (Confirmed stickllm_layout.DATA_FLASH_MIB). Stay here.
CURRENT_DATA_FLASH_MIB = 12 * 1024

# First-boot free-space gate today (load path): A0_loaded×1.10 + 0.5 + 2 GiB.
LOAD_GATE_FIXED_MIB = int(0.5 * 1024)  # runtime writable allowance
LOAD_GATE_HEADROOM_MIB = 2 * 1024
# After pre-install: no docker load; only growth / writable headroom on grown Data.
PREINSTALL_GATE_WRITABLE_MIB = int(0.5 * 1024)
PREINSTALL_GATE_HEADROOM_MIB = 2 * 1024


def payload_bytes(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = A0_FLASH_ALLOC_BYTES,
) -> int:
    """Model + flash-time A0 allocation (default: Nink's ~5 GiB budget)."""
    return int(model_bytes) + int(a0_bytes)


def fits_flash_data(payload: int, data_flash_mib: int, *, fs_overhead_mib: int = 512) -> bool:
    """True if payload + reserved FS overhead fit the flash-time Data partition."""
    capacity = int(data_flash_mib) * MIB
    need = int(payload) + int(fs_overhead_mib) * MIB
    return need <= capacity


def recommend_data_flash_mib(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = A0_FLASH_ALLOC_BYTES,
    fs_overhead_mib: int = 512,
    candidates: tuple[int, ...] = (12 * 1024,),
) -> int:
    """Data flash MiB under the 5 GiB A0 budget (default: keep today's 12 GiB)."""
    payload = payload_bytes(model_bytes=model_bytes, a0_bytes=a0_bytes)
    for mib in candidates:
        if fits_flash_data(payload, mib, fs_overhead_mib=fs_overhead_mib):
            return mib
    raise ValueError(
        f"no candidate fits payload={payload} with overhead={fs_overhead_mib} MiB; "
        f"tried {candidates}"
    )


def image_bytes_for_data_mib(data_flash_mib: int) -> int:
    """Same formula as stickllm_layout.image_bytes with a substituted Data size.

    ESP 512 + OSA 6 GiB + OSB 6 GiB + settings 256 + Data + FIRST_START 1 + TAIL 1.
    """
    esp = 512
    os_mib = 6 * 1024
    settings = 256
    first = 1
    tail = 1
    end_mib = first + esp + os_mib + os_mib + settings + int(data_flash_mib) + tail
    return end_mib * MIB


def _ceil_tenth_gib(raw_bytes: int) -> int:
    tenths = math.ceil(raw_bytes / GIB * 10 - 1e-9)
    return int(round(tenths * GIB / 10))


def load_gate_required_bytes(a0_loaded_bytes: int = AGENT_ZERO_LOADED_BYTES) -> int:
    """Today's firstboot formula (docker load path), for comparison."""
    raw = int(a0_loaded_bytes) * 1.10 + (LOAD_GATE_FIXED_MIB + LOAD_GATE_HEADROOM_MIB) * MIB
    return _ceil_tenth_gib(int(raw))


def preinstall_gate_required_bytes(
    *,
    writable_mib: int = PREINSTALL_GATE_WRITABLE_MIB,
    headroom_mib: int = PREINSTALL_GATE_HEADROOM_MIB,
) -> int:
    """Free-space gate once A0 is already on Data (no docker load).

    Only writable-layer allowance + fixed headroom on the *grown* Data partition.
    """
    return _ceil_tenth_gib((int(writable_mib) + int(headroom_mib)) * MIB)


def expanded_graph_fits_flash_alloc(
    a0_bytes: int = AGENT_ZERO_LOADED_BYTES,
    alloc_bytes: int = A0_FLASH_ALLOC_BYTES,
) -> bool:
    """False when a fully expanded Docker graph cannot fit the 5 GiB flash budget."""
    return int(a0_bytes) <= int(alloc_bytes)


def size_report(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = A0_FLASH_ALLOC_BYTES,
    fs_overhead_mib: int = 512,
) -> dict:
    """JSON-serialisable sizing snapshot for design / dry runs."""
    payload = payload_bytes(model_bytes=model_bytes, a0_bytes=a0_bytes)
    recommended = recommend_data_flash_mib(
        model_bytes=model_bytes, a0_bytes=a0_bytes, fs_overhead_mib=fs_overhead_mib
    )
    return {
        "model_bytes": model_bytes,
        "a0_flash_alloc_bytes": A0_FLASH_ALLOC_BYTES,
        "a0_flash_alloc_mib": A0_FLASH_ALLOC_MIB,
        "a0_bytes_used_in_payload": a0_bytes,
        "payload_bytes": payload,
        "fs_overhead_mib": fs_overhead_mib,
        "current_data_flash_mib": CURRENT_DATA_FLASH_MIB,
        "current_fits": fits_flash_data(payload, CURRENT_DATA_FLASH_MIB, fs_overhead_mib=fs_overhead_mib),
        "recommended_data_flash_mib": recommended,
        "current_image_bytes": image_bytes_for_data_mib(CURRENT_DATA_FLASH_MIB),
        "recommended_image_bytes": image_bytes_for_data_mib(recommended),
        "image_bytes_unchanged": image_bytes_for_data_mib(recommended)
        == image_bytes_for_data_mib(CURRENT_DATA_FLASH_MIB),
        "bundle_bytes_replaced": AGENT_ZERO_BUNDLE_BYTES,
        "docker_loaded_bytes_historical": AGENT_ZERO_LOADED_BYTES,
        "seed_du_upper_bytes": AGENT_ZERO_SEED_DU_UPPER_BYTES,
        "expanded_graph_fits_5gib_alloc": expanded_graph_fits_flash_alloc(),
        "load_gate_required_bytes": load_gate_required_bytes(),
        "preinstall_gate_required_bytes": preinstall_gate_required_bytes(),
        "note": (
            "Nink: ~5 GiB flash A0 allocation; keep DATA_FLASH_MIB at 12 GiB. "
            "Keep STICKLLM_A0_SEED=0. Fully expanded 8.6 GB Docker graph does not "
            "fit the 5 GiB budget — flash payload must stay compressed / bindable."
        ),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(size_report(), indent=2))
