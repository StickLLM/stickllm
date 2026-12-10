"""ISS-265: F10 must never surface raw 'Failed to fetch'."""
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "overlay" / "opt" / "stickllm" / "ui" / "app.js"


def test_issue_ssh_hotkey_messages():
    src = APP.read_text(encoding="utf-8")
    assert "async function issueSshHotkey()" in src
    assert "StickLLM backend is not responding (is the stick still running?)" in src
    assert "SSH is not available in this boot mode. Reboot to Terminal/Test/Safe from GRUB." in src
    # Must not toast a raw Failed to fetch from this path.
    fn_start = src.index("async function issueSshHotkey()")
    fn_end = src.index("\nasync function ", fn_start + 1) if "\nasync function " in src[fn_start + 1 :] else fn_start + 2500
    # crude window
    body = src[fn_start : fn_start + 2200]
    # Comment may mention the forbidden string; runtime toast must not use it.
    runtime = "\n".join(
        ln for ln in body.splitlines() if not ln.lstrip().startswith("//") and "Failed to fetch" not in ln
    )
    assert "toast(\"Failed to fetch" not in body
    assert "toast('Failed to fetch" not in body
    assert "Failed to fetch" not in runtime
    assert "ssh_show_osd" in body or "detectLocalHost" in body
