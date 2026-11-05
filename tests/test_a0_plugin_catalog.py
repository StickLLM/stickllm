"""Catalog hash gate for Agent Zero plugins."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_agent.py"
ALLOWLIST = ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "a0-plugin-allowlist.json"


def _load():
    loader = importlib.machinery.SourceFileLoader("stickllm_agent_catalog", str(AGENT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


def _plugin(tmp_path: Path, name: str = "clock") -> Path:
    root = tmp_path / name
    root.mkdir()
    (root / "plugin.yaml").write_text("name: clock\n", encoding="utf-8")
    (root / "main.py").write_text("print('ok')\n", encoding="utf-8")
    return root


def _catalog(mod, root: Path, plugin_id: str = "clock") -> dict:
    return {plugin_id: {"id": plugin_id, "sha256": mod.catalog_plugin_hash(root), "verdict": "ALLOW"}}


def test_matching_hash_allows(tmp_path):
    mod = _load()
    root = _plugin(tmp_path)
    decision = mod.plugin_catalog_decision("clock", root, unlocked=False, catalog=_catalog(mod, root))
    assert decision["ok"] is True


def test_changed_file_blocks(tmp_path):
    mod = _load()
    root = _plugin(tmp_path)
    catalog = _catalog(mod, root)
    (root / "main.py").write_text("print('changed')\n", encoding="utf-8")
    decision = mod.plugin_catalog_decision("clock", root, unlocked=False, catalog=catalog)
    assert decision["ok"] is False
    assert "hash" in decision["reason"]


def test_unknown_plugin_blocks(tmp_path):
    mod = _load()
    root = _plugin(tmp_path, "stranger")
    decision = mod.plugin_catalog_decision("stranger", root, unlocked=False, catalog={})
    assert decision["ok"] is False
    assert decision["reason"] == "not on the allowlist"


def test_unlock_bypasses(tmp_path):
    mod = _load()
    root = _plugin(tmp_path, "stranger")
    decision = mod.plugin_catalog_decision("stranger", root, unlocked=True, catalog={})
    assert decision["ok"] is True
    assert decision["reason"] == "unlocked"


def test_needs_review_list_records_a_block(tmp_path, monkeypatch):
    mod = _load()
    path = tmp_path / "needs.json"
    monkeypatch.setenv("STICKLLM_A0_PLUGIN_REVIEW", str(path))
    root = _plugin(tmp_path, "stranger")
    decision = mod.plugin_catalog_decision("stranger", root, unlocked=False, catalog={})
    assert decision["ok"] is False
    mod.record_plugin_needs_review("stranger", decision["reason"], path)
    listed = mod.read_plugin_needs_review(path)
    assert listed == [{"id": "stranger", "reason": "not on the allowlist"}]


def test_allowlist_file_matches_the_hash_function():
    mod = _load()
    doc = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    assert doc["agent_zero"] == "v2.15"
    assert doc["plugins"]
    for row in doc["plugins"]:
        assert row["verdict"] in ("ALLOW", "ALLOW-WITH-NOTE")
        assert len(row["sha256"]) == 64
        assert row["commit"]
