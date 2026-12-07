"""CRED1 / ISS-225: check-release-creds.py overlay + GRUB gating."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-release-creds.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_release_creds", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_overlay_and_grub_pass():
    mod = _load()
    bad = mod.scan_root(ROOT / "overlay", "overlay")
    # Overlay has no /etc/shadow; bootstrap + unit must be clean.
    assert not any("hardcoded" in b for b in bad)
    assert not any("missing Condition" in b for b in bad)
    grub_bad = mod.check_grub_menu1(
        (ROOT / "boot" / "grub-ab.cfg").read_text(encoding="utf-8"), "grub"
    )
    assert grub_bad == []


def test_cli_overlay_exit_0():
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--overlay", str(ROOT / "overlay"), "--grub", str(ROOT / "boot" / "grub-ab.cfg")],
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr + run.stdout


def test_bootstrap_hardcoded_detected():
    mod = _load()
    data = b"echo 'stickllm:sekritpass' | chpasswd\n"
    bad = mod.check_bootstrap(data, "t")
    assert bad and "hardcoded" in bad[0]


def test_menu1_ssh_detected():
    mod = _load()
    text = 'menuentry "1 StickLLM" {\n  linux /live/vmlinuz stickllm.chat stickllm.ssh ---\n}\n'
    bad = mod.check_grub_menu1(text, "g")
    assert bad and "stickllm.ssh" in bad[0]
