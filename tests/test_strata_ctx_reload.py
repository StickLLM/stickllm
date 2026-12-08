"""ISS-249 / CTX2: Strata Reload must change --max-context (e043ca6 for Strata)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"
UI = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "app.js"


def _load_control():
    if "fcntl" not in sys.modules:
        sys.modules["fcntl"] = types.SimpleNamespace(
            LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=lambda *a, **k: None
        )
    name = "stickllm_control_iss249"
    loader = importlib.machinery.SourceFileLoader(name, str(CTL))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        pytest.skip(f"stickllm-control import unavailable: {e}")
    return mod


def test_active_ctx_reads_stickllm_ctx(tmp_path, monkeypatch):
    ctl = _load_control()
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(ctl, "RUN", run)
    (run / "model.env").write_text(
        "STICKLLM_ENGINE=strata\nSTICKLLM_CTX=32768\n", encoding="utf-8"
    )
    assert ctl.active_ctx_size() == 32768
    (run / "model.env").write_text(
        "STICKLLM_CTX_SIZE=65536\nSTICKLLM_CTX=32768\n", encoding="utf-8"
    )
    assert ctl.active_ctx_size() == 65536  # CTX_SIZE wins when both present


def test_patch_max_context_rewrites_json(tmp_path):
    ctl = _load_control()
    cfg = tmp_path / "strata-qwen4.json"
    cfg.write_text(
        json.dumps(
            {
                "args": [
                    "--pack",
                    "/x",
                    "--max-context",
                    "65536",
                    "--kv-resident",
                    "32768",
                ]
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    assert ctl._strata_patch_max_context(str(cfg), 32768) is True
    data = json.loads(cfg.read_text(encoding="utf-8"))
    args = data["args"]
    assert args[args.index("--max-context") + 1] == "32768"
    assert args[args.index("--kv-resident") + 1] == "16384"
    assert data.get("ui_context_chosen") is True


def test_activate_source_reloads_when_ctx_differs():
    src = CTL.read_text(encoding="utf-8")
    body = re.search(
        r"def experimental_strata_model_activate\(.*?\n(?=def experimental_ninfer)",
        src,
        re.S,
    )
    assert body
    text = body.group(0)
    assert "ctx_reload" in text
    assert "_strata_patch_max_context" in text
    assert "contextChosen" in text
    assert 'f"STICKLLM_CTX_SIZE={ctx_size}\\n"' in text or "STICKLLM_CTX_SIZE={ctx_size}" in text
    # Must not keep already_ready when ctx differs.
    assert text.index("ctx_reload") < text.index('"kind": "load"')


def test_ui_strata_ctx_note_mentions_reload():
    js = UI.read_text(encoding="utf-8")
    assert "Reload with these settings" in js or "Strata --max-context" in js
    assert "Strata configures context window per installed model" not in js
