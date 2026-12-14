"""Item 39 / DRVGATE1: after the bake, the squashfs must carry the pinned NVIDIA driver and CUDA
runtime, and bake-report.json records them next to the IMG/ISO SHA-256."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "live-build" / "nvidia-driver.pin"
IMG_SHA = "a" * 64
ISO_SHA = "b" * 64


@pytest.fixture(scope="module")
def S():
    spec = importlib.util.spec_from_file_location("check_nvidia_stamp", ROOT / "scripts" / "check-nvidia-stamp.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def pin(S):
    return S.parse_env(PIN.read_text(encoding="utf-8"))


def _good(pin):
    pin_env = {"nvidia_driver_version": pin["VERSION"], "nvidia_driver_branch": pin["DRIVER_BRANCH"],
               "nvidia_driver_module_type": "proprietary", "cuda_driver_api": pin["CUDA_DRIVER_API"],
               "cuda_runtime_version": pin["CUDA_RUNTIME"]}
    manifest = {"version": "0.8.27", "kind": "release", "commit": "abc1234", "build_time": "2026-12-11T15:00:00Z",
                "nvidia": {"driver_version": pin["VERSION"], "cuda_runtime": pin["CUDA_RUNTIME"], "gate": "pass",
                           "status": "current", "latest_production_branch": pin["VERSION"],
                           "latest_source": "nvidia-api", "allow_old_driver_reason": ""}}
    cuda = {"cuda_runtime_version": pin["CUDA_RUNTIME"], "libcudart": "libcudart.so.13.5.76"}
    libs = [f"libcuda.so.{pin['VERSION']}", "libcuda.so.1", "libcudart.so.13", "libcudart.so.13.5.76"]
    return pin_env, manifest, cuda, libs


def test_matching_image_passes(S, pin):
    assert S.verdict(pin, *_good(pin)) == []


@pytest.mark.parametrize("mutate,needle", [
    (lambda e, m, c, l: e.update(nvidia_driver_version="575.57.08"), "driver 575.57.08 != pin 620.85.02"),
    (lambda e, m, c, l: e.update(cuda_runtime_version="12.4.1"), "CUDA runtime 12.4.1 != pin 13.5.1"),
    (lambda e, m, c, l: e.update(cuda_driver_api="12.9"), "CUDA driver API 12.9 != pin 13.5"),
    (lambda e, m, c, l: e.clear(), "nvidia-driver.pin.env is missing"),
    (lambda e, m, c, l: m.pop("nvidia"), "no 'nvidia' record"),
    (lambda e, m, c, l: m["nvidia"].update(driver_version="620.73.04"), "driver 620.73.04 != pin"),
    (lambda e, m, c, l: m["nvidia"].update(gate="fail"), "driver gate='fail'"),
    (lambda e, m, c, l: c.update(cuda_runtime_version="12.4.1"), "cuda-runtime.env CUDA 12.4.1"),
    (lambda e, m, c, l: c.clear(), "cuda-runtime.env CUDA missing"),
    (lambda e, m, c, l: l.remove("libcuda.so.620.85.02"), "libcuda.so.620.85.02 not in the squashfs"),
    (lambda e, m, c, l: [l.remove(x) for x in ("libcudart.so.13", "libcudart.so.13.5.76")], "no libcudart.so.13"),
    (lambda e, m, c, l: l.append("libcudart.so.12.4.127"), "older CUDA runtime still shipped"),
])
def test_mismatches_fail(S, pin, mutate, needle):
    e, m, c, l = _good(pin)
    mutate(e, m, c, l)
    bad = S.verdict(pin, e, m, c, l)
    assert any(needle in b for b in bad), bad


def test_missing_manifest_fails(S, pin):
    e, _m, c, l = _good(pin)
    assert any("build-manifest.json is missing" in b for b in S.verdict(pin, e, None, c, l))


def test_parse_sums_binary_and_text_modes(S):
    text = f"{IMG_SHA} *StickLLM-v0.8.27.img\n{ISO_SHA}  StickLLM-v0.8.27-ab-source.iso\njunk\n"
    assert S.parse_sums(text) == {"StickLLM-v0.8.27.img": IMG_SHA, "StickLLM-v0.8.27-ab-source.iso": ISO_SHA}


def test_report_has_driver_next_to_img_hash(S, pin):
    e, m, c, l = _good(pin)
    sums = {"StickLLM-v0.8.27.img": IMG_SHA, "StickLLM-v0.8.27-ab-source.iso": ISO_SHA}
    rep = S.build_report(pin, e, m, c, [], sums, now=dt.datetime(2026, 12, 11, 20, 0, tzinfo=dt.timezone.utc))
    assert rep["artifacts"][0] == {"name": "StickLLM-v0.8.27-ab-source.iso", "sha256": ISO_SHA}
    assert {"name": "StickLLM-v0.8.27.img", "sha256": IMG_SHA} in rep["artifacts"]
    nv = rep["nvidia"]
    assert nv["driver_version"] == "620.85.02" and nv["cuda_runtime"] == "13.5.1"
    assert nv["llama_cuda_runtime"] == "13.5.1" and nv["libcudart"] == "libcudart.so.13.5.76"
    assert nv["freshness"] == "current" and nv["gate"] == "pass"
    assert rep["stamp_check"] == "pass" and rep["checked_at"] == "2026-12-11T20:00:00Z"
    assert rep["version"] == "0.8.27" and rep["kind"] == "release"


def test_main_writes_report_and_fails_on_mismatch(S, pin, tmp_path, monkeypatch, capsys):
    sq = tmp_path / "filesystem.squashfs"
    sq.write_bytes(b"x")
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(f"{IMG_SHA} *StickLLM-v0.8.27.img\n", encoding="utf-8")
    report = tmp_path / "bake-report.json"
    monkeypatch.setattr(S, "read_squashfs", lambda p: _good(pin))
    assert S.main(["--squashfs", str(sq), "--sums", str(sums), "--report", str(report)]) == 0
    rep = json.loads(report.read_text(encoding="utf-8"))
    assert rep["stamp_check"] == "pass" and rep["artifacts"] == [{"name": "StickLLM-v0.8.27.img", "sha256": IMG_SHA}]
    out = capsys.readouterr().out
    assert f"StickLLM-v0.8.27.img sha256={IMG_SHA}" in out and "driver=620.85.02" in out and "PASS" in out

    def stale(p):
        e, m, c, l = _good(pin)
        e["nvidia_driver_version"] = "575.57.08"
        return e, m, c, l

    monkeypatch.setattr(S, "read_squashfs", stale)
    assert S.main(["--squashfs", str(sq), "--report", str(report)]) == 1
    rep = json.loads(report.read_text(encoding="utf-8"))
    assert rep["stamp_check"] == "fail" and rep["problems"]


def _seven_available():
    import shutil
    return bool(shutil.which("7z")) or Path(r"C:\Program Files\7-Zip\7z.exe").is_file()


@pytest.mark.skipif(not _seven_available(), reason="needs 7-Zip")
def test_real_7z_extract_and_listing(S, pin, tmp_path):
    """Same 7z calls as on a real squashfs, on a zip holding the image paths."""
    import zipfile

    e, m, c, _l = _good(pin)
    arc = tmp_path / "image.squashfs"
    with zipfile.ZipFile(arc, "w") as z:
        z.writestr(S.PIN_ENV_REL, "".join(f"{k}={v}\n" for k, v in e.items()))
        z.writestr(S.MANIFEST_REL, json.dumps(m))
        z.writestr(S.CUDA_STAMP_REL, "".join(f"{k}={v}\n" for k, v in c.items()))
        z.writestr("opt/stickllm/lib/libcudart.so.13.5.76", b"elf")
        z.writestr("opt/stickllm/lib/libcudart.so.13", b"elf")
        z.writestr(f"usr/lib/x86_64-linux-gnu/libcuda.so.{pin['VERSION']}", b"elf")
        z.writestr("usr/lib/x86_64-linux-gnu/libcuda.so.1", b"elf")
    pin_env, manifest, cuda, libs = S.read_squashfs(arc)
    assert pin_env["nvidia_driver_version"] == "620.85.02"
    assert manifest["nvidia"]["gate"] == "pass" and cuda["cuda_runtime_version"] == "13.5.1"
    assert "libcuda.so.620.85.02" in libs and "libcudart.so.13.5.76" in libs
    assert S.verdict(pin, pin_env, manifest, cuda, libs) == []


def test_main_fails_cleanly_when_squashfs_unreadable(S, tmp_path, capsys):
    assert S.main(["--squashfs", str(tmp_path / "missing.squashfs")]) == 1
    assert "NVIDIA_STAMP_CHECK FAIL" in capsys.readouterr().err
