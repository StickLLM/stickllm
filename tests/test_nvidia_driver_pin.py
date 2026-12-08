"""NVIDIA .run bake pin must be present and fail-loud (v0.8.19 regression)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "live-build/nvidia-driver.pin"
HOOK = ROOT / "live-build/hooks/normal/0120-nvidia-run-pin.hook.chroot"
DOCKER = ROOT / "scripts/lib/docker-build-live.sh"
SMOKE = ROOT / "scripts/lib/smoke-iso-verify.sh"


def test_nvidia_driver_pin_file_committed_shape():
    assert PIN.is_file(), "live-build/nvidia-driver.pin must be in the tree"
    text = PIN.read_text(encoding="utf-8")
    for key in ("VERSION=", "URL=", "SHA256=", "MODULE_TYPE="):
        assert key in text, key
    assert "575.57.08" in text
    assert "proprietary" in text
    # Never embed the .run blob path as a committed binary expectation.
    assert ".run" in text


def test_nvidia_pin_hook_fails_if_pin_missing():
    hook = HOOK.read_text(encoding="utf-8")
    assert "missing $PIN_SRC" in hook or "missing ${PIN_SRC}" in hook or "nvidia-driver.pin" in hook
    assert "exit 0" not in hook.split("nvidia-driver.pin", 1)[1].split("VERSION=", 1)[0]
    assert "bake cannot continue without the NVIDIA pin" in hook
    assert "exit 1" in hook
    assert "/usr/bin/nvidia-smi" in hook
    assert "nvidia.ko" in hook


def test_docker_build_and_smoke_gate_nvidia_in_image():
    docker = DOCKER.read_text(encoding="utf-8")
    assert "chroot missing /usr/bin/nvidia-smi" in docker
    assert "chroot missing nvidia.ko" in docker
    smoke = SMOKE.read_text(encoding="utf-8")
    assert "nvidia-smi missing from squashfs" in smoke
    assert "nvidia.ko missing from squashfs" in smoke
