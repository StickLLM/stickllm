"""Item 39 / DRVGATE1 + item 37 / DRV1: kiosk self-test HW-10 (running NVIDIA driver + CUDA = build
manifest; skip without an NVIDIA GPU) and HW-11 (shipped libcudart = the manifest's CUDA 13.x).
The real proof needs a stick; these tests pin the commands and the judging."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools/selftest/run-selftest.py"
YAML = ROOT / "docs/NEW-STICK-SELFTEST.yaml"
GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")


@pytest.fixture(scope="module")
def rs():
    spec = importlib.util.spec_from_file_location("run_selftest_drv", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(RUNNER.parent))
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def checks(rs):
    doc = rs.load_yaml(str(YAML))
    return {c["id"]: c for c in doc["checks"]}, doc["acceptance_map"]


PIN_ENV = ("nvidia_driver_version=620.85.02\nnvidia_driver_module_type=proprietary\n"
           "nvidia_driver_sha256=7e4d8a1e690ca3d4b9bd5650d19450b864ef970eb4d0a8b3a74dfcb84395e534\n"
           "nvidia_driver_url=https://download.nvidia.com/XFree86/Linux-x86_64/620.85.02/NVIDIA-Linux-x86_64-620.85.02.run\n"
           "nvidia_driver_branch=R620\ncuda_driver_api=13.5\ncuda_runtime_version=13.5.1\nstrata_cuda12_min_driver=575.51\n")
MAN = "man_driver=620.85.02\nman_cuda_api=13.5\n"


def test_yaml_has_hw10_hw11_in_acceptance_a(checks):
    by_id, acc = checks
    for cid in ("HW-10", "HW-11"):
        c = by_id[cid]
        assert c["automated"] == "yes" and c["acceptance"] == ["A"], cid
        assert "/etc/stickllm/build-manifest.json" in c["cmd"]
        assert "Not proven on a stick yet" in c["notes"]
        assert cid in acc["A"]["checks"]
    assert "nvidia-smi --query-gpu=driver_version" in by_id["HW-10"]["cmd"]
    assert "CUDA Version" in by_id["HW-10"]["cmd"] and "NO_NVIDIA_GPU" in by_id["HW-10"]["cmd"]
    assert "/opt/stickllm/lib/libcudart.so.*" in by_id["HW-11"]["cmd"]
    assert "/opt/stickllm/lib/cuda-runtime.env" in by_id["HW-11"]["cmd"]


def test_new_checks_are_not_skipped_by_policy(rs, checks):
    by_id, _ = checks
    assert rs.skip_reason(by_id["HW-10"]) is None and rs.skip_reason(by_id["HW-11"]) is None
    assert rs.strip_comment(by_id["HW-10"]["cmd"]) == by_id["HW-10"]["cmd"]


def test_hw10_pass_on_matching_nvidia_box(rs):
    out = PIN_ENV + MAN + "smi_driver=620.85.02\nsmi_cuda=13.5\n"
    assert rs.judge("HW-10", 0, out, "", {}) == ("PASS", "driver 620.85.02 CUDA 13.5")


def test_hw10_skips_on_amd_only_box(rs):
    res, note = rs.judge("HW-10", 0, PIN_ENV + MAN + "NO_NVIDIA_GPU\n", "", {})
    assert res == "SKIP" and "no NVIDIA GPU" in note and "620.85.02" in note


@pytest.mark.parametrize("smi,needle", [
    ("smi_driver=575.57.08\nsmi_cuda=12.9\n", "nvidia-smi driver 575.57.08 != manifest 620.85.02"),
    ("smi_driver=620.85.02\nsmi_cuda=13.4\n", "nvidia-smi CUDA 13.4 != manifest 13.5"),
    ("smi_driver=\nsmi_cuda=\n", "nvidia-smi driver ? != manifest"),
])
def test_hw10_fails_on_mismatch(rs, smi, needle):
    res, note = rs.judge("HW-10", 0, PIN_ENV + MAN + smi, "", {})
    assert res == "FAIL" and needle in note


def test_hw10_fails_when_image_has_no_manifest(rs):
    res, note = rs.judge("HW-10", 1, PIN_ENV + "Traceback ... FileNotFoundError\nsmi_driver=620.85.02\n", "", {})
    assert res == "FAIL" and "build-manifest.json" in note


def test_hw10_fails_when_pin_env_disagrees(rs):
    out = PIN_ENV.replace("nvidia_driver_version=620.85.02", "nvidia_driver_version=620.73.04") + MAN + \
        "smi_driver=620.85.02\nsmi_cuda=13.5\n"
    res, note = rs.judge("HW-10", 0, out, "", {})
    assert res == "FAIL" and "pin.env driver 620.73.04" in note


HW11_OK = ("libcudart.so.13\nlibcudart.so.13.5.76\n"
           "cuda_runtime_version=13.5.1\ncuda_devel_image=nvidia/cuda:13.5.1-devel-ubuntu22.04@sha256:45a7\n"
           "libcudart=libcudart.so.13.5.76\nllama_cpp_tag=master\n"
           "cuda_runtime_version=13.5.1\nman_cuda_rt=13.5.1\n")


def test_hw11_pass(rs):
    assert rs.judge("HW-11", 0, HW11_OK, "", {}) == ("PASS", "CUDA runtime 13.5.1 (libcudart.so.13.5.76)")


@pytest.mark.parametrize("change,needle", [
    (lambda o: o.replace("libcudart.so.13\nlibcudart.so.13.5.76\n", "libcudart.so.12\nlibcudart.so.12.4.127\n"), "no libcudart.so.13"),
    (lambda o: "libcudart.so.12.4.127\n" + o, "other CUDA runtime shipped: libcudart.so.12.4.127"),
    (lambda o: o.replace("cuda_runtime_version=13.5.1\ncuda_devel", "cuda_runtime_version=12.4.1\ncuda_devel"), "stamp/pin.env CUDA 12.4.1"),
    (lambda o: o.replace("cuda_runtime_version=13.5.1\nman_", "cuda_runtime_version=13.4.0\nman_"), "disagree"),
    (lambda o: o.replace("man_cuda_rt=13.5.1\n", ""), "build-manifest.json"),
])
def test_hw11_fails(rs, change, needle):
    res, note = rs.judge("HW-11", 0, change(HW11_OK), "", {})
    assert res == "FAIL" and needle in note, note


def test_env_lines_first_value_wins(rs):
    assert rs.env_lines("a=1\na=2\nnot a pair\nb==x\n") == {"a": "1", "b": "=x"}


# --- run the real YAML commands against a fake root (stand-in for the stick) ------------------

bash_exe = str(GIT_BASH) if sys.platform == "win32" and GIT_BASH.is_file() else shutil.which("bash")


def _bp(p: Path) -> str:
    s = str(p.resolve())
    if sys.platform == "win32" and s[1:2] == ":":
        return "/" + s[0].lower() + s[2:].replace("\\", "/")
    return s


def _fake_stick(tmp_path, *, gpu=True, smi_driver="620.85.02", smi_cuda="13.5"):
    (tmp_path / "share").mkdir()
    (tmp_path / "share" / "nvidia-driver.pin.env").write_text(PIN_ENV, encoding="utf-8", newline="\n")
    man = {"nvidia": {"driver_version": "620.85.02", "cuda_driver_api": "13.5", "cuda_runtime": "13.5.1"}}
    (tmp_path / "build-manifest.json").write_text(json.dumps(man), encoding="utf-8")
    lib = tmp_path / "lib"
    lib.mkdir()
    for f in ("libcudart.so.13", "libcudart.so.13.5.76"):
        (lib / f).write_bytes(b"elf")
    (lib / "cuda-runtime.env").write_text("cuda_runtime_version=13.5.1\nlibcudart=libcudart.so.13.5.76\n",
                                          encoding="utf-8", newline="\n")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    smi = ("#!/bin/sh\n"
           + ("" if gpu else "exit 9\n")
           + 'case "$1" in -L) echo "GPU 0: NVIDIA GeForce RTX 3090";; '
           + f'--query-gpu=*) echo "{smi_driver}";; '
           + f'*) echo "| NVIDIA-SMI {smi_driver}  Driver Version: {smi_driver}  CUDA Version: {smi_cuda}  |";; esac\n')
    (bin_ / "nvidia-smi").write_text(smi, encoding="utf-8", newline="\n")
    py = bin_ / "python3"
    py.write_text(f'#!/bin/sh\nexec "{_bp(Path(sys.executable))}" "$@"\n', encoding="utf-8", newline="\n")
    return bin_


def _fp(p: Path) -> str:
    """File path both bash and python3 open (C:/x on Windows; the fake python3 is Windows Python)."""
    return str(p.resolve()).replace("\\", "/")


def _run(cmd, tmp_path, bin_):
    cmd = (cmd.replace("/usr/share/stickllm/nvidia-driver.pin.env", _fp(tmp_path / "share" / "nvidia-driver.pin.env"))
              .replace("/etc/stickllm/build-manifest.json", _fp(tmp_path / "build-manifest.json"))
              .replace("/opt/stickllm/lib/", _fp(tmp_path / "lib") + "/"))
    r = subprocess.run([bash_exe, "-c", f"export PATH='{_bp(bin_)}':\"$PATH\"; {cmd}"],
                       capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


@pytest.mark.skipif(bash_exe is None, reason="needs bash")
@pytest.mark.parametrize("gpu,smi_driver,want", [(True, "620.85.02", "PASS"), (False, "620.85.02", "SKIP"),
                                                 (True, "575.57.08", "FAIL")])
def test_hw10_command_end_to_end(rs, checks, tmp_path, gpu, smi_driver, want):
    bin_ = _fake_stick(tmp_path, gpu=gpu, smi_driver=smi_driver)
    rc, out, err = _run(checks[0]["HW-10"]["cmd"], tmp_path, bin_)
    assert rs.judge("HW-10", rc, out, err, {})[0] == want, out + err


@pytest.mark.skipif(bash_exe is None, reason="needs bash")
def test_hw11_command_end_to_end(rs, checks, tmp_path):
    bin_ = _fake_stick(tmp_path)
    rc, out, err = _run(checks[0]["HW-11"]["cmd"], tmp_path, bin_)
    assert rs.judge("HW-11", rc, out, err, {}) == ("PASS", "CUDA runtime 13.5.1 (libcudart.so.13.5.76)"), out + err
    (tmp_path / "lib" / "libcudart.so.12.4.127").write_bytes(b"old")
    rc, out, err = _run(checks[0]["HW-11"]["cmd"], tmp_path, bin_)
    assert rs.judge("HW-11", rc, out, err, {})[0] == "FAIL"
