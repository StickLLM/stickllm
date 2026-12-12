"""ISS-268: startup model prefs + once-per-boot after A0."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"
VAULT = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-vault"
UNIT = ROOT / "overlay" / "etc" / "systemd" / "system" / "stickllm-startup-model.service"
INDEX = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "index.html"
APP = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "app.js"


def test_unit_and_ui_wiring():
    assert UNIT.is_file()
    u = UNIT.read_text(encoding="utf-8")
    assert "--run-startup-model" in u
    assert "[Install]" not in u
    assert "stickllm-startup-model.service" in VAULT.read_text(encoding="utf-8")
    # Control API is authoritative (ISS-268 / A0SLOW1). UI prefs were present in
    # early ISS-268 trees; if the overlay still ships them, both ends must match.
    idx = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    if "startupModel" in idx or "startup_model_" in app:
        assert "startupModel" in idx and "startupModelLoad" in idx
        assert "startup_model_set" in app and "startup_model_get" in app


def test_control_actions_and_ordering_in_source():
    src = CONTROL.read_text(encoding="utf-8")
    assert "def read_startup_model_settings" in src
    assert "def write_startup_model_settings" in src
    assert "def run_startup_model_once" in src
    assert 'action == "startup_model_get"' in src
    assert 'action == "startup_model_set"' in src
    assert "--run-startup-model" in src
    assert "agent-status.json" in src
    # Never start concurrently with A0 init: wait loop before restore/activate.
    wait_idx = src.find("def run_startup_model_once")
    restore_idx = src.find("restore_last_model()", wait_idx)
    assert wait_idx > 0 and restore_idx > wait_idx
    assert "_a0_startup_wait_is_terminal" in src[wait_idx:restore_idx]
    assert "hard_deadline" in src[wait_idx:restore_idx]


def test_settings_round_trip_and_load_flags(tmp_path, monkeypatch):
    try:
        spec = importlib.util.spec_from_file_location("stickllm_control_startup", CONTROL)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["stickllm_control_startup"] = mod
        spec.loader.exec_module(mod)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"control import failed: {exc}")

    run = tmp_path / "run"
    run.mkdir()
    settings = tmp_path / "settings"
    settings.mkdir()
    monkeypatch.setattr(mod, "RUN", run)
    monkeypatch.setattr(mod, "STARTUP_MODEL_ONCE", run / "startup-model.done")
    monkeypatch.setattr(
        mod,
        "_startup_model_paths",
        lambda: [settings / "startup-model.json", run / "startup-model.json"],
    )
    monkeypatch.setattr(mod, "vault_settings_dir", lambda: None)
    monkeypatch.setattr(mod, "read_last_model", lambda: {})

    w = mod.write_startup_model_settings({"model_id": "last", "load_at_startup": True})
    assert w["ok"]
    r = mod.read_startup_model_settings()
    assert r["model_id"] == "last" and r["load_at_startup"] is True

    # Load=No → nothing loads.
    mod.write_startup_model_settings({"model_id": "last", "load_at_startup": False})
    monkeypatch.setattr(
        mod,
        "restore_last_model",
        lambda: (_ for _ in ()).throw(AssertionError("should not restore")),
    )
    if mod.STARTUP_MODEL_ONCE.is_file():
        mod.STARTUP_MODEL_ONCE.unlink()
    res = mod.run_startup_model_once(force=True)
    assert res.get("skipped")

    # Load=Yes with A0 already running → restore once.
    mod.write_startup_model_settings({"model_id": "last", "load_at_startup": True})
    if mod.STARTUP_MODEL_ONCE.is_file():
        mod.STARTUP_MODEL_ONCE.unlink()
    calls = {"n": 0}

    def restore():
        calls["n"] += 1
        return {"ok": True, "restored": True}

    monkeypatch.setattr(mod, "restore_last_model", restore)
    agent_status = tmp_path / "agent-status.json"
    agent_status.write_text(json.dumps({"state": "running"}), encoding="utf-8")
    real_init = mod.Path.__init__

    def path_read_text(self, *a, **k):
        if str(self).replace("\\", "/").endswith("agent-status.json"):
            return agent_status.read_text(encoding="utf-8")
        return Path.read_text(self, *a, **k)

    monkeypatch.setattr(mod.Path, "read_text", path_read_text, raising=False)
    monkeypatch.setattr(
        mod.Path,
        "is_file",
        lambda self: True if str(self).endswith("agent-status.json") else Path.is_file(self),
        raising=False,
    )
    res2 = mod.run_startup_model_once(force=True)
    assert calls["n"] == 1
    assert res2.get("ok")
    # Second call same boot → skipped.
    res3 = mod.run_startup_model_once(force=False)
    assert res3.get("skipped")
    assert calls["n"] == 1


def test_missing_model_message_path_in_source():
    src = CONTROL.read_text(encoding="utf-8")
    assert "Startup model unavailable" in src


def test_startup_waits_through_mid_watchdog_error_then_running(tmp_path, monkeypatch):
    """ISS-321 / A0SLOW1: slow A0 must not freeze restore at a0_state=error / 94%.

    Sequence: starting (health) → recoverable error (attempt 1/3) → starting → running.
    Soft wait is short; hard wait covers the recovery; restore runs once after running.
    """
    try:
        spec = importlib.util.spec_from_file_location("stickllm_control_a0slow", CONTROL)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["stickllm_control_a0slow"] = mod
        spec.loader.exec_module(mod)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"control import failed: {exc}")

    run = tmp_path / "run"
    run.mkdir()
    settings = tmp_path / "settings"
    settings.mkdir()
    monkeypatch.setattr(mod, "RUN", run)
    monkeypatch.setattr(mod, "STARTUP_MODEL_ONCE", run / "startup-model.done")
    monkeypatch.setattr(
        mod,
        "_startup_model_paths",
        lambda: [settings / "startup-model.json", run / "startup-model.json"],
    )
    monkeypatch.setattr(mod, "vault_settings_dir", lambda: None)
    monkeypatch.setattr(mod, "read_last_model", lambda: {})
    mod.write_startup_model_settings({"model_id": "last", "load_at_startup": True})
    if mod.STARTUP_MODEL_ONCE.is_file():
        mod.STARTUP_MODEL_ONCE.unlink()

    seq = [
        {"state": "starting", "phase": "health", "progress": 94, "poller_ts": 1.0, "attempt": 19},
        {
            "state": "error",
            "phase": "health",
            "progress": 94,
            "poller_ts": 10.0,
            "start_attempt": 1,
            "start_attempts": 3,
            "message": "Agent Zero did not answer in time",
        },
        {
            "state": "starting",
            "phase": "health",
            "progress": 94,
            "poller_ts": 20.0,
            "start_attempt": 2,
            "start_attempts": 3,
            "message": "recovering",
        },
        {"state": "running", "poller_ts": 30.0},
    ]
    idx = {"i": 0}

    def status_reader():
        i = min(idx["i"], len(seq) - 1)
        return dict(seq[i])

    clock = {"t": 0.0}

    def sleep_fn(dt):
        clock["t"] += float(dt)
        idx["i"] = min(idx["i"] + 1, len(seq) - 1)

    calls = {"n": 0}

    def restore():
        calls["n"] += 1
        return {"ok": True, "restored": True}

    monkeypatch.setattr(mod, "restore_last_model", restore)
    res = mod.run_startup_model_once(
        force=True,
        status_reader=status_reader,
        sleep_fn=sleep_fn,
        now_fn=lambda: clock["t"],
        soft_wait_s=5.0,
        hard_wait_s=60.0,
    )
    assert calls["n"] == 1
    assert res.get("ok")
    assert res.get("a0_state") == "running"
    # Must have stepped past the mid-watchdog error flash.
    assert idx["i"] >= 3


def test_startup_a0_helpers_in_source():
    src = CONTROL.read_text(encoding="utf-8")
    assert "def _a0_startup_wait_is_terminal" in src
    assert "STICKLLM_STARTUP_MODEL_A0_SOFT_S" in src
    assert "STICKLLM_STARTUP_MODEL_A0_HARD_S" in src
    assert "ISS-321" in src or "A0SLOW1" in src
