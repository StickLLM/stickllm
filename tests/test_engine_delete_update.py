"""Experimental engine Delete (DELETE_ENGINE) and Update (latest tag)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"


def _load():
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    loader = importlib.machinery.SourceFileLoader("stickllm_control_eng", str(CTL))
    spec = importlib.util.spec_from_loader("stickllm_control_eng", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class _Eng:
    def __init__(self, root: Path, *, tag="v1", active="llama.cpp", latest="v2"):
        self.ENGINES_ROOT = root
        self.tag = tag
        self.active = active
        self.latest = latest
        self.api = "https://example.invalid/releases/latest"

    def normalize_engine_id(self, raw: str) -> str:
        return str(raw or "").strip().lower()

    def scan_installed_engines(self):
        dest = self.ENGINES_ROOT / "strata" / self.tag
        if not dest.is_dir():
            return {}
        return {"strata": {"engine": "strata", "tag": self.tag, "dest": str(dest), "installed": True}}

    def read_active_engine(self):
        return {"engine": self.active}

    def engine_api_for(self, engine: str) -> str:
        if engine == "future-engine":
            raise ValueError(f"unknown engine {engine}")
        return self.api

    def fetch_github_latest(self, _api: str):
        return {"tag_name": self.latest}


def test_delete_refuses_without_phrase():
    ctl = _load()
    out = ctl.experimental_engine_delete({"engine": "strata", "confirm": "delete"})
    assert out["ok"] is False
    assert "DELETE_ENGINE" in out["error"]


def test_delete_removes_engine_tree(tmp_path, monkeypatch):
    ctl = _load()
    eng = _Eng(tmp_path)
    pack = tmp_path / "strata" / "v1"
    pack.mkdir(parents=True)
    (pack / "engine.bin").write_bytes(b"x" * 32)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: eng)
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: None)
    monkeypatch.setattr(ctl, "vault_download_models_dir", lambda: None)
    out = ctl.experimental_engine_delete({"engine": "strata", "confirm": "DELETE_ENGINE"})
    assert out["ok"] is True, out
    assert not (tmp_path / "strata").exists()
    assert "models" in out["note"].lower()


def test_delete_preview_reports_size_and_cleans_models_dir(tmp_path, monkeypatch):
    """Item 55: preview size; Delete removes models/<engine>/ including .part."""
    ctl = _load()
    eng = _Eng(tmp_path)
    pack = tmp_path / "strata" / "v1"
    pack.mkdir(parents=True)
    (pack / "engine.bin").write_bytes(b"E" * 40)
    models = tmp_path / "models"
    mtree = models / "strata"
    mtree.mkdir(parents=True)
    (mtree / "weights.bin").write_bytes(b"M" * 80)
    (mtree / "chunk.part").write_bytes(b"P" * 20)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: eng)
    monkeypatch.setattr(ctl, "get_preferred_models_dir", lambda: models)
    monkeypatch.setattr(ctl, "vault_download_models_dir", lambda: None)
    prev = ctl.experimental_engine_delete({"engine": "strata", "preview": True})
    assert prev["ok"] is True and prev["preview"] is True
    assert prev["total_bytes"] >= 140
    assert prev["part_bytes"] >= 20
    assert "GB" in (prev.get("note") or "") or prev["freed_gb"] is not None
    out = ctl.experimental_engine_delete({"engine": "strata", "confirm": "DELETE_ENGINE"})
    assert out["ok"] is True, out
    assert not pack.exists()
    assert not mtree.exists()
    assert out["freed_bytes"] >= 140


def test_update_reports_current_tag(tmp_path, monkeypatch):
    ctl = _load()
    eng = _Eng(tmp_path, tag="v2", latest="v2")
    (tmp_path / "strata" / "v2").mkdir(parents=True)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: eng)
    out = ctl.experimental_engine_update({"engine": "strata"})
    assert out["ok"] is True
    assert out["up_to_date"] is True
    assert out["latest"] == "v2"


def test_update_starts_download_when_newer(tmp_path, monkeypatch):
    ctl = _load()
    eng = _Eng(tmp_path, tag="v1", latest="v9")
    (tmp_path / "strata" / "v1").mkdir(parents=True)
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: eng)
    monkeypatch.setattr(
        ctl,
        "experimental_engine_download",
        lambda params: {"ok": True, "started": True, "engine": params.get("engine")},
    )
    out = ctl.experimental_engine_update({"engine": "strata"})
    assert out["ok"] is True
    assert out.get("up_to_date") is not True
    assert out["latest"] == "v9"
    assert "v1" in out["note"] and "v9" in out["note"]


def test_engine_buttons_are_a_block_of_four():
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert "expEngActions" in js
    assert "data-exp-update" in js
    assert "data-exp-delete" in js
    assert 'typeWord: "DELETE_ENGINE"' in js
    assert "experimental_engine_update" in js
    assert "experimental_engine_delete" in js
    assert 'id="cfType"' in html
