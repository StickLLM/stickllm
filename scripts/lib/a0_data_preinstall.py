"""A0PRE1 helpers: size math for pre-installing Agent Zero into A/B Data.

Does **not** change ``stickllm_layout.DATA_FLASH_MIB`` or wire ``build-ab-image``.
Those need a measured ``a0_seed`` ``du`` (8.6 GB Docker vs ~11.5 GB historical
seed gap) and Nink's pick of 16 vs 18 GiB Data — see
``internal/a0-preinstall-design.md``.

Layout rule (Agreed): keep ``STICKLLM_A0_SEED=0`` for A/B (OS-only squashfs);
materialize the docker data-root into the Data payload at assemble time.
"""
from __future__ import annotations

MIB = 1 << 20
GIB = 1 << 30

# From overlay/usr/local/share/stickllm/release-manifest.json (Confirmed).
AGENT_ZERO_LOADED_BYTES = 8_601_000_000
# Spark X2.6 4B Q8_0 (Confirmed build.sh / plan).
DEFAULT_MODEL_BYTES = 4_375_021_824
# Registry gzip layer total cited in the A/B plan (Confirmed doc).
AGENT_ZERO_BUNDLE_BYTES = 3_196_968_960
# Historical squashfs seed du upper bound (Confirmed plan; unreconciled vs Docker).
AGENT_ZERO_SEED_DU_UPPER_BYTES = 11_527_998_367

# Current flash Data (Confirmed stickllm_layout.DATA_FLASH_MIB).
CURRENT_DATA_FLASH_MIB = 12 * 1024


def payload_bytes(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = AGENT_ZERO_LOADED_BYTES,
) -> int:
    """Model + A0 graph only (no filesystem overhead)."""
    return int(model_bytes) + int(a0_bytes)


def fits_flash_data(payload: int, data_flash_mib: int, *, fs_overhead_mib: int = 1024) -> bool:
    """True if payload + reserved FS overhead fit the flash-time Data partition."""
    capacity = int(data_flash_mib) * MIB
    need = int(payload) + int(fs_overhead_mib) * MIB
    return need <= capacity


def recommend_data_flash_mib(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = AGENT_ZERO_LOADED_BYTES,
    fs_overhead_mib: int = 1024,
    candidates: tuple[int, ...] = (12 * 1024, 14 * 1024, 16 * 1024, 18 * 1024, 20 * 1024),
) -> int:
    """Smallest candidate Data MiB that fits payload + overhead."""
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


def size_report(
    *,
    model_bytes: int = DEFAULT_MODEL_BYTES,
    a0_bytes: int = AGENT_ZERO_LOADED_BYTES,
    fs_overhead_mib: int = 1024,
) -> dict:
    """JSON-serialisable sizing snapshot for design / dry runs."""
    payload = payload_bytes(model_bytes=model_bytes, a0_bytes=a0_bytes)
    recommended = recommend_data_flash_mib(
        model_bytes=model_bytes, a0_bytes=a0_bytes, fs_overhead_mib=fs_overhead_mib
    )
    return {
        "model_bytes": model_bytes,
        "a0_bytes": a0_bytes,
        "payload_bytes": payload,
        "fs_overhead_mib": fs_overhead_mib,
        "current_data_flash_mib": CURRENT_DATA_FLASH_MIB,
        "current_fits": fits_flash_data(payload, CURRENT_DATA_FLASH_MIB, fs_overhead_mib=fs_overhead_mib),
        "recommended_data_flash_mib": recommended,
        "current_image_bytes": image_bytes_for_data_mib(CURRENT_DATA_FLASH_MIB),
        "recommended_image_bytes": image_bytes_for_data_mib(recommended),
        "bundle_bytes_replaced": AGENT_ZERO_BUNDLE_BYTES,
        "seed_du_upper_bytes": AGENT_ZERO_SEED_DU_UPPER_BYTES,
        "note": (
            "Keep STICKLLM_A0_SEED=0 for A/B; seed into Data at assemble time. "
            "Do not change DATA_FLASH_MIB until a0_seed du is measured on ext4."
        ),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(size_report(), indent=2))
