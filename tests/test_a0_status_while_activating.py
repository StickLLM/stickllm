"""FIX 12: kiosk shows install/start progress; never "status monitor stopped" while activating."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
READY = ROOT / "overlay/usr/local/lib/stickllm_a0_readiness.py"
APP = ROOT / "ui/app.js"
OV_APP = ROOT / "overlay/opt/stickllm/ui/app.js"


@pytest.fixture()
def ready(tmp_path, monkeypatch):
    status = tmp_path / "agent-status.json"
    monkeypatch.setenv("STICKLLM_AGENT_STATUS", str(status))
    spec = importlib.util.spec_from_file_location("stickllm_a0_readiness_fix12", READY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod.STATUS_PATH = status
    return mod, status


def _doc(saved: dict) -> dict:
    return {"ok": True, "state": saved["state"], "running": False, "message": saved.get("message", "")}


@pytest.mark.parametrize("step,phase", [(1, "loading"), (3, "repairing"), (4, "creating"), (5, "egress")])
def test_steps_1_to_5_never_monitor_stopped(ready, step, phase):
    mod, _ = ready
    # Old poller_ts left over from an earlier attempt must not count either.
    for extra in ({}, {"poller_ts": time.time() - 600}):
        saved = {"state": "starting", "phase": phase, "step": step, "steps": 6, "message": "x", **extra}
        out = mod.apply_stale_poller_to_status_doc(_doc(saved), saved, activating_fn=lambda: False)
        assert out["state"] == "starting"
        assert "status monitor stopped" not in out["message"]


def test_installing_never_monitor_stopped(ready):
    mod, _ = ready
    saved = {"state": "installing", "phase": "loading", "step": 1, "steps": 6, "progress": 55}
    out = mod.apply_stale_poller_to_status_doc(_doc(saved), saved, activating_fn=lambda: False)
    assert out["state"] == "installing"


def test_step6_stale_but_unit_activating_is_not_error(ready):
    mod, _ = ready
    saved = {"state": "starting", "phase": "health", "step": 6, "steps": 6, "poller_ts": time.time() - 60}
    out = mod.apply_stale_poller_to_status_doc(_doc(saved), saved, activating_fn=lambda: True)
    assert out["state"] == "starting"


def test_step6_dead_poller_still_surfaces(ready):
    mod, _ = ready
    saved = {"state": "starting", "phase": "health", "step": 6, "steps": 6, "poller_ts": time.time() - 60}
    out = mod.apply_stale_poller_to_status_doc(_doc(saved), saved, activating_fn=lambda: False)
    assert out["state"] == "error"
    assert out["message"] == mod.STALE_POLLER_MESSAGE


def test_step6_first_beat_grace_uses_status_mtime(ready):
    mod, status = ready
    saved = {"state": "starting", "phase": "health", "step": 6, "steps": 6}
    status.write_text(json.dumps(saved), encoding="utf-8")
    assert mod.poller_stale(saved, now=time.time()) is False
    old = time.time() - 120
    os.utime(status, (old, old))
    assert mod.poller_stale(saved, now=time.time()) is True


def test_activating_probe_parses_systemctl(ready, monkeypatch):
    mod, _ = ready

    def fake_run(cmd, **_kw):
        assert cmd[:2] == ["systemctl", "is-active"]
        return subprocess.CompletedProcess(cmd, 3, stdout="inactive\nactivating\nactive\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert mod.agent_units_activating() is True

    def fake_run_idle(cmd, **_kw):
        return subprocess.CompletedProcess(cmd, 3, stdout="inactive\nactive\nfailed\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run_idle)
    assert mod.agent_units_activating() is False


def _progress_line(state: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    src = APP.read_text(encoding="utf-8")
    start = src.index("function agentProgressLine(s)")
    end = src.index("\nfunction setBtnBusy", start)
    script = src[start:end] + f"\nprocess.stdout.write(agentProgressLine({json.dumps(state)}));\n"
    return subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, encoding="utf-8").stdout


def test_kiosk_line_installing_with_step_and_percent():
    line = _progress_line({"state": "installing", "step": 1, "steps": 6, "step_name": "Loading", "progress": 55})
    assert line == "Agent Zero installing… (step 1 of 6: Loading 55%)"


def test_kiosk_line_starting_with_step_and_percent():
    line = _progress_line({"state": "starting", "step": 3, "steps": 6, "step_name": "Repairing", "progress": 40})
    assert line == "Agent Zero starting… (step 3 of 6: Repairing 40%)"


def test_overlay_ui_in_sync():
    assert OV_APP.read_text(encoding="utf-8") == APP.read_text(encoding="utf-8")
