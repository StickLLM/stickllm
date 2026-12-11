"""ISS-266: single clean A0 start per boot."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_SH = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-agent"
DOCKERD = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-dockerd"
AGENT_PY = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_agent.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_graceful_stop_not_kill_and_no_dockerd_restart_while_running():
    src = AGENT_SH.read_text(encoding="utf-8")
    assert "docker stop -t 20" in src or "stop -t 20" in src
    assert "a0_prepare_clean_start" in src
    assert "a0-prestart-scan" in src
    assert "a0-record-start" in src
    d = DOCKERD.read_text(encoding="utf-8")
    assert "stickllm-agent-zero" in d
    assert "stop -t 20" in d


def test_prestart_quarantines_bad_chat_json(tmp_path, monkeypatch):
    mod = _load(AGENT_PY, "stickllm_agent_prestart")
    addon = tmp_path / "addon"
    chats = addon / "state" / "chats" / "c1"
    chats.mkdir(parents=True)
    bad = chats / "chat.json"
    bad.write_text("{not-json", encoding="utf-8")
    (chats / "empty.lock").write_text("", encoding="utf-8")
    zero = chats / "zero.tmp"
    zero.write_bytes(b"")
    init = tmp_path / "a0-init.log"
    monkeypatch.setenv("STICKLLM_A0_INIT_LOG", str(init))
    monkeypatch.setattr(mod, "addon_root", lambda: addon)
    res = mod.a0_prestart_scan(addon)
    assert res["ok"]
    assert any("quarantined" in x for x in res["findings"]) or res["quarantined"]
    assert not bad.exists()
    assert init.is_file() and init.stat().st_size > 0


def test_record_start_increments(tmp_path, monkeypatch):
    mod = _load(AGENT_PY, "stickllm_agent_record")
    status = tmp_path / "agent-status.json"
    monkeypatch.setattr(mod, "STATUS_PATH", status)
    status.write_text(json.dumps({"state": "starting"}), encoding="utf-8")
    r1 = mod.a0_record_start(reason="ephemeral")
    r2 = mod.a0_record_start(reason="retry")
    assert r1["start_count_this_boot"] == 1
    assert r2["start_count_this_boot"] == 2
    doc = json.loads(status.read_text(encoding="utf-8"))
    assert doc["start_reason"] == "retry"
    assert doc["start_count_this_boot"] == 2
