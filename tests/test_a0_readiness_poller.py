"""ISS-261: readiness poller cannot die silently on empty a0-init.log."""
from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
READY = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_a0_readiness.py"
AGENT_SH = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-agent"
AGENT_PY = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_agent.py"
READY_UNIT = ROOT / "overlay" / "etc" / "systemd" / "system" / "stickllm-agent-ready.service"
OLD_SHELL = ROOT / "tests" / "fixtures" / "a0-poller" / "old-step6-subshell.sh"
BASH = shutil.which("bash")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def readiness(tmp_path, monkeypatch):
    status = tmp_path / "agent-status.json"
    init_log = tmp_path / "a0-init.log"
    init_log.write_text("", encoding="utf-8")
    monkeypatch.setenv("STICKLLM_AGENT_STATUS", str(status))
    monkeypatch.setenv("STICKLLM_A0_INIT_LOG", str(init_log))
    mod = _load(READY, "stickllm_a0_readiness")
    mod.STATUS_PATH = status
    mod.A0_INIT_LOG = init_log
    return mod, status, init_log


def test_unit_file_shape():
    text = READY_UNIT.read_text(encoding="utf-8")
    assert "Type=simple" in text
    assert "Restart=on-failure" in text
    assert "RestartSec=2" in text
    assert "BindsTo=stickllm-agent.service" in text
    assert "After=stickllm-agent.service" in text
    assert "[Install]" not in text
    assert "a0-watchdog" in text or "a0-readiness" in text


def test_agent_starts_ready_unit_not_bash_subshell():
    src = AGENT_SH.read_text(encoding="utf-8")
    assert "stickllm-agent-ready.service" in src
    assert "a0-readiness" in src
    assert "seq 1 180" not in src
    assert 'detail="$(' not in src


def test_cli_wired():
    src = AGENT_PY.read_text(encoding="utf-8")
    assert 'cmd == "a0-readiness"' in src
    assert "apply_stale_poller_to_status_doc" in src


