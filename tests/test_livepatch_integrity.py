"""Items 19-23: livepatch integrity (sha256 + Ed25519), atomic apply, create-only rollback,
unique backup ids, clean errors; stickllm-updater clean 'must run as root'."""
from __future__ import annotations

import base64
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIVEPATCH = ROOT / "overlay/usr/local/sbin/stickllm-livepatch"
LIB = ROOT / "overlay/usr/local/lib"
SIGNER = ROOT / "scripts/sign-livepatch.py"
sys.path.insert(0, str(LIB))

import stickllm_ed25519 as ed  # noqa: E402

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX absolute target paths")


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


@pytest.fixture
def lp(monkeypatch, tmp_path):
    mod = _load("stickllm_livepatch_integrity", LIVEPATCH)
    tar_root = tmp_path / "lp"
    tar_root.mkdir()
    share = tmp_path / "share"
    share.mkdir()
    seed = os.urandom(32)
    pub = tmp_path / "pub.json"
    pub.write_text(json.dumps({"alg": "ed25519", "public_key": base64.b64encode(ed.public_key(seed)).decode()}))
    monkeypatch.setattr(mod, "TAR_ROOT", tar_root)
    monkeypatch.setattr(mod, "BACKUP_ROOT", tmp_path / "root")
    monkeypatch.setattr(mod, "LOG", tmp_path / "lp.log")
    monkeypatch.setattr(mod, "PUBKEY_PATH", pub)
    monkeypatch.setattr(mod, "LIB_DIR", LIB)
    monkeypatch.setattr(mod, "ALLOWED_PREFIXES", (share,))

    def target(name):
        n = name.lstrip("/")
        if ".." in Path(n).parts:
            mod.die("rejected '..' in member: %s" % name)
        if not n.startswith("share/"):
            mod.die("target outside allowed dirs: %s" % n)
        return (tmp_path / n).resolve()

    monkeypatch.setattr(mod, "safe_member_target", target)
    monkeypatch.setattr(mod, "assert_allowed_abs", lambda p: p)
    mod._seed = seed
    mod._share = share
    return mod


