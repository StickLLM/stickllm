"""ISS-302 / KIND1: build.sh needs an explicit --kind, forwards it into the build container,
and the bake fails unless the squashfs carries that kind."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "scripts" / "build.sh"
LIVE = ROOT / "scripts" / "lib" / "docker-build-live.sh"

bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_build_kind", ROOT / "scripts" / "check-build-kind.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(tmp_path: Path, args: list[str], env_extra: dict | None = None):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    called = tmp_path / "docker-called"
    for tool in ("docker", "curl", "python3", "python"):
        p = fake / tool
        p.write_text(f"#!/bin/sh\necho \"$0 $*\" >> '{called}'\nexit 0\n")
        p.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("STICKLLM_BUILD_KIND", "BUILD_KIND")}
    env["PATH"] = f"{fake}:{env.get('PATH', '/usr/bin:/bin')}"
    env.update(env_extra or {})
    r = subprocess.run(["bash", str(BUILD), *args], cwd=ROOT, capture_output=True, text=True, env=env, timeout=60)
    return r, called


@bash
@pytest.mark.parametrize(
    "args,env",
    [
        ([], None),
        (["--kind"], None),
        (["--kind", "prod"], None),
        (["--kind="], None),
        (["--kind", "Release"], None),
        ([], {"STICKLLM_BUILD_KIND": "release"}),
        ([], {"BUILD_KIND": "release"}),
        ([], {"STICKLLM_BUILD_KIND": "lab", "STICKLLM_ALLOW_LAB_KEY": "1"}),
        (["--layout", "ab"], None),
    ],
)
def test_build_refuses_without_explicit_kind_before_any_work(tmp_path, args, env):
    r, called = _run(tmp_path, args, env)
    assert r.returncode != 0
    assert "REFUSE" in r.stderr and "--kind lab|release" in r.stderr
    assert not called.exists(), called.read_text()


@bash
@pytest.mark.parametrize("kind,env_kind", [("release", "lab"), ("lab", "release"), ("release", None)])
def test_flag_kind_is_forwarded_into_the_build_container(tmp_path, kind, env_kind):
    env = {"STICKLLM_BUILD_KIND": env_kind, "BUILD_KIND": env_kind} if env_kind else None
    r, called = _run(tmp_path, ["--kind", kind, "--print-docker-run"], env)
    assert r.returncode == 0, r.stderr
    argv = r.stdout.rstrip("\n").split("\n")
    assert argv[0] == "docker" and argv[1] == "run"
    assert f"STICKLLM_BUILD_KIND={kind}" in argv
    assert sum(a.startswith("STICKLLM_BUILD_KIND=") for a in argv) == 1
    assert argv[argv.index(f"STICKLLM_BUILD_KIND={kind}") - 1] == "-e"
    assert argv[-1].endswith("docker-build-live.sh")
    assert not called.exists() or "docker" not in called.read_text()


def test_kind_printed_at_start_and_end_and_gate_after_build():
    text = BUILD.read_text(encoding="utf-8")
    start = text.index("(start) ===")
    first_work = text.index("vendor-methodc-wheels.sh")
    assert start < first_work
    assert text.index('docker "${LB_DOCKER_ARGS[@]}"') < text.index("check-build-kind.py --iso")
    assert '--expect "$KIND"' in text
    assert "(end; marker verified in the squashfs)" in text
    assert text.rindex("check-build-kind.py") < text.index("(end; marker verified")


def test_container_has_no_default_kind():
    text = LIVE.read_text(encoding="utf-8")
    assert "STICKLLM_BUILD_KIND:-lab" not in text
    block = text.split('KIND="${STICKLLM_BUILD_KIND:-}"', 1)[1].split("build-kind", 1)[0]
    assert "lab|release) ;;" in block and "exit 1" in block


def test_wsl_wrapper_passes_arguments_through():
    assert './scripts/build.sh "$@"' in (ROOT / "scripts" / "wsl-build.sh").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "kind_text,marker,expect,ok",
    [
        ("release\n", True, "release", True),
        ("lab\n", False, "lab", True),
        ("lab\n", False, "release", False),
        ("release\n", False, "release", False),
        ("lab\n", True, "lab", False),
        (None, False, "lab", False),
        ("release\n", True, "lab", False),
    ],
)
def test_squashfs_kind_verdict(kind_text, marker, expect, ok):
    assert (not _load_checker().verdict(kind_text, marker, expect)) is ok


def test_checker_main_fails_on_mismatch(monkeypatch, tmp_path):
    mod = _load_checker()
    sq = tmp_path / "filesystem.squashfs"
    sq.write_bytes(b"x")
    monkeypatch.setattr(mod, "read_squashfs", lambda p: ("lab\n", False))
    assert mod.main(["--squashfs", str(sq), "--expect", "release"]) == 1
    assert mod.main(["--squashfs", str(sq), "--expect", "lab"]) == 0
