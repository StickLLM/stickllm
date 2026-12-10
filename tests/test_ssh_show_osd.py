"""ISS-267: F10 control action shows OSD; response never includes a password."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"
APP = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "app.js"
OSD = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-ssh-osd"
INDEX = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "index.html"


def test_control_ssh_show_osd_wired_and_secret_free():
    src = CONTROL.read_text(encoding="utf-8")
    assert "def ssh_show_osd" in src
    assert 'action == "ssh_show_osd"' in src
    # Function returns messages only — never a password field.
    fn = src[src.index("def ssh_show_osd") : src.index("def terminal_ssh_password_clipboard")]
    assert '"password"' not in fn
    assert "password=" not in fn
    assert "generate_password" not in fn
    assert "stickllm-ssh-osd" in fn or "stickllm-ssh-grant" in fn


def test_f10_calls_control_only_when_local():
    src = APP.read_text(encoding="utf-8")
    body = src[src.index("async function issueSshHotkey()") : src.index("async function issueSshHotkey()") + 2500]
    assert "ssh_show_osd" in body
    assert "detectLocalHost()" in body
    assert "top-centre" in body.lower() or "top-centre" in src.lower()


def test_osd_raises_above_fullscreen():
    src = OSD.read_text(encoding="utf-8")
    assert "--on-top" in src or "wmctrl" in src or "xdotool" in src
    assert "OSD_SECS" in src or "timeout" in src.lower()


def test_help_text_matches_behaviour():
    html = INDEX.read_text(encoding="utf-8")
    assert "top-centre" in html or "OSD" in html
    assert "stickllm-ssh-grant" in html
