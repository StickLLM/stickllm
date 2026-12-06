"""Phase C: Ed25519, signed manifest, staged download, inactive-slot install, trial commit and rollback."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import tarfile
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIB))

import stickllm_ed25519 as ed  # noqa: E402
import stickllm_layout as L  # noqa: E402
import stickllm_updater as U  # noqa: E402

SEED = bytes(range(32))
PUB = ed.public_key(SEED)


def test_ed25519_rfc8032_vectors():
    v1 = (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        b"",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    )
    v2 = (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        bytes.fromhex("72"),
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    )
    for seed, pub, msg, sig in (v1, v2):
        assert ed.public_key(bytes.fromhex(seed)).hex() == pub
        assert ed.sign(bytes.fromhex(seed), msg).hex() == sig
        assert ed.verify(bytes.fromhex(pub), msg, bytes.fromhex(sig))
        assert not ed.verify(bytes.fromhex(pub), msg + b"x", bytes.fromhex(sig))


def payload(version="0.8.17", blob=b"x" * 5000, **kw):
    p = {
        "version": version,
        "os_image_url": "https://updates.example.test/os.tar",
        "os_image_sha256": hashlib.sha256(blob).hexdigest(),
        "os_image_bytes": len(blob),
        "min_version_to_update_from": "0.8.16",
        "data_format": 1,
        "notes": "test",
    }
    p.update(kw)
    return p


def test_manifest_signature_and_tamper_detection():
    doc = U.sign_manifest(payload(), SEED)
    assert U.verify_manifest(doc, PUB)["version"] == "0.8.17"
    bad = json.loads(json.dumps(doc))
    bad["payload"]["os_image_sha256"] = "0" * 64
    with pytest.raises(U.ManifestError):
        U.verify_manifest(bad, PUB)
    other = ed.public_key(bytes(32))
    with pytest.raises(U.ManifestError):
        U.verify_manifest(doc, other)
    with pytest.raises(U.ManifestError):
        U.verify_manifest({"payload": {}, "sig": ""}, PUB)
    with pytest.raises(U.ManifestError):
        U.verify_manifest(U.sign_manifest(payload(os_image_url="http://x/y"), SEED), PUB)


def test_evaluate_versions_and_data_format():
    p = payload()
    assert U.evaluate(p, "0.8.16")["result"] == "available"
    assert U.evaluate(p, "0.8.17")["result"] == "current"
    assert U.evaluate(p, "0.8.15")["result"] == "blocked"
    assert U.evaluate(payload(data_format=2), "0.8.16")["result"] == "blocked"


class Resp(io.BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def opener_for(body_by_url, calls=None, fail_after=None):
    def op(req, timeout=0):
        if calls is not None:
            calls.append((req.full_url, dict(req.header_items())))
        data = body_by_url[req.full_url]
        rng = req.headers.get("Range")
        if rng:
            start = int(rng.split("=")[1].rstrip("-"))
            return Resp(data[start:], 206)
        if fail_after is not None:
            class Cut(Resp):
                def read(self, n=-1):
                    chunk = super().read(min(n, fail_after) if n > 0 else fail_after)
                    if not chunk:
                        raise urllib.error.URLError("connection reset")
                    return chunk
            return Cut(data[:fail_after])
        return Resp(data)
    return op


def test_check_sends_only_version_and_channel_and_records_available(tmp_path):
    doc = U.sign_manifest(payload(), SEED)
    calls = []
    st = U.check("0.8.16", PUB, "https://u.test/{channel}/m.json", opener_for({"https://u.test/stable/m.json": json.dumps(doc).encode()}, calls), tmp_path / "s.json")
    assert st["state"] == "available" and st["version"] == "0.8.17"
    url, headers = calls[0]
    assert url == "https://u.test/stable/m.json"
    assert headers["User-agent"] == "StickLLM/0.8.16"
    assert set(headers) <= {"User-agent", "Accept"}


def test_check_failure_modes_never_leave_available(tmp_path):
    bad = U.sign_manifest(payload(), bytes(32))
    st = U.check("0.8.16", PUB, "https://u.test/m", opener_for({"https://u.test/m": json.dumps(bad).encode()}), tmp_path / "s.json")
    assert st["state"] == "failed" and "trusted" in st["message"]

    def boom(req, timeout=0):
        raise urllib.error.URLError("offline")

    st = U.check("0.8.16", PUB, "https://u.test/m", boom, tmp_path / "s.json", cooldown=0)
    assert st["state"] == "idle" and st["message"] == U.NO_SERVER_MESSAGE and st["server_available"] is False
    cur = U.sign_manifest(payload(version="0.8.16"), SEED)
    st = U.check("0.8.16", PUB, "https://u.test/m", opener_for({"https://u.test/m": json.dumps(cur).encode()}), tmp_path / "s.json")
    assert st["state"] == "idle"


def test_stage_downloads_verifies_and_is_idempotent(tmp_path):
    blob = bytes(range(256)) * 40
    p = payload(blob=blob)
    got = U.stage(p, 10 << 30, opener_for({p["os_image_url"]: blob}), tmp_path, tmp_path / "s.json")
    assert got.read_bytes() == blob
    assert U.read_status(tmp_path / "s.json")["state"] == "staged"
    calls = []
    U.stage(p, 10 << 30, opener_for({p["os_image_url"]: blob}, calls), tmp_path, tmp_path / "s.json")
    assert calls == [], "a verified staged file is reused"


def test_progress_percent_helper_and_stage_reaches_100(tmp_path):
    # ISS-239 / UPB1
    assert U.progress_percent(0, 100) == 0
    assert U.progress_percent(50, 100) == 50
    assert U.progress_percent(100, 100) == 100
    assert U.progress_percent(150, 100) == 100
    assert U.progress_percent(1, 0) == 0
    blob = bytes(range(256)) * 40
    p = payload(blob=blob)
    status = tmp_path / "s.json"
    seen = []
    orig = U.write_status

    def capture(doc, path=None):
        seen.append(dict(doc))
        return orig(doc, path or status)

    U.write_status = capture  # type: ignore[assignment]
    try:
        U.stage(p, 10 << 30, opener_for({p["os_image_url"]: blob}), tmp_path, status, progress_every=0)
    finally:
        U.write_status = orig  # type: ignore[assignment]
    downs = [s for s in seen if s.get("state") == "downloading"]
    assert downs, "expected downloading statuses"
    assert downs[-1].get("progress_percent") == 100
    assert any(s.get("state") == "verifying" and s.get("progress_percent") == 100 for s in seen)


def test_install_reports_progress_during_write(tmp_path):
    # ISS-239 / UPB1: installing must emit progress_percent (bar used to vanish).
    m = Machine(tmp_path)
    tar, p = tar_payload(tmp_path)
    status = m.esp.parent / "st.json"
    seen = []
    orig = U.write_status

    def capture(doc, path=None):
        seen.append(dict(doc))
        return orig(doc, path or status)

    U.write_status = capture  # type: ignore[assignment]
    try:
        st = do_install(m, tar, p)
    finally:
        U.write_status = orig  # type: ignore[assignment]
    assert st["state"] == "trial"
    installs = [s for s in seen if s.get("state") == "installing"]
    assert installs, "expected installing statuses"
    assert any(s.get("progress_percent") is not None for s in installs)
    assert installs[-1].get("progress_percent") == 100


def test_stage_resumes_after_interruption(tmp_path):
    blob = bytes(range(256)) * 40
    p = payload(blob=blob)
    with pytest.raises(U.UpdateError):
        U.stage(p, 10 << 30, opener_for({p["os_image_url"]: blob}, fail_after=3000), tmp_path, tmp_path / "s.json", progress_every=0)
    st = U.read_status(tmp_path / "s.json")
    assert st["state"] == "failed" and "unchanged" in st["message"]
    d, final, part = U.staging_paths(p, tmp_path)
    assert part.stat().st_size == 3000 and not final.exists()
    calls = []
    got = U.stage(p, 10 << 30, opener_for({p["os_image_url"]: blob}, calls), tmp_path, tmp_path / "s.json")
    assert got.read_bytes() == blob
    assert calls[0][1].get("Range") == "bytes=3000-"


def test_stage_rejects_corrupt_download_and_low_space(tmp_path):
    blob = b"a" * 4096
    p = payload(blob=blob)
    evil = b"b" * 4096
    with pytest.raises(U.UpdateError):
        U.stage(p, 10 << 30, opener_for({p["os_image_url"]: evil}), tmp_path, tmp_path / "s.json")
    d, final, part = U.staging_paths(p, tmp_path)
    assert not final.exists() and not part.exists()
    assert "damaged" in U.read_status(tmp_path / "s.json")["message"]
    with pytest.raises(U.UpdateError):
        U.stage(p, 100, opener_for({p["os_image_url"]: blob}), tmp_path, tmp_path / "s.json")


# ---- install into the inactive slot ----

def make_update_tar(path: Path, version="0.8.17", extra=None, wrong_hash=False):
    files = {
        "live/vmlinuz": b"kernel" * 100,
        "live/initrd.img": b"initrd" * 100,
        "live/filesystem.squashfs": b"squash" * 1000,
    }
    sums = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    if wrong_hash:
        sums["live/vmlinuz"] = "0" * 64
    manifest = json.dumps({"version": version, "files": sums}).encode()
    with tarfile.open(path, "w") as t:
        for name, data in list(files.items()) + [("SLOT-MANIFEST", manifest)] + list((extra or {}).items()):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    return path


class Machine:
    """Fake mount/mkfs/blkid; the slot 'device' is a directory that mkfs wipes."""

    def __init__(self, tmp_path, booted="a", trial="", slot="a", tries="0", failed=""):
        self.esp = tmp_path / "esp"
        self.slot = tmp_path / "slot"
        self.dev_dir = tmp_path / "dev"
        (self.esp / "EFI" / "stickllm").mkdir(parents=True)
        self.slot.mkdir()
        self.dev_dir.mkdir()
        self.env_path = self.esp / "EFI" / "stickllm" / "grubenv"
        L.write_env_file(self.env_path, {"slot": slot, "trial_slot": trial, "tries_left": tries, "failed_slot": failed})
        self.cmdline = f"boot=live stickllm.layout=ab stickllm.slot={booted}"
        self.calls = []
        self.mounted = []

    def run(self, argv, input=None, timeout=0):
        self.calls.append(list(argv))
        n = argv[0]
        if n == "blkid":
            return 0, "/dev/" + argv[2] + "\n"
        if n == "findmnt":
            # ESP path already exists in the fake tree → treat as mounted (ISS-229).
            return 0, "ro,relatime\n"
        if n == "mkfs.ext4":
            for p in self.dev_dir.glob("*"):
                p.unlink()
            shutil.rmtree(self.slot, ignore_errors=True)
            self.slot.mkdir()
            return 0, ""
        if n in ("mount", "umount"):
            return 0, ""
        raise AssertionError(argv)


def do_install(m, tar, p, **kw):
    return U.install(p, tar, m.run, m.cmdline, m.esp, m.slot, m.esp.parent / "st.json", sync=lambda: None, drop_caches=kw.get("drop"))


def tar_payload(tmp_path, **kw):
    tar = make_update_tar(tmp_path / "u.tar", **kw)
    p = payload(blob=tar.read_bytes())
    return tar, p


def test_install_writes_only_the_inactive_slot_then_marks_trial(tmp_path):
    m = Machine(tmp_path)
    tar, p = tar_payload(tmp_path)
    st = do_install(m, tar, p)
    assert st["state"] == "trial" and st["reboot_required"] and st["slot"] == "b"
    mkfs = [c for c in m.calls if c[0] == "mkfs.ext4"]
    assert mkfs == [["mkfs.ext4", "-q", "-F", "-L", "STICKLLM-OSB", "/dev/STICKLLM-OSB"]]
    assert not any("STICKLLM-OSA" in " ".join(c) for c in m.calls if c[0] in ("mkfs.ext4", "mount") and "STICKLLM-OSA" in c), "active slot untouched"
    env = L.read_env_file(m.env_path)
    assert env["slot"] == "a" and env["trial_slot"] == "b" and env["tries_left"] == "3"
    assert (m.slot / "live" / "vmlinuz").exists()
    # ISS-229: when ESP is already mounted, install remounts rw (not a fresh mount).
    assert ["mount", "-o", "remount,rw", str(m.esp)] in m.calls


def test_install_mounts_esp_rw_when_not_already_mounted(tmp_path):
    m = Machine(tmp_path)

    def run_unmounted(argv, input=None, timeout=0):
        if argv and argv[0] == "findmnt":
            m.calls.append(list(argv))
            return 1, ""
        return Machine.run(m, argv, input=input, timeout=timeout)

    m.run = run_unmounted
    tar, p = tar_payload(tmp_path)
    st = do_install(m, tar, p)
    assert st["state"] == "trial"
    assert ["mount", "-o", "rw", "/dev/STICKLLM-BT", str(m.esp)] in m.calls
    assert not any(c[:3] == ["mount", "-o", "remount,rw"] for c in m.calls)


def test_install_refuses_when_the_running_slot_is_an_uncommitted_trial(tmp_path):
    m = Machine(tmp_path, booted="b", trial="b", slot="a", tries="2")
    tar, p = tar_payload(tmp_path)
    with pytest.raises(U.UpdateError):
        do_install(m, tar, p)
    assert not [c for c in m.calls if c[0] == "mkfs.ext4"]


def test_install_failure_leaves_grubenv_unchanged(tmp_path):
    m = Machine(tmp_path)
    tar, p = tar_payload(tmp_path, wrong_hash=True)
    before = m.env_path.read_bytes()
    with pytest.raises(U.UpdateError):
        do_install(m, tar, p)
    assert m.env_path.read_bytes() == before
    assert U.read_status(m.esp.parent / "st.json")["state"] == "failed"


def test_install_readback_catches_corruption_written_to_the_device(tmp_path):
    m = Machine(tmp_path)
    tar, p = tar_payload(tmp_path)
    before = m.env_path.read_bytes()

    def flip():
        f = m.slot / "live" / "filesystem.squashfs"
        data = bytearray(f.read_bytes())
        data[10] ^= 0xFF
        f.write_bytes(bytes(data))

    with pytest.raises(U.UpdateError):
        do_install(m, tar, p, drop=flip)
    assert m.env_path.read_bytes() == before


def test_install_rejects_unexpected_tar_members(tmp_path):
    m = Machine(tmp_path)
    tar, p = tar_payload(tmp_path, extra={"../evil": b"x"})
    with pytest.raises(U.UpdateError):
        do_install(m, tar, p)
    tar2, p2 = tar_payload(tmp_path, extra={"etc/passwd": b"x"})
    with pytest.raises(U.UpdateError):
        do_install(m, tar2, p2)


def test_install_not_on_ab_image_is_refused(tmp_path):
    m = Machine(tmp_path)
    m.cmdline = "boot=live components"
    tar, p = tar_payload(tmp_path)
    with pytest.raises(U.UpdateError):
        do_install(m, tar, p)


# ---- commit / rollback ----

def commit_run(m, healthy=True, wait=0):
    return U.os_commit(m.run, m.cmdline, lambda name: healthy, m.esp, m.esp.parent / "st.json", wait_s=wait, sleep=lambda s: None)


def test_healthy_trial_boot_commits(tmp_path):
    m = Machine(tmp_path, booted="b", trial="b", slot="a", tries="2")
    st = commit_run(m)
    assert st["state"] == "idle" and st["committed"] == "b"
    env = L.read_env_file(m.env_path)
    assert env["slot"] == "b" and env["trial_slot"] == ""
    assert ["mount", "-o", "remount,rw", str(m.esp)] in m.calls


def test_unhealthy_trial_is_not_committed(tmp_path):
    m = Machine(tmp_path, booted="b", trial="b", slot="a", tries="2")
    st = commit_run(m, healthy=False)
    assert st["state"] == "trial" and st["unhealthy"]
    assert L.read_env_file(m.env_path)["slot"] == "a"


def test_rolled_back_boot_reports_the_failed_update(tmp_path):
    m = Machine(tmp_path, booted="a", trial="", slot="a", tries="0", failed="b")
    st = commit_run(m)
    assert st["state"] == "failed" and st["rolled_back"] and "previous version" in st["message"]


def test_normal_boot_is_a_noop_and_never_writes_the_boot_partition(tmp_path):
    m = Machine(tmp_path)
    st = commit_run(m)
    assert st["state"] == "idle"
    assert not any(c[:3] == ["mount", "-o", "remount,rw"] for c in m.calls)


def test_commit_is_inert_off_the_ab_image(tmp_path):
    m = Machine(tmp_path)
    m.cmdline = "boot=live"
    assert commit_run(m)["state"] == "na" and m.calls == []


def test_status_state_names_are_the_documented_ones():
    assert set(U.STATES) >= {"idle", "available", "downloading", "verifying", "staged", "trial", "failed"}
    with pytest.raises(ValueError):
        U.write_status({"state": "bogus"}, Path("/nonexistent/x.json"))


# ---- host not live yet (updates.stickllm.com has no DNS or server) -----------------------------

import socket  # noqa: E402


def _raises(exc):
    calls = []

    def op(req, timeout=0):
        calls.append(timeout)
        raise exc

    op.calls = calls
    return op


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError(socket.gaierror(-2, "Name or service not known")),
        urllib.error.URLError(ConnectionRefusedError(111, "refused")),
        urllib.error.HTTPError("https://u.test/m", 404, "Not Found", {}, None),
        urllib.error.HTTPError("https://u.test/m", 503, "Unavailable", {}, None),
        socket.timeout("timed out"),
        TimeoutError("timed out"),
        ConnectionResetError(104, "reset"),
    ],
)
def test_unreachable_or_missing_manifest_says_no_server_yet(tmp_path, exc):
    op = _raises(exc)
    st = U.check("0.8.16", PUB, None, op, tmp_path / "s.json", cooldown=0)
    assert st["state"] == "idle"
    assert st["message"] == U.NO_SERVER_MESSAGE == "Current Version"
    assert st["server_available"] is False
    assert not st.get("manifest") and st["state"] != "failed"
    assert len(op.calls) == 1 and op.calls[0] <= 10


def test_non_manifest_answer_is_also_no_server_but_bad_signature_is_not(tmp_path):
    page = opener_for({"https://u.test/m": b"<html>parked domain</html>"})
    st = U.check("0.8.16", PUB, "https://u.test/m", page, tmp_path / "s.json", cooldown=0)
    assert st["message"] == U.NO_SERVER_MESSAGE
    bad = U.sign_manifest(payload(), bytes(32))
    st = U.check("0.8.16", PUB, "https://u.test/m", opener_for({"https://u.test/m": json.dumps(bad).encode()}), tmp_path / "s.json", cooldown=0)
    assert st["state"] == "failed" and "trusted" in st["message"]


def test_no_retry_storm_cooldown_makes_one_request(tmp_path):
    op = _raises(urllib.error.URLError(socket.gaierror(-2, "no dns")))
    status = tmp_path / "s.json"
    t0 = U.time.time()
    first = U.check("0.8.16", PUB, "https://u.test/m", op, status, now=t0, cooldown=60)
    again = [U.check("0.8.16", PUB, "https://u.test/m", op, status, now=t0 + i, cooldown=60) for i in range(1, 20)]
    assert len(op.calls) == 1
    assert all(a["message"] == U.NO_SERVER_MESSAGE for a in again) and first["server_available"] is False
    U.check("0.8.16", PUB, "https://u.test/m", op, status, now=U.time.time() + 61, cooldown=60)
    assert len(op.calls) == 2


def test_manifest_url_is_one_config_value_with_documented_default(tmp_path, monkeypatch):
    cfg = tmp_path / "update-config.json"
    override = tmp_path / "update-url"
    monkeypatch.setattr(U, "UPDATE_CONFIG_PATH", cfg)
    monkeypatch.setattr(U, "URL_OVERRIDE_PATH", override)
    monkeypatch.delenv("STICKLLM_UPDATE_URL", raising=False)
    assert U.manifest_url() == U.DEFAULT_MANIFEST_URL == "https://updates.stickllm.com/v1/{channel}/manifest.json"
    cfg.write_text(json.dumps({"manifest_url": "https://cfg.test/{channel}.json"}))
    assert U.manifest_url() == "https://cfg.test/{channel}.json"
    override.write_text("# lab host\nhttps://lab.test/{channel}/manifest.json\n")
    assert U.manifest_url() == "https://lab.test/{channel}/manifest.json"
    monkeypatch.setenv("STICKLLM_UPDATE_URL", "https://env.test/m.json")
    assert U.manifest_url() == "https://env.test/m.json"
    assert U.valid_manifest_url("https://x.test/m") and U.valid_manifest_url("http://127.0.0.1:8000/m")
    assert not U.valid_manifest_url("http://evil.test/m") and not U.valid_manifest_url("file:///etc/passwd")


def test_baked_default_config_matches_code_and_says_planned():
    doc = json.loads((ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "update-config.json").read_text())
    assert doc["manifest_url"] == U.DEFAULT_MANIFEST_URL
    assert "planned" in doc["host_status"] and "not live" in doc["host_status"]


def test_no_server_never_touches_boot_or_grow_path():
    root = ROOT / "overlay"
    for rel in (
        "etc/systemd/system/stickllm-firstboot.service",
        "usr/local/lib/stickllm_firstboot.py",
        "usr/local/bin/stickllm-firstboot",
        "usr/local/bin/stickllm-agent",
    ):
        text = (root / rel).read_text()
        assert "stickllm_updater" not in text and "stickllm-updater" not in text and "updates.stickllm.com" not in text, rel
    commit = (root / "etc/systemd/system/stickllm-os-commit.service").read_text()
    assert "stickllm-updater commit" in commit and "check" not in commit.split("ExecStart=", 1)[1].splitlines()[0]
    # the only network caller is a user click: the gateway starts stickllm-updater@check on POST
    assert U.main(["x", "bogus"]) == 2


def test_cli_check_exits_zero_when_no_server(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(U, "STATUS_PATH", tmp_path / "update.json")
    monkeypatch.setattr(U, "load_pubkey", lambda path=None: PUB)
    monkeypatch.setattr(U, "installed_version", lambda path=None: "0.8.16")
    monkeypatch.setenv("STICKLLM_UPDATE_URL", "https://u.test/m")

    def boom(req, timeout=0):
        raise urllib.error.URLError(socket.gaierror(-2, "no dns"))

    monkeypatch.setattr(U.urllib.request, "urlopen", boom)
    assert U.main(["x", "check"]) == 0
    assert U.NO_SERVER_MESSAGE in capsys.readouterr().out
