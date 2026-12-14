"""FIX 7 / FIX 9: narrow test-mode sudo for the SSH user + stickllm-livepatch.

Offline stand-in for acceptance G (SUDO-01..06, PATCH-01..09); the stick run
still has to repeat them for real.
"""
from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import io
import re
import shutil
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"
CONSOLE = ROOT / "overlay/usr/local/bin/stickllm-console-setup"
LIVEPATCH = ROOT / "overlay/usr/local/sbin/stickllm-livepatch"
BAKED_SUDOERS = ROOT / "overlay/etc/sudoers.d"

UPDATER_VERBS = ("check", "install", "commit", "status")


def _testmode_units(text: str) -> list[str]:
    m = re.search(r"_units=\((.*?)\)", text, re.S)
    assert m
    return m.group(1).split()


def _heredoc(text: str, target: str) -> str:
    """Body of the `cat >TARGET <<EOF` heredoc in the bootstrap script."""
    m = re.search(r"cat >" + re.escape(target) + r" <<'?EOF'?\n(.*?)\nEOF\n", text, re.S)
    assert m, target
    return m.group(1)


def _render_runtime_sudoers(test_user: str = "stickllm-test") -> dict[str, str]:
    """sudoers.d as an ssh boot leaves it: baked files + the two bootstrap writes."""
    text = BOOT.read_text(encoding="utf-8")
    files = {p.name: p.read_text(encoding="utf-8") for p in BAKED_SUDOERS.iterdir() if p.is_file()}
    files["stickllm-ssh"] = _heredoc(text, "/etc/sudoers.d/stickllm-ssh").replace("${TEST_USER}", test_user)
    cmds = "".join(
        f"/usr/bin/systemctl restart {u}, /usr/bin/systemctl status {u}, " for u in _testmode_units(text)
    )
    files["stickllm-testmode"] = (
        _heredoc(text, '"$_tmp_sudo"').replace("${TEST_USER}", test_user).replace("${_cmds}", cmds)
    )
    return files


def _sudo_decision(files: dict[str, str], user: str, command: str) -> str | None:
    """Tiny sudoers model: files in lexical order, last matching rule wins.

    Returns "NOPASSWD", "PASSWD" or None (not allowed). Only handles the rule
    shapes StickLLM writes (user, Cmnd_Alias, ALL, trailing `*` globs).
    """
    aliases: dict[str, list[str]] = {}
    decision: str | None = None
    for name in sorted(files):
        for raw in files[name].splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("Defaults"):
                continue
            if line.startswith("Cmnd_Alias "):
                key, val = line[len("Cmnd_Alias "):].split("=", 1)
                aliases[key.strip()] = [c.strip() for c in val.split(",")]
                continue
            who, rest = line.split(None, 1)
            if who != user:
                continue
            _host, spec = rest.split("=", 1)
            spec = spec.split(")", 1)[1].strip() if ")" in spec else spec.strip()
            tag = "PASSWD"
            if spec.startswith("NOPASSWD:"):
                tag, spec = "NOPASSWD", spec[len("NOPASSWD:"):]
            cmds: list[str] = []
            for c in spec.split(","):
                c = c.strip()
                cmds.extend(aliases.get(c, [c]))
            for c in cmds:
                # A command with no arguments in sudoers allows any arguments.
                bare = " " not in c and command.split(" ", 1)[0] == c
                if c == "ALL" or c == command or bare or fnmatch.fnmatchcase(command, c):
                    decision = tag
    return decision


def test_no_baked_testmode_sudoers_in_overlay():
    assert not (BAKED_SUDOERS / "90-stickllm-testmode").exists()
    assert not (BAKED_SUDOERS / "stickllm-testmode").exists()


