"""v0.8.16 disk layout (A/B OS slots + shared Data) and GRUB slot selection.

Pure functions: the build script, the first-boot service, the commit service and
the updater all share this one definition, and the tests run it without root.

Layout (GPT, UEFI only), as flashed:

    1  STICKLLM-BT     512 MiB  FAT32  EFI/BOOT/BOOTX64.EFI, grub.cfg, grubenv
    2  STICKLLM-OSA      6 GiB  ext4   live/{vmlinuz,initrd.img,filesystem.squashfs}
    3  STICKLLM-OSB      6 GiB  ext4   same, the other slot
    4  (settings)      256 MiB  raw    claimed by stickllm-usb-settings (LUKS)
    5  STICKLLM-DATA    14 GiB  ext4   models + pre-expanded A0 seed (no compressed bundle); grown once

Slot size is flash-time only (ISS-232 / SLOT1). Sticks flashed with 10 GiB OSA/OSB
keep that layout; OTA cannot repartition. New images use 6 GiB OS slots. Data was
12 GiB through 0.8.28; v0.8.29 uses **14 GiB** so expanded A0 (~8.02 GiB) + Spark
(~4.08 GiB) fit with ≥1 GiB headroom (compressed A0 bundle is **not** staged when
the expanded tree is present). Minimum stick **32 GB**.
"""
from __future__ import annotations

import os
import re

MIB = 1 << 20
GIB = 1 << 30
SECTOR = 512

ESP_GUID = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
LINUX_GUID = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"

ESP_MIB = 512
OS_MIB = 6 * 1024  # Nink 2026-12-06: was 10 GiB; OTA cannot shrink existing sticks
SETTINGS_MIB = 256
DATA_FLASH_MIB = 14 * 1024  # Nink 2026-12-12: expanded A0 + model + ≥1 GiB headroom
FIRST_START_MIB = 1
TAIL_MIB = 1

LABEL_ESP = "STICKLLM-BT"  # FAT volume labels hold 11 characters; "STICKLLM-BOOT" was stored as "STICKLLM-BO"
LABEL_A = "STICKLLM-OSA"
LABEL_B = "STICKLLM-OSB"
LABEL_DATA = "STICKLLM-DATA"
SLOT_LABELS = {"a": LABEL_A, "b": LABEL_B}
DATA_PARTITION_NUMBER = 5


def plan() -> list[dict]:
    """The five partitions as flashed (start/size in MiB, 1 MiB aligned)."""
    parts = []
    cursor = FIRST_START_MIB
    for number, name, size, guid, label in (
        (1, "boot", ESP_MIB, ESP_GUID, LABEL_ESP),
        (2, "os-a", OS_MIB, LINUX_GUID, LABEL_A),
        (3, "os-b", OS_MIB, LINUX_GUID, LABEL_B),
        (4, "settings", SETTINGS_MIB, LINUX_GUID, ""),
        (5, "data", DATA_FLASH_MIB, LINUX_GUID, LABEL_DATA),
    ):
        parts.append(
            {
                "number": number,
                "name": name,
                "start_mib": cursor,
                "size_mib": size,
                "end_mib": cursor + size,
                "guid": guid,
                "label": label,
            }
        )
        cursor += size
    return parts


def image_bytes() -> int:
    """Total size of the flashed image including the GPT backup area."""
    return (plan()[-1]["end_mib"] + TAIL_MIB) * MIB


def data_start_bytes() -> int:
    return plan()[-1]["start_mib"] * MIB


def sfdisk_script() -> str:
    lines = ["label: gpt", "unit: sectors", ""]
    for p in plan():
        name = p["label"] or "STICKLLM-SETTINGS-SLOT"
        lines.append(
            f'start={p["start_mib"] * MIB // SECTOR}, size={p["size_mib"] * MIB // SECTOR}, '
            f'type={p["guid"]}, name="{name}"'
        )
    return "\n".join(lines) + "\n"


