"""ISS-316 / LEG580: legacy 580 pin + PCI→branch select + fallback (no GPU required).

What these tests prove:
  * live-build/nvidia-driver.pin carries LEGACY_* for 580.119.02
  * freshness still passes for the main 620 pin (legacy is a recorded exception)
  * PCI device-id fixtures map Maxwell/Pascal/Volta → legacy, Turing+ → main
  * fallback order and status JSON shape

What they cannot prove (lab only has RTX 3090 + RX 570):
  * real Maxwell / Pascal / Volta module load
  * 580 userspace talking to those GPUs
  * CUDA 13.5 llama.cpp on a 580-loaded legacy card (expected: Vulkan/CPU)
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "live-build" / "nvidia-driver.pin"
HOOK = ROOT / "live-build" / "hooks" / "normal" / "0120-nvidia-run-pin.hook.chroot"
INSTALL = ROOT / "scripts" / "lib" / "nvidia-run-pin-install.sh"
ARGS_SH = ROOT / "scripts" / "lib" / "nvidia_userspace_installer_args.sh"
SELECT_PY = ROOT / "overlay" / "usr/local/lib" / "stickllm_nvidia_select.py"
SELECT_BIN = ROOT / "overlay" / "usr/local/bin" / "stickllm-nvidia-select"
FIXTURE = ROOT / "tests" / "fixtures" / "nvidia-pb-lookup-2026-12-11.json"
DOCKER = ROOT / "scripts" / "lib" / "docker-build-live.sh"


@pytest.fixture(scope="module")
def sel():
    spec = importlib.util.spec_from_file_location("stickllm_nvidia_select", SELECT_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def F():
    spec = importlib.util.spec_from_file_location(
        "nvidia_driver_freshness", ROOT / "scripts/lib/nvidia_driver_freshness.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_pin_has_legacy_580_fields():
    text = PIN.read_text(encoding="utf-8")
    assert "VERSION=620.85.02" in text
    assert "LEGACY_VERSION=580.119.02" in text
    assert "LEGACY_SHA256=8020f5dfd3ee88aee7a38990d0c3d2afe54751e9a170ba9eadd7ea670138ecd7" in text
    assert "LEGACY_URL=https://download.nvidia.com/XFree86/Linux-x86_64/580.119.02/" in text
    assert "LEGACY_SIZE_BYTES=397786077" in text
    assert "LEGACY_CUDA_DRIVER_API=13.0" in text
    assert "LEGACY_DRIVER_BRANCH=R580" in text


def test_freshness_passes_for_620_with_legacy_exception(F):
    pin = F.read_pin(PIN)
    assert pin["VERSION"] == "620.85.02"
    assert pin["LEGACY_VERSION"] == "580.119.02"
    assert F.pin_problems(pin) == []
    rec = F.evaluate(pin, fixture=str(FIXTURE))
    assert rec["gate"] == "pass" and rec["status"] == "current"
    assert rec["driver_version"] == "620.85.02"
    assert rec["legacy_driver_version"] == "580.119.02"
    assert "ISS-316" in rec["legacy_exception"]
    # Legacy must not be compared to latest PB (would be "behind").
    assert rec["latest_production_branch"] == "620.85.02"


def test_legacy_pin_shape_errors(F):
    pin = F.read_pin(PIN)
    bad = dict(pin, LEGACY_SHA256="abc")
    assert any("LEGACY_SHA256" in e for e in F.legacy_pin_problems(bad))
    bad2 = dict(pin, LEGACY_DRIVER_BRANCH="R620")
    assert any("LEGACY_DRIVER_BRANCH" in e for e in F.legacy_pin_problems(bad2))


@pytest.mark.parametrize(
    "device_id,expect_branch,hint_substr",
    [
        ("13c2", "legacy", "maxwell"),  # GTX 970
        ("1b80", "legacy", "pascal"),  # GTX 1080
        ("1db4", "legacy", "volta"),  # Tesla V100
        ("1e04", "main", "turing"),  # RTX 2080 Ti
        ("2204", "main", "ampere"),  # RTX 3090 lab
        ("2684", "main", "ada"),  # RTX 4090
        (0x2204, "main", "ampere"),
    ],
)
def test_pci_device_id_branch(sel, device_id, expect_branch, hint_substr):
    br, hint = sel.branch_for_device_id(device_id)
    assert br == expect_branch
    assert hint_substr in hint


def test_plan_mixed_legacy_wins(sel):
    gpus = [
        sel.PciGpu("0000:01:00.0", "10de", "2204", branch="main", arch_hint="ampere"),
        sel.PciGpu("0000:02:00.0", "10de", "1b80", branch="legacy", arch_hint="pascal"),
    ]
    plan = sel.plan_from_gpus(gpus, main_version="620.85.02", legacy_version="580.119.02")
    assert plan.preferred == "legacy"
    assert "pascal" in plan.reason
    assert "10de:1b80" in plan.pci_ids


def test_plan_no_nvidia(sel):
    plan = sel.plan_from_gpus([], main_version="620.85.02", legacy_version="580.119.02")
    assert plan.preferred == "none"


def test_plan_from_sysfs_fixture(sel, tmp_path, monkeypatch):
    # Windows cannot mkdir names with ':' (PCI BDF). Stub the sysfs reader.
    pin = tmp_path / "pin.env"
    pin.write_text(
        "nvidia_driver_version=620.85.02\nnvidia_legacy_driver_version=580.119.02\n",
        encoding="utf-8",
    )

    def _gpus_3090(_sysfs):
        return [
            sel.PciGpu(
                "0000:01:00.0", "10de", "2204",
                pci_class="0x030000", branch="main", arch_hint="ampere",
            )
        ]

    monkeypatch.setattr(sel, "list_nvidia_gpus_from_sysfs", _gpus_3090)
    plan = sel.plan_from_sysfs(sysfs=tmp_path, pin_env=pin)
    assert plan.preferred == "main"
    assert plan.main_version == "620.85.02"

    def _gpus_pascal(_sysfs):
        return [
            sel.PciGpu(
                "0000:01:00.0", "10de", "1b80",
                pci_class="0x030000", branch="legacy", arch_hint="pascal",
            )
        ]

    monkeypatch.setattr(sel, "list_nvidia_gpus_from_sysfs", _gpus_pascal)
    plan2 = sel.plan_from_sysfs(sysfs=tmp_path, pin_env=pin)
    assert plan2.preferred == "legacy"


def test_list_nvidia_gpus_reads_sysfs_flat(sel, tmp_path):
    """sysfs reader: use a safe dirname and still parse vendor/device files."""
    # Use a hyphenated dir so the test runs on Windows; production uses BDF names.
    dev = tmp_path / "pci-0000-01-00.0"
    dev.mkdir()
    (dev / "vendor").write_text("0x10de\n", encoding="utf-8")
    (dev / "device").write_text("0x2204\n", encoding="utf-8")
    (dev / "class").write_text("0x030000\n", encoding="utf-8")
    gpus = sel.list_nvidia_gpus_from_sysfs(tmp_path)
    assert len(gpus) == 1
    assert gpus[0].device == "2204"
    assert gpus[0].branch == "main"


def test_fallback_order(sel):
    assert sel.order_attempts("legacy") == ["legacy", "main"]
    assert sel.order_attempts("main") == ["main", "legacy"]
    assert sel.order_attempts("none") == []


def test_status_json_roundtrip(sel, tmp_path):
    out = tmp_path / "nvidia-driver.json"
    res = sel.SelectResult(
        schema=1,
        version="580.119.02",
        branch="legacy",
        preferred="legacy",
        reason="pci_legacy_arch:pascal",
        pci_ids=["10de:1b80"],
        fallback_from="",
        load_ok=True,
        modules_path="/lib/modules/x/stickllm-nvidia/580.119.02",
        userspace="/usr/lib/stickllm/nvidia/580.119.02",
    )
    sel.write_status(res, out)
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["version"] == "580.119.02" and doc["branch"] == "legacy"
    assert doc["pci_ids"] == ["10de:1b80"]


def test_hook_installs_both_and_layout():
    hook = HOOK.read_text(encoding="utf-8")
    assert "LEGACY_VERSION" in hook
    assert "modules-stash" in hook
    assert "stickllm-nvidia/${LEGACY_VERSION}" in hook
    assert "/usr/lib/stickllm/nvidia/" in hook
    assert "dual-module stash" in hook or "LEGACY_VERSION" in hook
    assert "missing legacy userspace prefix" in hook
    assert "STICKLLM_NVIDIA_USERSPACE_PREFIX=" in hook
    # Legacy/main nvidia-installer uninstall each other; hook snapshots + dual-restores.
    assert "restoring main NVIDIA" in hook
    assert "stickllm-nvidia-legacy-userspace-bak" in hook
    assert "restoring legacy NVIDIA" in hook
    assert "STICKLLM_NVIDIA_SKIP_MODULES=1" in hook
    assert "main /usr/bin/nvidia-smi missing after dual NVIDIA install" in hook
    install = INSTALL.read_text(encoding="utf-8")
    assert "STICKLLM_NVIDIA_INSTALL_MODE" in install
    assert "modules-stash" in install
    assert "MODULE_STASH" in install
    assert "nvidia_userspace_installer_args.sh" in install
    # Guard may mention the flag; never pass it as an installer argv assignment.
    assert '--library-path-prefix="' not in install
    assert "--library-path-prefix=" not in ARGS_SH.read_text(encoding="utf-8")
    assert "refusing --library-path-prefix" in install
    assert ARGS_SH.is_file()
    assert SELECT_PY.is_file() and SELECT_BIN.is_file()
    unit = ROOT / "overlay/etc/systemd/system/stickllm-nvidia-select.service"
    assert unit.is_file()
    unit_txt = unit.read_text(encoding="utf-8")
    assert "Before=systemd-modules-load.service" in unit_txt
    # ISS-328 / NVSEL1: also before udev so cold-plug does not map .ko first.
    assert "systemd-udevd.service" in unit_txt
    docker = DOCKER.read_text(encoding="utf-8")
    assert "nvidia_userspace_installer_args.sh" in docker


def test_prefixed_userspace_installer_argv_guards_library_path_prefix():
    """Bake-1 fail: 580/620 nvidia-installer reject --library-path-prefix (known cause)."""
    import subprocess

    assert ARGS_SH.is_file()
    script = r"""
