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
    assert mod.result_lines(FAKE, None) == [FAKE, "Use within 5 minutes", "SSH stays open 59 minutes"]


def test_result_screen_keep_open_counts_down(monkeypatch):
    mod = _load(monkeypatch)
    lines = mod.result_lines(FAKE, 1000.0 + 3 * 3600, now=1000.0)
    assert lines == [FAKE, "Use within 5 minutes", "SSH stays open 180 minutes"]


def test_result_has_no_blank_line_item35(monkeypatch):
    mod = _load(monkeypatch)
    for keep in (None, 1000.0 + 3600):
        assert "" not in mod.result_lines(FAKE, keep, now=1000.0)


def test_result_title_names_the_login_item35(monkeypatch, tmp_path):
    mod = _load(monkeypatch)
    assert mod.result_title(["10.0.0.167"]) == "stickllm-test@10.0.0.167 SSH password"
    assert mod.result_title(["10.0.0.167", "192.168.1.5"]) == "stickllm-test@10.0.0.167 / 192.168.1.5 SSH password"
    assert mod.result_title([]) == "stickllm-test SSH password (no LAN IP yet)"
    ipf = tmp_path / "lan-ip.txt"
    monkeypatch.setattr(mod, "LAN_IP_PATH", ipf)
    assert mod.result_title() == "stickllm-test SSH password (no LAN IP yet)"
    ipf.write_text("\n", encoding="utf-8")
    assert mod.lan_ips() == []
    ipf.write_text("10.0.0.165\n", encoding="utf-8")
    assert mod.result_title() == "stickllm-test@10.0.0.165 SSH password"
    ipf.write_text("10.0.0.165 garbage 999.1.1.1 10.0.0.165 192.168.1.5\n", encoding="utf-8")
    assert mod.lan_ips() == ["10.0.0.165", "192.168.1.5"]


def test_close_and_focus_match_the_new_title_item35(monkeypatch):
    import re as _re

    mod = _load(monkeypatch)
    rx = _re.compile(f"(zenity|yad) .*--title={mod.TITLE_PATTERN}")
    assert rx.search("zenity --text-info --title=stickllm-test@10.0.0.165 SSH password --timeout=300")
    assert rx.search("zenity --forms --title=StickLLM SSH --text=x")
    assert rx.search("yad --text-info --title=stickllm-test SSH password (no LAN IP yet)")
    src = GRANT.read_text(encoding="utf-8")
    assert '"(zenity|yad) .*--title={TITLE_PATTERN}"' in src
    assert '["wmctrl", "-a", RESULT_TITLE_SUFFIX]' in src


def test_show_local_password_only_on_stdin(monkeypatch):
    mod = _load(monkeypatch)
    monkeypatch.setattr(mod, "_gui_available", lambda: True)
    calls = []

    def fake_dialog(cmd, *, text_in=None, timeout_s=0):
        calls.append((cmd, text_in))
        return 0, ""

    monkeypatch.setattr(mod, "_run_dialog", fake_dialog)
    monkeypatch.setattr(mod, "lan_ips", lambda: ["10.0.0.167"])
    mod._show_local(FAKE, None)
    assert len(calls) == 1
    cmd, text_in = calls[0]
    assert all(FAKE not in part for part in cmd)
    assert "--title=stickllm-test@10.0.0.167 SSH password" in cmd
    assert text_in == f"{FAKE}\nUse within 5 minutes\nSSH stays open 59 minutes\n"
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