@pytest.mark.skipif(not BASH or platform.system() == "Windows", reason="bash required")
def test_a0_poller_empty_log_regression(tmp_path, monkeypatch):
    """OLD subshell dies on iteration 1; NEW poller keeps heartbeating to error."""
    assert OLD_SHELL.is_file(), "fixture old-step6-subshell.sh missing"
    status = tmp_path / "status.json"
    init_log = tmp_path / "a0-init.log"
    init_log.write_text("", encoding="utf-8")
    writes: list[str] = []
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    # Fake curl always fails.
    (fake_bin / "curl").write_text("#!/bin/bash\nexit 1\n", encoding="utf-8")
    (fake_bin / "curl").chmod(0o755)
    # Fake python recorder for write-status / status-state.
    recorder = tmp_path / "recorder.py"
    recorder.write_text(
        "import json,sys\n"
        "cmd=sys.argv[1] if len(sys.argv)>1 else ''\n"
        f"p=r'{status.as_posix()}'\n"
        "if cmd=='write-status':\n"
        "  open(p,'a',encoding='utf-8').write('W\\n'); print('ok')\n"
        "elif cmd=='status-state':\n"
        "  print('starting')\n"
        "else:\n"
        "  print('ok')\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    env["PYBIN"] = sys.executable
    env["LIB"] = str(recorder)
    env["A0_INIT_LOG"] = str(init_log)
    env["POLL_ITERS"] = "5"
    env["POLL_SLEEP"] = "0"
    env["HEALTH_URL"] = "http://127.0.0.1:9/api/health"
    env["ROOT_URL"] = "http://127.0.0.1:9/"
    proc = subprocess.run(
        [BASH, str(OLD_SHELL)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    # Errexit kills after first grep|sed miss — exit non-zero, no durable heartbeat loop.
    assert proc.returncode != 0
    written = status.read_text(encoding="utf-8") if status.is_file() else ""
    # At most one write before death (or none if it died before write-status).
    assert written.count("W") <= 1

    # NEW poller with same empty log + failing health.
    mod = _load(READY, "stickllm_a0_readiness_new")
    heartbeats: list[dict] = []

    def write_fn(**kw):
        heartbeats.append(dict(kw))
        return kw

    def http_get(_url, _timeout):
        return None, ""

    t0 = time.monotonic()
    clock = {"t": 0.0}

    def now():
        return clock["t"]

    def sleep(dt):
        clock["t"] += dt

    res = mod.a0_readiness_loop(
        deadline_s=5.0,
        interval_s=1.0,
        http_get=http_get,
        sleep_fn=sleep,
        now_fn=now,
        write_fn=write_fn,
        detail_fn=lambda: mod.init_log_detail(init_log),
        status_path=status,
    )
    assert res["state"] == "error"
    assert res.get("reason") == "deadline"
    assert len(heartbeats) >= 3
    assert any(h.get("poller_ts") for h in heartbeats)
    assert any(h.get("state") == "error" for h in heartbeats)
    assert time.monotonic() - t0 < 2.0  # fake clock — wall time seconds-scale


def test_never_answering_port_errors_at_deadline(readiness):
    mod, status, _init = readiness

    class ResetHandler(BaseHTTPRequestHandler):
        def handle(self):
            self.request.close()

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), ResetHandler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    clock = {"t": 0.0}
    heartbeats: list[dict] = []

    def write_fn(**kw):
        heartbeats.append(dict(kw))
        return kw

    try:
        res = mod.a0_readiness_loop(
            deadline_s=4.0,
            interval_s=1.0,
            health_url=f"http://127.0.0.1:{port}/api/health",
            sleep_fn=lambda d: clock.__setitem__("t", clock["t"] + d),
            now_fn=lambda: clock["t"],
            write_fn=write_fn,
        )
    finally:
        srv.shutdown()
    assert res["state"] == "error"
    assert not any(h.get("state") == "running" for h in heartbeats)


def test_mid_watchdog_deadline_stays_starting_not_error(readiness):
    """ISS-321 / A0SLOW1: attempt 1 of 3 must not publish state=error at 94% health."""
    mod, _status, _init = readiness
    clock = {"t": 0.0}
    heartbeats: list[dict] = []

    def write_fn(**kw):
        heartbeats.append(dict(kw))
        return kw

    res = mod.a0_readiness_loop(
        deadline_s=3.0,
        interval_s=1.0,
        http_get=lambda *_: (None, ""),
        sleep_fn=lambda d: clock.__setitem__("t", clock["t"] + d),
        now_fn=lambda: clock["t"],
        write_fn=write_fn,
        attempt=1,
        attempts=3,
    )
    assert res.get("reason") == "deadline"
    assert res["state"] == "starting"
    assert res.get("ok") is False
    assert not any(h.get("state") == "error" for h in heartbeats)
    assert heartbeats[-1]["state"] == "starting"
    assert "will retry" in str(heartbeats[-1].get("message") or "")
    assert heartbeats[-1].get("start_attempt") == 1
    assert heartbeats[-1].get("start_attempts") == 3


def test_final_watchdog_deadline_clears_health_phase(readiness):
    """ISS-321: final attempt writes error without leaving phase=health (94% UI)."""
    mod, _status, _init = readiness
    clock = {"t": 0.0}
    heartbeats: list[dict] = []

    def write_fn(**kw):
        heartbeats.append(dict(kw))
        return kw

    res = mod.a0_readiness_loop(
        deadline_s=2.0,
        interval_s=1.0,
        http_get=lambda *_: (None, ""),
        sleep_fn=lambda d: clock.__setitem__("t", clock["t"] + d),
        now_fn=lambda: clock["t"],
        write_fn=write_fn,
        attempt=3,
        attempts=3,
    )
    assert res["state"] == "error"
    last = heartbeats[-1]
    assert last["state"] == "error"
    assert last.get("phase") in ("", None)
    assert last.get("progress") is None


def test_default_ready_deadline_covers_slow_usb_boot(readiness):
    """Default readiness budget is >= 600 s (was 360 — false error at health 94%)."""
    mod, _status, _init = readiness
    assert float(mod.DEFAULT_DEADLINE_S) >= 600.0
    assert float(mod.FIRST_INSTALL_DEADLINE_S) >= 600.0


def test_healthy_start_running_within_interval(readiness):
    mod, status, _init = readiness
    ready_after = {"n": 0}

    def http_get(_url, _timeout):
        ready_after["n"] += 1
        if ready_after["n"] >= 2:
            return 200, "ok"
        return None, ""

    clock = {"t": 0.0}
    heartbeats: list[dict] = []

    def write_fn(**kw):
        heartbeats.append(dict(kw))
        return kw

    res = mod.a0_readiness_loop(
        deadline_s=30.0,
        interval_s=1.0,
        http_get=http_get,
        sleep_fn=lambda d: clock.__setitem__("t", clock["t"] + d),
        now_fn=lambda: clock["t"],
        write_fn=write_fn,
    )
    assert res["state"] == "running"
    assert heartbeats[-1]["state"] == "running"
    # Heartbeats stop after running (loop returns).
    assert clock["t"] <= 2.0


def test_stale_heartbeat_gateway_error(readiness):
    mod, _status, _init = readiness
    saved = {"state": "starting", "poller_ts": time.time() - 20.0, "message": "step 6"}
    doc = {
        "ok": True,
        "state": "starting",
        "running": False,
        "message": "Starting Agent Zero… step 6 of 6",
    }
    out = mod.apply_stale_poller_to_status_doc(doc, saved, now=time.time())
    assert out["state"] == "error"
    assert "status monitor stopped" in out["message"]


def test_live_capture_regression_stale_and_heal(readiness):
    """2026-12-09 capture: state=starting, mtime==container start, no poller, health 200."""
    mod, status, _init = readiness
    container_start = time.time() - 38.0
    saved = {
        "state": "starting",
        "step": 6,
        "steps": 6,
        "poller_ts": container_start,  # never advanced after create
        "message": "Starting Agent Zero… step 6 of 6",
    }
    status.write_text(json.dumps(saved), encoding="utf-8")
    doc = {"ok": True, "state": "starting", "running": False, "message": saved["message"]}
    flagged = mod.apply_stale_poller_to_status_doc(doc, saved, now=time.time())
    assert flagged["state"] == "error"

    # New readiness unit sees health 200 → running within one interval.
    clock = {"t": 0.0}
    heartbeats: list[dict] = []

    def write_fn(**kw):
        heartbeats.append(dict(kw))
        status.write_text(json.dumps(kw), encoding="utf-8")
        return kw

    res = mod.a0_readiness_loop(
        deadline_s=30.0,
        interval_s=1.0,
        http_get=lambda *_: (200, "ok"),
        sleep_fn=lambda d: clock.__setitem__("t", clock["t"] + d),
        now_fn=lambda: clock["t"],
        write_fn=write_fn,
        status_path=status,
    )
    assert res["state"] == "running"
    assert status.read_text(encoding="utf-8")
    assert json.loads(status.read_text(encoding="utf-8"))["state"] == "running"


def test_errexit_audit_no_unguarded_bg_pipes():
    src = AGENT_SH.read_text(encoding="utf-8")
    # Extract background subshell blocks `( ... ) &`
    i = 0
    while True:
        start = src.find("(", i)
        if start < 0:
            break
        # crude: look for ") &" after
        end = src.find(") &", start)
        if end < 0:
            break
        block = src[start : end + 3]
        i = end + 3
        # skip the sync-model one-liner
        if "sync-model" in block:
            continue
        assert "local " not in block, f"local inside background subshell:\n{block[:200]}"
        # unguarded var="$(… | …)"
        for line in block.splitlines():
            if '="$(' in line and "|" in line and "||" not in line and "if " not in line:
                pytest.fail(f"unguarded piped assignment in bg subshell: {line.strip()}")
