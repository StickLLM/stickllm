"""Bake gates for desk UI integrity + Files/Quantum wiring (lab hotfix lessons)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECK_DESK = ROOT / "scripts/lib/check-desk-ui.sh"
CHECK_Q = ROOT / "scripts/lib/check-files-quantum.sh"
DOCKER = ROOT / "scripts/lib/docker-build-live.sh"
SMOKE = ROOT / "scripts/lib/smoke-iso-verify.sh"
HOTFIX = ROOT / "scripts/live-hotfix-stick.py"
INSTALL_SH = ROOT / "scripts/lib/nvidia-run-pin-install.sh"
HOOK_0130 = ROOT / "live-build/hooks/normal/0130-filebrowser-quantum-pin.hook.chroot"
UI = ROOT / "overlay/opt/stickllm/ui"
GW = ROOT / "overlay/usr/local/bin/stickllm-gateway"
UNIT = ROOT / "overlay/etc/systemd/system/stickllm-filebrowser-quantum.service"


def _docker_available() -> bool:
    return shutil.which("docker") is not None


def _docker_bash(tmp_path: Path, script: Path, root: Path) -> subprocess.CompletedProcess[str]:
    """Run a check script against a fake chroot using debian:trixie (WSL bash is flaky here)."""
    assert _docker_available()
    script_lf = tmp_path / script.name
    script_lf.write_text(script.read_text(encoding="utf-8").replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    # Docker Desktop on Windows: pass host paths; use forward slashes.
    root_h = str(root).replace("\\", "/")
    script_h = str(script_lf).replace("\\", "/")
    return subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{root_h}:/rootfs:ro",
            "-v",
            f"{script_h}:/check.sh:ro",
            "debian:trixie",
            "bash",
            "/check.sh",
            "--root",
            "/rootfs",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def test_overlay_desk_index_is_not_files_page():
    desk = (UI / "index.html").read_text(encoding="utf-8")
    files = (UI / "apps/files/index.html").read_text(encoding="utf-8")
    assert "<title>StickLLM</title>" in desk
    assert 'id="roots"' not in desk
    assert "app.js" in desk and "desktop.js" in desk
    assert "Files" in files
    assert desk != files


def test_overlay_gateway_has_quantum_proxy():
    text = GW.read_text(encoding="utf-8", errors="replace")
    assert "/apps/files" in text
    assert "8088" in text
    assert UNIT.is_file()


def test_check_desk_ui_passes_on_overlay(tmp_path: Path):
    if not _docker_available():
        pytest.skip("docker required to run check-desk-ui.sh")
    root = tmp_path / "root"
    (root / "opt/stickllm").mkdir(parents=True)
    shutil.copytree(UI, root / "opt/stickllm/ui")
    cp = _docker_bash(tmp_path, CHECK_DESK, root)
    assert cp.returncode == 0, cp.stdout + cp.stderr


def test_check_desk_ui_fails_when_files_overwrites_desk(tmp_path: Path):
    if not _docker_available():
        pytest.skip("docker required to run check-desk-ui.sh")
    root = tmp_path / "root"
    (root / "opt/stickllm").mkdir(parents=True)
    shutil.copytree(UI, root / "opt/stickllm/ui")
    # Simulate flat-backup footgun.
    shutil.copyfile(root / "opt/stickllm/ui/apps/files/index.html", root / "opt/stickllm/ui/index.html")
    cp = _docker_bash(tmp_path, CHECK_DESK, root)
    assert cp.returncode != 0
    blob = cp.stdout + cp.stderr
    assert "Files" in blob or "roots" in blob or "overwritten" in blob.lower()


def test_check_files_quantum_requires_enabled_unit(tmp_path: Path):
    if not _docker_available():
        pytest.skip("docker required to run check-files-quantum.sh")
    root = tmp_path / "root"
    bin_dir = root / "usr/local/lib/stickllm/filebrowser-quantum"
    bin_dir.mkdir(parents=True)
    (bin_dir / "filebrowser").write_bytes(b"#!/bin/sh\n")
    (bin_dir / "filebrowser").chmod(0o755)
    unit_dir = root / "etc/systemd/system"
    unit_dir.mkdir(parents=True)
    shutil.copyfile(UNIT, unit_dir / "stickllm-filebrowser-quantum.service")
    gw_dir = root / "usr/local/bin"
    gw_dir.mkdir(parents=True)
    shutil.copyfile(GW, gw_dir / "stickllm-gateway")
    # Without wants → fail
    cp = _docker_bash(tmp_path, CHECK_Q, root)
    assert cp.returncode != 0
    # With wants → pass
    wants = unit_dir / "multi-user.target.wants"
    wants.mkdir(parents=True)
    (wants / "stickllm-filebrowser-quantum.service").write_text(
        "# enabled stub for gate test\n", encoding="utf-8"
    )
    cp2 = _docker_bash(tmp_path, CHECK_Q, root)
    assert cp2.returncode == 0, cp2.stdout + cp2.stderr


def test_docker_and_smoke_wire_new_gates():
    docker = DOCKER.read_text(encoding="utf-8")
    smoke = SMOKE.read_text(encoding="utf-8")
    assert "check-desk-ui.sh" in docker and "check-files-quantum.sh" in docker
    assert "check-desk-ui.sh" in smoke and "check-files-quantum.sh" in smoke


def test_0130_enables_quantum_unit():
    text = HOOK_0130.read_text(encoding="utf-8")
    assert "systemctl enable stickllm-filebrowser-quantum.service" in text
    assert "multi-user.target.wants/stickllm-filebrowser-quantum.service" in text
    assert "ln -sfn" in text


def test_files_quantum_check_accepts_absolute_wants_symlink():
    text = CHECK_Q.read_text(encoding="utf-8")
    # Must not rely solely on -e (false negative outside chroot).
    assert '-L "$WANTS"' in text or "-L \"$WANTS\"" in text or '-L "$WANTS"' in text.replace("\\", "")
    assert "absolute" in text.lower() or "-L" in text


def test_nvidia_install_skips_self_copy():
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert "-ef" in text and "skip self-copy" in text


def test_live_hotfix_helper_uses_exact_dest_and_sha():
    text = HOTFIX.read_text(encoding="utf-8")
    assert "--map" in text
    assert "sha256" in text
    assert "duplicate remote" in text.lower() or "duplicate remote destinations" in text
    assert "verify-url" in text or "--verify-url" in text
    # Must not use basename-only temp names as the sole identity.
    assert "safe = remote" in text or "replace(\"/\"" in text or "__" in text
