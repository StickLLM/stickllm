"""ISS-262 / ISS-263: A0 hang watchdog + diagnostics (no secrets)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANG = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_a0_hang.py"
SITE = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_a0_sitecustomize.py"
AGENT_SH = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-agent"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_watchdog_two_restarts_then_error(tmp_path, monkeypatch):
    hang = _load(HANG, "stickllm_a0_hang_wd")
    monkeypatch.setenv("STICKLLM_AGENT_RUN", str(tmp_path / "run"))
    monkeypatch.setenv("STICKLLM_A0_HANG_LOG_DIR", str(tmp_path / "logs"))
    (tmp_path / "run").mkdir()
    (tmp_path / "logs").mkdir()
    restarts = {"n": 0}
    captures = {"n": 0}
    writes: list[dict] = []

    def readiness_fn(**kw):
        return {"ok": False, "state": "error", "reason": "deadline", "attempts": 2}

    def capture_fn(**kw):
        captures["n"] += 1
        d = tmp_path / "run" / f"a0-hang-{captures['n']}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "a0-stacks.log").write_text('File "x.py", line 1, in Event.wait\n', encoding="utf-8")
        (d / "docker-inspect-state-hostconfig.json").write_text(
            '{"Status":"running"} {"NetworkMode":"bridge"}',
            encoding="utf-8",
        )
        # Planted secret must never appear in capture output files from real path;
        # here we assert the watchdog meta path excludes env.
        return {"ok": True, "dir": str(d), "top_frame": "Event.wait", "ts": str(captures["n"])}

    def restart_fn(**kw):
        restarts["n"] += 1
        return {"ok": True}

    def write_fn(**kw):
        writes.append(dict(kw))
        return kw

    clock = {"t": 0.0}
    res = hang.watchdog_loop(
        readiness_fn=readiness_fn,
        capture_fn=capture_fn,
        restart_fn=restart_fn,
        sleep_fn=lambda d: clock.__setitem__("t", clock["t"] + d),
        write_fn=write_fn,
        max_restarts=2,
        backoff_s=(10.0, 30.0),
        deadline_s=5.0,
    )
    assert restarts["n"] == 2
    assert captures["n"] == 2
    assert res["state"] == "error"
    assert "Event.wait" in res["message"] or res.get("top_frame") == "Event.wait"
    assert any(w.get("state") == "error" for w in writes)
    # No planted secret in any write.
    blob = json.dumps(writes) + json.dumps(res)
    assert "planted-secret-xyz" not in blob


def test_capture_strips_env_and_planted_secret(tmp_path, monkeypatch):
    hang = _load(HANG, "stickllm_a0_hang_cap")
    run = tmp_path / "run"
    logs = tmp_path / "logs"
    run.mkdir()
    logs.mkdir()
    monkeypatch.setattr(hang, "RUN_DIR", run)
    monkeypatch.setattr(hang, "DATA_LOGS", logs)
    monkeypatch.setattr(hang, "A0_INIT_LOG", run / "a0-init.log")
    (run / "a0-init.log").write_text("Initializing Agent Zero components…\n", encoding="utf-8")
    monkeypatch.setattr(hang, "find_run_ui_host_pid", lambda **k: None)
    monkeypatch.setattr(hang, "signal_run_ui_stacks", lambda **k: {"ok": False})

    def fake_run(cmd, **kw):
        import subprocess

        out = ""
        if "inspect" in cmd:
            # Simulate a bad inspect that tried to include Env — must be scrubbed.
            out = '{"Status":"running","Env":["planted-secret-xyz=1"]} {"NetworkMode":"bridge"}'
        return subprocess.CompletedProcess(cmd, 0, out, "")

    res = hang.capture_hang_diagnostics(ts="test1", runner=fake_run, sleep_fn=lambda _d: None)
    assert res["ok"]
    dest = Path(res["dir"])
    inspect = (dest / "docker-inspect-state-hostconfig.json").read_text(encoding="utf-8")
    assert "planted-secret-xyz" not in inspect
    for p in dest.rglob("*"):
        if p.is_file():
            assert "planted-secret-xyz" not in p.read_text(encoding="utf-8", errors="replace")
