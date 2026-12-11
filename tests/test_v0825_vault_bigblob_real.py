"""v0.8.25 items 24/26 on real cryptsetup, real filesystems (root only).

Runs only with STICKLLM_REAL_LUKS=1 as root with cryptsetup (lab: WSL).
Each host filesystem is a sparse loop image mounted under /mnt/stkv-*, so no
real disk is touched. Checks:
  - ext4 and NTFS: a sparse extra vault blob larger than 2 TiB is created,
    unlocked, written, grown, and uses almost no real space;
  - exFAT (not sparse): the vault starts small (4 GiB) and grows;
  - change passcode re-keys main + extra vault together; old passcode dies.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay/usr/local/lib/stickllm_vaults.py"
VAULT_SH = ROOT / "overlay/usr/local/bin/stickllm-vault"

pytestmark = pytest.mark.skipif(
    os.environ.get("STICKLLM_REAL_LUKS") != "1"
    or not hasattr(os, "geteuid")
    or os.geteuid() != 0
    or not shutil.which("cryptsetup"),
    reason="real LUKS test: set STICKLLM_REAL_LUKS=1 and run as root with cryptsetup",
)

spec = importlib.util.spec_from_file_location("stickllm_vaults_real", LIB)
sv = importlib.util.module_from_spec(spec)
sys.modules["stickllm_vaults_real"] = sv
spec.loader.exec_module(sv)

PW = "lab-only-pass-1"
NEWPW = "lab-only-pass-2"
TIB = 1024**4


def sh(*argv, check=True, input=None):
    p = subprocess.run(argv, capture_output=True, text=True, input=input)
    if check and p.returncode != 0:
        raise AssertionError(f"{argv}: rc={p.returncode} {p.stderr[-400:]}")
    return p


@pytest.fixture()
def hostfs(tmp_path, request):
    made = []

    def make(kind: str, size: str) -> Path:
        img = Path("/var/tmp") / f"stkv-{kind}-{os.getpid()}.img"
        mnt = Path(f"/mnt/stkv-{kind}-{os.getpid()}")
        sh("truncate", "-s", size, str(img))
        if kind == "ext4":
            sh("mkfs.ext4", "-q", "-F", "-E", "lazy_itable_init=1,lazy_journal_init=1", str(img))
            opts = ["-o", "loop"]
            mtype = []
        elif kind == "ntfs":
            loop = sh("losetup", "-f", "--show", str(img)).stdout.strip()
            made.append(("loop", loop))
            sh("mkntfs", "-Q", "-F", "-q", loop)
            img = Path(loop)
            opts, mtype = [], ["-t", "ntfs-3g"]
        else:
            loop = sh("losetup", "-f", "--show", str(img)).stdout.strip()
            made.append(("loop", loop))
            sh("mkfs.exfat", loop)
            img = Path(loop)
            opts, mtype = [], ["-t", "exfat-fuse"] if shutil.which("mount.exfat-fuse") else ["-t", "exfat"]
        mnt.mkdir(parents=True, exist_ok=True)
        # FUSE mounts (ntfs-3g, exfat-fuse) leave a daemon holding any captured
        # pipe open, so no capture here.
        subprocess.run(["mount", *mtype, *opts, str(img), str(mnt)], check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        made.append(("mnt", str(mnt)))
        made.append(("img", f"/var/tmp/stkv-{kind}-{os.getpid()}.img"))
        return mnt

    yield make
    for kind, what in reversed(made):
        if kind == "mnt":
            sh("umount", what, check=False)
            shutil.rmtree(what, ignore_errors=True)
        elif kind == "loop":
            sh("losetup", "-d", what, check=False)
        else:
            Path(what).unlink(missing_ok=True)


def make_vaults(tmp_path: Path, primary_dir: Path) -> "sv.Vaults":
    run = tmp_path / "run"
    meta = tmp_path / "meta"
    run.mkdir()
    meta.mkdir()
    wrapper = tmp_path / "stickllm-vault"
    wrapper.write_text(
        "#!/bin/bash\n"
        f"export STICKLLM_RUN={run} STICKLLM_VAULT_META={meta} STICKLLM_DATA_MNT=/nonexistent-data\n"
        f'exec bash {VAULT_SH} "$@"\n'
    )
    wrapper.chmod(0o755)
    primary_dir.mkdir(parents=True, exist_ok=True)
    pblob = primary_dir / "stickllm-vault.img"
    sh("truncate", "-s", "64M", str(pblob))
    sh("cryptsetup", "luksFormat", "--type", "luks2", "--batch-mode", "--key-file=-", str(pblob), input=PW)
    (meta / "container").write_text(f"{pblob}\n")
    cfg = sv.Config(
        meta_dir=meta,
        vaults_root=tmp_path / "vaults",
        primary_mount=tmp_path / "primary-mnt",
        vault_bin=str(wrapper),
        settings_bin=str(tmp_path / "no-usb-settings"),
        owner_user="no-such-user-stickllm",
    )
    return sv.Vaults(cfg)


def big_vault_roundtrip(vs: "sv.Vaults", folder: Path, gib: int) -> dict:
    res = vs.add(str(folder), gib, "big", "models", "ADD-VAULT", PW)
    assert res["ok"], res
    v = res["vault"]
    try:
        assert v["state"] == "unlocked"
        assert v["size_bytes"] > 2 * TIB, v
        models = Path(v["models_dir"])
        (models / "probe.gguf").write_bytes(b"GGUF" + os.urandom(1 << 20))
        assert vs.models_dirs() == [str(models)]
        before = Path(v["blob"]).stat().st_size
        vs.grow(v["id"], 10, "GROW-VAULT", PW)
        assert Path(v["blob"]).stat().st_size == before + 10 * sv.GIB
        df = os.statvfs(v["mount"])
        assert df.f_blocks * df.f_frsize > 2 * TIB
        lk = vs.lock_extras()
        assert lk["ok"], lk
        un = vs.unlock_extras(PW)
        assert un["ok"], un
        assert (models / "probe.gguf").stat().st_size == (1 << 20) + 4
        alloc = Path(v["blob"]).stat().st_blocks * 512
        return {"apparent": Path(v["blob"]).stat().st_size, "alloc": alloc, "id": v["id"]}
    finally:
        vs.lock_extras()


def test_ext4_sparse_vault_over_2tib(tmp_path, hostfs):
    mnt = hostfs("ext4", "4T")
    vs = make_vaults(tmp_path, mnt / "main")
    out = big_vault_roundtrip(vs, mnt / "models-vault", 2600)
    print("EXT4_BIGBLOB", out)
    assert out["alloc"] < 8 * sv.GIB, out


def test_ntfs_sparse_vault_over_2tib(tmp_path, hostfs):
    if not shutil.which("mkntfs"):
        pytest.skip("mkntfs missing")
    mnt = hostfs("ntfs", "4T")
    vs = make_vaults(tmp_path, mnt / "main")
    out = big_vault_roundtrip(vs, mnt / "models-vault", 2600)
    print("NTFS_BIGBLOB", out)
    assert out["alloc"] < 8 * sv.GIB, out


def test_exfat_starts_small_then_grows(tmp_path, hostfs):
    if not shutil.which("mkfs.exfat"):
        pytest.skip("mkfs.exfat missing")
    mnt = hostfs("exfat", "64G")
    vs = make_vaults(tmp_path, tmp_path / "main")
    res = vs.add(str(mnt / "v"), 40, "ex", "models", "ADD-VAULT", PW)
    try:
        assert res["ok"] and res["size_gb"] == 4 and res["size_gb_requested"] == 40, res
        vs.grow(res["vault"]["id"], 2, "GROW-VAULT", PW)
        assert Path(res["vault"]["blob"]).stat().st_size == 6 * sv.GIB
    finally:
        vs.lock_extras()


def test_rekey_real_luks_main_and_extra(tmp_path, hostfs):
    mnt = hostfs("ext4", "64G")
    vs = make_vaults(tmp_path, mnt / "main")
    res = vs.add(str(mnt / "x"), 2, "x", "data", "ADD-VAULT", PW)
    assert res["ok"], res
    vs.lock_extras()
    blobs = [str(mnt / "main" / "stickllm-vault.img"), res["vault"]["blob"]]
    rk = vs.rekey(PW, NEWPW)
    assert rk["ok"] and rk["warnings"] == [], rk
    for b in blobs:
        assert sh("cryptsetup", "open", "--test-passphrase", "--key-file=-", b, input=NEWPW, check=False).returncode == 0
        assert sh("cryptsetup", "open", "--test-passphrase", "--key-file=-", b, input=PW, check=False).returncode != 0
