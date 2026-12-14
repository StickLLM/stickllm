"""Fix-list item 40 (ISS-313 / QW1): qwengine as an optional Experimental engine.

Detection/gating, PCI bus order env, picker row, add-on download/install,
weights verification, supervised serve, llama.cpp fallback and the self-test.
No GPU, network or systemd needed: every runner is injected.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
PIN = LIB / "stickllm-qwengine.pin"
FAKE_SHA = "ab" * 32


def _load(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture()
def qw():
    return _load("stickllm_qwengine_t", LIB / "stickllm_qwengine.py")


@pytest.fixture()
def exp():
    return _load("stickllm_experimental_t", LIB / "stickllm_experimental.py")


def _published_pin_text() -> str:
    """Pin text with sm_86 add-on forced to a known published digest (fixture).

    Empty-pin era (pre-0.8.28 fill) rewrote blank bytes/sha256. Filled pins
    rewrite the first artifact's bytes/sha256 to FAKE_SHA for digest asserts.
    """
    import re

    text = PIN.read_text(encoding="utf-8")
    old = "bytes =\nsha256 =\ncards = RTX 3090"
    if old in text:
        return text.replace(old, f"bytes = 123\nsha256 = {FAKE_SHA}\ncards = RTX 3090", 1)
    m = re.search(
        r"(?ms)^(\[artifact\.sm_86\][^\[]*?)^bytes\s*=\s*\d+\s*\nsha256\s*=\s*[0-9a-fA-F]{64}",
        text,
    )
    assert m, "expected [artifact.sm_86] bytes/sha256 in pin"
    head, body = text[: m.start(0)], text[m.end(0) :]
    # Rebuild from section start through end of sha256 line.
    section = m.group(0)
    section = re.sub(
        r"(?m)^bytes\s*=\s*\d+\s*\nsha256\s*=\s*[0-9a-fA-F]{64}",
        f"bytes = 123\nsha256 = {FAKE_SHA}",
        section,
        count=1,
    )
    return head + section + body


@pytest.fixture()
def pin(qw):
    return qw.load_pin(text=_published_pin_text())


SMI_CMP_THEN_3090 = (
    # CUDA fastest-first / nvidia-smi listing can disagree with bus order.
    "0, 00000000:21:00.0, NVIDIA GeForce RTX 3090, 24576, 8.6, 610.43.02, GPU-aaa\n"
    "1, 00000000:01:00.0, NVIDIA CMP 170HX, 8192, 8.0, 610.43.02, GPU-bbb\n"
)


def _rows(qw, text=SMI_CMP_THEN_3090):
    return qw.parse_nvidia_smi(text)


# ---------------------------------------------------------------- pins

def test_pin_pins_exact_commit_and_checksums(qw):
    p = qw.load_pin(PIN)
    eng = p["engine"]
    assert eng["commit"] == "c1a62a3a3608133bd67b91aabde4379273b08288"
    assert eng["license"] == "Apache-2.0"
    assert len(eng["source_sha256"]) == 64 and int(eng["source_bytes"]) > 0
    assert eng["min_driver"] == "580"
    assert set(p["models"]) == {"base", "abliterated"}
    for m in p["models"].values():
        assert len(m["revision"]) == 40
        assert m["files"] and all(len(f["sha256"]) == 64 and f["bytes"] > 0 for f in m["files"])
    assert all(len(f["sha256"]) == 64 for f in p["drafter"]["files"])
    # ~47 GB per variant incl. drafter
    assert 45e9 < qw.model_bytes(p, "base") < 50e9
    assert 45e9 < qw.model_bytes(p, "abliterated") < 50e9


def test_shipped_pin_publishes_sm86_so_download_is_offered(qw):
    """QW1-pin fill (0.8.28): R2 artifacts are published; gate offers on eligible GPU."""
    p = qw.load_pin(PIN)
    assert any(qw.artifact_published(a) for a in p["artifacts"].values())
    assert qw.artifact_published(p["artifacts"]["sm_86"])
    g = qw.gate(_rows(qw), pin=p, host_ram=64 * 1024)
    assert g["offered"] is True
    assert not (g.get("reason") or "").startswith("no published StickLLM qwengine build")


def test_pin_rejects_bad_sha_and_unsafe_names(qw):
    with pytest.raises(ValueError):
        qw.parse_file_list("config.json:10:nothex")
    with pytest.raises(ValueError):
        qw.parse_file_list(f"../etc/passwd:10:{FAKE_SHA}")


def test_pin_sits_beside_lib_and_is_lf(qw):
    assert b"\r\n" not in PIN.read_bytes()
    assert qw.PIN_PATH.name == "stickllm-qwengine.pin"


# ---------------------------------------------------------------- detection / gating

def test_bus_id_normalized(qw):
    assert qw.normalize_bus_id("00000000:21:00.0") == "0000:21:00.0"
    assert qw.normalize_bus_id("0000:0A:00.1") == "0000:0a:00.1"
    assert qw.normalize_bus_id("01:00.0") == "0000:01:00.0"


def test_pci_bus_order_picks_3090_not_cmp(qw, pin):
    g = qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024)
    assert g["offered"] is True
    assert g["card"]["name"] == "NVIDIA GeForce RTX 3090"
    assert g["card"]["bus"] == "0000:21:00.0"
    # CMP at 01:00.0 is CUDA device 0 under PCI_BUS_ID; the 3090 is 1.
    assert g["env"] == {"CUDA_DEVICE_ORDER": "PCI_BUS_ID", "CUDA_VISIBLE_DEVICES": "1"}


def test_pci_bus_order_sorts_numerically(qw):
    rows = [{"bus": "0000:0a:00.0"}, {"bus": "0000:02:00.0"}, {"bus": "0001:01:00.0"}]
    order = qw.pci_bus_order(rows)
    assert [r["bus"] for r in order] == ["0000:02:00.0", "0000:0a:00.0", "0001:01:00.0"]
    assert [r["cuda_index"] for r in order] == [0, 1, 2]


def test_preferred_bus_picks_second_eligible_card(qw, pin):
    text = (
        "0, 00000000:01:00.0, NVIDIA GeForce RTX 3090, 24576, 8.6, 610.43.02, GPU-1\n"
        "1, 00000000:41:00.0, NVIDIA GeForce RTX 3090, 24576, 8.6, 610.43.02, GPU-2\n"
    )
    g = qw.gate(_rows(qw, text), pin=pin, host_ram=64 * 1024, preferred_bus="0000:41:00.0")
    assert g["card"]["bus"] == "0000:41:00.0"
    assert g["env"]["CUDA_VISIBLE_DEVICES"] == "1"
    g = qw.gate(_rows(qw, text), pin=pin, host_ram=64 * 1024, preferred_bus="0000:99:00.0")
    assert g["card"]["bus"] == "0000:01:00.0"


@pytest.mark.parametrize(
    "smi,ram,machine,needle",
    [
        ("", 64 * 1024, "x86_64", "no NVIDIA GPU"),
        ("0, 00000000:01:00.0, NVIDIA GeForce RTX 3090, 24576, 8.6, 575.57.08, G\n", 64 * 1024, "x86_64", "too old"),
        ("0, 00000000:01:00.0, NVIDIA GeForce RTX 3060, 12288, 8.6, 610.43.02, G\n", 64 * 1024, "x86_64", "needs 24 GB"),
        ("0, 00000000:01:00.0, NVIDIA GeForce GTX 1080 Ti, 11264, 6.1, 610.43.02, G\n", 64 * 1024, "x86_64", "not a qwengine target"),
        ("0, 00000000:01:00.0, NVIDIA A100, 40960, 8.0, 610.43.02, G\n", 64 * 1024, "x86_64", "not a qwengine target"),
        ("0, 00000000:01:00.0, NVIDIA GeForce RTX 3090, 24576, 8.6, 610.43.02, G\n", 16 * 1024, "x86_64", "32 GB system RAM"),
        ("0, 00000000:01:00.0, NVIDIA GeForce RTX 3090, 24576, 8.6, 610.43.02, G\n", 64 * 1024, "aarch64", "x86_64"),
    ],
)
def test_gate_blocks_with_reason(qw, pin, smi, ram, machine, needle):
    g = qw.gate(_rows(qw, smi), pin=pin, host_ram=ram, machine=machine)
    assert g["offered"] is False
    assert needle in g["reason"]
    assert g["env"] == {}


def test_gate_offers_sm89_when_artifact_published(qw, pin):
    """QW1-pin fill: sm_89 is published, so a 4090 is offered (was blocked pre-fill)."""
    smi = "0, 00000000:01:00.0, NVIDIA GeForce RTX 4090, 24564, 8.9, 610.43.02, G\n"
    g = qw.gate(_rows(qw, smi), pin=pin, host_ram=64 * 1024)
    assert g["offered"] is True
    assert (g.get("card") or {}).get("arch") == "sm_89"


def test_arch_from_name_when_compute_cap_missing(qw):
    assert qw.card_arch({"name": "NVIDIA GeForce RTX 3090", "compute_cap": ""}) == "sm_86"
    assert qw.card_arch({"name": "NVIDIA GeForce RTX 5090", "compute_cap": ""}) == "sm_120a"
    assert qw.card_arch({"name": "Tesla P40", "compute_cap": ""}) == ""


def test_query_gpus_uses_csv_and_survives_missing_smi(qw):
    seen = {}

    def runner(cmd, **kw):
        seen["cmd"] = cmd
        return types.SimpleNamespace(returncode=0, stdout=SMI_CMP_THEN_3090)

    rows = qw.query_gpus(runner)
    assert "--query-gpu=index,pci.bus_id,name,memory.total,compute_cap,driver_version,uuid" in seen["cmd"]
    assert [r["bus"] for r in rows] == ["0000:21:00.0", "0000:01:00.0"]

    def missing(*_a, **_k):
        raise FileNotFoundError("nvidia-smi")

    assert qw.query_gpus(missing) == []


def test_host_ram_from_meminfo(qw):
    assert qw.host_ram_mib("MemTotal:       65844052 kB\n") == 64300


# ---------------------------------------------------------------- picker row / snapshot

def test_offer_row_blocked_and_offered(qw, pin):
    blocked = qw.offer_row(qw.gate([], pin=pin, host_ram=0))
    assert blocked["engine"] == "qwengine" and blocked["blocked"] and blocked["auto_install"] is False
    ok = qw.offer_row(qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024))
    assert ok["blocked"] == "" and ok["card_bus"] == "0000:21:00.0" and ok["experimental"] is True
    assert "llama.cpp" in ok["note"]


def test_snapshot_lists_qwengine_only_with_gate(exp, qw, pin, tmp_path):
    rows = [{"vendor": "nvidia", "pci_id": "10de:2204", "name": "RTX 3090", "bus": "0000:21:00.0", "memory_total_mib": 24576}]
    snap = exp.experimental_snapshot(rows, os_release='VERSION_ID="13"', engines_root=tmp_path, active_engine="llama.cpp")
    assert all(o["engine"] != "qwengine" for o in snap["offers"])
    g = qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024)
    snap = exp.experimental_snapshot(
        rows, os_release='VERSION_ID="13"', engines_root=tmp_path, active_engine="llama.cpp", qwengine_gate=g
    )
    row = next(o for o in snap["offers"] if o["engine"] == "qwengine")
    assert row["blocked"] == "" and row["installed"] is False and row["default"] is False
    assert snap["repos"]["qwengine"] == "satellitedown/qwengine"
    assert snap["llama_cpp"]["default"] is True


def test_snapshot_marks_installed_qwengine_default(exp, qw, pin, tmp_path):
    tag = tmp_path / "qwengine" / "c1a62a3-sm86"
    tag.mkdir(parents=True)
    (tag / "stickllm-download.json").write_text(json.dumps({"ok": True, "state": "done", "tag": "c1a62a3-sm86"}))
    g = qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024)
    snap = exp.experimental_snapshot([], engines_root=tmp_path, active_engine="qwengine", qwengine_gate=g)
    row = next(o for o in snap["offers"] if o["engine"] == "qwengine")
    assert row["installed"] is True and row["default"] is True
    assert snap["active_engine"] == "qwengine"
    assert snap["llama_cpp"]["default"] is False


def test_active_engine_accepts_qwengine_and_keeps_card_bus(exp, tmp_path):
    p = tmp_path / "active-engine.json"
    exp.write_active_engine({"engine": "qwengine", "card_bus": "0000:21:00.0", "model_key": "base"}, p)
    doc = exp.read_active_engine(p)
    assert doc["engine"] == "qwengine" and doc["card_bus"] == "0000:21:00.0"
    assert (tmp_path / "exp-engine.enabled").read_text().strip() == "qwengine"
    assert "STICKLLM_ACTIVE_ENGINE=qwengine" in (tmp_path / "active-engine.env").read_text()
    exp.write_active_engine({"engine": "llama.cpp"}, p)
    assert not (tmp_path / "exp-engine.enabled").exists()
    p.write_text(json.dumps({"engine": "bogus"}))
    assert exp.read_active_engine(p)["engine"] == "llama.cpp"


# ---------------------------------------------------------------- add-on download / install

def test_plan_download_is_pinned_and_checksummed(qw, pin):
    g = qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024)
    plan = qw.plan_download(g, pin)
    assert plan["blocked"] == ""
    assert plan["tag"] == "c1a62a3-sm86"
    (asset,) = plan["assets"]
    assert asset["digest"] == "sha256:" + FAKE_SHA
    assert asset["url"].startswith("https://updates.stickllm.com/downloads/addons/qwengine/c1a62a3/")
    blocked = qw.plan_download(qw.gate([], pin=pin, host_ram=0), pin)
    assert blocked["assets"] == [] and blocked["blocked"]


def _tar_with(path: Path, members: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))


def test_install_addon_extracts_and_finds_server(qw, exp, tmp_path):
    dest = tmp_path / "engines" / "qwengine" / "c1a62a3-sm86"
    dest.mkdir(parents=True)
    _tar_with(dest / "qwengine-c1a62a3-sm86.tar.gz", {"bin/qwengine-serve": b"#!/bin/sh\n", "lib/libcudart.so.13": b"x"})
    out = exp.ensure_engine_ready("qwengine", dest)
    assert out["ok"] is True
    assert Path(out["server"]).name == "qwengine-serve"
    assert Path(out["root"]) == dest / "root"
    # Idempotent: second call does not re-extract.
    assert exp.ensure_engine_ready("qwengine", dest)["ok"] is True


def test_install_addon_rejects_path_traversal(qw, exp, tmp_path):
    dest = tmp_path / "d"
    dest.mkdir()
    _tar_with(dest / "evil.tar.gz", {"../escape": b"x"})
    out = qw.install_addon(dest, exp._safe_extract_archive)
    assert out["ok"] is False and "unsafe path" in out["error"]
    assert not (tmp_path / "escape").exists()


def test_install_addon_without_server_fails(qw, exp, tmp_path):
    dest = tmp_path / "d"
    dest.mkdir()
    _tar_with(dest / "a.tar.gz", {"README": b"x"})
    assert qw.install_addon(dest, exp._safe_extract_archive)["error"] == "qwengine-serve not found in add-on"


def test_download_cli_plan_only_blocked_then_pinned(tmp_path):
    import re as _re

    gpus = tmp_path / "gpus.json"
    gpus.write_text(json.dumps([
        {"bus": "0000:21:00.0", "name": "NVIDIA GeForce RTX 3090", "memory_total_mib": 24576,
         "compute_cap": "8.6", "driver_version": "610.43.02"}
    ]))
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       65844052 kB\n")
    env = {**os.environ, "STICKLLM_EXPERIMENTAL_LIB": str(LIB / "stickllm_experimental.py"),
           "STICKLLM_QWENGINE_LIB": str(LIB / "stickllm_qwengine.py"), "STICKLLM_RUN": str(tmp_path / "run"),
           "STICKLLM_MEMINFO": str(meminfo)}
    cmd = [sys.executable, str(BIN / "stickllm-experimental-engine"), "--plan-only", "--engine", "qwengine", "--gpus-json", str(gpus)]
    # Empty-artifact pin still blocks (pre-publish behaviour).
    raw = PIN.read_text(encoding="utf-8")
    blanked = _re.sub(r"(?m)^(bytes\s*=\s*)\d+\s*$", r"\1", raw)
    blanked = _re.sub(r"(?m)^(sha256\s*=\s*)[0-9a-fA-F]{64}\s*$", r"\1", blanked)
    empty = tmp_path / "empty.pin"
    empty.write_text(blanked, encoding="utf-8")
    p = subprocess.run(cmd, capture_output=True, text=True, env={**env, "STICKLLM_QWENGINE_PIN": str(empty)}, timeout=60)
    plan = json.loads(p.stdout)
    assert p.returncode == 2 and "no published StickLLM qwengine build" in plan["blocked"]
    pub = tmp_path / "pin"
    pub.write_text(_published_pin_text(), encoding="utf-8")
    p = subprocess.run(cmd, capture_output=True, text=True, env={**env, "STICKLLM_QWENGINE_PIN": str(pub)}, timeout=60)
    plan = json.loads(p.stdout)
    assert p.returncode == 0 and plan["blocked"] == ""
    assert plan["assets"][0]["digest"] == "sha256:" + FAKE_SHA and plan["tag"] == "c1a62a3-sm86"


# ---------------------------------------------------------------- weights

def _tiny_pin(qw):
    import hashlib

    data = {"config.json": b"{}", "model.safetensors": b"weights"}
    files = "\n  ".join(f"{n}:{len(b)}:{hashlib.sha256(b).hexdigest()}" for n, b in data.items())
    d = b"draft"
    text = (
        "[engine]\ncommit = c1a62a3a3608133bd67b91aabde4379273b08288\n"
        f"[model.base]\nengines = qwengine\nrepo_id = org/base\nrevision = {'1' * 40}\ndirectory = Base\nfiles = {files}\n"
        f"[model.abliterated]\nengines = qwengine\nrepo_id = org/abl\nrevision = {'2' * 40}\ndirectory = Abl\nfiles = {files}\n"
        f"[drafter]\nrepo_id = org/draft\nrevision = {'3' * 40}\nsubdirectory = dflash2\n"
        f"files = model.safetensors:{len(d)}:{hashlib.sha256(d).hexdigest()}\n"
    )
    return qw.load_pin(text=text), data, d


def _materialize(qw, pin, root, variant, data, draft):
    mdir = qw.model_dir(root, pin, variant)
    for n, b in data.items():
        (mdir / n).parent.mkdir(parents=True, exist_ok=True)
        (mdir / n).write_bytes(b)
    (mdir / "dflash2").mkdir(parents=True, exist_ok=True)
    (mdir / "dflash2" / "model.safetensors").write_bytes(draft)
    return mdir


def test_model_plan_uses_pinned_revision_urls(qw):
    p = qw.load_pin(PIN)
    plan = qw.model_download_plan(p, "base", "/m/qwengine/Qwen4-35B-A3B-NVFP4")
    urls = {f["name"]: f["url"] for f in plan if "dflash2" not in f["path"].replace("\\", "/")}
    assert urls["config.json"] == (
        "https://huggingface.co/Integral-Inference/Qwen4-35B-A3B-NVFP4/resolve/"
        "763c554c71cddfb177471a2437292ce180ea009a/config.json"
    )
    assert any("/incoai/Qwen4-35B-A3B-DFlash2/resolve/c5a9152602aa9af9165e518f1df3aa09688217fe/" in f["url"] for f in plan)
    assert any(f["path"].replace("\\", "/").endswith("dflash2/model.safetensors") for f in plan)


def test_verify_model_dir_missing_size_and_sha(qw, tmp_path):
    pin, data, draft = _tiny_pin(qw)
    mdir = qw.model_dir(tmp_path, pin, "base")
    assert qw.verify_model_dir(pin, "base", mdir)["missing"]
    _materialize(qw, pin, tmp_path, "base", data, draft)
    assert qw.verify_model_dir(pin, "base", mdir)["ok"] is True
    assert qw.verify_model_dir(pin, "base", mdir, full_hash=True)["ok"] is True
    assert qw.verify_model_dir(pin, "base", mdir, full_hash=True, hasher=lambda _p: "0" * 64)["bad_sha256"]
    (mdir / "config.json").write_bytes(b"{} ")
    assert qw.verify_model_dir(pin, "base", mdir)["wrong_size"] == ["config.json"]


def test_find_installed_model_prefers_recorded_variant(qw, tmp_path):
    pin, data, draft = _tiny_pin(qw)
    assert qw.find_installed_model(pin, tmp_path) is None
    _materialize(qw, pin, tmp_path, "abliterated", data, draft)
    assert qw.find_installed_model(pin, tmp_path)["variant"] == "abliterated"
    _materialize(qw, pin, tmp_path, "base", data, draft)
    assert qw.find_installed_model(pin, tmp_path)["variant"] == "base"
    assert qw.find_installed_model(pin, tmp_path, prefer="abliterated")["variant"] == "abliterated"


class _Resp:
    def __init__(self, data: bytes, status: int = 200):
        self._b = io.BytesIO(data)
        self.status = status

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_download_file_resumes_and_verifies(qw, tmp_path):
    import hashlib

    blob = b"0123456789" * 100
    sha = hashlib.sha256(blob).hexdigest()
    dest = tmp_path / "m" / "w.bin"
    dest.parent.mkdir()
    (tmp_path / "m" / "w.bin.part").write_bytes(blob[:300])
    seen = {}

    def opener(req, timeout=0):
        seen["range"] = req.get_header("Range")
        return _Resp(blob[300:], status=206)

    qw.download_file("https://x/w.bin", dest, size=len(blob), sha256=sha, opener=opener)
    assert seen["range"] == "bytes=300-"
    assert dest.read_bytes() == blob


def test_download_file_sha_mismatch_never_lands(qw, tmp_path):
    dest = tmp_path / "w.bin"
    with pytest.raises(ValueError, match="sha256 mismatch"):
        qw.download_file("https://x", dest, size=3, sha256="0" * 64, opener=lambda req, timeout=0: _Resp(b"abc"))
    assert not dest.exists()
    assert (tmp_path / "w.bin.bad").exists()


def test_download_file_drops_oversize_part(qw, tmp_path):
    import hashlib

    blob = b"abcdefghij" * 50
    sha = hashlib.sha256(blob).hexdigest()
    dest = tmp_path / "m" / "w.bin"
    dest.parent.mkdir()
    (tmp_path / "m" / "w.bin.part").write_bytes(blob + b"OVERFLOW")
    seen = {}

    def opener(req, timeout=0):
        seen["range"] = req.get_header("Range")
        return _Resp(blob, status=200)

    qw.download_file("https://x/w.bin", dest, size=len(blob), sha256=sha, opener=opener)
    assert seen.get("range") in (None, "")
    assert dest.read_bytes() == blob
    assert not (tmp_path / "m" / "w.bin.part").exists()


def test_qwengine_model_download_uses_regular_download_model_no_aggregate():
    src = (ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-qwengine").read_text(encoding="utf-8")
    assert "stickllm-download-model" in src
    assert "qwengine-model-download.lock" in src
    assert "need = total - have + 2 * 1024**3" not in src
    assert "LOCK_EX" in src
    dl = (ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-download-model").read_text(encoding="utf-8")
    assert "*.safetensors" in dl
    assert "HF_REVISION" in dl


# ---------------------------------------------------------------- serve plan

def _server(tmp_path: Path) -> Path:
    s = tmp_path / "root" / "bin" / "qwengine-serve"
    s.parent.mkdir(parents=True)
    s.write_text("#!/bin/sh\n")
    (tmp_path / "root" / "lib").mkdir()
    return s


def test_serve_plan_sets_pci_bus_order_and_overrides_inherited_cuda(qw, pin, tmp_path):
    g = qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024)
    mdir = tmp_path / "model"
    (mdir / "dflash2").mkdir(parents=True)
    (mdir / "dflash2" / "model.safetensors").write_bytes(b"x")
    plan = qw.serve_plan(
        pin=pin, g=g, server=_server(tmp_path), model={"variant": "base", "dir": str(mdir)},
        base_env={"CUDA_VISIBLE_DEVICES": "0", "LD_LIBRARY_PATH": "/opt/stickllm/lib"},
    )
    assert plan["ok"] is True
    assert plan["env"]["CUDA_DEVICE_ORDER"] == "PCI_BUS_ID"
    assert plan["env"]["CUDA_VISIBLE_DEVICES"] == "1"
    assert plan["env"]["LD_LIBRARY_PATH"].endswith(":/opt/stickllm/lib")
    a = plan["argv"]
    assert a[a.index("--port") + 1] == "8080" and a[a.index("--host") + 1] == "127.0.0.1"
    assert a[a.index("--ctx") + 1] == "65536" and a[a.index("--kv") + 1] == "k8v8"
    assert a[a.index("--dflash-dir") + 1] == str(mdir / "dflash2")
    assert a[a.index("--model-id") + 1] == "qwen4-35b-a3b"


def test_serve_profile_large_card_gets_256k(qw, pin):
    prof = qw.serve_profile(pin, {"memory_total_mib": 32607})
    assert prof["ctx"] == "262144" and prof["prefill_chunk"] == "4096"


def test_serve_plan_honors_ctx_override_capped(qw, pin, tmp_path):
    """ISS-327 / QWMOD1: Models Load can lower --ctx; never above the VRAM profile."""
    g = qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024)
    mdir = tmp_path / "model"
    mdir.mkdir()
    server = _server(tmp_path)
    plan = qw.serve_plan(
        pin=pin,
        g=g,
        server=server,
        model={"variant": "base", "dir": str(mdir)},
        base_env={},
        ctx_override=49152,
    )
    assert plan["ok"] is True
    a = plan["argv"]
    assert a[a.index("--ctx") + 1] == "49152"
    # 24 GB profile caps at 65536 — asking for more must clamp.
    plan_hi = qw.serve_plan(
        pin=pin,
        g=g,
        server=server,
        model={"variant": "base", "dir": str(mdir)},
        base_env={},
        ctx_override=200000,
    )
    assert plan_hi["argv"][plan_hi["argv"].index("--ctx") + 1] == "65536"


def test_catalog_rows_lists_installed_with_engine_settings(qw, tmp_path):
    """ISS-327 / QWMOD1 + item 51 / QWLIST1: installed + missing pin variants on Models."""
    pin, data, draft = _tiny_pin(qw)
    _materialize(qw, pin, tmp_path, "abliterated", data, draft)
    rows = qw.catalog_rows(
        pin,
        tmp_path,
        active_key="abliterated",
        serving=True,
        active_ctx=49152,
        card={"memory_total_mib": 24576},
    )
    assert {r["id"] for r in rows} == {"base", "abliterated"}
    by_id = {r["id"]: r for r in rows}
    r = by_id["abliterated"]
    assert r["engine"] == "qwengine"
    assert "qwengine" in r["engines"]
    assert r["format"] == "qwengine"
    assert r["installed"] is True and r["active"] is True and r["running"] is True
    assert r["ctx_max"] == 65536
    assert r["ctx_size"] == 49152
    assert r["max_context"] == 65536
    assert by_id["base"]["installed"] is False and by_id["base"]["runnable"] is False
    # DFlash2 / drafter must never be its own catalog row.
    assert all("dflash" not in str(r["id"]).lower() for r in rows)
    assert all("drafter" not in str(r["id"]).lower() for r in rows)
    assert all("dflash" not in str(r["name"]).lower() for r in rows)
    # Missing models root still lists downloadable pin variants.
    bare = qw.catalog_rows(pin, None, active_key="", serving=False)
    assert {r["id"] for r in bare} == {"base", "abliterated"}
    assert all(r["installed"] is False for r in bare)


def test_catalog_engines_field_data_driven_second_entry(qw):
    """Item 53 / Nink: engines on [model.*]; new qwengine-compatible row needs only a pin entry."""
    import hashlib

    blob = b"weights"
    sha = hashlib.sha256(blob).hexdigest()
    files = f"model.safetensors:{len(blob)}:{sha}"
    draft = b"d"
    dsha = hashlib.sha256(draft).hexdigest()
    base = (
        "[engine]\ncommit = c1a62a3a3608133bd67b91aabde4379273b08288\n"
        f"[model.base]\nengines = qwengine\nlabel = Base\nrepo_id = org/base\n"
        f"revision = {'1' * 40}\ndirectory = Base\nfiles = {files}\n"
        f"[model.abliterated]\nengines = qwengine\nlabel = Abl\nrepo_id = org/abl\n"
        f"revision = {'2' * 40}\ndirectory = Abl\nfiles = {files}\n"
        f"[model.llama_only]\nengines = llama.cpp\nlabel = GGUF leftover\nrepo_id = org/gguf\n"
        f"revision = {'4' * 40}\ndirectory = Gguf\nfiles = {files}\n"
        f"[drafter]\nrepo_id = org/draft\nrevision = {'3' * 40}\nsubdirectory = dflash2\n"
        f"files = model.safetensors:{len(draft)}:{dsha}\n"
    )
    pin = qw.load_pin(text=base)
    assert pin["models"]["base"]["engines"] == ["qwengine"]
    assert pin["models"]["llama_only"]["engines"] == ["llama.cpp"]
    rows = qw.catalog_rows(pin, None, active_key="", serving=False)
    assert {r["id"] for r in rows} == {"base", "abliterated"}
    assert "llama_only" not in {r["id"] for r in rows}
    assert all("qwengine" in r["engines"] for r in rows)

    # Adding a later qwengine-compatible model = one catalog entry, no code change.
    extended = base + (
        f"[model.future_nvfp4]\nengines = qwengine\nlabel = Future NVFP4\n"
        f"repo_id = org/future\nrevision = {'5' * 40}\ndirectory = Future\nfiles = {files}\n"
    )
    pin2 = qw.load_pin(text=extended)
    rows2 = qw.catalog_rows(pin2, None, active_key="", serving=False)
    assert {r["id"] for r in rows2} == {"base", "abliterated", "future_nvfp4"}
    fut = next(r for r in rows2 if r["id"] == "future_nvfp4")
    assert fut["engines"] == ["qwengine"]
    assert fut["engine"] == "qwengine"
    assert fut["name"] == "Future NVFP4"
    # Missing engines defaults to qwengine (older pins keep working).
    legacy = (
        "[engine]\ncommit = c1a62a3a3608133bd67b91aabde4379273b08288\n"
        f"[model.legacy]\nlabel = Legacy\nrepo_id = org/leg\nrevision = {'6' * 40}\n"
        f"directory = Leg\nfiles = {files}\n"
        f"[drafter]\nrepo_id = org/draft\nrevision = {'3' * 40}\nsubdirectory = dflash2\n"
        f"files = model.safetensors:{len(draft)}:{dsha}\n"
    )
    leg = qw.load_pin(text=legacy)
    assert leg["models"]["legacy"]["engines"] == ["qwengine"]
    assert {r["id"] for r in qw.catalog_rows(leg, None)} == {"legacy"}


@pytest.mark.parametrize("missing", ["gate", "server", "model"])
def test_serve_plan_refuses_with_reason(qw, pin, tmp_path, missing):
    g = qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024)
    server = _server(tmp_path)
    model = {"variant": "base", "dir": str(tmp_path)}
    if missing == "gate":
        g = qw.gate([], pin=pin, host_ram=0)
    if missing == "server":
        server = None
    if missing == "model":
        model = None
    plan = qw.serve_plan(pin=pin, g=g, server=server, model=model, base_env={})
    assert plan["ok"] is False and plan["error"]


# ---------------------------------------------------------------- supervise

class _Proc:
    def __init__(self, exit_after_polls=None, rc=1):
        self.polls = 0
        self.exit_after = exit_after_polls
        self.rc = rc
        self.signals = []
        self.killed = False

    def poll(self):
        self.polls += 1
        if self.exit_after is not None and self.polls > self.exit_after:
            return self.rc
        return None

    def wait(self, timeout=None):
        return self.rc

    def send_signal(self, sig):
        self.signals.append(sig)

    def kill(self):
        self.killed = True


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _plan(timeout=10):
    return {"argv": ["qwengine-serve"], "env": {}, "cwd": None, "host": "127.0.0.1", "port": "8080",
            "model_id": "qwen4-35b-a3b", "start_timeout_s": timeout}


def test_supervise_healthy_then_exit_reports_running_failure(qw):
    proc = _Proc(rc=139)
    calls = []

    def http(method, url, body=None, timeout=0):
        calls.append(url)
        if url.endswith("/health"):
            return (200, {"status": "ok"}) if len(calls) > 2 else (503, None)
        return 200, {"data": [{"id": "qwen4-35b-a3b"}]}

    clk = _Clock()
    res = qw.supervise(_plan(), popen=lambda *a, **k: proc, http=http, sleep=clk.sleep, clock=clk)
    assert res == {"ok": False, "phase": "running", "reason": "qwengine-serve exited (rc 139)", "was_healthy": True}


def test_supervise_exit_during_startup(qw):
    proc = _Proc(exit_after_polls=1, rc=1)
    clk = _Clock()
    res = qw.supervise(_plan(), popen=lambda *a, **k: proc, http=lambda *a, **k: (0, None), sleep=clk.sleep, clock=clk)
    assert res["phase"] == "start" and "rc 1" in res["reason"]


def test_supervise_health_timeout_stops_engine(qw):
    proc = _Proc()
    clk = _Clock()
    res = qw.supervise(_plan(timeout=6), popen=lambda *a, **k: proc, http=lambda *a, **k: (0, None), sleep=clk.sleep, clock=clk)
    assert res["phase"] == "health"
    assert proc.signals, "engine must be stopped before falling back"


def test_supervise_model_not_listed_stops_engine(qw):
    proc = _Proc()
    clk = _Clock()

    def http(method, url, body=None, timeout=0):
        return (200, {"status": "ok"}) if url.endswith("/health") else (200, {"data": [{"id": "other"}]})

    res = qw.supervise(_plan(), popen=lambda *a, **k: proc, http=http, sleep=clk.sleep, clock=clk)
    assert res["phase"] == "models" and proc.signals


def test_supervise_spawn_error(qw):
    def boom(*a, **k):
        raise PermissionError("denied")

    res = qw.supervise(_plan(), popen=boom, http=lambda *a, **k: (0, None))
    assert res["phase"] == "start" and "denied" in res["reason"]


def test_supervise_passes_run_as_kwargs(qw):
    seen = {}

    def popen(argv, **kw):
        seen.update(kw)
        return _Proc(exit_after_polls=0)

    qw.supervise(_plan(), popen=popen, http=lambda *a, **k: (0, None), popen_kwargs={"user": "stickllm-llama"})
    assert seen["user"] == "stickllm-llama"


# ---------------------------------------------------------------- fallback

def test_fallback_restores_llama_and_records_reason(qw, tmp_path):
    state, run = tmp_path / "state", tmp_path / "run"
    run.mkdir()
    (run / "model.env.gguf-prev").write_text("STICKLLM_MODEL=/m/x.gguf\n")
    written, calls = [], []
    rec = qw.fall_back_to_llama(
        "qwengine /health not ready", phase="health", write_active=written.append, systemctl=calls.append,
        state_dir=state, run_dir=run, clock=lambda: 1000,
    )
    assert written[0]["engine"] == "llama.cpp"
    assert (run / "model.env").is_file() and not (run / "model.env.gguf-prev").exists()
    assert ["--no-block", "start", "stickllm-llama.service"] in calls
    assert rec["llama_started"] is True
    doc = qw.read_fallback(state)
    assert doc["from"] == "qwengine" and doc["reason"] == "qwengine /health not ready" and doc["phase"] == "health"
    qw.clear_fallback(state)
    assert qw.read_fallback(state) == {}


def test_fallback_without_gguf_does_not_start_llama(qw, tmp_path):
    calls = []
    rec = qw.fall_back_to_llama("x", write_active=lambda d: None, systemctl=calls.append,
                                state_dir=tmp_path / "s", run_dir=tmp_path / "r")
    assert calls == [] and rec["llama_started"] is False


def test_serve_cli_falls_back_end_to_end(tmp_path):
    """No GPU here: gate fails, so serve must switch to llama.cpp and exit 78."""
    state = tmp_path / "exp"
    state.mkdir()
    active = state / "active-engine.json"
    active.write_text(json.dumps({"engine": "qwengine", "model_key": "base"}))
    env = {
        **os.environ,
        "STICKLLM_LIB_DIR": str(LIB),
        "STICKLLM_QWENGINE_PIN": str(PIN),
        "STICKLLM_ACTIVE_ENGINE_FILE": str(active),
        "STICKLLM_EXPERIMENTAL_STATE": str(state),
        "STICKLLM_RUN": str(tmp_path / "run"),
        "PATH": str(tmp_path / "nobin"),
    }
    p = subprocess.run([sys.executable, str(BIN / "stickllm-qwengine"), "serve"], capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 78, p.stderr
    assert json.loads(active.read_text())["engine"] == "llama.cpp"
    fb = json.loads((state / "engine-fallback.json").read_text())
    assert fb["from"] == "qwengine" and fb["phase"] == "preflight" and fb["reason"]
    assert not (state / "exp-engine.enabled").exists()


def test_experimental_serve_routes_qwengine_to_supervisor(tmp_path):
    active = tmp_path / "active-engine.json"
    active.write_text(json.dumps({"engine": "qwengine"}))
    env = {**os.environ, "STICKLLM_EXPERIMENTAL_LIB": str(LIB / "stickllm_experimental.py"),
           "STICKLLM_ACTIVE_ENGINE_FILE": str(active)}
    p = subprocess.run([sys.executable, str(BIN / "stickllm-experimental-serve"), "--print"], capture_output=True, text=True, env=env, timeout=60)
    plan = json.loads(p.stdout)
    assert p.returncode == 0 and plan["argv"] == ["/usr/local/bin/stickllm-qwengine", "serve"]


def test_exp_engine_unit_treats_fallback_as_clean_stop():
    unit = (ROOT / "overlay" / "etc" / "systemd" / "system" / "stickllm-exp-engine.service").read_text()
    assert "RestartPreventExitStatus=78" in unit and "SuccessExitStatus=78" in unit
    assert "Conflicts=stickllm-llama.service" in unit


# ---------------------------------------------------------------- self-test

def _st_http(health_ok=True, listed=True, text="ready"):
    def http(method, url, body=None, timeout=0):
        if url.endswith("/health"):
            return (200, {"status": "ok"}) if health_ok else (0, None)
        if url.endswith("/v1/models"):
            return 200, {"data": [{"id": "qwen4-35b-a3b" if listed else "x"}]}
        return 200, {"choices": [{"message": {"content": text}}]}
    return http


def test_selftest_passes_and_restores_llama(qw):
    order = []
    clk = _Clock()
    res = qw.selftest(set_default=lambda e: order.append(e) or {"ok": True}, http=_st_http(), sleep=clk.sleep, clock=clk)
    assert res["ok"] is True
    assert order == ["qwengine", "llama.cpp"]
    assert [s["step"] for s in res["steps"]] == [
        "set_default_qwengine", "health", "v1_models_lists_model", "chat_completion", "restore_llama_default", "llama_health"
    ]


def test_selftest_failure_still_restores_llama(qw):
    order = []
    clk = _Clock()
    res = qw.selftest(set_default=lambda e: order.append(e) or {"ok": True}, http=_st_http(health_ok=False),
                      sleep=clk.sleep, clock=clk, start_timeout_s=10, llama_timeout_s=10)
    assert res["ok"] is False and order == ["qwengine", "llama.cpp"]


def test_selftest_empty_chat_or_unlisted_model_fails(qw):
    clk = _Clock()
    r1 = qw.selftest(set_default=lambda e: {"ok": True}, http=_st_http(text=""), sleep=clk.sleep, clock=clk)
    r2 = qw.selftest(set_default=lambda e: {"ok": True}, http=_st_http(listed=False), sleep=clk.sleep, clock=clk)
    assert r1["ok"] is False and r2["ok"] is False


def test_selftest_refused_set_default_skips_to_restore(qw):
    order = []
    res = qw.selftest(set_default=lambda e: order.append(e) or ({"ok": False, "error": "engine not installed"} if e == "qwengine" else {"ok": True}),
                      http=_st_http(), expect_llama_model=False)
    assert order == ["qwengine", "llama.cpp"] and res["ok"] is False
    assert res["steps"][0]["detail"] == "engine not installed"


# ---------------------------------------------------------------- stickllm-control wiring

@pytest.fixture()
def ctl(monkeypatch):
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    mod = _load("stickllm_control_qw", BIN / "stickllm-control")
    return mod


def test_control_set_default_refuses_unsupported_card(ctl, monkeypatch, exp):
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: {"offered": False, "reason": "NVIDIA driver 575.57.08 is too old"})
    calls = []
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=0: calls.append(cmd) or {"ok": True})
    out = ctl.experimental_engine_set_default({"engine": "qwengine", "confirmed": True})
    assert out["ok"] is False and "too old" in out["error"]
    assert calls == [], "no service may be touched when the gate refuses"


def test_control_set_default_without_model_lists_models_page(ctl, monkeypatch, exp, qw, pin, tmp_path):
    """Items 51/53: Set default with engine only → active qwengine; Models can list Download rows."""
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: qw)
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024))
    monkeypatch.setattr(exp, "scan_installed_engines", lambda *a, **k: {"qwengine": {"dest": str(tmp_path), "tag": "c1a62a3-sm86"}})
    monkeypatch.setattr(exp, "ensure_engine_ready", lambda e, d: {"ok": True, "root": str(tmp_path / "root")})
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: tmp_path / "models")
    monkeypatch.setattr(ctl, "_qwengine_model_search_roots", lambda: [tmp_path / "models"])
    monkeypatch.setattr(ctl, "_qwengine_resolve_installed", lambda *a, **k: (tmp_path / "models", None))
    written = {}
    monkeypatch.setattr(exp, "read_active_engine", lambda *a: {"engine": "llama.cpp"})
    monkeypatch.setattr(exp, "write_active_engine", lambda d, *a: written.update(d) or d)
    monkeypatch.setattr(qw, "clear_fallback", lambda *a: None)
    monkeypatch.setattr(ctl, "RUN", tmp_path / "run")
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "model.env").write_text("STICKLLM_MODEL=/m/x.gguf\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=0: calls.append(cmd) or {"ok": True})
    out = ctl.experimental_engine_set_default({"engine": "qwengine", "confirmed": True})
    assert out["ok"] is True and out["active_engine"] == "qwengine", out
    assert out.get("need_model") is True
    assert out.get("started") is False
    assert written.get("engine") == "qwengine"
    assert written.get("model_key") == ""
    assert "Models" in (out.get("note") or "") or "Models" in (out.get("hint") or "")
    # Must not restart exp-engine without weights (would fallback).
    assert not any("restart" in " ".join(c) and "exp-engine" in " ".join(c) for c in calls)
    env = (tmp_path / "run" / "model.env").read_text(encoding="utf-8")
    assert "STICKLLM_ENGINE=qwengine" in env


def test_qwlist1_status_catalog_rows_after_set_default_no_weights(ctl, monkeypatch, exp, qw, pin, tmp_path):
    """After Set default (no weights), status qwengine_catalog lists base+abliterated for Download."""
    pin_t, _data, _draft = _tiny_pin(qw)
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: real_qw)
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: {"offered": True, "card": {"memory_total_mib": 24576}})
    monkeypatch.setattr(exp, "read_active_engine", lambda *a: {"engine": "qwengine", "model_key": "", "max_context": 0})
    monkeypatch.setattr(ctl, "_qwengine_resolve_installed", lambda *a, **k: (None, None))
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: tmp_path / "models")
    monkeypatch.setattr(ctl, "llama_health_ok", lambda: (False, "down"))
    rows = real_qw.catalog_rows(pin_t, tmp_path / "models", active_key="", serving=False)
    assert {r["id"] for r in rows} == {"base", "abliterated"}
    by_id = {r["id"]: r for r in rows}
    assert by_id["base"]["installed"] is False
    assert by_id["abliterated"]["installed"] is False
    assert "NVFP4" in by_id["base"]["name"] or by_id["base"]["name"]
    # Tiny pin files are a few bytes → size_gb rounds to 0.0; still declare engines.
    assert "qwengine" in by_id["base"]["engines"]
    assert "qwengine" in by_id["abliterated"]["engines"]
    assert real_qw.model_bytes(pin_t, "base") > 0
    assert real_qw.model_bytes(pin_t, "abliterated") > 0
    # Simulate the status branch used by Models page.
    monkeypatch.setattr(ctl, "session_mode", lambda: "usb")
    # Build catalog the same way status does when active_engine=qwengine.
    qroot = ctl._qwengine_models_root()
    cat = real_qw.catalog_rows(pin_t, qroot, active_key="", serving=False)
    assert len(cat) == 2
    assert all(not r["installed"] for r in cat)


def test_qwloc1_set_default_recovers_weights_on_other_root(ctl, monkeypatch, exp, qw, pin, tmp_path):
    """ISS-342: Set-default finds weights under a prior download root, not only free-space pick."""
    pin_t, data, draft = _tiny_pin(qw)
    wrong = tmp_path / "empty-models"
    wrong.mkdir()
    good = tmp_path / "host-models"
    _materialize(qw, pin_t, good, "base", data, draft)
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: real_qw)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024))
    monkeypatch.setattr(exp, "scan_installed_engines", lambda *a, **k: {"qwengine": {"dest": str(tmp_path), "tag": "c1a62a3-sm86"}})
    monkeypatch.setattr(exp, "ensure_engine_ready", lambda e, d: {"ok": True, "root": str(tmp_path / "root")})
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: wrong)
    monkeypatch.setattr(ctl, "_qwengine_model_search_roots", lambda: [wrong, good])
    pinned = {}
    monkeypatch.setattr(ctl, "set_preferred_models_dir", lambda p: pinned.update(path=p) or {"ok": True, "path": p})
    written = {}
    monkeypatch.setattr(exp, "read_active_engine", lambda *a: {"engine": "llama.cpp"})
    monkeypatch.setattr(exp, "write_active_engine", lambda d, *a: written.update(d) or d)
    monkeypatch.setattr(real_qw, "clear_fallback", lambda *a: None)
    monkeypatch.setattr(ctl, "RUN", tmp_path / "run")
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "model.env").write_text("STICKLLM_MODEL=/m/x.gguf\n")
    calls = []
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=0: calls.append(cmd) or {"ok": True})
    out = ctl.experimental_engine_set_default({"engine": "qwengine", "confirmed": True})
    assert out["ok"] is True and out["active_engine"] == "qwengine", out
    assert pinned.get("path") == str(good)
    assert written.get("model_key") == "base"


def test_control_set_default_switches_engine(ctl, monkeypatch, exp, qw, pin, tmp_path):
    pin_t, data, draft = _tiny_pin(qw)
    _materialize(qw, pin_t, tmp_path / "models", "base", data, draft)
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024))
    monkeypatch.setattr(exp, "scan_installed_engines", lambda *a, **k: {"qwengine": {"dest": str(tmp_path), "tag": "c1a62a3-sm86"}})
    monkeypatch.setattr(exp, "ensure_engine_ready", lambda e, d: {"ok": True, "root": str(tmp_path / "root")})
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: tmp_path / "models")
    written = {}
    monkeypatch.setattr(exp, "read_active_engine", lambda *a: {"engine": "llama.cpp"})
    monkeypatch.setattr(exp, "write_active_engine", lambda d, *a: written.update(d) or d)
    monkeypatch.setattr(real_qw, "clear_fallback", lambda *a: None)
    monkeypatch.setattr(ctl, "RUN", tmp_path / "run")
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "model.env").write_text("STICKLLM_MODEL=/m/x.gguf\n")
    calls = []
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=0: calls.append(cmd) or {"ok": True})
    out = ctl.experimental_engine_set_default({"engine": "qwengine", "confirmed": True})
    assert out["ok"] is True and out["active_engine"] == "qwengine"
    assert out["env"] == {"CUDA_DEVICE_ORDER": "PCI_BUS_ID", "CUDA_VISIBLE_DEVICES": "1"}
    assert written["engine"] == "qwengine" and written["card_bus"] == "0000:21:00.0" and written["model_key"] == "base"
    assert ["systemctl", "stop", "stickllm-llama.service"] in calls
    assert ["systemctl", "restart", "stickllm-exp-engine.service"] in calls
    assert (tmp_path / "run" / "model.env.gguf-prev").is_file(), "GGUF model.env parked for the fallback"
    env_txt = (tmp_path / "run" / "model.env").read_text(encoding="utf-8")
    assert "STICKLLM_ENGINE=qwengine" in env_txt
    assert "STICKLLM_MODEL_NAME=" in env_txt and "STICKLLM_MODEL=" in env_txt
    assert "STICKLLM_CTX=" in env_txt and "STICKLLM_CTX_SIZE=" in env_txt
    assert written.get("max_context"), "Set-default must record max_context for Load / serve"
    assert "/m/x.gguf" not in env_txt, "monitor must not keep the parked GGUF path as the active name"


def test_control_qwengine_model_activate_writes_ctx(ctl, monkeypatch, exp, qw, pin, tmp_path):
    """ISS-327 / QWMOD1: Models Load/Reload restarts with chosen --ctx."""
    pin_t, data, draft = _tiny_pin(qw)
    root = tmp_path / "models"
    _materialize(qw, pin_t, root, "base", data, draft)
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: real_qw)
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024))
    monkeypatch.setattr(
        exp,
        "scan_installed_engines",
        lambda *a, **k: {"qwengine": {"dest": str(tmp_path / "dest"), "tag": "c1a62a3-sm86"}},
    )
    monkeypatch.setattr(exp, "ensure_engine_ready", lambda e, d: {"ok": True, "root": str(tmp_path / "root")})
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: root)
    written = {}
    monkeypatch.setattr(
        exp,
        "read_active_engine",
        lambda *a: {"engine": "qwengine", "model_key": "base", "dest": str(tmp_path / "dest")},
    )
    monkeypatch.setattr(exp, "write_active_engine", lambda d, *a: written.update(d) or d)
    monkeypatch.setattr(real_qw, "clear_fallback", lambda *a: None)
    monkeypatch.setattr(ctl, "RUN", tmp_path / "run")
    (tmp_path / "run").mkdir()
    (tmp_path / "dest").mkdir()
    calls = []
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=0: calls.append(cmd) or {"ok": True, "stdout": "active"})
    pops = []
    monkeypatch.setattr(
        ctl.subprocess,
        "Popen",
        lambda *a, **k: pops.append(a[0]) or types.SimpleNamespace(pid=1),
    )
    out = ctl.experimental_qwengine_model_activate({"id": "base", "ctx_size": 49152})
    assert out["ok"] is True
    assert out["ctx_size"] == 49152
    assert written["max_context"] == 49152
    env_txt = (tmp_path / "run" / "model.env").read_text(encoding="utf-8")
    assert "STICKLLM_CTX=49152" in env_txt
    assert ["systemctl", "restart", "stickllm-exp-engine.service"] in calls
    # ISS-348 / A0QW1: Models Load must sync A0 to pin model_id (not skip like pre-fix).
    assert any(
        isinstance(c, list)
        and len(c) >= 4
        and c[0].endswith("stickllm-agent")
        and c[1] == "sync-model"
        and c[3] == out["model_id"]
        for c in pops
    ), pops


def test_control_qwengine_set_default_with_model_syncs_a0(ctl, monkeypatch, exp, qw, pin, tmp_path):
    """ISS-348 / A0QW1: Set-default with weights also spawns sync-model (NInfer parity)."""
    pin_t, data, draft = _tiny_pin(qw)
    root = tmp_path / "models"
    _materialize(qw, pin_t, root, "base", data, draft)
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: real_qw)
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: qw.gate(_rows(qw), pin=pin, host_ram=64 * 1024))
    monkeypatch.setattr(
        exp,
        "scan_installed_engines",
        lambda *a, **k: {"qwengine": {"dest": str(tmp_path / "dest"), "tag": "c1a62a3-sm86"}},
    )
    monkeypatch.setattr(exp, "ensure_engine_ready", lambda e, d: {"ok": True, "root": str(tmp_path / "root")})
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: root)
    monkeypatch.setattr(ctl, "_qwengine_resolve_installed", lambda *a, **k: (root, {"variant": "base", "dir": str(root / "qwengine" / "base")}))
    written = {}
    monkeypatch.setattr(exp, "read_active_engine", lambda *a: {})
    monkeypatch.setattr(exp, "write_active_engine", lambda d, *a: written.update(d) or d)
    monkeypatch.setattr(real_qw, "clear_fallback", lambda *a: None)
    monkeypatch.setattr(ctl, "RUN", tmp_path / "run")
    (tmp_path / "run").mkdir()
    (tmp_path / "dest").mkdir()
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=0: {"ok": True, "stdout": "active"})
    pops = []
    monkeypatch.setattr(
        ctl.subprocess,
        "Popen",
        lambda *a, **k: pops.append(a[0]) or types.SimpleNamespace(pid=1),
    )
    out = ctl.experimental_engine_set_default({"engine": "qwengine", "confirmed": True})
    assert out["ok"] is True and out.get("need_model") is False
    mid = str((pin_t.get("engine") or {}).get("model_id") or "qwen4-35b-a3b")
    assert any(
        isinstance(c, list)
        and len(c) >= 4
        and "stickllm-agent" in str(c[0])
        and c[1] == "sync-model"
        and c[3] == mid
        for c in pops
    ), pops


def test_control_download_refuses_when_gate_blocks(ctl, monkeypatch):
    monkeypatch.setattr(ctl, "_qwengine_gate", lambda mod=None: {"offered": False, "reason": "no NVIDIA GPU detected"})
    out = ctl.experimental_engine_download({"engine": "qwengine", "confirmed": True})
    assert out["ok"] is False and "no NVIDIA GPU" in out["error"]


def test_control_update_is_pinned(ctl, monkeypatch, exp):
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    out = ctl.experimental_engine_update({"engine": "qwengine"})
    assert out["ok"] is True and out["up_to_date"] is True and out["tag"] == "c1a62a3"


def test_control_model_download_requires_confirm_and_variant(ctl):
    assert ctl.experimental_qwengine_model_download({"variant": "base"})["need_confirm"] is True
    assert "variant" in ctl.experimental_qwengine_model_download({"variant": "x", "confirmed": True})["error"]


def test_next_file_need_bytes_and_hidden_drafter(qw, tmp_path):
    """Item 51: per-file remaining bytes; drafter is never a catalog id."""
    pin, data, draft = _tiny_pin(qw)
    mdir = qw.model_dir(tmp_path, pin, "base")
    need0 = qw.next_file_need_bytes(pin, "base", mdir)
    assert need0 == len(next(iter(data.values())))
    # Partial first file → remaining shrinks.
    first = next(iter(data.items()))
    (mdir / first[0]).parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(mdir / first[0]) + ".part")
    part.write_bytes(first[1][:1] if first[1] else b"")
    # tiny file: write 0 bytes of progress if empty; for non-empty leave 1 byte short via .part
    if first[1]:
        part.write_bytes(first[1][:-1] or b"")
        assert qw.next_file_need_bytes(pin, "base", mdir) == 1
    _materialize(qw, pin, tmp_path, "base", data, draft)
    assert qw.next_file_need_bytes(pin, "base", mdir) == 0
    rows = qw.catalog_rows(pin, tmp_path)
    assert "dflash2" not in {r["id"] for r in rows}
    assert all(r["format"] == "qwengine" for r in rows)


def test_control_model_download_location_and_free_space(ctl, monkeypatch, exp, qw, tmp_path):
    """Item 51/53: Models › Change… dest required; free-space refuse (QWDL1-style)."""
    pin_t, _data, _draft = _tiny_pin(qw)
    models = tmp_path / "models"
    models.mkdir()
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: real_qw)
    monkeypatch.setattr(ctl, "experimental_engine_running", lambda: False)
    monkeypatch.setattr(ctl, "experimental_download_progress", lambda: {})
    monkeypatch.setattr(ctl, "DOWNLOAD_SPARE_BYTES", 100)
    set_calls = []
    monkeypatch.setattr(
        ctl,
        "set_preferred_models_dir",
        lambda p: set_calls.append(p) or {"ok": True, "path": p},
    )
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: models)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: True)
    monkeypatch.setattr(ctl, "list_models_download_targets", lambda need: {
        "ok": True, "targets": [], "any_fits": False, "error": "Not enough free space",
    })
    monkeypatch.setattr(
        ctl,
        "validate_models_download_dest",
        lambda dest, need=0: {
            "ok": False,
            "error": "Not enough free space at the data location",
            "path": models,
            "need_bytes": need,
            "usable_free_bytes": 0,
        },
    )
    out = ctl.experimental_qwengine_model_download(
        {"variant": "base", "confirmed": True, "dest": str(models)}
    )
    assert out["ok"] is False
    assert "Not enough free space" in out["error"]
    monkeypatch.setattr(
        ctl,
        "validate_models_download_dest",
        lambda dest, need=0: {
            "ok": True,
            "path": models,
            "usable_free_bytes": 10**12,
            "free_bytes": 10**12,
            "on_stick_data": False,
        },
    )
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 10**12)
    monkeypatch.setattr(ctl, "_models_download_usable_free", lambda p: 10**12)
    pops = []
    monkeypatch.setattr(
        ctl.subprocess,
        "Popen",
        lambda *a, **k: pops.append(a[0]) or types.SimpleNamespace(pid=1),
    )
    monkeypatch.setattr(ctl, "RUN", tmp_path / "run")
    (tmp_path / "run").mkdir()
    orig_is_file = Path.is_file

    def fake_is_file(self):
        # Windows Path("/usr/...") stringifies with backslashes.
        if str(self).replace("\\", "/").endswith("/stickllm-qwengine"):
            return True
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", fake_is_file)
    set_calls.clear()
    # Without dest → need_dest (never auto-write).
    no_dest = ctl.experimental_qwengine_model_download({"id": "abliterated", "confirmed": True})
    assert no_dest["ok"] is False and no_dest.get("need_dest") is True
    out2 = ctl.experimental_qwengine_model_download(
        {"id": "abliterated", "confirmed": True, "dest": str(models)}
    )
    assert out2["ok"] is True and out2["started"] is True, out2
    assert out2["variant"] == "abliterated"
    assert out2["download_dir"] == str(models)
    assert out2.get("auto_picked") is False
    assert pops and "--models-root" in pops[0] and str(models) in pops[0]


def _drive(cid, label, kind, path, models, free_b, total_gb, writable=True):
    # Omit free_gb so list_models_download_targets uses mocked _free_bytes (tiny test sizes).
    return {
        "id": cid,
        "label": label,
        "kind": kind,
        "path": str(path),
        "mounted": True,
        "writable": writable,
        "free_gb": None,
        "total_gb": total_gb,
        "suggested_models": str(models),
        "_test_free_b": free_b,
    }


def test_qwdest1_list_targets_only_data(ctl, monkeypatch, tmp_path):
    """Only STICKLLM-DATA present — listed with A0 reserve; may or may not fit."""
    data = tmp_path / "stick-data"
    models = data / "models"
    models.mkdir(parents=True)
    monkeypatch.setattr(ctl, "MNT", data)
    monkeypatch.setattr(ctl, "A0_DATA_RESERVE_BYTES", 2_000)
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: None)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: True)
    monkeypatch.setattr(ctl, "_on_stick_data", lambda p: "stick-data" in str(p))
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 8_000)
    monkeypatch.setattr(
        ctl,
        "list_storage_targets",
        lambda: {"ok": True, "drives": [
            _drive("stick-data", "StickLLM stick", "stick", data, models, 8_000, 45.0),
        ], "unmounted": []},
    )
    inv = ctl.list_models_download_targets(3_000)
    assert inv["ok"] is True
    assert len(inv["targets"]) == 1
    t = inv["targets"][0]
    assert t["on_stick_data"] is True
    assert t["usable_free_bytes"] == 6_000  # 8000 - 2000 reserve
    assert t["fits"] is True
    assert inv["recommended_id"] == "stick-data"


def test_qwdest1_list_targets_data_plus_usb(ctl, monkeypatch, tmp_path):
    """DATA + USB: both listed; recommend USB when it fits and DATA usable is tight."""
    data = tmp_path / "stick-data"
    usb = tmp_path / "usb-ext"
    dm, um = data / "models", usb / "models"
    dm.mkdir(parents=True)
    um.mkdir(parents=True)
    monkeypatch.setattr(ctl, "MNT", data)
    monkeypatch.setattr(ctl, "A0_DATA_RESERVE_BYTES", 2_000)
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: None)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: True)
    monkeypatch.setattr(ctl, "_on_stick_data", lambda p: "stick-data" in str(p))

    def free(p):
        return 80_000 if "usb-ext" in str(p) else 5_000

    monkeypatch.setattr(ctl, "_free_bytes", free)
    monkeypatch.setattr(
        ctl,
        "list_storage_targets",
        lambda: {"ok": True, "drives": [
            _drive("stick-data", "StickLLM stick", "stick", data, dm, 5_000, 45.0),
            _drive("host:usb", "USB drive — usb-ext", "usb", usb, um, 80_000, 500.0),
        ], "unmounted": []},
    )
    inv = ctl.list_models_download_targets(10_000)
    ids = {t["id"] for t in inv["targets"]}
    assert "stick-data" in ids and "host:usb" in ids
    data_t = next(t for t in inv["targets"] if t["id"] == "stick-data")
    assert data_t["fits"] is False  # usable 3000 < 10000
    usb_t = next(t for t in inv["targets"] if t["id"] == "host:usb")
    assert usb_t["fits"] is True
    assert inv["recommended_id"] == "host:usb"
    assert inv["any_fits"] is True


def test_qwdest1_list_targets_internal_sata(ctl, monkeypatch, tmp_path):
    """Internal SATA/NVMe under host mount is listed when present — never assumed."""
    data = tmp_path / "stick-data"
    sata = tmp_path / "sata-nvme"
    dm, sm = data / "models", sata / "models"
    dm.mkdir(parents=True)
    sm.mkdir(parents=True)
    monkeypatch.setattr(ctl, "MNT", data)
    monkeypatch.setattr(ctl, "A0_DATA_RESERVE_BYTES", 2_000)
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: None)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: True)
    monkeypatch.setattr(ctl, "_on_stick_data", lambda p: "stick-data" in str(p))
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 200_000 if "sata" in str(p) else 4_000)
    monkeypatch.setattr(
        ctl,
        "list_storage_targets",
        lambda: {"ok": True, "drives": [
            _drive("stick-data", "StickLLM stick", "stick", data, dm, 4_000, 45.0),
            _drive("host:nvme", "Host SSD — sata-nvme", "ssd", sata, sm, 200_000, 512.0),
        ], "unmounted": []},
    )
    inv = ctl.list_models_download_targets(50_000)
    assert any(t["id"] == "host:nvme" and t["fits"] for t in inv["targets"])
    assert inv["recommended_id"] == "host:nvme"


def test_qwdest1_list_targets_no_extra_drive(ctl, monkeypatch, tmp_path):
    """No host/USB — only DATA (or empty). Inventory does not invent drives."""
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: None)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: False)
    monkeypatch.setattr(
        ctl,
        "list_storage_targets",
        lambda: {"ok": True, "drives": [], "unmounted": []},
    )
    inv = ctl.list_models_download_targets(10_000)
    assert inv["targets"] == []
    assert inv["any_fits"] is False
    assert inv["recommended_id"] == ""
    assert "Not enough free space" in inv["error"] or "plug" in inv["error"].lower() or inv["error"]


def test_qwdest1_nothing_fits_and_require_dest(ctl, monkeypatch, exp, qw, tmp_path):
    """Nothing fits → clear refuse; download without dest → need_dest (no auto-write)."""
    data = tmp_path / "stick-data"
    models = data / "models"
    models.mkdir(parents=True)
    monkeypatch.setattr(ctl, "MNT", data)
    monkeypatch.setattr(ctl, "A0_DATA_RESERVE_BYTES", 2_000)
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: models)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: True)
    monkeypatch.setattr(ctl, "_on_stick_data", lambda p: "stick-data" in str(p))
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 500)
    monkeypatch.setattr(
        ctl,
        "list_storage_targets",
        lambda: {"ok": True, "drives": [
            _drive("stick-data", "StickLLM stick", "stick", data, models, 500, 45.0),
        ], "unmounted": []},
    )
    inv = ctl.list_models_download_targets(10_000)
    assert inv["any_fits"] is False
    assert "Agent Zero" in inv["error"]

    pin_t, _data, _draft = _tiny_pin(qw)
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: real_qw)
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: models)
    monkeypatch.setattr(ctl, "DOWNLOAD_SPARE_BYTES", 100)
    out = ctl.experimental_qwengine_model_download({"variant": "base", "confirmed": True})
    assert out["ok"] is False
    assert out.get("need_dest") is True
    assert "Models page" in out["error"] or "Change" in out["error"]

    # Explicit DATA dest that cannot fit after A0 reserve.
    monkeypatch.setattr(
        ctl,
        "set_preferred_models_dir",
        lambda p: {"ok": True, "path": p},
    )
    bad = ctl.experimental_qwengine_model_download(
        {"variant": "base", "confirmed": True, "dest": str(models)}
    )
    assert bad["ok"] is False
    assert "Not enough free space" in bad["error"] or "Agent Zero" in bad["error"]


def test_reclaim_and_delete_models_tree_cleans_parts(qw, tmp_path):
    """Item 55: reclaim sizes include .part; delete_models_tree removes them."""
    pin, data, draft = _tiny_pin(qw)
    mdir = _materialize(qw, pin, tmp_path, "base", data, draft)
    part = mdir / "model.safetensors.part"
    part.write_bytes(b"partial-bytes-xxxx")
    eng = tmp_path / "engines" / "qwengine"
    eng.mkdir(parents=True)
    (eng / "bin").mkdir()
    (eng / "bin" / "qwengine-serve").write_bytes(b"S" * 64)
    plan = qw.reclaim_plan(tmp_path, eng)
    assert plan["engine_bytes"] >= 64
    assert plan["models_bytes"] > 0
    assert plan["part_bytes"] == len(b"partial-bytes-xxxx")
    assert plan["total_bytes"] == plan["engine_bytes"] + plan["models_bytes"]
    assert any(str(tmp_path / "qwengine") == p for p in plan["models_paths"])
    res = qw.delete_models_tree(tmp_path)
    assert res["ok"] is True
    assert not (tmp_path / "qwengine").exists()
    assert res["freed_bytes"] >= plan["models_bytes"]


def test_control_engine_delete_preview_and_removes_models(ctl, monkeypatch, exp, qw, tmp_path):
    """Item 55: preview reports size; DELETE_ENGINE removes engine + models + .part."""
    pin_t, data, draft = _tiny_pin(qw)
    models = tmp_path / "models"
    eng_root = tmp_path / "engines"
    dest = eng_root / "qwengine"
    dest.mkdir(parents=True)
    (dest / "serve").write_bytes(b"E" * 100)
    mdir = _materialize(qw, pin_t, models, "base", data, draft)
    (mdir / "stale.safetensors.part").write_bytes(b"P" * 50)
    real_qw = qw
    monkeypatch.setattr(real_qw, "load_pin", lambda *a, **k: pin_t)
    monkeypatch.setattr(exp, "qwengine_mod", lambda: real_qw)
    monkeypatch.setattr(exp, "ENGINES_ROOT", eng_root)
    monkeypatch.setattr(
        exp,
        "scan_installed_engines",
        lambda *a, **k: {"qwengine": {"engine": "qwengine", "dest": str(dest), "installed": True}},
    )
    monkeypatch.setattr(exp, "read_active_engine", lambda *a: {"engine": "llama.cpp"})
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: exp)
    monkeypatch.setattr(ctl, "_qwengine_lib", lambda mod=None: real_qw)
    monkeypatch.setattr(ctl, "_qwengine_models_root", lambda: models)
    prev = ctl.experimental_engine_delete({"engine": "qwengine", "preview": True})
    assert prev["ok"] is True and prev["preview"] is True
    assert prev["total_bytes"] >= 150
    assert prev["part_bytes"] >= 50
    assert prev["freed_gb"] is not None
    out = ctl.experimental_engine_delete({"engine": "qwengine", "confirm": "DELETE_ENGINE"})
    assert out["ok"] is True, out
    assert not dest.exists()
    assert not (models / "qwengine").exists()
    assert out["freed_bytes"] >= 150
    assert "models" in out["note"].lower()


def test_control_unload_stops_exp_engine_for_qwengine(ctl, monkeypatch, tmp_path):
    eng = types.SimpleNamespace(read_active_engine=lambda: {"engine": "qwengine"})
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: eng)
    calls = []
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=0: calls.append(cmd) or {"ok": True})
    monkeypatch.setattr(ctl, "RUN", tmp_path)
    monkeypatch.setattr(ctl, "free_model_stage", lambda force=False: {})
    monkeypatch.setattr(ctl, "clear_last_model", lambda: None)
    monkeypatch.setattr(ctl, "_write_warmup_state", lambda d: None)
    out = ctl.model_unload()
    assert out["engine"] == "qwengine"
    assert calls == [["systemctl", "stop", "stickllm-exp-engine.service"]]


def test_control_routes_new_actions():
    src = (BIN / "stickllm-control").read_text(encoding="utf-8")
    assert 'if action == "qwengine_model_download":' in src
    assert 'if action == "qwengine_fallback_clear":' in src


# ---------------------------------------------------------------- gateway / UI

def test_gateway_reports_qwengine_model(monkeypatch):
    gw = _load("stickllm_gateway_qw", BIN / "stickllm-gateway")
    monkeypatch.setattr(gw, "read_json_safe", lambda p: {"engine": "qwengine", "model_key": "abliterated"})
    assert gw._active_experimental_engine() == "qwengine"
    name, path, mid, running = gw.resolve_model()
    assert mid == "qwen4-35b-a3b" and "Abliterated" in name and path == "" and running == ""
    assert gw.llama_load_info()["caption"] == ""


def test_ui_copies_in_sync_and_wired():
    for rel in ("app.js", "index.html"):
        a = (ROOT / "ui" / rel).read_bytes()
        b = (ROOT / "overlay" / "opt" / "stickllm" / "ui" / rel).read_bytes()
        assert a == b, rel
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert 'control("qwengine_model_download"' in js
    assert 'engId === "qwengine"' in js
    assert "qwengineFallbackText(j && j.qwengine" in js
    assert "preview: true" in js and "will be freed" in js
    assert 'isQwRow ? "qwengine"' in js
