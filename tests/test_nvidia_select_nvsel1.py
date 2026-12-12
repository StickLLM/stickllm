"""ISS-328 / NVSEL1: atomic .ko install (no ETXTBSY overwrite of mapped modules).

Proves:
  * identical active .ko is skipped (no rewrite)
  * non-identical install uses sibling temp + os.replace (never open dst for write)
  * ETXTBSY on replace falls back to unlink+rename
  * select unit orders before systemd-udevd
  * bin no longer shutil.copy2 into updates/dkms

Does not prove: real NVIDIA boot / mapped .ko on a stick.
"""
from __future__ import annotations

import errno
import importlib.util
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SELECT_PY = ROOT / "overlay" / "usr/local/lib" / "stickllm_nvidia_select.py"
SELECT_BIN = ROOT / "overlay" / "usr/local/bin" / "stickllm-nvidia-select"
SELECT_UNIT = ROOT / "overlay/etc/systemd/system/stickllm-nvidia-select.service"


@pytest.fixture(scope="module")
def sel():
    spec = importlib.util.spec_from_file_location("stickllm_nvidia_select_nvsel1", SELECT_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_ko(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def test_files_identical_true_and_false(sel, tmp_path):
    a = tmp_path / "a.ko"
    b = tmp_path / "b.ko"
    _write_ko(a, b"nvidia-module-bytes-v1")
    _write_ko(b, b"nvidia-module-bytes-v1")
    assert sel.files_identical(a, b) is True
    _write_ko(b, b"nvidia-module-bytes-v2")
    assert sel.files_identical(a, b) is False
    assert sel.files_identical(a, tmp_path / "missing.ko") is False


def test_install_ko_skips_identical(sel, tmp_path):
    src = tmp_path / "stash" / "nvidia.ko"
    dst = tmp_path / "active" / "nvidia.ko"
    payload = b"same-ko-content"
    _write_ko(src, payload)
    _write_ko(dst, payload)
    before = dst.stat().st_mtime_ns
    assert sel.install_ko_atomic(src, dst) == "skipped_identical"
    assert dst.read_bytes() == payload
    assert dst.stat().st_mtime_ns == before


def test_install_ko_atomic_replace_does_not_open_dst_for_write(sel, tmp_path):
    src = tmp_path / "stash" / "nvidia.ko"
    dst = tmp_path / "active" / "nvidia.ko"
    _write_ko(src, b"new-driver-ko")
    _write_ko(dst, b"old-driver-ko")

    real_open = open
    opened_for_write = []

    def guarded_open(path, mode="r", *args, **kwargs):
        path_s = str(path)
        mode_s = mode if isinstance(mode, str) else str(mode)
        if path_s == str(dst) and any(c in mode_s for c in "wax+"):
            opened_for_write.append((path_s, mode_s))
            raise OSError(errno.ETXTBSY, "Text file busy", path_s)
        return real_open(path, mode, *args, **kwargs)

    with mock.patch("builtins.open", guarded_open):
        assert sel.install_ko_atomic(src, dst) == "installed"
    assert dst.read_bytes() == b"new-driver-ko"
    assert opened_for_write == [], "must not open destination for write (ETXTBSY risk)"
    assert not list(dst.parent.glob("*.stickllm-new"))


def test_install_ko_unlink_fallback_on_etxtbsy_replace(sel, tmp_path):
    src = tmp_path / "stash" / "nvidia.ko"
    dst = tmp_path / "active" / "nvidia.ko"
    _write_ko(src, b"replacement")
    _write_ko(dst, b"busy-old")

    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src_p, dst_p):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(errno.ETXTBSY, "Text file busy", str(dst_p))
        return real_replace(src_p, dst_p)

    with mock.patch.object(os, "replace", flaky_replace):
        assert sel.install_ko_atomic(src, dst) == "installed"
    assert dst.read_bytes() == b"replacement"
    assert calls["n"] == 2


def test_install_modules_from_stash_batch(sel, tmp_path):
    kver = "6.1.0-test"
    version = "620.85.02"
    stash = sel.module_stash_path(kver, version, tmp_path)
    required = ("nvidia.ko", "nvidia-modeset.ko", "nvidia-drm.ko", "nvidia-uvm.ko")
    for name in required:
        _write_ko(stash / name, f"body-{name}".encode())
    # Pre-seed one identical active module to prove skip.
    active = tmp_path / kver / "updates" / "dkms"
    _write_ko(active / "nvidia.ko", b"body-nvidia.ko")

    path, actions = sel.install_modules_from_stash(
        version, kver=kver, modules_root=tmp_path, required=required
    )
    assert path == str(stash)
    assert "nvidia.ko:skipped_identical" in actions
    assert "nvidia-modeset.ko:installed" in actions
    for name in required:
        assert (active / name).read_bytes() == f"body-{name}".encode()


def test_select_bin_uses_atomic_helper_not_copy2_into_dkms():
    text = SELECT_BIN.read_text(encoding="utf-8")
    assert "sel.install_modules_from_stash" in text
    assert "NVSEL1" in text or "ISS-328" in text
    # The old always-overwrite path must be gone for updates/dkms .ko files.
    assert "shutil.copy2(src, dst)" not in text
    assert "shutil.copy2(peer, ACTIVE_DIR" not in text


def test_select_unit_before_udevd_and_modules_load():
    unit = SELECT_UNIT.read_text(encoding="utf-8")
    assert "Before=systemd-modules-load.service" in unit
    assert "systemd-udevd.service" in unit
    before = [ln for ln in unit.splitlines() if ln.startswith("Before=")][0]
    assert "systemd-modules-load.service" in before
    assert "systemd-udevd.service" in before
