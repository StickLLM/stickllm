"""FIX 8: F10 shows SSH password OSD above kiosk; never in API/logs/remote."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "overlay/usr/local/bin/stickllm-control"
HOTKEY = ROOT / "overlay/usr/local/bin/stickllm-ssh-hotkey"
HOTKEY_UNIT = ROOT / "overlay/etc/systemd/system/stickllm-ssh-hotkey.service"
OSD = ROOT / "overlay/usr/local/bin/stickllm-ssh-osd"
SHOW = ROOT / "overlay/usr/local/bin/stickllm-show-secrets"
APP = ROOT / "ui/app.js"
INDEX = ROOT / "ui/index.html"
OV_APP = ROOT / "overlay/opt/stickllm/ui/app.js"


def test_control_ssh_show_osd_test_mode_off_and_60s():
    src = CONTROL.read_text(encoding="utf-8")
    fn = src[src.index("def ssh_show_osd") : src.index("def terminal_ssh_password_clipboard")]
    assert '"Test mode is off"' in fn
    assert 'STICKLLM_SSH_OSD_SECS"' in fn or "STICKLLM_SSH_OSD_SECS" in fn
    assert '"60"' in fn
    assert '"password"' not in fn
    assert "password=" not in fn
    assert "generate_password" not in fn
    # May read /proc/cmdline; must never read the password file into the response.
    assert "PASS_FILE.read_text" not in fn
    assert "pass_file.read_text" not in fn
    assert "open(pass_file" not in fn
    assert "open(PASS_FILE" not in fn


def test_hotkey_prefers_osd_then_grant():
    src = HOTKEY.read_text(encoding="utf-8")
    assert "stickllm-ssh-osd" in src
    assert "stickllm-ssh-grant" in src
    assert "Test mode is off" in src
    assert "STICKLLM_SSH_OSD_SECS" in src
    assert '"60"' in src or "'60'" in src
    # Must not print password file contents.
    assert "print(open(PASS_FILE" not in src
    assert "read_text" not in src


def test_hotkey_unit_not_only_ssh_cmdline():
    """F10 must work to say Test mode is off even when stickllm.ssh is absent."""
    unit = HOTKEY_UNIT.read_text(encoding="utf-8")
    assert "ConditionKernelCommandLine=stickllm.ssh" not in unit
    assert "stickllm-ssh-hotkey" in unit


def test_osd_on_top_kept_boot_path():
    src = OSD.read_text(encoding="utf-8")
    assert "--on-top" in src or "wmctrl" in src
    assert "stdin" in src.lower() or "osd_message_stream" in src
    assert "ssh-password.txt" in src
    # Boot default remains 30 unless env overrides (F10 sets 60).
    assert 'OSD_SECS="${STICKLLM_SSH_OSD_SECS:-30}"' in src


def test_ui_f10_calls_local_control_only():
    src = APP.read_text(encoding="utf-8")
    body = src[src.index("async function issueSshHotkey()") : src.index("async function issueSshHotkey()") + 2800]
    assert "ssh_show_osd" in body
    assert "detectLocalHost()" in body
    assert "Test mode is off" in body
    assert "60" in body
    # Must not paint password from a response field.
    assert "show.password" not in body
    assert OV_APP.read_text(encoding="utf-8") == src


def test_help_text_matches():
    html = INDEX.read_text(encoding="utf-8")
    assert "Test mode is off" in html
    assert "60 s" in html or "~60 s" in html
    assert "above the browser" in html.lower() or "above browser" in html.lower()


def test_show_secrets_never_prints_password():
    text = SHOW.read_text(encoding="utf-8")
    assert "tr -d" not in text or "pair-code" in text  # may strip pair code only
    assert "cat \"$PASS_FILE\"" not in text
    assert "stickllm-ssh-osd" in text
    assert "Test mode is off" in text