def tgz(path: Path, members: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def sign(mod, path: Path, seed: bytes | None = None) -> str:
    signer = _load("sign_livepatch_t", SIGNER)
    doc = signer.sign_archive(path.read_bytes(), path.name, seed or mod._seed)
    path.with_name(path.name + ".sig").write_text(json.dumps(doc))
    return doc["payload"]["sha256"]


def apply(mod, path: Path, sha: str | None):
    return mod.apply_tar(mod.resolve_tar(str(path)), sha)


@posix_only
def test_signed_apply_and_created_file_rollback(lp):
    p = tgz(lp.TAR_ROOT / "a.tgz", {"share/new/x.txt": b"hello\n"})
    assert apply(lp, p, sign(lp, p)) == 0
    created = lp._share / "new" / "x.txt"
    assert created.read_bytes() == b"hello\n"
    assert lp.cmd_rollback(None) == 0
    assert not created.exists() and not created.parent.exists()  # item 19: file and dir removed
    with pytest.raises(SystemExit):
        lp.cmd_rollback(None)  # nothing left to roll back


@posix_only
@pytest.mark.parametrize("case", ["no-sha", "wrong-sha", "no-sig", "wrong-key", "tampered"])
def test_integrity_rejections_write_nothing(lp, case):
    p = tgz(lp.TAR_ROOT / "a.tgz", {"share/x.txt": b"ok\n"})
    sha = sign(lp, p, os.urandom(32) if case == "wrong-key" else None)
    if case == "no-sha":
        sha = None
    elif case == "wrong-sha":
        sha = "0" * 64
    elif case == "no-sig":
        p.with_name("a.tgz.sig").unlink()
    elif case == "tampered":
        tgz(p, {"share/x.txt": b"evil\n"})
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
    with pytest.raises(SystemExit):
        apply(lp, p, sha)
    assert not (lp._share / "x.txt").exists()
    assert lp.backup_sets() == []


@posix_only
def test_atomic_apply_rejects_whole_archive(lp):
    """Item 21: a good member listed before a broken .py is never written."""
    p = tgz(lp.TAR_ROOT / "m.tgz", {"share/good.txt": b"good\n", "share/bad.py": b"def (\n"})
    with pytest.raises(SystemExit):
        apply(lp, p, sign(lp, p))
    assert not (lp._share / "good.txt").exists()
    assert lp.backup_sets() == []  # item 20: no empty set


@posix_only
def test_rejected_apply_keeps_rollback_latest_working(lp):
    tgt = lp._share / "r.txt"
    tgt.write_bytes(b"v1\n")
    p = tgz(lp.TAR_ROOT / "p.tgz", {"share/r.txt": b"v2\n"})
    assert apply(lp, p, sign(lp, p)) == 0
    bad = tgz(lp.TAR_ROOT / "b.tgz", {"share/zz.py": b"def (\n"})
    with pytest.raises(SystemExit):
        apply(lp, bad, sign(lp, bad))
    assert lp.cmd_rollback(None) == 0
    assert tgt.read_bytes() == b"v1\n"


@posix_only
def test_two_applies_same_second_get_unique_ids(lp, monkeypatch):
    monkeypatch.setattr(lp.time, "time", lambda: 1765400000.5)
    for i in range(3):
        p = tgz(lp.TAR_ROOT / f"p{i}.tgz", {f"share/f{i}.txt": b"x\n"})
        assert apply(lp, p, sign(lp, p)) == 0
    ids = [lp.date_id_of(b) for b in lp.backup_sets()]
    assert len(set(ids)) == 3


@posix_only
def test_manifest_records_sha256_and_rollback_verifies(lp):
    tgt = lp._share / "r.txt"
    tgt.write_bytes(b"v1\n")
    p = tgz(lp.TAR_ROOT / "p.tgz", {"share/r.txt": b"v2\n"})
    assert apply(lp, p, sign(lp, p)) == 0
    man = (lp.backup_sets()[0] / "MANIFEST.txt").read_text()
    assert f"replace {hashlib.sha256(b'v1\n').hexdigest()} {hashlib.sha256(b'v2\n').hexdigest()} " in man
    tgt.write_bytes(b"changed later\n")
    with pytest.raises(SystemExit):
        lp.cmd_rollback(None)  # file no longer what the patch wrote
    assert tgt.read_bytes() == b"changed later\n"


@posix_only
def test_corrupt_gzip_is_a_clean_message(lp, capsys):
    p = lp.TAR_ROOT / "c.tgz"
    p.write_bytes(b"\x1f\x8b\x08\x00garbage-not-gzip")
    with pytest.raises(SystemExit):
        apply(lp, p, sign(lp, p))
    err = capsys.readouterr().err
    assert "not a valid tar" in err and "Traceback" not in err
    assert len(err.strip().splitlines()) == 1


def test_help_documents_integrity():
    r = subprocess.run([sys.executable, str(LIVEPATCH), "--help"], capture_output=True, text=True)
    assert r.returncode == 0
    assert "--sha256" in r.stdout and "signature" in r.stdout


def test_signer_refuses_seed_in_repo(tmp_path):
    signer = _load("sign_livepatch_t2", SIGNER)
    seed = ROOT / "tests" / "_tmp_seed_never.bin"
    assert signer.main(["--seed-file", str(seed), str(tmp_path / "x.tgz")]) == 1


def _as_normal_user() -> list[str] | None:
    if not hasattr(os, "geteuid"):
        return None
    if os.geteuid() != 0:
        return []
    import shutil

    if shutil.which("setpriv"):
        return ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups"]
    return None


@pytest.mark.skipif(_as_normal_user() is None, reason="needs a non-root user (or setpriv)")
def test_updater_check_as_normal_user_is_clean(tmp_path):
    ro = tmp_path / "run"
    ro.mkdir()
    ro.chmod(0o555)
    tmp_path.chmod(0o755)
    env = dict(os.environ, STICKLLM_RUN=str(ro), STICKLLM_UPDATE_STATUS=str(ro / "update.json"))
    cmd = _as_normal_user() + [sys.executable, str(LIB / "stickllm_updater.py"), "check"]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd="/")
    ro.chmod(0o700)
    assert r.returncode != 0
    assert "must run as root" in r.stderr
    assert "Traceback" not in r.stderr
