"""ISS-307 / NET1: Docker network for the bake containers. Default host; bridge is opt-in;
anything else is refused before any docker work."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "scripts" / "build.sh"
TEXT = BUILD.read_text(encoding="utf-8")

bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


def _run(tmp_path: Path, args: list[str], net: str | None):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    called = tmp_path / "docker-called"
    for tool in ("docker", "curl", "python3", "python"):
        p = fake / tool
        p.write_text(f"#!/bin/sh\necho \"$0 $*\" >> '{called}'\nexit 0\n")
        p.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("STICKLLM_BUILD_KIND", "BUILD_KIND", "STICKLLM_DOCKER_NETWORK")}
    env["PATH"] = f"{fake}:{env.get('PATH', '/usr/bin:/bin')}"
    if net is not None:
        env["STICKLLM_DOCKER_NETWORK"] = net
    r = subprocess.run(["bash", str(BUILD), *args], cwd=ROOT, capture_output=True, text=True, env=env, timeout=60)
    return r, called


def _net(argv: list[str]) -> str:
    assert argv.count("--network") == 1
    return argv[argv.index("--network") + 1]


@bash
@pytest.mark.parametrize("kind", ["lab", "release"])
def test_default_network_is_host(tmp_path, kind):
    r, _ = _run(tmp_path, ["--kind", kind, "--print-docker-run"], None)
    assert r.returncode == 0, r.stderr
    assert _net(r.stdout.rstrip("\n").split("\n")) == "host"


@bash
def test_empty_value_means_default_host(tmp_path):
    r, _ = _run(tmp_path, ["--kind", "lab", "--print-docker-run"], "")
    assert r.returncode == 0, r.stderr
    assert _net(r.stdout.rstrip("\n").split("\n")) == "host"


@bash
@pytest.mark.parametrize("kind", ["lab", "release"])
def test_bridge_is_opt_in(tmp_path, kind):
    r, _ = _run(tmp_path, ["--kind", kind, "--print-docker-run"], "bridge")
    assert r.returncode == 0, r.stderr
    argv = r.stdout.rstrip("\n").split("\n")
    assert _net(argv) == "bridge"
    assert f"STICKLLM_BUILD_KIND={kind}" in argv
    assert "--privileged" in argv


@bash
@pytest.mark.parametrize("bad", ["none", "Host", "BRIDGE", "container:x", "host --privileged", "my-net"])
def test_invalid_network_refused_before_any_docker_work(tmp_path, bad):
    r, called = _run(tmp_path, ["--kind", "release"], bad)
    assert r.returncode == 2
    assert "STICKLLM_DOCKER_NETWORK must be host or bridge" in r.stderr
    assert not called.exists(), called.read_text()


@bash
def test_invalid_network_refused_even_for_print(tmp_path):
    r, _ = _run(tmp_path, ["--kind", "lab", "--print-docker-run"], "none")
    assert r.returncode == 2 and r.stdout == ""


def test_both_bake_containers_use_the_same_setting():
    assert TEXT.count('--network "$DOCKER_NET"') == 2
    assert "--network host" not in TEXT
    assert 'DOCKER_NET="${STICKLLM_DOCKER_NETWORK:-host}"' in TEXT
    assert "docker_network=${DOCKER_NET}" in TEXT


def test_network_check_runs_before_the_print_exit_and_any_docker_call():
    check = TEXT.index('case "$DOCKER_NET" in')
    assert check < TEXT.index("if (( PRINT_DOCKER_RUN ))")
    assert check < TEXT.index("docker run")
