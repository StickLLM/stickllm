"""FIX 7: narrow test-mode sudo + stickllm-livepatch (apply / list / rollback)."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"
CONSOLE = ROOT / "overlay/usr/local/bin/stickllm-console-setup"
LIVEPATCH = ROOT / "overlay/usr/local/sbin/stickllm-livepatch"
SUDOERS_BAKED = ROOT / "overlay/etc/sudoers.d/90-stickllm-testmode"


def test_no_baked_testmode_sudoers_in_overlay():
    assert not SUDOERS_BAKED.exists()


def test_bootstrap_writes_narrow_nopasswd_sudoers():
    text = BOOT.read_text(encoding="utf-8")
    assert "90-stickllm-testmode" in text
    assert (
        "stickllm ALL=(root) NOPASSWD: /usr/bin/systemctl restart stickllm-*, "
        "/usr/bin/systemctl status stickllm-*, /usr/local/sbin/stickllm-livepatch"
    ) in text
    assert "NOPASSWD: ALL" not in text
    assert "visudo -cf" in text
    prod = text.split("release-no-maintenance-ssh", 1)[1].split("ssh-keygen", 1)[0]
    assert "rm -f /etc/sudoers.d/90-stickllm-testmode" in prod


def test_console_setup_removes_testmode_sudoers_when_ssh_off():
    text = CONSOLE.read_text(encoding="utf-8")
    assert "rm -f /etc/sudoers.d/90-stickllm-testmode" in text


def test_livepatch_script_contract():
    assert LIVEPATCH.is_file()
    text = LIVEPATCH.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env python3")
    for needle in (
        "/usr/local/lib/stickllm_appagent",
        "/usr/local/share/stickllm",
        "/opt/stickllm/ui/apps",
        "/home/stickllm/livepatch",
        "ROLLBACK.sh",
        "MANIFEST.txt",
        "--rollback",
        "--list",
        "py_compile",
        "/var/log/stickllm-livepatch.log",
    ):
        assert needle in text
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
    tar_root = tmp_path / "home" / "stickllm" / "livepatch"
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
        resolved = path.resolve(strict=False)
        for prefix in mod.ALLOWED_PREFIXES:
            try:
                resolved.relative_to(prefix.resolve())
                return resolved
            except ValueError:
                continue
        mod.die("outside")

    monkeypatch.setattr(mod, "safe_member_target", safe_under_tmp)
    monkeypatch.setattr(mod, "assert_allowed_abs", assert_allowed)
    return mod, tar_root, bak_root, tmp_path


def test_livepatch_rejects_outside_and_dotdot(monkeypatch, tmp_path):
    mod, tar_root, _, _ = _load_livepatch(monkeypatch, tmp_path)
    with pytest.raises(SystemExit):
        mod.resolve_tar(str(tmp_path / "evil.tgz"))
    with pytest.raises(SystemExit):
        mod.resolve_tar(str(Path("..") / "x.tgz"))
    with pytest.raises(SystemExit):
        mod.safe_member_target("etc/shadow")
    with pytest.raises(SystemExit):
        mod.safe_member_target("usr/local/lib/stickllm_appagent/../../etc/shadow")


def test_livepatch_apply_list_rollback_byte_identical(monkeypatch, tmp_path):
    """Simulate Linux layout: MANIFEST uses /usr/...; files live under tmp_path."""
    mod, tar_root, bak_root, root = _load_livepatch(monkeypatch, tmp_path)
    rel = "usr/local/lib/stickllm_appagent/manuals/MANUAL_x.md"
    target = root / rel
    target.parent.mkdir(parents=True)
    original = b"original-bytes-v1\n"
    target.write_bytes(original)
    orig_hash = hashlib.sha256(original).hexdigest()

    stamp = "20261210-120000"
    backup = bak_root / (mod.BACKUP_PREFIX + stamp)
    backup.mkdir()
    bak = backup / rel
    bak.parent.mkdir(parents=True)
    shutil.copy2(target, bak)
    # MANIFEST as on the stick (POSIX abs). Map /usr/... → tmp_path/usr/...
    (backup / "MANIFEST.txt").write_text("/" + rel + "\n", encoding="utf-8")
    (backup / "ROLLBACK.sh").write_text("#!/bin/bash\n", encoding="utf-8")

    target.write_bytes(b"patched-bytes-v2\n")
    assert hashlib.sha256(target.read_bytes()).hexdigest() != orig_hash

    def assert_allowed(path: Path):
        s = path.as_posix().replace("\\", "/")
        if not s.startswith("/"):
            s = "/" + s
        if ".." in Path(s).parts:
            mod.die("..")
        mapped = root / s.lstrip("/")
        for prefix in mod.ALLOWED_PREFIXES:
            try:
                mapped.resolve().relative_to(prefix.resolve())
                return mapped
            except ValueError:
                continue
        mod.die("outside")

    monkeypatch.setattr(mod, "assert_allowed_abs", assert_allowed)

    sets = mod.backup_sets()
    assert sets and mod.date_id_of(sets[0]) == stamp
    assert any(p.as_posix().endswith(rel) for p in mod.recorded_files(backup))

    assert mod.cmd_rollback(None) == 0
    assert target.read_bytes() == original
    assert hashlib.sha256(target.read_bytes()).hexdigest() == orig_hash

    # Named rollback also works.
    target.write_bytes(b"patched-again\n")
    assert mod.cmd_rollback(stamp) == 0
    assert target.read_bytes() == original


def test_ssh_bootstrap_testmode_still_locks_test_user():
    text = BOOT.read_text(encoding="utf-8")
    assert 'TEST_USER="${STICKLLM_SSH_USER:-stickllm-test}"' in text
    assert 'usermod -L "$TEST_USER"' in text
    assert "${TEST_USER} ALL=(ALL:ALL) ALL" in text
