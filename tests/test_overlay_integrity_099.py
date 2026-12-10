"""Pre-bake integrity gate for overlay scripts, systemd units, and Agent Zero startup (ISS-099)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"
BIN_DIR = OVERLAY / "usr" / "local" / "bin"
LIB_DIR = OVERLAY / "usr" / "local" / "lib"
UNIT_DIR = OVERLAY / "etc" / "systemd" / "system"
SUDOERS_DIR = OVERLAY / "etc" / "sudoers.d"
BUILD_LIVE = ROOT / "scripts" / "lib" / "docker-build-live.sh"
SMOKE_VERIFY = ROOT / "scripts" / "lib" / "smoke-iso-verify.sh"

UTF8_BOM = b"\xef\xbb\xbf"
ELF_MAGIC = b"\x7fELF"


def _iter_overlay_text_files():
    for base in (BIN_DIR, UNIT_DIR, SUDOERS_DIR):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            if p.is_file() and not p.is_symlink():
                raw = p.read_bytes()
                if not raw.startswith(ELF_MAGIC):
                    yield p, raw
    if LIB_DIR.is_dir():
        for p in sorted(LIB_DIR.rglob("*")):
            if "__pycache__" in p.parts:
                continue
            if p.is_file() and not p.is_symlink() and p.suffix in (".py", ".sh"):
                yield p, p.read_bytes()


def test_no_utf8_bom_anywhere_in_overlay_runtime():
    """ISS-099: a UTF-8 BOM before #! makes the Linux kernel reject the shebang (ExecCondition fails)."""
    offenders = [
        str(p.relative_to(ROOT))
        for p, raw in _iter_overlay_text_files()
        if raw.startswith(UTF8_BOM)
    ]
    assert offenders == [], f"UTF-8 BOM found in overlay runtime files: {offenders}"


def test_no_crlf_in_overlay_runtime():
    """CRLF shebangs cause exec 127 on Linux and break systemd units / sudoers."""
    offenders = [
        str(p.relative_to(ROOT))
        for p, raw in _iter_overlay_text_files()
        if b"\r" in raw
    ]
    assert offenders == [], f"CRLF found in overlay runtime files: {offenders}"


def test_all_overlay_bin_scripts_have_byte0_shebang():
    missing = []
    for p in sorted(BIN_DIR.iterdir()):
        if not p.is_file() or p.is_symlink():
            continue
        raw = p.read_bytes()
        if raw.startswith(ELF_MAGIC):
            continue
        if not raw.startswith(b"#!"):
            missing.append(str(p.relative_to(ROOT)))
    assert missing == [], f"overlay/usr/local/bin files missing byte-0 #!: {missing}"


def test_all_overlay_python_files_compile():
    bad = []
    for p, raw in _iter_overlay_text_files():
        first = raw.splitlines()[0] if raw else b""
        if p.suffix == ".py" or b"python" in first:
            try:
                compile(raw.decode("utf-8"), str(p), "exec")
            except SyntaxError as exc:
                bad.append(f"{p.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")
    assert bad == [], f"Python syntax errors in overlay: {bad}"


def _find_working_bash() -> str | None:
    candidates = []
    if Path(r"C:\Program Files\Git\bin\bash.exe").is_file():
        candidates.append(r"C:\Program Files\Git\bin\bash.exe")
    found = shutil.which("bash")
    if found and found not in candidates:
        candidates.append(found)
    for cand in candidates:
        try:
            probe = subprocess.run([cand, "-c", "true"], capture_output=True, text=True, timeout=5)
            if probe.returncode == 0:
                return cand
        except Exception:
            continue
    return None


def test_all_overlay_bash_scripts_pass_syntax_check():
    bash = _find_working_bash()
    if not bash:
        pytest.skip("working bash not available on host")
    bad = []
    for p in sorted(BIN_DIR.iterdir()):
        if not p.is_file() or p.is_symlink():
            continue
        raw = p.read_bytes()
        if raw.startswith(ELF_MAGIC):
            continue
        first = raw.splitlines()[0].decode("utf-8", "replace") if raw else ""
        if "bash" in first or first.endswith("/sh"):
            res = subprocess.run([bash, "-n", str(p)], capture_output=True, text=True, timeout=15)
            if res.returncode != 0:
                bad.append(f"{p.relative_to(ROOT)}: {res.stderr.strip()}")
    assert bad == [], f"bash -n failures in overlay/usr/local/bin: {bad}"


def test_agent_zero_startup_contract_iss099_iss076():
    """Guard against every repeat Agent Zero startup failure (ISS-099 BOM/local, ISS-076 vault gate)."""
    agent_bin = BIN_DIR / "stickllm-agent"
    raw = agent_bin.read_bytes()
    assert raw.startswith(b"#!/bin/bash\n"), "stickllm-agent must begin with LF #!/bin/bash at byte 0"

    text = raw.decode("utf-8")
    assert "start_step health 6" in text
    # ISS-099 only applies to the old background health subshell ending at
    # ") 9>&- &". ISS-261 removed that subshell; do not scan to EOF.
    after = text.split("start_step health 6", 1)[1]
    close = ") 9>&- &"
    if close in after:
        health_block = after.split(close, 1)[0]
        bad_local = [
            line.strip()
            for line in health_block.splitlines()
            if line.lstrip().startswith("local ")
        ]
        assert bad_local == [], f"Forbidden `local` inside health subshell (ISS-099): {bad_local}"
    else:
        assert "stickllm-agent-ready" in text or "a0-readiness" in text, (
            "health 6 without background subshell must use readiness unit (ISS-261)"
        )

    for helper in ("stickllm-agent-entrypoint", "stickllm-dockerd"):
        hraw = (BIN_DIR / helper).read_bytes()
        assert hraw.startswith(b"#!/bin/bash\n"), f"{helper} must begin with LF #!/bin/bash"

    unit = (UNIT_DIR / "stickllm-agent.service").read_text(encoding="utf-8")
    assert "ExecCondition=/usr/local/bin/stickllm-agent image-ready" in unit
    assert "ExecStart=/usr/local/bin/stickllm-agent run" in unit
    assert "ConditionPathIsMountPoint=/var/lib/stickllm/vault" not in unit


def test_iso_build_and_smoke_gates_enforce_overlay_and_agent_zero_checks():
    build_text = BUILD_LIVE.read_text(encoding="utf-8")
    assert "overlay BOM/CRLF/syntax + Agent Zero gate" in build_text
    assert 'raw.startswith(BOM)' in build_text
    assert '["bash", "-n"' in build_text

    smoke_text = SMOKE_VERIFY.read_text(encoding="utf-8")
    assert "stickllm-agent.service" in smoke_text
    assert "efbbbf" in smoke_text
    assert "bash -n" in smoke_text
    assert (
        "stickllm-agent health subshell has no local" in smoke_text
        or "stickllm-agent health not in background subshell" in smoke_text
    )
