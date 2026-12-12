"""ISS-329 / BOOTCLEAN1: boot splash shows only plain real errors.

Proves (source + bash helpers):
  * nvidia_driver_line uses ok|/err| tags; no raw reason / Errno on splash
  * none + no_nvidia_pci stays silent; real failure is plain words
  * draw_plain checkmark only on ok|; err| uses "! "
  * failed units map through plain_failed_unit (never paint .service names)
  * no "! Problem: $last_failed" / "FAILED: $unit" unit-name paint

Does not prove: live HDMI splash on a stick.
"""
from __future__ import annotations

import json
import os
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOTSTATUS = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-bootstatus"


def test_bootstatus_source_has_bootclean1_guards():
    text = BOOTSTATUS.read_text(encoding="utf-8")
    assert "plain_failed_unit()" in text
    assert "BOOTCLEAN1" in text or "ISS-329" in text
    assert 'echo "ok|NVIDIA driver' in text
    assert 'echo "err|Graphics driver could not start"' in text
    assert "NVIDIA driver not loaded" not in text
    assert '"! Problem: $last_failed"' not in text
    assert "FAILED: $last_failed" not in text
    assert 'center "${ok} ${nd#ok|}"' in text
    assert 'center "! ${nd#err|}"' in text
    assert 'center "! ${last_failed}"' in text
    # Must not paint unit names via the old Problem line.
    assert "Something went wrong during startup" in text


def _bash_available() -> bool:
    try:
        r = subprocess.run(["bash", "-c", "echo ok"], capture_output=True, text=True, timeout=10)
        return r.returncode == 0 and "ok" in r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _extract_helpers() -> str:
    """Pull plain_failed_unit + nvidia_driver_line bodies for isolated bash tests."""
    text = BOOTSTATUS.read_text(encoding="utf-8")
    # Extract from plain_failed_unit through end of nvidia_driver_line.
    start = text.index("plain_failed_unit() {")
    end = text.index("\nprobe_services() {")
    chunk = text[start:end]
    assert "nvidia_driver_line() {" in chunk
    return chunk


@pytest.mark.skipif(not _bash_available(), reason="bash required")
def test_plain_failed_unit_never_echoes_unit_name(tmp_path):
    helpers = _extract_helpers()
    script = textwrap.dedent(
        f"""
        set -euo pipefail
        RUN="{tmp_path}"
        {helpers}
        plain_failed_unit "stickllm-agent-install.service"
        plain_failed_unit "stickllm-llama.service"
        plain_failed_unit "stickllm-gateway.service"
        plain_failed_unit "weird-unknown.service"
        """
    )
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert r.returncode == 0, (r.stdout, r.stderr)
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    assert lines == [
        "Agent Zero did not finish installing",
        "The AI model service did not start",
        "StickLLM services did not start",
        "Something went wrong during startup",
    ]
    assert ".service" not in r.stdout


@pytest.mark.skipif(not _bash_available(), reason="bash required")
def test_nvidia_driver_line_ok_err_and_silent(tmp_path):
    helpers = _extract_helpers()
    status = tmp_path / "nvidia-driver.json"

    def run_case(doc: dict) -> str:
        status.write_text(json.dumps(doc) + "\n", encoding="utf-8")
        script = textwrap.dedent(
            f"""
            set -euo pipefail
            RUN="{tmp_path}"
            {helpers}
            nvidia_driver_line || true
            """
        )
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
        assert r.returncode == 0, (r.stdout, r.stderr)
        return r.stdout.strip()

    assert run_case(
        {"version": "620.85.02", "branch": "main", "reason": "pci_main_arch:ampere"}
    ) == "ok|NVIDIA driver 620.85.02 (R620)"

    assert run_case(
        {"version": "580.119.02", "branch": "legacy", "reason": "pci_legacy_arch:pascal"}
    ) == "ok|NVIDIA driver 580.119.02 (legacy 580)"

    # No NVIDIA PCI / intentional CPU path → silent (not a splash error).
    assert run_case({"version": "", "branch": "none", "reason": "no_nvidia_pci"}) == ""

    # Real failure → plain words, no raw activate_failed / Errno.
    out = run_case(
        {
            "version": "",
            "branch": "none",
            "reason": "main_activate_failed:[Errno 26] Text file busy: '/lib/modules/x/updates/dkms/nvidia.ko'",
        }
    )
    assert out == "err|Graphics driver could not start"
    assert "Errno" not in out
    assert "dkms" not in out
    assert "not loaded" not in out
