"""Item 31: no "(ALL:ALL) ALL" sudo for stickllm-test or the kiosk user; log groups on test boots."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_testmode_livepatch_sudo import _render_runtime_sudoers, _sudo_decision

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"
CONSOLE = ROOT / "overlay/usr/local/bin/stickllm-console-setup"
BAKED = ROOT / "overlay/etc/sudoers.d"
HOOK = ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot"

FULL_RULE = re.compile(r"^[^#]*ALL\s*=\s*\([^)]*\)\s*(NOPASSWD:\s*)?ALL\s*$", re.M)


def test_no_baked_full_sudo_file():
    assert not (BAKED / "stickllm-ssh").exists()
    for f in BAKED.iterdir():
        assert not FULL_RULE.search(f.read_text(encoding="utf-8")), f.name


def test_runtime_sudoers_have_no_all_rule():
    for name, body in _render_runtime_sudoers().items():
        assert not FULL_RULE.search(body), name


@pytest.mark.parametrize("user", ["stickllm", "stickllm-test", "user"])
@pytest.mark.parametrize("command", ["/bin/bash", "/usr/bin/cat /etc/shadow", "/usr/bin/sudo -i", "/usr/bin/visudo"])
def test_no_user_gets_a_shell_or_shadow(user, command):
    assert _sudo_decision(_render_runtime_sudoers(), user, command) is None


def test_test_user_log_groups_on_ssh_boots_only():
    boot = BOOT.read_text(encoding="utf-8")
    assert "for _g in systemd-journal adm" in boot
    assert 'usermod -aG "$_g" "$TEST_USER"' in boot
    console = CONSOLE.read_text(encoding="utf-8")
    off = console.split("if ! grep -qw stickllm.ssh /proc/cmdline", 1)[1].split("\nfi", 1)[0]
    assert "gpasswd -d stickllm-test systemd-journal" in off
    assert "gpasswd -d stickllm-test adm" in off


def test_console_setup_strips_full_rules_and_sudo_group():
    console = CONSOLE.read_text(encoding="utf-8")
    assert "for _sf in /etc/sudoers.d/*" in console
    assert "gpasswd -d stickllm sudo" in console
    assert "gpasswd -d stickllm-test sudo" in console


@pytest.mark.skipif(not shutil.which("bash") or not shutil.which("sed"), reason="needs bash + sed")
def test_console_setup_strip_regex_keeps_narrow_rules(tmp_path):
    console = CONSOLE.read_text(encoding="utf-8")
    m = re.search(r"sed -i -E '(/.*?/d)'", console)
    assert m
    sample = tmp_path / "s"
    sample.write_text(
        "Defaults:stickllm-test logfile=/var/log/stickllm-sudo.log\n"
        "stickllm ALL=(ALL:ALL) ALL\n"
        "stickllm-test ALL=(ALL) NOPASSWD: ALL\n"
        "stickllm-test ALL=(root) NOPASSWD: STICKLLM_TESTMODE\n"
        "user ALL=(root) NOPASSWD: /usr/local/bin/stickllm-wifi-apply, /usr/local/bin/stickllm-wifi-setup\n",
        encoding="utf-8",
    )
    subprocess.run(["sed", "-i", "-E", m.group(1), str(sample)], check=True)
    out = sample.read_text(encoding="utf-8")
    assert "ALL=(ALL:ALL) ALL" not in out and "NOPASSWD: ALL" not in out
    assert "STICKLLM_TESTMODE" in out and "stickllm-wifi-apply" in out and "Defaults:" in out


def test_hook_keeps_users_out_of_sudo_group():
    text = HOOK.read_text(encoding="utf-8")
    assert "gpasswd -d stickllm sudo" in text
    assert "gpasswd -d stickllm-test sudo" in text
