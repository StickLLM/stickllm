"""Shipped kernel must be pinned exactly (no floating linux-*-amd64 meta)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG_LIST = ROOT / "live-build/package-lists/stickllm.list.chroot"
DOCKER = ROOT / "scripts/lib/docker-build-live.sh"
SMOKE = ROOT / "scripts/lib/smoke-iso-verify.sh"
CHECK = ROOT / "scripts/lib/check-shipped-kernel.sh"

SHIPPED = "6.12.121+deb13-amd64"


def test_package_list_pins_exact_kernel_not_meta():
    lines = [
        ln.strip()
        for ln in PKG_LIST.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert f"linux-image-{SHIPPED}" in lines
    assert f"linux-headers-{SHIPPED}" in lines
    assert "linux-headers-amd64" not in lines
    assert "linux-image-amd64" not in lines


def test_lb_config_uses_exact_kernel_stub_plus_flavour():
    text = DOCKER.read_text(encoding="utf-8")
    # live-build appends -<flavour> to each stub → exact packages.
    assert '--linux-packages "linux-image-6.12.121+deb13 linux-headers-6.12.121+deb13"' in text
    assert "--linux-flavours amd64" in text
    assert 'linux-packages "linux-image linux-headers"' not in text
    assert "check-shipped-kernel.sh" in text


def test_smoke_iso_runs_shipped_kernel_check():
    text = SMOKE.read_text(encoding="utf-8")
    assert "check-shipped-kernel.sh" in text
    assert SHIPPED in text


def test_check_shipped_kernel_script_shape():
    assert CHECK.is_file()
    text = CHECK.read_text(encoding="utf-8")
    assert SHIPPED in text
    assert "exactly one kernel" in text
    assert "live/vmlinuz" in text or "live_vmlinuz" in text
    assert "--live-dir" in text and "--iso" in text
    assert "SHIPPED_KVER" in text
    # Bake2 lesson: cmp boot/vmlinuz-$KVER ↔ live/vmlinuz; never bare `file -b`.
    assert "cmp -s" in text
    assert f"vmlinuz-${{SHIPPED_KVER}}" in text or "vmlinuz-${SHIPPED_KVER}" in text
    assert "file -b" not in text
    assert "vmlinuz_version" not in text
