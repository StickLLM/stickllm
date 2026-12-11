"""FIX 11: F10 prompt says "Enter vault password"; result shows only the password + two lines."""
from __future__ import annotations

import importlib.util
import re
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRANT = ROOT / "overlay/usr/local/bin/stickllm-ssh-grant"
LIB = ROOT / "overlay/usr/local/lib"
FAKE = "alpha-bravo-charlie-delta-echo"


def _load(monkeypatch):
    monkeypatch.syspath_prepend(str(LIB))
    loader = SourceFileLoader("stickllm_ssh_grant_cli_text", str(GRANT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_prompt_label_exact(monkeypatch):
    mod = _load(monkeypatch)
    seen = {}

    def fake_zenity(args, **_kw):
        seen["args"] = args
        return 0, "secret-typed"

    monkeypatch.setattr(mod, "_run_zenity", fake_zenity)
    assert mod._prompt_passcode_gui() == "secret-typed"
    args = seen["args"]
    assert "--forms" in args
    assert "--add-password=Enter vault password" in args
    assert "--text=Enter vault password" in args
    assert not any("passcode" in a.lower() for a in args)


def test_tty_prompt_label():
    src = GRANT.read_text(encoding="utf-8")
    assert '_tty_ask(f"{PROMPT_LABEL}: ", secret=True)' in src
    assert "Vault passcode (does not unlock the vault)" not in src


def test_result_screen_only_password_and_two_lines(monkeypatch):
    mod = _load(monkeypatch)
    assert mod.result_lines(FAKE, None) == [FAKE, "", "Use within 5 minutes", "SSH stays open 59 minutes"]


def test_result_screen_keep_open_counts_down(monkeypatch):
    mod = _load(monkeypatch)
    lines = mod.result_lines(FAKE, 1000.0 + 3 * 3600, now=1000.0)
    assert lines == [FAKE, "", "Use within 5 minutes", "SSH stays open 180 minutes"]


def test_show_local_password_only_on_stdin(monkeypatch):
    mod = _load(monkeypatch)
    monkeypatch.setattr(mod, "_gui_available", lambda: True)
    calls = []

    def fake_dialog(cmd, *, text_in=None, timeout_s=0):
        calls.append((cmd, text_in))
        return 0, ""

    monkeypatch.setattr(mod, "_run_dialog", fake_dialog)
    mod._show_local(FAKE, None)
    assert len(calls) == 1
    cmd, text_in = calls[0]
    assert all(FAKE not in part for part in cmd)
    assert text_in == f"{FAKE}\n\nUse within 5 minutes\nSSH stays open 59 minutes\n"
    for gone in ("Host key", "@", "stickllm-test"):
        assert gone not in text_in


def test_grant_cli_never_sends_or_logs_password():
    src = GRANT.read_text(encoding="utf-8")
    for mod_name in ("socket", "urllib", "http.client", "requests"):
        assert not re.search(rf"^\s*(import|from)\s+{re.escape(mod_name)}\b", src, re.M), mod_name
    for line in src.splitlines():
        s = line.strip()
        if s.startswith(("print(", "log(", "logging.", "sys.stderr.write", "syslog")):
            assert "password" not in s.replace("vault password", ""), s
            assert "passcode}" not in s, s
