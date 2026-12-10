"""FIX 10: one F10 grant dialog at a time; no orphaned zenity after timeout/exit."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import textwrap
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GRANT = ROOT / "overlay/usr/local/bin/stickllm-ssh-grant"
KIOSK = ROOT / "overlay/usr/local/bin/stickllm-kiosk"
LIB = ROOT / "overlay/usr/local/lib"

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="needs flock/killpg (Linux)")


def _load_grant(monkeypatch, tmp_path: Path):
    monkeypatch.syspath_prepend(str(LIB))
    loader = SourceFileLoader("stickllm_ssh_grant_cli", str(GRANT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    monkeypatch.setattr(mod, "LOCK_PATH", tmp_path / "ssh-grant-dialog.lock")
    monkeypatch.setattr(mod, "_kiosk_cmd", lambda tool: list(tool))
    return mod


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            return fh.read().split()[2] != "Z"
    except OSError:
        return False


def test_grant_contract():
    src = GRANT.read_text(encoding="utf-8")
    assert "start_new_session=True" in src
    assert "os.killpg" in src
    assert "fcntl.LOCK_EX | fcntl.LOCK_NB" in src
    assert "--timeout=" in src
    assert "DIALOG_TIMEOUT_S = 60" in src
    assert "--close-dialogs" in src
    assert "atexit.register(_kill_all_dialogs)" in src
    # Old pattern that orphaned zenity: subprocess.run(..., timeout=600) on runuser.
    assert "timeout=600" not in src


def test_desktop_reload_closes_ssh_dialogs():
    src = KIOSK.read_text(encoding="utf-8")
    fn = src[src.index("restore_display_console() {") :]
    fn = fn[: fn.index("\n}\n")]
    assert "stickllm-ssh-grant --close-dialogs" in fn


@posix_only
def test_three_f10_presses_one_dialog(monkeypatch, tmp_path):
    mod = _load_grant(monkeypatch, tmp_path)
    first = mod.acquire_single_instance()
    assert first is not None
    assert mod.acquire_single_instance() is None
    assert mod.acquire_single_instance() is None
    assert mod._lock_holder_pid() == os.getpid()
    first.close()
    again = mod.acquire_single_instance()
    assert again is not None
    again.close()


@posix_only
def test_three_f10_processes_one_dialog(tmp_path):
    """Three concurrent grant-like processes: exactly one gets to open a dialog."""
    marker = tmp_path / "dialogs"
    marker.mkdir()
    harness = tmp_path / "press.py"
    harness.write_text(
        textwrap.dedent(
            f"""
            import sys, time
            from importlib.machinery import SourceFileLoader
            import importlib.util
            from pathlib import Path
            sys.path.insert(0, {str(LIB)!r})
            loader = SourceFileLoader("g", {str(GRANT)!r})
            spec = importlib.util.spec_from_loader(loader.name, loader)
            mod = importlib.util.module_from_spec(spec)
            loader.exec_module(mod)
            mod.LOCK_PATH = Path({str(tmp_path / "lock")!r})
            h = mod.acquire_single_instance()
            if h is None:
                sys.exit(0)
            Path({str(marker)!r}, str(__import__("os").getpid())).write_text("x")
            time.sleep(1.5)
            """
        ),
        encoding="utf-8",
    )
    procs = [subprocess.Popen([sys.executable, str(harness)]) for _ in range(3)]
    for p in procs:
        assert p.wait(timeout=30) == 0
    assert len(list(marker.iterdir())) == 1


@posix_only
def test_timeout_kills_whole_dialog_group(monkeypatch, tmp_path):
    """runuser -> zenity stand-in: parent and child both gone after the timeout."""
    mod = _load_grant(monkeypatch, tmp_path)
    monkeypatch.setattr(mod, "KILL_GRACE_S", 0)
    pidfile = tmp_path / "child.pid"
    cmd = ["sh", "-c", f"sleep 300 & echo $! > {pidfile}; wait"]
    t0 = time.monotonic()
    rc, out = mod._run_dialog(cmd, timeout_s=1)
    assert rc == 124 and out == ""
    assert time.monotonic() - t0 < 10
    child = int(pidfile.read_text().strip())
    deadline = time.monotonic() + 3
    while _alive(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(child), "zenity stand-in orphaned after timeout"
    assert not mod._dialog_groups


@posix_only
def test_exit_handler_kills_open_dialogs(monkeypatch, tmp_path):
    mod = _load_grant(monkeypatch, tmp_path)
    p = subprocess.Popen(["sleep", "300"], start_new_session=True)
    mod._dialog_groups.add(p.pid)
    mod._kill_all_dialogs()
    assert p.wait(timeout=5) != 0
    assert not mod._dialog_groups


@posix_only
def test_close_dialogs_signals_lock_holder(monkeypatch, tmp_path):
    mod = _load_grant(monkeypatch, tmp_path)
    holder = tmp_path / "hold.py"
    holder.write_text(
        textwrap.dedent(
            f"""
            import fcntl, os, time
            fd = os.open({str(mod.LOCK_PATH)!r}, os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.write(fd, (str(os.getpid()) + "\\n").encode())
            time.sleep(300)
            """
        ),
        encoding="utf-8",
    )
    p = subprocess.Popen([sys.executable, str(holder)])
    deadline = time.monotonic() + 10
    while mod._lock_holder_pid() != p.pid and time.monotonic() < deadline:
        time.sleep(0.05)
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    assert mod.close_dialogs() == 0
    assert p.wait(timeout=5) != 0
