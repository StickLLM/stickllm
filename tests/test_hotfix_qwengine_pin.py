"""PINHF1: stickllm-hotfix installs only stickllm-qwengine.pin (strict allow-list).

Functional runs use Git Bash + STICKLLM_HOTFIX_TEST_ROOT (no root, no stick).
Livepatch must stay narrow — pin path is not an allowed livepatch target.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOTFIX = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-hotfix"
GOOD_PIN = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm-qwengine.pin"
LIVEPATCH = ROOT / "overlay" / "usr" / "local" / "sbin" / "stickllm-livepatch"

GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")
PY314 = Path(r"C:\Python314\python.exe")


def test_hotfix_source_has_pin_allow_list_and_guards():
    text = HOTFIX.read_text(encoding="utf-8")
    assert "stickllm-*.pin" in text
    assert "stickllm-qwengine.pin" in text
    assert "refusing pin (not allow-listed)" in text
    assert "refusing pin (bad content)" in text
    assert "hotfix-pin-bak" in text
    assert "rollback: cp -a" in text
    assert "STICKLLM_HOTFIX_TEST_ROOT" in text
    # Must not open a broad *.pin or unfiltered install of every lib file.
    assert 'for f in "$SRC/usr/local/lib"/*.pin' not in text
    assert "stickllm-*.pin" in text


def test_livepatch_still_excludes_qwengine_pin():
    text = LIVEPATCH.read_text(encoding="utf-8")
    assert "stickllm_appagent" in text
    assert "qwengine" not in text
    assert "stickllm-qwengine.pin" not in text
    assert 'Path("/usr/local/lib")' not in text or "stickllm_appagent" in text
    # Explicit: bare /usr/local/lib is not an allowed prefix.
    assert 'Path("/usr/local/lib/stickllm_appagent")' in text
    assert "ALLOWED_PREFIXES" in text


def _bash() -> str:
    if not GIT_BASH.is_file():
        pytest.skip("Git Bash not installed")
    return str(GIT_BASH)


def _run_hotfix(tmp: Path, staged_names: dict[str, bytes], *, extra_env: dict | None = None):
    """Stage files under tmp/src/usr/local/lib and run hotfix with TEST_ROOT=tmp/dest."""
    src = tmp / "src"
    dest = tmp / "dest"
    lib = src / "usr" / "local" / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    (dest / "usr" / "local" / "lib").mkdir(parents=True, exist_ok=True)
    (dest / "var" / "lib" / "stickllm").mkdir(parents=True, exist_ok=True)
    for name, body in staged_names.items():
        (lib / name).write_bytes(body)
    env = os.environ.copy()
    env["STICKLLM_HOTFIX_SRC"] = str(src).replace("\\", "/")
    env["STICKLLM_HOTFIX_TEST_ROOT"] = str(dest).replace("\\", "/")
    if PY314.is_file():
        env["STICKLLM_HOTFIX_PYTHON"] = str(PY314).replace("\\", "/")
    if extra_env:
        env.update(extra_env)
    # Convert Windows path to Git Bash path for the script itself.
    hotfix_unix = str(HOTFIX).replace("\\", "/")
    if len(hotfix_unix) >= 2 and hotfix_unix[1] == ":":
        hotfix_unix = f"/{hotfix_unix[0].lower()}{hotfix_unix[2:]}"
    src_unix = env["STICKLLM_HOTFIX_SRC"]
    if len(src_unix) >= 2 and src_unix[1] == ":":
        src_unix = f"/{src_unix[0].lower()}{src_unix[2:]}"
        env["STICKLLM_HOTFIX_SRC"] = src_unix
    dest_unix = env["STICKLLM_HOTFIX_TEST_ROOT"]
    if len(dest_unix) >= 2 and dest_unix[1] == ":":
        dest_unix = f"/{dest_unix[0].lower()}{dest_unix[2:]}"
        env["STICKLLM_HOTFIX_TEST_ROOT"] = dest_unix
    if "STICKLLM_HOTFIX_PYTHON" in env:
        py = env["STICKLLM_HOTFIX_PYTHON"]
        if len(py) >= 2 and py[1] == ":":
            env["STICKLLM_HOTFIX_PYTHON"] = f"/{py[0].lower()}{py[2:]}"
    proc = subprocess.run(
        [_bash(), hotfix_unix],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    return proc, dest


def test_hotfix_installs_good_qwengine_pin(tmp_path: Path):
    good = GOOD_PIN.read_bytes()
    assert good.startswith(b"# Stick")
    # Seed an empty prior pin so backup + replace is exercised.
    prior = textwrap.dedent(
        """\
        # prior empty pin
        [engine]
        id = qwengine
        [artifact.sm_86]
        name = old
        url = https://updates.stickllm.com/downloads/addons/qwengine/c1a62a3/old.tar.gz
        bytes =
        sha256 =
        [artifact.sm_89]
        name = old
        url = https://updates.stickllm.com/downloads/addons/qwengine/c1a62a3/old.tar.gz
        bytes =
        sha256 =
        [artifact.sm_120a]
        name = old
        url = https://updates.stickllm.com/downloads/addons/qwengine/c1a62a3/old.tar.gz
        bytes =
        sha256 =
        """
    ).encode()
    dest_pin = tmp_path / "dest" / "usr" / "local" / "lib" / "stickllm-qwengine.pin"
    dest_pin.parent.mkdir(parents=True, exist_ok=True)
    dest_pin.write_bytes(prior)

    proc, dest = _run_hotfix(tmp_path, {"stickllm-qwengine.pin": good})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = proc.stdout + proc.stderr
    assert "installed" in out and "stickllm-qwengine.pin" in out
    assert "backed up" in out
    assert "rollback: cp -a" in out
    assert "sha256=" in out
    installed = dest / "usr" / "local" / "lib" / "stickllm-qwengine.pin"
    assert installed.read_bytes() == good
    # Backup kept the prior bytes.
    bak_root = dest / "var" / "lib" / "stickllm" / "hotfix-pin-bak"
    baks = list(bak_root.glob("*/stickllm-qwengine.pin"))
    assert baks, "expected a backup pin"
    assert baks[0].read_bytes() == prior


def test_hotfix_refuses_other_pin_name(tmp_path: Path):
    body = GOOD_PIN.read_bytes()
    proc, dest = _run_hotfix(tmp_path, {"stickllm-evil.pin": body})
    assert proc.returncode != 0
    assert "not allow-listed" in (proc.stdout + proc.stderr)
    assert not (dest / "usr" / "local" / "lib" / "stickllm-evil.pin").exists()


def test_hotfix_refuses_bad_sha256(tmp_path: Path):
    bad = GOOD_PIN.read_text(encoding="utf-8").replace(
        "325bf990ebe8c91f1e7a4526c277cecee7f9b0238d5c2e7e68ce31e933c94e0e",
        "not-a-hash",
    )
    proc, dest = _run_hotfix(tmp_path, {"stickllm-qwengine.pin": bad.encode()})
    assert proc.returncode != 0
    assert "bad content" in (proc.stdout + proc.stderr) or "bad sha256" in (proc.stdout + proc.stderr)
    # Destination unchanged / absent.
    installed = dest / "usr" / "local" / "lib" / "stickllm-qwengine.pin"
    assert not installed.exists() or installed.read_text(encoding="utf-8") != bad


def test_hotfix_refuses_non_updates_url(tmp_path: Path):
    bad = GOOD_PIN.read_text(encoding="utf-8").replace(
        "https://updates.stickllm.com/",
        "https://evil.example/",
        1,
    )
    proc, _dest = _run_hotfix(tmp_path, {"stickllm-qwengine.pin": bad.encode()})
    assert proc.returncode != 0
    assert "bad content" in (proc.stdout + proc.stderr) or "url must be" in (proc.stdout + proc.stderr)


def test_hotfix_refuses_missing_artifact_section(tmp_path: Path):
    bad = textwrap.dedent(
        """\
        [engine]
        id = qwengine
        [artifact.sm_86]
        name = x
        url = https://updates.stickllm.com/downloads/addons/qwengine/c1a62a3/x.tar.gz
        bytes =
        sha256 =
        """
    ).encode()
    proc, _dest = _run_hotfix(tmp_path, {"stickllm-qwengine.pin": bad})
    assert proc.returncode != 0


def test_hotfix_refuses_pin_symlink(tmp_path: Path):
    if os.name == "nt":
        # Creating symlinks often needs admin on Windows; skip rather than flake.
        try:
            target = tmp_path / "target.pin"
            target.write_bytes(GOOD_PIN.read_bytes())
            link = tmp_path / "link-check"
            link.symlink_to(target)
        except OSError:
            pytest.skip("symlinks not permitted")
    # Stage a symlink under the hotfix src tree via bash (MSYS).
    src = tmp_path / "src" / "usr" / "local" / "lib"
    src.mkdir(parents=True)
    real = tmp_path / "real.pin"
    real.write_bytes(GOOD_PIN.read_bytes())
    # Use bash ln -s so the hotfix sees a symlink even on Windows.
    real_unix = str(real).replace("\\", "/")
    link_unix = str(src / "stickllm-qwengine.pin").replace("\\", "/")
    if real_unix[1] == ":":
        real_unix = f"/{real_unix[0].lower()}{real_unix[2:]}"
        link_unix = f"/{link_unix[0].lower()}{link_unix[2:]}"
    subprocess.run([_bash(), "-lc", f"ln -s '{real_unix}' '{link_unix}'"], check=True)
    # Run hotfix pointing at this src (don't use _run_hotfix which overwrites files).
    dest = tmp_path / "dest"
    (dest / "usr" / "local" / "lib").mkdir(parents=True)
    (dest / "var" / "lib" / "stickllm").mkdir(parents=True)
    env = os.environ.copy()
    src_root = str(tmp_path / "src").replace("\\", "/")
    dest_root = str(dest).replace("\\", "/")
    if src_root[1] == ":":
        src_root = f"/{src_root[0].lower()}{src_root[2:]}"
        dest_root = f"/{dest_root[0].lower()}{dest_root[2:]}"
    env["STICKLLM_HOTFIX_SRC"] = src_root
    env["STICKLLM_HOTFIX_TEST_ROOT"] = dest_root
    if PY314.is_file():
        py = str(PY314).replace("\\", "/")
        env["STICKLLM_HOTFIX_PYTHON"] = f"/{py[0].lower()}{py[2:]}"
    hotfix_unix = str(HOTFIX).replace("\\", "/")
    hotfix_unix = f"/{hotfix_unix[0].lower()}{hotfix_unix[2:]}"
    proc = subprocess.run([_bash(), hotfix_unix], capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode != 0
    assert "symlink" in (proc.stdout + proc.stderr).lower()