def expanded_data_bytes(device_bytes: int) -> int:
    """Data size after the first-boot grow: to the end of the stick, 1 MiB aligned."""
    usable_end = (int(device_bytes) // MIB - TAIL_MIB) * MIB
    return max(0, usable_end - data_start_bytes())


FAT_LABEL_MAX = 11
EXT4_LABEL_MAX = 16


def label_problems() -> list[str]:
    """Filesystem labels must fit their filesystem: mformat silently truncates a FAT label."""
    problems = []
    if len(LABEL_ESP) > FAT_LABEL_MAX:
        problems.append(f"FAT label {LABEL_ESP} is {len(LABEL_ESP)} chars; FAT keeps {FAT_LABEL_MAX}")
    for lab in (LABEL_A, LABEL_B, LABEL_DATA):
        if len(lab) > EXT4_LABEL_MAX:
            problems.append(f"ext4 label {lab} is {len(lab)} chars; ext4 keeps {EXT4_LABEL_MAX}")
    return problems


def validate_table(sfdisk_json: dict, device_bytes: int | None = None, *, grown: bool = False) -> list[str]:
    """Compare an `sfdisk -J` document with the plan. Empty list means it matches."""
    problems: list[str] = []
    table = (sfdisk_json or {}).get("partitiontable") or {}
    if table.get("label") != "gpt":
        problems.append("partition table is not GPT")
    parts = table.get("partitions") or []
    want = plan()
    if len(parts) != len(want):
        problems.append(f"expected {len(want)} partitions, found {len(parts)}")
        return problems
    for got, exp in zip(parts, want):
        start = int(got.get("start", 0)) * SECTOR
        size = int(got.get("size", 0)) * SECTOR
        n = exp["number"]
        if start != exp["start_mib"] * MIB:
            problems.append(f"partition {n} starts at {start // MIB} MiB, plan says {exp['start_mib']} MiB")
        if exp["name"] == "data" and grown:
            if device_bytes is not None and size < expanded_data_bytes(device_bytes) - 2 * MIB:
                problems.append("data partition was not grown to the end of the stick")
        elif size != exp["size_mib"] * MIB:
            problems.append(f"partition {n} is {size // MIB} MiB, plan says {exp['size_mib']} MiB")
        if str(got.get("type", "")).upper() != exp["guid"]:
            problems.append(f"partition {n} type {got.get('type')} differs from the plan")
    return problems


# ---- grubenv + slot selection -------------------------------------------------

GRUBENV_SIZE = 1024
GRUBENV_HEADER = "# GRUB Environment Block\n"
TRIES = 3


def parse_grubenv(data: bytes) -> dict[str, str]:
    text = data.decode("utf-8", "replace")
    if not text.startswith("# GRUB Environment Block"):
        raise ValueError("not a grubenv block")
    env: dict[str, str] = {}
    for line in text.split("\n")[1:]:
        if not line or line.startswith("#"):
            continue
        key, sep, val = line.partition("=")
        if sep and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            env[key] = val
    return env


def render_grubenv(env: dict[str, str]) -> bytes:
    body = GRUBENV_HEADER + "".join(f"{k}={v}\n" for k, v in sorted(env.items()))
    raw = body.encode("utf-8")
    if len(raw) > GRUBENV_SIZE:
        raise ValueError("grubenv would exceed 1024 bytes")
    return raw + b"#" * (GRUBENV_SIZE - len(raw))


def initial_env() -> dict[str, str]:
    return {"slot": "a", "trial_slot": "", "tries_left": "0", "failed_slot": ""}


def other_slot(slot: str) -> str:
    if slot not in SLOT_LABELS:
        raise ValueError(f"unknown slot {slot!r}")
    return "b" if slot == "a" else "a"


def boot_choice(env: dict[str, str]) -> tuple[str, dict[str, str]]:
    """What boot/grub-ab.cfg does: pick the slot and rewrite the env.

    A trial boot burns one try before it starts. When the tries are gone and the
    trial was never committed, the next boot falls back to the committed slot.
    """
    e = dict(initial_env(), **(env or {}))
    slot = e["slot"] if e["slot"] in SLOT_LABELS else "a"
    trial = e["trial_slot"]
    if trial in SLOT_LABELS:
        try:
            left = int(e["tries_left"] or 0)
        except ValueError:
            left = 0
        if left > 0:
            e["tries_left"] = str(left - 1)
            return trial, e
        e["failed_slot"] = trial
        e["trial_slot"] = ""
        e["tries_left"] = "0"
    return slot, e


def begin_trial(env: dict[str, str], target: str, tries: int = TRIES) -> dict[str, str]:
    """Mark `target` (the freshly written inactive slot) for a trial boot."""
    e = dict(initial_env(), **(env or {}))
    if target not in SLOT_LABELS:
        raise ValueError(f"unknown slot {target!r}")
    if target == e["slot"]:
        raise ValueError("refusing a trial on the committed slot")
    e["trial_slot"] = target
    e["tries_left"] = str(int(tries))
    e["failed_slot"] = ""
    return e


def commit(env: dict[str, str], booted: str) -> dict[str, str]:
    """The trial slot passed its health check: make it the committed slot."""
    e = dict(initial_env(), **(env or {}))
    if e["trial_slot"] != booted:
        raise ValueError("booted slot is not the pending trial")
    e["slot"] = booted
    e["trial_slot"] = ""
    e["tries_left"] = "0"
    return e


def booted_slot(cmdline: str) -> str:
    m = re.search(r"(?:^|\s)stickllm\.slot=([ab])(?:\s|$)", cmdline or "")
    return m.group(1) if m else ""


def layout_mode(cmdline: str) -> str:
    """'ab' when booted from the A/B image, else 'iso' (the hybrid ISO layout)."""
    return "ab" if re.search(r"(?:^|\s)stickllm\.layout=ab(?:\s|$)", cmdline or "") else "iso"


def slot_state(env: dict[str, str], booted: str = "") -> dict:
    e = dict(initial_env(), **(env or {}))
    return {
        "committed": e["slot"],
        "trial": e["trial_slot"],
        "tries_left": int(e["tries_left"] or 0) if str(e["tries_left"]).isdigit() else 0,
        "failed": e["failed_slot"],
        "booted": booted,
        "inactive": other_slot(e["slot"]),
    }


def read_env_file(path) -> dict[str, str]:
    with open(path, "rb") as fh:
        return parse_grubenv(fh.read())


def write_env_file(path, env: dict[str, str]) -> None:
    """Replace grubenv atomically (temp file + fsync + rename on the boot partition)."""
    raw = render_grubenv(env)
    tmp = str(path) + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
