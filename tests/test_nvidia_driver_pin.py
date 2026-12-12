"""NVIDIA .run bake pin must be present and fail-loud (v0.8.19 / NVPIN1).

Also gates Strata cuda12 floor: driver >= 575.51 and nvidia.ko for the
shipped kernel (ISS-245 extension, Nink 2026-12-08).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "live-build/nvidia-driver.pin"
HOOK = ROOT / "live-build/hooks/normal/0120-nvidia-run-pin.hook.chroot"
DOCKER = ROOT / "scripts/lib/docker-build-live.sh"
SMOKE = ROOT / "scripts/lib/smoke-iso-verify.sh"
GATE_PY = ROOT / "scripts/lib/nvidia_bake_gate.py"
INSTALL_SH = ROOT / "scripts/lib/nvidia-run-pin-install.sh"


def _load_gate():
    import sys

    spec = importlib.util.spec_from_file_location("nvidia_bake_gate", GATE_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # dataclasses need the module registered before exec (Py3.14).
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def gate():
    return _load_gate()


def test_nvidia_driver_pin_file_committed_shape():
    assert PIN.is_file(), "live-build/nvidia-driver.pin must be in the tree"
    text = PIN.read_text(encoding="utf-8")
    for key in ("VERSION=", "URL=", "SHA256=", "MODULE_TYPE=", "DRIVER_BRANCH=", "CUDA_RUNTIME=",
                "CUDA_DRIVER_API=", "CUDA_DEVEL_IMAGE=", "CUDA_DEVEL_IMAGE_DIGEST=",
                "LEGACY_VERSION=", "LEGACY_URL=", "LEGACY_SHA256=", "LEGACY_CUDA_DRIVER_API="):
        assert key in text, key
    # DRV1 (item 37): R620 production branch + CUDA 13.5 (CUDA 13 needs driver >= 580).
    assert "VERSION=620.85.02" in text
    assert "DRIVER_BRANCH=R620" in text
    assert "CUDA_RUNTIME=13.5.1" in text
    assert "575.51" in text
    assert "proprietary" in text
    # ISS-316 / LEG580: dual bake of legacy 580 for Maxwell/Pascal/Volta.
    assert "LEGACY_VERSION=580.119.02" in text
    assert "LEGACY_DRIVER_BRANCH=R580" in text
    # Never embed the .run blob path as a committed binary expectation.
    assert ".run" in text


def test_nvidia_pin_hook_fails_if_pin_missing():
    hook = HOOK.read_text(encoding="utf-8")
    assert "nvidia-driver.pin" in hook
    assert "bake cannot continue without the NVIDIA pin" in hook
    assert "exit 1" in hook
    assert "nvidia_bake_gate.py" in hook
    assert "--min 575.51" in hook
    assert '--expect "$VERSION"' in hook
    for key in ("nvidia_driver_branch=", "cuda_driver_api=", "cuda_runtime_version=",
                "nvidia_legacy_driver_version="):
        assert key in hook, key
    # Prefer staged chroot path; /stickllm is invisible inside lb chroot hooks.
    assert "/usr/share/stickllm/nvidia-driver.pin" in hook
    assert "/usr/local/lib/stickllm/nvidia_bake_gate.py" in hook
    # Hook must invoke the exact shared install script (no rewritten copy).
    assert "nvidia-run-pin-install.sh" in hook
    assert 'bash "$INSTALL_SH"' in hook
    assert "/usr/local/lib/stickllm/nvidia-run-pin-install.sh" in hook
    # Dual install: main full + legacy modules-stash.
    assert "modules-stash" in hook
    assert "LEGACY_VERSION" in hook


def test_nvidia_run_pin_install_script_pinned_kernel_and_make():
    assert INSTALL_SH.is_file()
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert "linux-image-${KVER}" in text or 'linux-image-${KVER}' in text
    assert "6.12.121+deb13-amd64" in text
    assert "SYSSRC=" in text
    assert "SYSOUT=" in text
    assert "linux-headers-6.12.121+deb13-common" in text
    assert "no newest" in text.lower() or "no fallback" in text.lower() or "Never" in text
    assert "vermagic" in text
    assert "nvidia-uvm" in text and "nvidia-modeset" in text and "nvidia-drm" in text
    # ISS-316: dual-module stash + modules-stash mode for legacy 580.
    assert "STICKLLM_NVIDIA_INSTALL_MODE" in text
    assert "modules-stash" in text
    assert "stickllm-nvidia" in text
    # Bake-1 LEG580: never pass unsupported --library-path-prefix to nvidia-installer.
    assert '--library-path-prefix="' not in text
    assert "refusing --library-path-prefix" in text
    assert "nvidia_userspace_installer_args.sh" in text
    args_sh = ROOT / "scripts/lib/nvidia_userspace_installer_args.sh"
    assert args_sh.is_file()
    args_txt = args_sh.read_text(encoding="utf-8")
    # Comment may name the bad flag; argv builder must never emit it.
    assert "--library-path-prefix=" not in args_txt
    assert "opengl-libdir=lib" in args_txt
    assert "utility-libdir=lib" in args_txt
    # Must not dkms-add the unfilled .run template.
    assert "unfilled template" in text
    assert "__VERSION_STRING" in text
    # Bake1: hook places .run in WORKDIR then install.sh must not self-cp.
    assert "-ef" in text
    assert "skip self-copy" in text


def test_nvidia_hook_and_install_tolerate_workdir_staged_run():
    """Bake staging: docker → pin-staged → hook copies into WORKDIR → install.sh."""
    hook = HOOK.read_text(encoding="utf-8")
    install = INSTALL_SH.read_text(encoding="utf-8")
    assert "stickllm-nvidia-pin-staged" in hook
    assert "skip self-copy" in install or "-ef" in install
    # Hook must export RUN inside WORKDIR (the layout that triggered bake1).
    assert 'STICKLLM_NVIDIA_RUN="${WORKDIR}/${RUN_FILE}"' in hook
    assert "STICKLLM_NVIDIA_WORKDIR" in hook


def test_docker_build_and_smoke_gate_nvidia_in_image():
    docker = DOCKER.read_text(encoding="utf-8")
    assert "chroot missing /usr/bin/nvidia-smi" in docker
    assert "chroot missing nvidia.ko" in docker
    assert "nvidia_bake_gate.py" in docker
    assert "--min 575.51" in docker
    assert '--expect "$NV_VER"' in docker
    # Stage pin into includes.chroot so 0120 can see it (ISS-245 mount class).
    assert "config/includes.chroot/usr/share/stickllm/nvidia-driver.pin" in docker
    assert "config/includes.chroot/usr/local/lib/stickllm/nvidia_bake_gate.py" in docker
    assert "nvidia-run-pin-install.sh" in docker
    assert "config/includes.chroot/usr/local/lib/stickllm/nvidia-run-pin-install.sh" in docker
    assert "nvidia_userspace_installer_args.sh" in docker
    assert "config/includes.chroot/usr/local/lib/stickllm/nvidia_userspace_installer_args.sh" in docker
    smoke = SMOKE.read_text(encoding="utf-8")
    assert "nvidia-smi missing from squashfs" in smoke
    assert "nvidia.ko missing from squashfs" in smoke
    assert "nvidia_bake_gate.py" in smoke
    assert "--min 575.51" in smoke


def test_driver_meets_min_pass_575_57_08(gate):
    assert gate.driver_meets_min("575.57.08") is True
    assert gate.driver_meets_min("575.51") is True
    assert gate.driver_meets_min("575.51.0") is True
    assert gate.driver_meets_min("580.65.01") is True


def test_driver_meets_min_fail_550_and_missing(gate):
    assert gate.driver_meets_min("550.54.14") is False
    assert gate.driver_meets_min("550.163.01") is False
    assert gate.driver_meets_min("575.50") is False
    assert gate.driver_meets_min("574.99") is False
    assert gate.driver_meets_min("") is False
    assert gate.driver_meets_min(None) is False
    assert gate.driver_meets_min("not-a-version") is False


def _fake_image(tmp_path: Path, *, kver: str, driver: str | None, with_ko: bool, with_smi: bool = True):
    """Minimal fake squash/chroot tree for the bake gate."""
    kdir = tmp_path / "lib" / "modules" / kver
    kdir.mkdir(parents=True)
    (kdir / "modules.dep").write_text("# fake\n", encoding="utf-8")
    if with_ko:
        updates = kdir / "updates" / "dkms"
        updates.mkdir(parents=True)
        (updates / "nvidia.ko").write_bytes(b"fake-ko")
    if with_smi:
        smi = tmp_path / "usr" / "bin" / "nvidia-smi"
        smi.parent.mkdir(parents=True)
        smi.write_text("#!/bin/sh\necho fake\n", encoding="utf-8")
    if driver is not None:
        env = tmp_path / "usr" / "share" / "stickllm" / "nvidia-driver.pin.env"
        env.parent.mkdir(parents=True)
        env.write_text(
            f"nvidia_driver_version={driver}\n"
            "nvidia_driver_module_type=proprietary\n"
            "strata_cuda12_min_driver=575.51\n",
            encoding="utf-8",
        )
    return tmp_path


def test_verify_root_pass_575_57_08(gate, tmp_path):
    root = _fake_image(tmp_path, kver="6.12.57+deb13-amd64", driver="575.57.08", with_ko=True)
    result = gate.verify_nvidia_bake_root(root)
    assert result.ok is True, result.errors
    assert result.driver_version == "575.57.08"
    assert "6.12.57+deb13-amd64" in result.kernel_versions
    assert "6.12.57+deb13-amd64" in result.modules
    log = "\n".join(result.log_lines())
    assert "kernel=6.12.57+deb13-amd64" in log
    assert "driver=575.57.08" in log
    assert "min 575.51" in log


def test_verify_root_fail_550_x(gate, tmp_path):
    root = _fake_image(tmp_path, kver="6.12.57+deb13-amd64", driver="550.163.01", with_ko=True)
    result = gate.verify_nvidia_bake_root(root)
    assert result.ok is False
    assert any("550.163.01" in e and "575.51" in e for e in result.errors)


def test_verify_root_fail_missing_ko(gate, tmp_path):
    root = _fake_image(tmp_path, kver="6.12.57+deb13-amd64", driver="575.57.08", with_ko=False)
    result = gate.verify_nvidia_bake_root(root)
    assert result.ok is False
    assert any("no nvidia.ko for shipped kernel" in e for e in result.errors)


def test_verify_root_fail_missing_driver_version(gate, tmp_path):
    root = _fake_image(tmp_path, kver="6.12.57+deb13-amd64", driver=None, with_ko=True)
    result = gate.verify_nvidia_bake_root(root)
    assert result.ok is False
    assert any("driver version missing" in e for e in result.errors)


def test_verify_root_fail_missing_smi(gate, tmp_path):
    root = _fake_image(
        tmp_path,
        kver="6.12.57+deb13-amd64",
        driver="575.57.08",
        with_ko=True,
        with_smi=False,
    )
    result = gate.verify_nvidia_bake_root(root)
    assert result.ok is False
    assert any("nvidia-smi missing" in e for e in result.errors)


def test_cli_exit_codes(gate, tmp_path):
    ok_root = _fake_image(
        tmp_path / "ok", kver="6.12.0", driver="575.57.08", with_ko=True
    )
    bad_root = _fake_image(
        tmp_path / "bad", kver="6.12.0", driver="550.54.14", with_ko=True
    )
    assert gate.main(["--root", str(ok_root), "--min", "575.51"]) == 0
    assert gate.main(["--root", str(bad_root), "--min", "575.51"]) == 1


def _userspace(root: Path, ver: str) -> None:
    lib = root / "usr" / "lib" / "x86_64-linux-gnu"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / f"libcuda.so.{ver}").write_bytes(b"elf")
    (lib / f"libnvidia-ml.so.{ver}").write_bytes(b"elf")
    (lib / "libcuda.so.1").write_bytes(b"link")


def test_expect_passes_when_image_carries_exactly_the_pin(gate, tmp_path):
    root = _fake_image(tmp_path, kver="6.12.121+deb13-amd64", driver="620.85.02", with_ko=True)
    _userspace(root, "620.85.02")
    result = gate.verify_nvidia_bake_root(root, expect="620.85.02")
    assert result.ok, result.errors
    assert gate.userspace_driver_versions(root) == {"620.85.02"}
    assert gate.main(["--root", str(root), "--min", "575.51", "--expect", "620.85.02"]) == 0


def test_expect_fails_on_pin_env_or_userspace_mismatch(gate, tmp_path):
    root = _fake_image(tmp_path / "a", kver="6.12.121+deb13-amd64", driver="575.57.08", with_ko=True)
    _userspace(root, "575.57.08")
    result = gate.verify_nvidia_bake_root(root, expect="620.85.02")
    assert not result.ok
    assert any("575.57.08 is not the pinned 620.85.02" in e for e in result.errors)
    assert any("no libcuda.so.620.85.02" in e and "575.57.08" in e for e in result.errors)
    # pin.env says the right version but the .run left older userspace behind
    root2 = _fake_image(tmp_path / "b", kver="6.12.121+deb13-amd64", driver="620.85.02", with_ko=True)
    _userspace(root2, "575.57.08")
    assert not gate.verify_nvidia_bake_root(root2, expect="620.85.02").ok
    assert gate.main(["--root", str(root2), "--expect", "620.85.02"]) == 1


def test_expect_checks_module_version_when_modinfo_works(gate, tmp_path, monkeypatch):
    root = _fake_image(tmp_path, kver="6.12.121+deb13-amd64", driver="620.85.02", with_ko=True)
    _userspace(root, "620.85.02")
    monkeypatch.setattr(gate, "read_modinfo_version", lambda ko: "575.57.08")
    result = gate.verify_nvidia_bake_root(root, expect="620.85.02")
    assert not result.ok
    assert any("nvidia.ko for 6.12.121+deb13-amd64 is version 575.57.08" in e for e in result.errors)
    monkeypatch.setattr(gate, "read_modinfo_version", lambda ko: "")
    assert gate.verify_nvidia_bake_root(root, expect="620.85.02").ok