set -euo pipefail
source "$1"
mapfile -t P < <(stickllm_nvidia_userspace_installer_args /tmp/t /usr/lib/stickllm/nvidia/580.119.02)
mapfile -t S < <(stickllm_nvidia_userspace_installer_args /tmp/t "")
printf '%s\n' "${P[@]}" "${S[@]}" | grep -q -- '--library-path-prefix' && exit 2 || true
printf '%s\n' "${P[@]}" | grep -qx -- '--opengl-prefix=/usr/lib/stickllm/nvidia/580.119.02'
printf '%s\n' "${P[@]}" | grep -qx -- '--opengl-libdir=lib'
printf '%s\n' "${P[@]}" | grep -qx -- '--utility-prefix=/usr/lib/stickllm/nvidia/580.119.02'
printf '%s\n' "${P[@]}" | grep -qx -- '--utility-libdir=lib'
printf '%s\n' "${P[@]}" | grep -qx -- '--no-install-libglvnd'
printf '%s\n' "${P[@]}" | grep -qx -- '--no-install-compat32-libs'
printf '%s\n' "${P[@]}" | grep -qx -- '--no-systemd'
printf '%s\n' "${S[@]}" | grep -qx -- '--no-systemd'
printf '%s\n' "${S[@]}" | grep -qx -- '--install-libglvnd'
printf '%s\n' "${S[@]}" | grep -qx -- '--disable-nouveau'
# Main/system argv must not use prefix flags.
printf '%s\n' "${S[@]}" | grep -q -- '--utility-prefix=' && exit 3 || true
"""
    bash = None
    r = None
    for cand in (
        r"C:\Program Files\Git\bin\bash.exe",
        "/usr/bin/bash",
        "bash",
    ):
        try:
            r = subprocess.run(
                [cand, "-c", script, "argvtest", str(ARGS_SH)],
                capture_output=True,
                text=True,
                check=False,
            )
            bash = cand
            break
        except FileNotFoundError:
            continue
    assert bash is not None and r is not None, "bash required for argv guard"
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)


def test_mapping_source_documented(sel):
    doc = (sel.__doc__ or "") + SELECT_PY.read_text(encoding="utf-8")[:2000]
    assert "Architecture Matrix" in doc or "architecture-matrix" in doc
    assert "R580" in doc or "580" in doc
    assert "supportedchips" in doc or "pci-ids" in doc or "custhelp" in doc
