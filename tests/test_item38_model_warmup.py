"""ITEM 38 (ISS-308 WARM1): model-load bar stuck at 92% after autoload.

Warmup polls llama /health until it answers (configurable timeout, 180 s default),
then runs and writes ready; on timeout it writes status=error with the reason.
Gateway/UI: loaded = /health 200 + a model in /v1/models, whatever warmup says;
a warmup error is shown, never a frozen bar.
"""
from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "overlay/usr/local/bin/stickllm-control"
GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"
STARTUP_UNIT = ROOT / "overlay/etc/systemd/system/stickllm-startup-model.service"
APP = ROOT / "ui/app.js"
OV_APP = ROOT / "overlay/opt/stickllm/ui/app.js"


def _load(path: Path, name: str):
    if "fcntl" not in sys.modules:
        fake = types.ModuleType("fcntl")
        fake.LOCK_EX, fake.LOCK_NB, fake.LOCK_UN = 2, 4, 8
        fake.flock = lambda *a, **k: None
        sys.modules["fcntl"] = fake
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _FakeLlama(http.server.BaseHTTPRequestHandler):
    models: list = [{"id": "Spark-X2.6-4B-Q8_0.gguf"}]
    completions = 0

    def log_message(self, *a):
        pass

    def _send(self, code: int, doc: dict):
        body = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"status": "ok"})
        elif self.path == "/v1/models":
            self._send(200, {"object": "list", "data": type(self).models})
        else:
            self._send(404, {"error": "nf"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        type(self).completions += 1
        self._send(200, {"choices": [{"message": {"content": "pong"}}]})


@pytest.fixture()
def control(tmp_path, monkeypatch):
    mod = _load(CONTROL, f"stickllm_control_item38_{time.time_ns()}")
    run = tmp_path / "run"
    run.mkdir()
    state = run / "llama-warmup.json"
    monkeypatch.setattr(mod, "RUN", run)
    monkeypatch.setattr(mod, "WARMUP_PATH", state)
    monkeypatch.setattr(mod, "WARMUP_PATH_FALLBACK", tmp_path / "tmp-llama-warmup.json")
    monkeypatch.setattr(mod, "_warmup_paths", lambda: [state])
    return mod, state


# ---- control: warmup writer -------------------------------------------------

def test_warmup_timeout_is_configurable_and_defaults_to_180(monkeypatch):
    monkeypatch.delenv("STICKLLM_WARMUP_HEALTH_TIMEOUT", raising=False)
    mod = _load(CONTROL, "stickllm_control_item38_default")
    assert mod.WARMUP_HEALTH_TIMEOUT_S == 180.0
    monkeypatch.setenv("STICKLLM_WARMUP_HEALTH_TIMEOUT", "2.5")
    mod2 = _load(CONTROL, "stickllm_control_item38_env")
    assert mod2.WARMUP_HEALTH_TIMEOUT_S == 2.5
    monkeypatch.setenv("STICKLLM_WARMUP_HEALTH_TIMEOUT", "junk")
    assert _load(CONTROL, "stickllm_control_item38_junk").WARMUP_HEALTH_TIMEOUT_S == 180.0


def test_health_refused_then_200_reaches_ready(control, monkeypatch):
    """Real HTTP: nothing listens at first (connection refused), then llama comes up."""
    if not shutil.which("curl"):
        pytest.skip("curl not installed")
    mod, state = control
    port = _free_port()
    monkeypatch.setattr(mod, "LLAMA_BASE", f"http://127.0.0.1:{port}")
    ok, msg = mod.llama_health_ok()
    assert not ok and msg  # refused, with curl's reason

    srv_box: dict = {}

    def bring_up_later():
        time.sleep(1.5)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _FakeLlama)
        srv_box["srv"] = srv
        srv.serve_forever()

    _FakeLlama.completions = 0
    threading.Thread(target=bring_up_later, daemon=True).start()
    seen: list[str] = []
    real_write = mod._write_warmup_state

    def spy(doc):
        seen.append(doc.get("status"))
        real_write(doc)

    monkeypatch.setattr(mod, "_write_warmup_state", spy)
    try:
        out = mod.llama_warmup(20, poll=0.2)
    finally:
        if "srv" in srv_box:
            srv_box["srv"].shutdown()
    assert out["status"] == "ready" and out["ok"] and out["ready"], out
    assert seen[0] == "waiting" and "running" in seen and seen[-1] == "ready"
    assert _FakeLlama.completions == 1
    doc = json.loads(state.read_text(encoding="utf-8"))
    assert doc["status"] == "ready"


def test_never_healthy_writes_error_with_reason_at_timeout(control, monkeypatch):
    mod, state = control
    calls = {"n": 0}

    def refused():
        calls["n"] += 1
        return False, "curl: (7) Failed to connect to 127.0.0.1 port 8080: Connection refused"

    monkeypatch.setattr(mod, "llama_health_ok", refused)
    t0 = time.time()
    out = mod.llama_warmup(0.6, poll=0.05)
    assert time.time() - t0 < 5
    assert calls["n"] >= 2  # it kept retrying, not one probe and give up
    assert out["status"] == "error" and out["ok"] is False and out["ready"] is False
    assert out["reason"] == "health_timeout"
    assert "not ready after 0 s" in out["error"] or "not ready after 1 s" in out["error"]
    assert "Connection refused" in out["error"]
    doc = json.loads(state.read_text(encoding="utf-8"))
    assert doc["status"] == "error" and "Connection refused" in doc["error"]


def test_waiting_state_carries_pid_and_deadline(control, monkeypatch):
    mod, state = control
    docs: list[dict] = []
    monkeypatch.setattr(mod, "_write_warmup_state", lambda d: docs.append(dict(d)))
    monkeypatch.setattr(mod, "llama_health_ok", lambda: (False, "loading model"))
    mod.llama_warmup(0.1, poll=0.05)
    waiting = docs[0]
    assert waiting["status"] == "waiting"
    assert waiting["pid"] == os.getpid()
    assert waiting["timeout_s"] == 0 and waiting["deadline"] >= waiting["ts"]


def test_spawn_uses_transient_unit_when_root(control, monkeypatch):
    mod, _ = control
    ran: list[list[str]] = []

    class P:
        returncode = 0

    monkeypatch.setattr(mod.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(mod.shutil, "which", lambda n: "/usr/bin/systemd-run" if n == "systemd-run" else None)
    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, *a, **k: (ran.append(list(cmd)), P())[1])
    monkeypatch.setattr(mod.subprocess, "Popen", lambda *a, **k: pytest.fail("must not fork a cgroup child"))
    mod.spawn_llama_warmup()
    assert ran and ran[0][0] == "systemd-run"
    assert any(a.startswith("--unit=stickllm-llama-warmup-") for a in ran[0])
    assert "--collect" in ran[0] and ran[0][-2:] == ["--warmup", "180"]


def test_spawn_falls_back_to_popen_without_systemd_run(control, monkeypatch, tmp_path):
    mod, state = control
    popened: list = []
    monkeypatch.setattr(mod.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(mod.shutil, "which", lambda n: None)
    monkeypatch.setattr(mod, "_warmup_log_paths", lambda: [tmp_path / "warmup.log"])
    monkeypatch.setattr(mod.subprocess, "Popen", lambda cmd, *a, **k: popened.append(list(cmd)))
    mod.spawn_llama_warmup(42)
    assert popened and popened[0][-2:] == ["--warmup", "42"]
    assert json.loads(state.read_text(encoding="utf-8"))["status"] == "queued"


def test_callers_use_the_180s_default_and_startup_unit_keeps_children():
    src = CONTROL.read_text(encoding="utf-8")
    assert "spawn_llama_warmup(600)" not in src
    assert '"status": "timeout"' not in src
    unit = STARTUP_UNIT.read_text(encoding="utf-8")
    assert "Type=oneshot" in unit and "KillMode=process" in unit


# ---- gateway: loaded / warmup status ---------------------------------------

@pytest.fixture()
def gw(tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<html></html>", encoding="utf-8")
    (ui / "stickllm.json").write_text(json.dumps({"version": "0.8.27"}), encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setenv("STICKLLM_UI", str(ui))
    monkeypatch.setenv("STICKLLM_RUN", str(run))
    mod = _load(GATEWAY, f"gw_item38_{time.time_ns()}")
    monkeypatch.setattr(mod, "RUN_DIR", run)
    monkeypatch.setattr(mod, "WARMUP_FALLBACK_PATH", tmp_path / "no-fallback.json")
    return mod, run


def _write_warm(run: Path, doc: dict):
    (run / "llama-warmup.json").write_text(json.dumps(doc), encoding="utf-8")


def test_model_loaded_logic():
    mod = _load(GATEWAY, "gw_item38_logic")
    assert mod.model_loaded_state(True, True) is True
    assert mod.model_loaded_state(True, False) is False  # healthy but nothing listed yet
    assert mod.model_loaded_state(True, None) is True  # engine without open /v1/models
    assert mod.model_loaded_state(False, True) is False


def test_warmup_info_reports_dead_and_stale_warmups(gw, monkeypatch):
    mod, run = gw
    now = int(time.time())
    _write_warm(run, {"status": "waiting", "ts": now, "pid": 999999, "deadline": now + 180, "timeout_s": 180})
    monkeypatch.setattr(mod, "_pid_alive", lambda pid: False)
    w = mod.llama_warmup_info()
    assert w["status"] == "error" and "exited while waiting" in w["error"] and w["reason"] == "stale"
    monkeypatch.setattr(mod, "_pid_alive", lambda pid: True)
    assert mod.llama_warmup_info()["status"] == "waiting"
    _write_warm(run, {"status": "waiting", "ts": now - 400, "pid": 1, "deadline": now - 200, "timeout_s": 180})
    w = mod.llama_warmup_info()
    assert w["status"] == "error" and "past 180 s" in w["error"]
    # The exact file left on the stick (no pid, no deadline) stays "waiting" for the
    # warmup itself, but the UI no longer keys "loaded" off it (see health test).
    _write_warm(run, {"status": "waiting", "ts": now})
    assert mod.llama_warmup_info()["status"] == "waiting"
    _write_warm(run, {"status": "queued", "ts": now - 120})
    assert mod.llama_warmup_info()["error"] == "warmup never started"
    _write_warm(run, {"ok": False, "status": "timeout", "error": "llama not healthy", "ts": now})
    w = mod.llama_warmup_info()
    assert w["status"] == "error" and w["ok"] is False and w["error"] == "llama not healthy"


def _serve_health(mod, monkeypatch, llama_port: int):
    monkeypatch.setattr(mod, "LLAMA", f"http://127.0.0.1:{llama_port}")
    monkeypatch.setattr(mod, "uplink_ok", lambda *a, **k: False)
    monkeypatch.setattr(mod, "detect_backend", lambda *a, **k: "cuda")
    monkeypatch.setattr(mod, "get_session_mode", lambda *a, **k: "ephemeral")
    monkeypatch.setattr(mod, "connect_info", lambda *a, **k: {})
    monkeypatch.setattr(mod, "llama_load_info", lambda *a, **k: {})
    monkeypatch.setattr(mod, "llama_unit_state", lambda *a, **k: "active")
    monkeypatch.setattr(mod, "stage_progress_info", lambda *a, **k: {})
    monkeypatch.setattr(mod, "vault_unlocked", lambda: False)
    monkeypatch.setattr(mod, "vault_configured", lambda: False)

    class H(mod.Handler):
        def _client_ip(self):
            return "127.0.0.1"

        def _is_loopback(self):
            return True

        def log_message(self, *a):
            pass

    srv = mod.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _health(srv) -> dict:
    import urllib.request

    url = f"http://127.0.0.1:{srv.server_address[1]}/api/health"
    with urllib.request.urlopen(url, timeout=15) as r:
        return json.loads(r.read())


def test_health_loaded_even_when_warmup_stuck_waiting(gw, monkeypatch):
    """The stick's state: /health 200, model listed, warmup file frozen at waiting."""
    mod, run = gw
    _write_warm(run, {"status": "waiting", "ts": int(time.time())})
    llama = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeLlama)
    threading.Thread(target=llama.serve_forever, daemon=True).start()
    srv = _serve_health(mod, monkeypatch, llama.server_address[1])
    try:
        _FakeLlama.models = [{"id": "Spark-X2.6-4B-Q8_0.gguf"}]
        doc = _health(srv)
        assert doc["llama_ok"] is True and doc["model_listed"] is True
        assert doc["model_loaded"] is True
        assert doc["llama_warmup"]["status"] == "waiting"
        _FakeLlama.models = []
        doc = _health(srv)
        assert doc["llama_ok"] is True and doc["model_loaded"] is False
    finally:
        _FakeLlama.models = [{"id": "Spark-X2.6-4B-Q8_0.gguf"}]
        srv.shutdown()
        llama.shutdown()


def test_health_not_loaded_when_llama_refused(gw, monkeypatch):
    mod, run = gw
    srv = _serve_health(mod, monkeypatch, _free_port())
    try:
        doc = _health(srv)
        assert doc["llama_ok"] is False and doc["model_loaded"] is False
    finally:
        srv.shutdown()


# ---- on-stick self-test verdict (script itself needs a stick) ---------------

def test_selftest_verdict():
    st = _load(ROOT / "scripts/selftest-model-warmup.py", "selftest_item38")
    assert st.evaluate(100.0, 110.0, "ready", 112.0)[0] == "PASS"
    assert st.evaluate(100.0, 110.0, "error", 112.0)[0] == "WARN"
    assert st.evaluate(100.0, 170.0, "ready", 171.0)[0] == "FAIL"  # > 60 s
    assert st.evaluate(100.0, 101.0, "waiting", None)[0] == "FAIL"  # the stick's bug
    assert st.evaluate(100.0, None, "ready", 105.0)[0] == "FAIL"
    assert st.evaluate(None, None, "", None)[0] == "FAIL"
    assert (ROOT / "docs/RELEASE.md").read_text(encoding="utf-8").count("selftest-model-warmup.py") >= 2


# ---- UI: status logic -------------------------------------------------------

def _serve_state(payload: dict) -> dict:
    js = APP.read_text(encoding="utf-8")
    start = js.index("function modelServeState(j)")
    end = js.index("let warmupErrorToasted")
    script = js[start:end] + "\nprocess.stdout.write(JSON.stringify(modelServeState(" + json.dumps(payload) + ")));\n"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.fixture()
def need_node():
    if not shutil.which("node"):
        pytest.skip("node not installed")


def test_ui_loaded_with_warmup_waiting(need_node):
    for st in ("queued", "waiting", "running"):
        s = _serve_state({"llama_ok": True, "model_listed": True, "model_loaded": True,
                          "llama_warmup": {"status": st}})
        assert s["loaded"] is True and s["warming"] is True and s["warmupError"] is False


def test_ui_loaded_from_health_and_models_on_old_gateway(need_node):
    s = _serve_state({"llama_ok": True, "llama_warmup": {"status": "waiting"}})
    assert s["loaded"] is True
    s = _serve_state({"llama_ok": True, "model_listed": False, "llama_warmup": {"status": "ready"}})
    assert s["loaded"] is False
    s = _serve_state({"llama_ok": False, "model_loaded": False})
    assert s["loaded"] is False


def test_ui_warmup_error_is_visible(need_node):
    s = _serve_state({"llama_ok": True, "model_loaded": True,
                      "llama_warmup": {"status": "error", "error": "llama /health not ready after 180 s: refused"}})
    assert s["loaded"] is True and s["warmupError"] is True
    assert "Warmup failed" in s["warmupText"] and "not ready after 180 s" in s["warmupText"]
    assert "model is loaded" in s["warmupText"]


def test_ui_never_freezes_bar_on_warmup_and_surfaces_errors():
    js = APP.read_text(encoding="utf-8")
    assert APP.read_bytes() == OV_APP.read_bytes()
    branch = js.split("} else if (j.llama_ok) {\n      stopLoadPoll();", 1)[1].split("} else if (strataSt === \"loading\")", 1)[0]
    assert "modelServeState(j)" in branch
    assert "ms.loaded" in branch and "noteWarmupError(ms)" in branch
    assert "warming ? " not in branch and "llama_warmup.status" not in branch
    assert '" · warmup failed"' in js
    assert "toast(ms.warmupText)" in js
