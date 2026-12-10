"""Item 13: Terminal-mode F10 (bash bind -x) must not hang on the prompt.

Readline runs bind -x commands with the TTY in raw mode (no ICANON / ICRNL), so
input()/getpass never saw Enter (KeyboardInterrupt at line 224 on the stick). These
tests drive a real interactive bash on a pty and press F10.
"""
from __future__ import annotations

import os
import re
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GRANT = ROOT / "overlay/usr/local/bin/stickllm-ssh-grant"
PROFILE = ROOT / "overlay/etc/profile.d/stickllm-terminal.sh"

posix = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs a pty + bash")
F10 = b"\x1b[21~"


def _read_until(fd: int, pattern: bytes, timeout: float = 10.0) -> bytes:
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if re.search(pattern, buf):
                return buf
    raise AssertionError(f"timeout waiting for {pattern!r}; got {buf[-400:]!r}")


def _spawn_bash(tmp_path: Path, rc: str):
    import pty

    rcfile = tmp_path / "rc"
    rcfile.write_text("PS1='PROMPT$ '\nbind 'set enable-bracketed-paste off'\n" + rc)
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.update({"PS1": "PROMPT$ ", "TERM": "xterm", "INPUTRC": "/dev/null"})
        os.execvp("bash", ["bash", "--noprofile", "--rcfile", str(rcfile), "-i"])
    _read_until(fd, rb"PROMPT\$ ")
    return pid, fd


def _stub(tmp_path: Path) -> Path:
    """A grant stand-in that uses the real _tty_ask from the shipped script."""
    stub = tmp_path / "ask.py"
    stub.write_text(
        "import importlib.machinery, importlib.util, sys, types\n"
        "sys.modules['stickllm_ssh_grant'] = types.SimpleNamespace(LOGIN_WINDOW_S=300, SESSION_CAP_S=3600)\n"
        f"ld = importlib.machinery.SourceFileLoader('grant', {str(GRANT)!r})\n"
        "spec = importlib.util.spec_from_loader('grant', ld); m = importlib.util.module_from_spec(spec); ld.exec_module(m)\n"
        "a = m._tty_ask('Enter vault password: ', secret=True)\n"
        "b = m._tty_ask('Keep SSH open? [y/N]: ')\n"
        "print('GOT', len(a), b, flush=True)\n"
    )
    return stub


@posix
def test_bind_x_prompt_finishes_with_enter(tmp_path):
    stub = _stub(tmp_path)
    pid, fd = _spawn_bash(tmp_path, f"bind -x '\"\\e[21~\": {sys.executable} {stub}'\n")
    try:
        os.write(fd, F10)
        _read_until(fd, rb"Enter vault password: ")
        os.write(fd, b"s3cret\r")  # readline raw mode: Enter arrives as CR
        out = _read_until(fd, rb"Keep SSH open\? \[y/N\]: ")
        assert b"s3cret" not in out  # secret prompt does not echo
        os.write(fd, b"y\r")
        out = _read_until(fd, rb"GOT 6 y")
        # Back at a working prompt: readline still edits the line afterwards.
        os.write(fd, b"echo AFTER_$((1+1))\r")
        _read_until(fd, rb"AFTER_2")
    finally:
        os.write(fd, b"exit\r")
        os.waitpid(pid, 0)


@posix
def test_profile_wrapper_runs_grant_on_tty_and_prints_lan_ip(tmp_path):
    """The real profile.d F10 wrapper: grant on /dev/tty, then the LAN IP line."""
    fake = tmp_path / "usr/local/bin"
    fake.mkdir(parents=True)
    (fake / "stickllm-ssh-grant").write_text(f"#!/bin/sh\nexec {sys.executable} {_stub(tmp_path)}\n")
    (fake / "stickllm-lan-ip").write_text("#!/bin/sh\necho 192.168.50.23\n")
    (fake / "stickllm-show-secrets").write_text("#!/bin/sh\nexit 0\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    cmdline = tmp_path / "cmdline"
    cmdline.write_text("boot=live stickllm.ssh\n")
    prof = PROFILE.read_text(encoding="utf-8").replace("/usr/local/bin/", str(fake) + "/").replace("/proc/cmdline", str(cmdline))
    pid, fd = _spawn_bash(tmp_path, prof)
    try:
        os.write(fd, F10)
        _read_until(fd, rb"Enter vault password: ")
        os.write(fd, b"pw123456\r")
        _read_until(fd, rb"Keep SSH open")
        os.write(fd, b"n\r")
        out = _read_until(fd, rb"ssh stickllm-test@192\.168\.50\.23")
        assert b"127.0.0.1" not in out
        os.write(fd, b"echo AFTER_$((2+2))\r")
        _read_until(fd, rb"AFTER_4")
    finally:
        os.write(fd, b"exit\r")
        os.waitpid(pid, 0)


def test_grant_has_no_input_or_getpass():
    code = "\n".join(ln for ln in GRANT.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith(("#", "F10 in", "raw mode")))
    assert " input(" not in code and "getpass." not in code and "import getpass" not in code
    src = code
    assert "os.ttyname(1)" not in src


def test_net_up_terminal_only_and_enabled():
    unit = (ROOT / "overlay/etc/systemd/system/stickllm-net-up.service").read_text(encoding="utf-8")
    assert "ConditionKernelCommandLine=stickllm.ssh" in unit and "ConditionKernelCommandLine=!stickllm.chat" in unit
    assert "Type=simple" in unit
    hook = (ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot").read_text(encoding="utf-8")
    assert "systemctl enable stickllm-net-up.service" in hook
    script = (ROOT / "overlay/usr/local/sbin/stickllm-net-up").read_text(encoding="utf-8")
    assert "stickllm-ethernet" in script and "radio wifi on" in script
    assert "stickllm-vault" not in script.split("set -u", 1)[1]  # never touches the vault


@posix
def test_lan_ip_never_loopback(tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "ip").write_text(
        "#!/bin/sh\n"
        'case "$*" in *"addr show"*) echo "1: lo    inet 127.0.0.1/8 scope host lo";;'
        ' *"route get"*) echo "1.1.1.1 dev lo src 127.0.0.1 uid 0";; esac\n'
    )
    (fake / "ip").chmod(0o755)
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}", STICKLLM_RUN=str(tmp_path / "run"))
    r = subprocess.run(["bash", str(ROOT / "overlay/usr/local/bin/stickllm-lan-ip")], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "127." not in r.stdout
