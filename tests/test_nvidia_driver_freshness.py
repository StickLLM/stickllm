"""Item 39 / DRVGATE1: build.sh refuses a pinned NVIDIA driver behind NVIDIA's latest Linux
production branch unless --allow-old-driver "<reason>"; the lookup works offline from a saved
NVIDIA response and fails safe when NVIDIA cannot be reached. Item 37 / DRV1: the pin is R620 +
CUDA 13.x and the llama build takes its CUDA toolkit from the pin."""
from __future__ import annotations

import copy
import datetime as dt
import http.server
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "nvidia-pb-lookup-2026-12-11.json"
PIN = ROOT / "live-build" / "nvidia-driver.pin"
BUILD = ROOT / "scripts" / "build.sh"
LIVE = ROOT / "scripts" / "lib" / "docker-build-live.sh"
LLAMA = ROOT / "scripts" / "build-llama-server.sh"
LLAMA_IN = ROOT / "scripts" / "lib" / "docker-build-llama.sh"
SMOKE = ROOT / "scripts" / "lib" / "smoke-iso-verify.sh"
GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")


@pytest.fixture(scope="module")
def F():
    spec = importlib.util.spec_from_file_location("nvidia_driver_freshness", ROOT / "scripts/lib/nvidia_driver_freshness.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def pin(F):
    return F.read_pin(PIN)


def _doc():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _with_newer(doc, version="620.92.01"):
    d = copy.deepcopy(doc)
    d["IDS"].insert(0, {"downloadInfo": {
        "DisplayVersion": version, "Version": version.rsplit(".", 1)[0], "IsBeta": "0", "IsRecommended": "1",
        "IsFeaturePreview": "0", "ReleaseDateTime": "Tue Jan 05, 2027",
        "DownloadURL": f"https://us.download.nvidia.com/XFree86/Linux-x86_64/{version}/NVIDIA-Linux-x86_64-{version}.run",
    }})
    d["Success"] = str(int(d["Success"]) + 1)
    return d


def _write(tmp_path, doc, name="lookup.json"):
    p = tmp_path / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return str(p)


# --- parsing NVIDIA's lookup ---------------------------------------------------------------

def test_fixture_latest_production_branch_is_620_85_02(F):
    latest = F.latest_from_lookup(_doc())
    assert latest["version"] == "620.85.02"
    assert latest["released"] == "Tue Dec 01, 2026"
    assert latest["download_url"].endswith("/620.85.02/NVIDIA-Linux-x86_64-620.85.02.run")


def test_new_feature_branch_and_beta_are_not_production(F):
    doc = _doc()
    nfb = [i for i in doc["IDS"] if i["downloadInfo"]["IsFeaturePreview"] == "1"]
    assert nfb, "fixture must hold New Feature Branch rows (615.x / 610.x)"
    d = _with_newer(doc, "630.10.01")
    d["IDS"][0]["downloadInfo"]["IsFeaturePreview"] = "1"
    d["IDS"][0]["downloadInfo"]["IsRecommended"] = "0"
    assert F.latest_from_lookup(d)["version"] == "620.85.02"
    d["IDS"][0]["downloadInfo"].update(IsFeaturePreview="0", IsRecommended="1", IsBeta="1")
    assert F.latest_from_lookup(d)["version"] == "620.85.02"


def test_blank_display_version_falls_back_to_download_url(F):
    d = _with_newer(_doc(), "620.99.03")
    d["IDS"][0]["downloadInfo"]["DisplayVersion"] = ""
    d["IDS"][0]["downloadInfo"]["Version"] = "620.99"
    assert F.latest_from_lookup(d)["version"] == "620.99.03"


def test_versions_compare_numerically_not_as_text(F):
    d = _with_newer(_doc(), "620.100.01")
    assert F.latest_from_lookup(d)["version"] == "620.100.01"


@pytest.mark.parametrize("doc", [{}, {"Success": "0", "IDS": []}, {"Success": "1", "IDS": []}, [], "x"])
def test_empty_or_odd_lookup_is_an_error_not_a_guess(F, doc):
    with pytest.raises(F.LookupError_):
        F.latest_from_lookup(doc)


# --- verdict ---------------------------------------------------------------------------------

def test_current_pin_passes_against_fixture(F, pin, tmp_path):
    rec = F.evaluate(pin, fixture=str(FIXTURE))
    assert rec["status"] == "current" and rec["gate"] == "pass" and rec["errors"] == []
    assert rec["latest_production_branch"] == "620.85.02"
    assert rec["latest_source"] == f"fixture:{FIXTURE}"
    assert rec["driver_version"] == "620.85.02" and rec["cuda_runtime"] == "13.5.1"


def test_behind_fails_with_clear_message(F, pin, tmp_path):
    rec = F.evaluate(pin, fixture=_write(tmp_path, _with_newer(_doc())))
    assert rec["status"] == "behind" and rec["gate"] == "fail"
    msg = " ".join(rec["errors"])
    assert "620.85.02 is behind" in msg and "620.92.01" in msg and "--allow-old-driver" in msg


def test_behind_with_reason_passes_and_records_reason(F, pin, tmp_path):
    reason = "620.92 regresses RTX 3090 suspend in the lab"
    rec = F.evaluate(pin, reason=reason, fixture=_write(tmp_path, _with_newer(_doc())))
    assert rec["gate"] == "pass-with-reason" and rec["status"] == "behind"
    assert rec["allow_old_driver_reason"] == reason


def test_short_reason_is_refused_and_not_recorded(F, pin, tmp_path):
    rec = F.evaluate(pin, reason="ok", fixture=_write(tmp_path, _with_newer(_doc())))
    assert rec["gate"] == "fail" and rec["allow_old_driver_reason"] == ""
    assert any("too short" in e for e in rec["errors"])


def test_ahead_of_production_branch_passes(F, pin, tmp_path):
    p = dict(pin, VERSION="620.90.01", URL=pin["URL"].replace("620.85.02", "620.90.01"))
    assert F.evaluate(p, fixture=str(FIXTURE))["status"] == "ahead"


def test_old_575_pin_is_behind(F, pin):
    p = dict(pin, VERSION="575.57.08", DRIVER_BRANCH="R575",
             URL="https://download.nvidia.com/XFree86/Linux-x86_64/575.57.08/NVIDIA-Linux-x86_64-575.57.08.run")
    rec = F.evaluate(p, fixture=str(FIXTURE))
    assert rec["status"] == "behind" and rec["gate"] == "fail"


# --- unreachable lookup fails safe -----------------------------------------------------------

def test_unreachable_nvidia_fails_safe(F, pin):
    rec = F.evaluate(pin, url="http://127.0.0.1:9/unreachable")
    assert rec["status"] == "unknown" and rec["gate"] == "fail"
    msg = " ".join(rec["errors"])
    assert "could not determine NVIDIA's latest production-branch" in msg
    assert "STICKLLM_NVIDIA_PB_FIXTURE" in msg and "--allow-old-driver" in msg
    assert rec["lookup_error"]


def test_unreachable_with_reason_passes_but_is_marked_unknown(F, pin):
    rec = F.evaluate(pin, reason="offline lab bake at the bench", url="http://127.0.0.1:9/unreachable")
    assert rec["gate"] == "pass-with-reason" and rec["status"] == "unknown"


def test_unreadable_fixture_fails_safe(F, pin, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    rec = F.evaluate(pin, fixture=str(bad))
    assert rec["gate"] == "fail" and "unreadable" in rec["lookup_error"]


def test_env_fixture_override(F, pin, monkeypatch):
    monkeypatch.setenv("STICKLLM_NVIDIA_PB_FIXTURE", str(FIXTURE))
    rec = F.evaluate(pin)
    assert rec["gate"] == "pass" and rec["latest_source"].startswith("fixture:")


@pytest.fixture()
def http_server():
    payload = {"body": b""}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload["body"])

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv, payload
    srv.shutdown()


def test_lookup_over_http_from_local_server(F, pin, http_server, monkeypatch):
    srv, payload = http_server
    payload["body"] = json.dumps(_with_newer(_doc())).encode()
    url = f"http://127.0.0.1:{srv.server_port}/AjaxDriverService.php?func=DriverManualLookup"
    monkeypatch.setenv("STICKLLM_NVIDIA_PB_URL", url)
    rec = F.evaluate(pin)
    assert rec["status"] == "behind" and rec["latest_production_branch"] == "620.92.01"
    assert rec["latest_source"] == f"url:{url}"


def test_default_url_is_nvidias_driver_lookup(F):
    assert F.NVIDIA_PB_URL.startswith("https://gfwsl.geforce.com/services_toolkit/services/com/nvidia/services/AjaxDriverService.php")
    assert "osID=12" in F.NVIDIA_PB_URL and "func=DriverManualLookup" in F.NVIDIA_PB_URL


# --- pin consistency (always enforced, --allow-old-driver cannot skip it) --------------------

def test_committed_pin_is_consistent(F, pin):
    assert F.pin_problems(pin) == []


@pytest.mark.parametrize("change,needle", [
    ({"CUDA_RUNTIME": "12.9.1", "CUDA_DEVEL_IMAGE": "nvidia/cuda:12.9.1-devel-ubuntu22.04", "CUDA_DRIVER_API": "12.9"}, "not CUDA 13.x"),
    ({"DRIVER_BRANCH": "R595"}, "is not the branch of driver"),
    ({"CUDA_DRIVER_API": "13.4"}, "does not match the driver's CUDA"),
    ({"CUDA_DEVEL_IMAGE": "nvidia/cuda:13.4.0-devel-ubuntu22.04"}, "tag is not CUDA_RUNTIME"),
    ({"SHA256": "abc"}, "SHA256 is not 64"),
    ({"URL": "https://download.nvidia.com/x.run"}, "URL does not name VERSION"),
    ({"CUDA_DEVEL_IMAGE_DIGEST": "latest"}, "DIGEST"),
])
def test_inconsistent_pin_fails_even_with_reason(F, pin, change, needle):
    rec = F.evaluate(dict(pin, **change), reason="lab experiment on purpose", fixture=str(FIXTURE))
    assert rec["gate"] == "fail"
    assert any(needle in e for e in rec["errors"]), rec["errors"]


# --- stable policy used by Update Admin ------------------------------------------------------

def _rec(**kw):
    base = {"driver_version": "620.85.02", "cuda_runtime": "13.5.1", "gate": "pass", "status": "current",
            "latest_production_branch": "620.85.02", "latest_source": "nvidia-api", "allow_old_driver_reason": ""}
    base.update(kw)
    return base


def test_stable_problem(F):
    assert F.stable_problem(_rec()) == ""
    assert "no NVIDIA driver record" in F.stable_problem(None)
    assert "gate did not pass" in F.stable_problem(_rec(gate="fail"))
    assert "behind" in F.stable_problem(_rec(status="behind", latest_production_branch="620.92.01"))
    assert F.stable_problem(_rec(status="behind", allow_old_driver_reason="Pascal cards in the field", gate="pass-with-reason")) == ""
    assert "not NVIDIA's live lookup" in F.stable_problem(_rec(latest_source="fixture:x.json"))
    assert F.stable_problem(_rec(latest_source="fixture:x.json", allow_old_driver_reason="offline bake, checked by hand")) == ""
    assert "unknown" in F.stable_problem(_rec(status="unknown", latest_source=""))


def test_message_is_plain(F):
    assert F.message(_rec()) == "NVIDIA driver 620.85.02 (CUDA 13.5.1): current production branch"
    m = F.message(_rec(status="behind", latest_production_branch="620.92.01", allow_old_driver_reason="lab only"))
    assert "BEHIND production branch 620.92.01" in m and "allowed: lab only" in m
    assert F.message(None) == "NVIDIA driver: no record in this image"


# --- CLI -------------------------------------------------------------------------------------

def test_cli_writes_record_and_exit_codes(F, tmp_path, capsys):
    out = tmp_path / "gate.json"
    assert F.main(["--fixture", str(FIXTURE), "--write", str(out)]) == 0
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["gate"] == "pass" and rec["checked_at"].endswith("Z")
    newer = _write(tmp_path, _with_newer(_doc()))
    assert F.main(["--fixture", newer, "--write", str(out)]) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["gate"] == "fail"
    assert F.main(["--fixture", newer, "--allow-old-driver", "waiting on lab proof of 620.92"]) == 0
    err = capsys.readouterr().err
    assert "NVIDIA_DRIVER_GATE ERROR" in err


def test_cli_missing_pin(F, tmp_path):
    assert F.main(["--pin", str(tmp_path / "nope.pin"), "--fixture", str(FIXTURE)]) == 1


# --- build.sh wiring -------------------------------------------------------------------------

def test_build_sh_runs_gate_before_any_work_and_stamp_after_kind_gate():
    text = BUILD.read_text(encoding="utf-8")
    gate = text.index("scripts/lib/nvidia_driver_freshness.py")
    assert text.index("(start) ===") < gate < text.index("vendor-methodc-wheels.sh")
    assert text.index('exit 0\nfi\necho "=== BUILD_KIND') < gate  # --print-docker-run stays offline
    assert gate < text.index("check-release-key.py") < text.index("build-llama-server.sh")
    assert "--allow-old-driver)" in text and "--check-driver-only)" in text
    assert '--allow-old-driver "$ALLOW_OLD_DRIVER"' in text
    assert "STICKLLM_NVIDIA_GATE=/stickllm-out/${NVIDIA_GATE_REL}" in text
    stamp = text.index("scripts/check-nvidia-stamp.py")
    assert text.rindex("check-build-kind.py") < stamp < text.index("(end; marker verified")
    assert "bake-report.json" in text and "SHA256SUMS" in text[stamp - 600:stamp]


def test_docker_build_live_ships_gate_record_in_manifest():
    text = LIVE.read_text(encoding="utf-8")
    assert 'NV_GATE="${STICKLLM_NVIDIA_GATE:-}"' in text
    assert "NVIDIA driver gate record missing" in text
    assert "config/includes.chroot/etc/stickllm/build-manifest.json" in text
    assert '"allow_old_driver_reason"' in text and '"nvidia": nvidia' in text
    assert "opt/stickllm/lib/cuda-runtime.env" in text and "pin CUDA_RUNTIME" in text
    # manifest written after the build-kind marker, before lb build
    assert text.index("etc/stickllm/build-kind") < text.index("build-manifest.json") < text.index("lb build\n")


def test_smoke_checks_manifest_and_exact_driver():
    text = SMOKE.read_text(encoding="utf-8")
    assert "/etc/stickllm/build-manifest.json" in text
    assert "${PIN_VER:+--expect \"$PIN_VER\"}" in text
    assert "libcuda.so.*" in text


# --- DRV1: llama build follows the pin --------------------------------------------------------

def test_llama_build_takes_cuda_image_from_pin_by_digest():
    text = LLAMA.read_text(encoding="utf-8")
    assert "nvidia/cuda:12.4.1" not in text
    assert "pin_get CUDA_DEVEL_IMAGE" in text and "pin_get CUDA_DEVEL_IMAGE_DIGEST" in text
    assert 'CUDA_IMAGE_REF="${CUDA_IMAGE}@${CUDA_IMAGE_DIGEST}"' in text
    assert '"${CUDA_IMAGE_REF}"' in text
    assert "STICKLLM_CUDA_RUNTIME=${CUDA_RUNTIME}" in text
    # stale CUDA 12 libs cannot short-circuit the rebuild
    assert "cuda_stamp_matches" in text and "FORCE_BUILD=1" in text
    assert "STICKLLM_SKIP_CUDA_BUILD=1 ignored" in text


def test_llama_container_refuses_wrong_toolkit_and_writes_stamp():
    text = LLAMA_IN.read_text(encoding="utf-8")
    assert '"${CUDA_VERSION:-}" != "$WANT_CUDA"' in text
    assert 'rm -f "$OUT_LIB"/libcudart.so*' in text
    assert "readelf -d" in text and "libcudart.so.${CUDA_MAJOR}" in text
    assert "cuda_runtime_version=${WANT_CUDA}" in text


bash_exe = None
if sys.platform == "win32":
    bash_exe = str(GIT_BASH) if GIT_BASH.is_file() else None
else:
    bash_exe = shutil.which("bash")
needs_bash = pytest.mark.skipif(bash_exe is None, reason="needs bash (Git Bash on Windows)")


def _bash_path(p: Path) -> str:
    s = str(p.resolve())
    if sys.platform == "win32" and len(s) > 1 and s[1] == ":":
        return "/" + s[0].lower() + s[2:].replace("\\", "/")
    return s


def _run_llama_skip_logic(tmp_path, stamp: str | None, *, binaries=True):
    """Run build-llama-server.sh in a copy of the tree with docker faked out."""
    work = tmp_path / "tree"
    (work / "scripts" / "lib").mkdir(parents=True)
    (work / "live-build").mkdir()
    shutil.copy(LLAMA, work / "scripts" / "build-llama-server.sh")
    shutil.copy(PIN, work / "live-build" / "nvidia-driver.pin")
    # LLAMA1: build-llama-server.sh requires live-build/llama.cpp.pin (or env).
    llama_pin = ROOT / "live-build" / "llama.cpp.pin"
    if llama_pin.is_file():
        shutil.copy(llama_pin, work / "live-build" / "llama.cpp.pin")
    else:
        (work / "live-build" / "llama.cpp.pin").write_text(
            "COMMIT=9a0a0c97b0614a1ac773eb3f7a5e36392bb3fea5\n",
            encoding="utf-8",
        )
    lib = work / "overlay/opt/stickllm/lib"
    for d in ("overlay/opt/stickllm/bin", "overlay/opt/stickllm/lib", "overlay/opt/stickllm/lib-vulkan"):
        (work / d).mkdir(parents=True)
    if binaries:
        for f in ("bin/llama-server", "bin/llama-server-cpu", "bin/llama-server-vulkan",
                  "lib/libllama-server-impl.so", "lib-vulkan/libggml-vulkan.so"):
            (work / "overlay/opt/stickllm" / f).write_bytes(b"x")
    if stamp is not None:
        # LLAMA1: skip/reuse path also requires llama_cpp_commit to match the pin.
        pin_commit = "9a0a0c97b0614a1ac773eb3f7a5e36392bb3fea5"
        llama_pin = work / "live-build" / "llama.cpp.pin"
        if llama_pin.is_file():
            for line in llama_pin.read_text(encoding="utf-8").splitlines():
                if line.startswith("COMMIT="):
                    pin_commit = line.split("=", 1)[1].strip()
                    break
        (lib / "cuda-runtime.env").write_text(
            f"cuda_runtime_version={stamp}\nllama_cpp_commit={pin_commit}\n",
            encoding="utf-8",
        )
    fake = tmp_path / "bin"
    fake.mkdir()
    log = tmp_path / "docker.log"
    (fake / "docker").write_text(f"#!/bin/sh\necho \"$*\" >> '{_bash_path(log)}'\nexit 0\n", encoding="utf-8", newline="\n")
    (fake / "docker").chmod(0o755)
    cmd = f"export PATH='{_bash_path(fake)}':\"$PATH\"; bash scripts/build-llama-server.sh"
    r = subprocess.run([bash_exe, "-c", cmd], cwd=work, capture_output=True, text=True, timeout=60)
    return r, (log.read_text(encoding="utf-8") if log.exists() else "")


@needs_bash
def test_llama_build_reuses_tree_only_when_cuda_stamp_matches(tmp_path):
    r, log = _run_llama_skip_logic(tmp_path, "13.5.1")
    assert r.returncode == 0, r.stderr
    assert "llama-server already built" in r.stdout and log == ""


@needs_bash
@pytest.mark.parametrize("stamp", [None, "12.4.1"])
def test_llama_build_rebuilds_when_cuda_libs_are_not_the_pinned_runtime(tmp_path, stamp):
    r, log = _run_llama_skip_logic(tmp_path, stamp)
    assert "full rebuild" in r.stdout
    assert "nvidia/cuda:13.5.1-devel-ubuntu22.04@sha256:45a781aa" in log
    assert "STICKLLM_FORCE_LLAMA_BUILD=1" in log and "STICKLLM_CUDA_RUNTIME=13.5.1" in log
    # the fake docker wrote no new stamp, so the script must refuse to continue
    assert r.returncode != 0 and "does not say CUDA 13.5.1" in r.stderr


def _run_build(tmp_path, args, extra_env):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    called = tmp_path / "called"
    for tool in ("docker", "curl"):
        p = fake / tool
        p.write_text(f"#!/bin/sh\necho \"$0 $*\" >> '{_bash_path(called)}'\nexit 0\n", encoding="utf-8", newline="\n")
        p.chmod(0o755)
    out = tmp_path / "out"
    env = {k: v for k, v in os.environ.items() if k not in ("STICKLLM_BUILD_KIND", "BUILD_KIND",
                                                             "STICKLLM_NVIDIA_PB_FIXTURE", "STICKLLM_NVIDIA_PB_URL")}
    env.update(STICKLLM_OUT_DIR=_bash_path(out), STICKLLM_VERSION="0.8.27", **extra_env)
    quoted = " ".join("'" + a.replace("'", "'\\''") + "'" for a in args)
    cmd = f"export PATH='{_bash_path(fake)}':\"$PATH\"; bash scripts/build.sh {quoted}"
    r = subprocess.run([bash_exe, "-c", cmd], cwd=ROOT, capture_output=True, text=True, env=env, timeout=120)
    return r, out / "v0.8.27" / "nvidia-driver-gate.json", called


@needs_bash
def test_build_sh_check_driver_only_passes_on_current_pin(tmp_path):
    r, gate, called = _run_build(tmp_path, ["--kind", "lab", "--check-driver-only"],
                                 {"STICKLLM_NVIDIA_PB_FIXTURE": str(FIXTURE)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "NVIDIA_DRIVER_GATE PASS" in r.stdout and "stopping before any build work" in r.stdout
    assert json.loads(gate.read_text(encoding="utf-8"))["gate"] == "pass"
    assert not called.exists()


@needs_bash
def test_build_sh_refuses_behind_driver_before_any_work(tmp_path):
    newer = _write(tmp_path, _with_newer(_doc()))
    # no --check-driver-only: a failing gate must stop the bake before any build step
    r, gate, called = _run_build(tmp_path, ["--kind", "lab"], {"STICKLLM_NVIDIA_PB_FIXTURE": newer})
    assert r.returncode == 1
    assert "is behind NVIDIA's latest production branch 620.92.01" in r.stderr
    assert "Nothing was built" in r.stderr
    assert "vendor-methodc" not in r.stdout and "StickLLM build" not in r.stdout
    assert not called.exists()
    assert json.loads(gate.read_text(encoding="utf-8"))["gate"] == "fail"


@needs_bash
def test_build_sh_allow_old_driver_records_reason(tmp_path):
    newer = _write(tmp_path, _with_newer(_doc()))
    reason = "620.92 not proven on the lab 3090 yet"
    r, gate, _ = _run_build(tmp_path, ["--kind", "lab", "--check-driver-only", "--allow-old-driver", reason],
                            {"STICKLLM_NVIDIA_PB_FIXTURE": newer})
    assert r.returncode == 0, r.stderr
    rec = json.loads(gate.read_text(encoding="utf-8"))
    assert rec["gate"] == "pass-with-reason" and rec["allow_old_driver_reason"] == reason


@needs_bash
def test_build_sh_unreachable_lookup_fails_safe(tmp_path):
    r, gate, called = _run_build(tmp_path, ["--kind", "lab"], {"STICKLLM_NVIDIA_PB_URL": "http://127.0.0.1:9/x"})
    assert r.returncode == 1
    assert "could not determine NVIDIA's latest production-branch" in r.stderr
    assert not called.exists()


@needs_bash
@pytest.mark.parametrize("args", [["--kind", "lab", "--allow-old-driver"],
                                  ["--kind", "lab", "--allow-old-driver", "--check-driver-only"],
                                  ["--kind", "lab", "--allow-old-driver="]])
def test_build_sh_allow_old_driver_needs_a_reason(tmp_path, args):
    r, gate, called = _run_build(tmp_path, args, {"STICKLLM_NVIDIA_PB_FIXTURE": str(FIXTURE)})
    assert r.returncode == 2 and "needs a reason" in r.stderr
    assert not gate.exists() and not called.exists()