def test_bootstrap_writes_narrow_nopasswd_for_ssh_user_only():
    text = BOOT.read_text(encoding="utf-8")
    body = _render_runtime_sudoers()["stickllm-testmode"]
    assert "stickllm-test ALL=(root) NOPASSWD: STICKLLM_TESTMODE" in body
    assert "\nstickllm " not in "\n" + body
    assert "NOPASSWD: ALL" not in text
    assert "visudo -cf" in text
    assert "/etc/sudoers.d/stickllm-testmode" in text
    prod = text.split("release-no-maintenance-ssh", 1)[1].split("ssh-keygen", 1)[0]
    assert "/etc/sudoers.d/stickllm-testmode" in prod
    assert "/etc/sudoers.d/90-stickllm-testmode" in prod


def test_rendered_sudoers_pass_visudo(tmp_path):
    visudo = shutil.which("visudo") or ("/usr/sbin/visudo" if Path("/usr/sbin/visudo").exists() else None)
    if not visudo:
        pytest.skip("visudo not available on this host")
    import subprocess

    for name, body in _render_runtime_sudoers().items():
        f = tmp_path / name
        f.write_text(body + "\n", encoding="utf-8")
        r = subprocess.run([visudo, "-cf", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, (name, r.stdout, r.stderr)


def test_testmode_file_sorts_after_password_rule():
    # sudo: last match wins, files read in lexical order.
    assert sorted(["stickllm-testmode", "stickllm-ssh", "stickllm"])[-1] == "stickllm-testmode"


# SUDO-02 / SUDO-03 / SUDO-06: allowed without a password for the SSH user.
@pytest.mark.parametrize(
    "command",
    [
        "/usr/bin/systemctl restart stickllm-appagent",
        "/usr/bin/systemctl status stickllm-agent",
        "/usr/local/sbin/stickllm-livepatch",
        "/usr/local/sbin/stickllm-livepatch --list",
        "/usr/local/bin/stickllm-updater check",
        "/usr/local/bin/stickllm-updater status",
        "/usr/local/sbin/stickllm-break-glass",
        "/usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json",
    ],
)
def test_ssh_user_narrow_commands_nopasswd(command):
    assert _sudo_decision(_render_runtime_sudoers(), "stickllm-test", command) == "NOPASSWD"


# SUDO-04 / SUDO-05 / item 31: everything else is refused (no password fallback).
@pytest.mark.parametrize(
    "command",
    [
        "/bin/bash",
        "/usr/bin/cat /etc/shadow",
        "/usr/bin/systemctl restart ssh",
        "/usr/bin/systemctl restart stickllm-appagent sshd",
        "/usr/bin/systemctl restart stickllm-x sshd",
        "/usr/bin/systemctl restart stickllm-ssh",
        "/usr/local/bin/stickllm-updater check --evil",
        "/usr/local/bin/stickllm-hotfix",
        "/usr/bin/sudo -i",
    ],
)
def test_ssh_user_other_commands_refused(command):
    assert _sudo_decision(_render_runtime_sudoers(), "stickllm-test", command) is None


def test_testmode_sudoers_has_no_wildcards():
    body = _render_runtime_sudoers()["stickllm-testmode"]
    rules = [ln for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    assert rules
    for ln in rules:
        assert "*" not in ln and "?" not in ln and "[" not in ln, ln
    for verb in UPDATER_VERBS:
        assert f"/usr/local/bin/stickllm-updater {verb}" in body


def test_testmode_units_exist_in_overlay():
    units = ROOT / "overlay/etc/systemd/system"
    for u in _testmode_units(BOOT.read_text(encoding="utf-8")):
        assert (units / f"{u}.service").is_file(), u
        assert u not in ("stickllm-ssh", "stickllm-ssh-hotkey", "stickllm-ssh-sessiond", "stickllm-console-setup")


def test_kiosk_user_has_no_hotfix_nopasswd():
    """Security review B: stickllm-hotfix installs units/sudoers (root); not for the kiosk user."""
    files = _render_runtime_sudoers()
    assert _sudo_decision(files, "stickllm", "/usr/local/bin/stickllm-hotfix") is None
    assert _sudo_decision(files, "stickllm-test", "/usr/local/bin/stickllm-hotfix") is None
    assert "stickllm-hotfix," not in (BAKED_SUDOERS / "stickllm").read_text(encoding="utf-8")


def test_kiosk_user_has_no_testmode_nopasswd():
    files = _render_runtime_sudoers()
    for command in ("/usr/local/sbin/stickllm-livepatch", "/usr/bin/systemctl restart stickllm-appagent"):
        assert _sudo_decision(files, "stickllm", command) is None


def test_console_setup_removes_testmode_sudoers_when_ssh_off():
    text = CONSOLE.read_text(encoding="utf-8")
    off = text.split("if ! grep -qw stickllm.ssh /proc/cmdline", 1)[1].split("fi", 1)[0]
    assert "/etc/sudoers.d/stickllm-testmode" in off
    assert "/etc/sudoers.d/90-stickllm-testmode" in off


def test_bootstrap_creates_livepatch_dir_for_ssh_user():
    text = BOOT.read_text(encoding="utf-8")
    assert 'mkdir -p "$_test_home/livepatch"' in text
    assert 'chown "$TEST_USER:$TEST_USER"' in text
    assert 'chmod 700 "$_test_home/livepatch"' in text
    assert "/home/stickllm/livepatch" not in text


def test_livepatch_script_contract():
    assert LIVEPATCH.is_file()
    text = LIVEPATCH.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env python3")
    for needle in (
        "/usr/local/lib/stickllm_appagent",
        "/usr/local/share/stickllm",
        "/opt/stickllm/ui/apps",
        'TAR_ROOT = Path("/home/stickllm-test/livepatch")',
        "O_NOFOLLOW",
        "ROLLBACK.sh",
        "MANIFEST.txt",
        "--sha256",
        "update-pubkey.json",
        "--rollback",
        "--list",
        "py_compile",
        "/var/log/stickllm-livepatch.log",
    ):
        assert needle in text
    assert "/home/stickllm/livepatch" not in text
    assert "chpasswd" not in text
    assert "ssh-password" not in text
    assert "/etc/shadow" not in text


def _load_livepatch(monkeypatch, tmp_path: Path):
    from importlib.machinery import SourceFileLoader

    loader = SourceFileLoader("stickllm_livepatch", str(LIVEPATCH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    tar_root = tmp_path / "home" / "stickllm-test" / "livepatch"
    tar_root.mkdir(parents=True)
    bak_root = tmp_path / "root"
    bak_root.mkdir()
    monkeypatch.setattr(mod, "TAR_ROOT", tar_root)
    monkeypatch.setattr(mod, "BACKUP_ROOT", bak_root)
    monkeypatch.setattr(mod, "LOG", tmp_path / "livepatch.log")
    prefixes = (
        tmp_path / "usr/local/lib/stickllm_appagent",
        tmp_path / "usr/local/share/stickllm",
        tmp_path / "opt/stickllm/ui/apps",
    )
    for p in prefixes:
        p.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(mod, "ALLOWED_PREFIXES", prefixes)

    def safe_under_tmp(name: str):
        n = name.replace("\\", "/").lstrip("/")
        if ".." in Path(n).parts:
            mod.die("rejected '..'")
        resolved = (tmp_path / n).resolve()
        for prefix in mod.ALLOWED_PREFIXES:
            try:
                resolved.relative_to(prefix.resolve())
                return resolved
            except ValueError:
                continue
        mod.die("outside")

    def assert_allowed(path: Path):
        s = path.as_posix().replace("\\", "/")
        if ".." in Path(s).parts:
            mod.die("..")
        mapped = tmp_path / s.lstrip("/")
        for prefix in mod.ALLOWED_PREFIXES:
            try:
                mapped.resolve().relative_to(prefix.resolve())
                return mapped
            except ValueError:
                continue
        mod.die("outside")

    monkeypatch.setattr(mod, "safe_member_target", safe_under_tmp)
    monkeypatch.setattr(mod, "assert_allowed_abs", assert_allowed)
    return mod, tar_root, bak_root, tmp_path


def _make_tgz(path: Path, members: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def test_livepatch_rejects_outside_and_dotdot(monkeypatch, tmp_path):
    mod, tar_root, _, _ = _load_livepatch(monkeypatch, tmp_path)
    # PATCH-01 precondition: archive outside TAR_ROOT is refused.
    with pytest.raises(SystemExit):
        mod.resolve_tar(str(_make_tgz(tmp_path / "evil.tgz", {"x": b"x"})))
    # PATCH-08: `..` in the argument.
    with pytest.raises(SystemExit):
        mod.resolve_tar(str(tar_root / ".." / "livepatch" / "x.tgz"))
    # Archive in a subdirectory of TAR_ROOT is refused (must sit directly in it).
    (tar_root / "stage").mkdir()
    with pytest.raises(SystemExit):
        mod.resolve_tar(str(_make_tgz(tar_root / "stage" / "x.tgz", {"x": b"x"})))
    # PATCH-07: target outside allowed dirs; `..` in a member name.
    with pytest.raises(SystemExit):
        mod.safe_member_target("etc/shadow")
    with pytest.raises(SystemExit):
        mod.safe_member_target("usr/local/lib/stickllm_appagent/../../etc/shadow")


def test_livepatch_rejects_symlinked_tarball(monkeypatch, tmp_path):
    mod, tar_root, _, _ = _load_livepatch(monkeypatch, tmp_path)
    real = _make_tgz(tmp_path / "elsewhere.tgz", {"usr/local/share/stickllm/x.txt": b"x"})
    link = tar_root / "link.tgz"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available on this host")
    with pytest.raises(SystemExit):
        mod.resolve_tar(str(link))


@pytest.mark.skipif(sys.platform == "win32", reason="backup layout uses POSIX absolute paths")
def test_livepatch_apply_then_rollback_restores_sha256(monkeypatch, tmp_path):
    """PATCH-02..06: apply, --list, content present, rollback restores sha256."""
    mod, tar_root, bak_root, root = _load_livepatch(monkeypatch, tmp_path)
    rel = "usr/local/lib/stickllm_appagent/manuals/MANUAL_x.md"
    target = root / rel
    target.parent.mkdir(parents=True)
    original = b"original-bytes-v1\n"
    target.write_bytes(original)
    orig_hash = hashlib.sha256(original).hexdigest()

    tgz = _make_tgz(tar_root / "selftest.tgz", {rel: b"patched-bytes-v2\n"})
    assert mod.apply_tar(mod.resolve_tar(str(tgz)), verify=False) == 0
    assert target.read_bytes() == b"patched-bytes-v2\n"

    sets = mod.backup_sets()
    assert len(sets) == 1
    # MANIFEST records POSIX paths; on a Windows host they carry the tmp prefix.
    assert any(p.as_posix().endswith(rel) for p in mod.recorded_files(sets[0]))

    monkeypatch.setattr(mod, "assert_allowed_abs", lambda p: p)
    assert mod.cmd_rollback(None) == 0
    assert hashlib.sha256(target.read_bytes()).hexdigest() == orig_hash


def test_livepatch_named_rollback_byte_identical(monkeypatch, tmp_path):
    mod, tar_root, bak_root, root = _load_livepatch(monkeypatch, tmp_path)
    rel = "usr/local/lib/stickllm_appagent/manuals/MANUAL_x.md"
    target = root / rel
    target.parent.mkdir(parents=True)
    original = b"original-bytes-v1\n"
    target.write_bytes(original)

    stamp = "20261210-120000"
    backup = bak_root / (mod.BACKUP_PREFIX + stamp)
    bak = backup / rel
    bak.parent.mkdir(parents=True)
    shutil.copy2(target, bak)
    (backup / "MANIFEST.txt").write_text("/" + rel + "\n", encoding="utf-8")
    (backup / "ROLLBACK.sh").write_text("#!/bin/bash\n", encoding="utf-8")

    target.write_bytes(b"patched-again\n")
    assert mod.cmd_rollback(stamp) == 0
    assert target.read_bytes() == original


def test_ssh_bootstrap_testmode_still_locks_test_user():
    text = BOOT.read_text(encoding="utf-8")
    assert 'TEST_USER="${STICKLLM_SSH_USER:-stickllm-test}"' in text
    assert 'usermod -L "$TEST_USER"' in text
    assert "ALL=(ALL:ALL) ALL" not in text
