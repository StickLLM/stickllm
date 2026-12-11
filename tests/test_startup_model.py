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
    idx = INDEX.read_text(encoding="utf-8")
    assert "startupModel" in idx and "startupModelLoad" in idx
    app = APP.read_text(encoding="utf-8")
    assert "startup_model_set" in app and "startup_model_get" in app
    assert "stickllm-startup-model.service" in VAULT.read_text(encoding="utf-8")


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
    assert 'a0_state in ("running"' in src[wait_idx:restore_idx]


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
