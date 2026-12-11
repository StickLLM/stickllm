"""Nit: Config card "Model defaults" fills sampling from the selected model's metadata."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "overlay/usr/local/bin/stickllm-control"
APP = ROOT / "ui/app.js"
HTML = ROOT / "ui/index.html"


@pytest.fixture(scope="module")
def ctl():
    loader = importlib.machinery.SourceFileLoader("stickllm_control_model_defaults", str(CTL))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _gguf(path: Path, kv: dict) -> Path:
    def s(text: str) -> bytes:
        b = text.encode()
        return struct.pack("<Q", len(b)) + b

    body = b""
    for key, val in kv.items():
        body += s(key)
        if isinstance(val, str):
            body += struct.pack("<I", 8) + s(val)
        elif isinstance(val, int):
            body += struct.pack("<I", 5) + struct.pack("<i", val)
        else:
            body += struct.pack("<I", 6) + struct.pack("<f", float(val))
    path.write_bytes(b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, len(kv)) + body)
    return path


def test_gguf_sampling_keys_win(ctl, tmp_path):
    p = _gguf(
        tmp_path / "Qwen3.5-9B-Q4_K_M.gguf",
        {
            "general.name": "Qwen3.5 9B",
            "general.sampling.temp": 0.6,
            "general.sampling.top_k": 40,
            "general.sampling.top_p": 0.95,
            "general.sampling.min_p": 0.05,
        },
    )
    d, src = ctl.model_sample_defaults(str(p), "Qwen3.5 9B")
    assert src == "gguf"
    assert d["top_k"] == 40 and abs(d["temp"] - 0.6) < 1e-6 and abs(d["top_p"] - 0.95) < 1e-6
    assert abs(d["min_p"] - 0.05) < 1e-6


def test_qwen35_without_metadata_uses_recommendation(ctl, tmp_path):
    p = _gguf(tmp_path / "Qwen3.5-4B-Q4_K_M.gguf", {"general.name": "Qwen3.5 4B"})
    d, src = ctl.model_sample_defaults(str(p), "")
    assert src == "qwen35"
    assert d == ctl.QWEN35_SAMPLE_DEFAULTS


def test_other_model_without_metadata_gets_nothing(ctl, tmp_path):
    p = _gguf(tmp_path / "Spark-X2.6-4B-Q8_0.gguf", {"general.name": "Spark X2.6 4B"})
    assert ctl.model_sample_defaults(str(p), "Spark X2.6 4B") == ({}, "")


def test_load_settings_get_returns_model_defaults():
    src = CTL.read_text(encoding="utf-8")
    assert '"sample_defaults": sample_defaults,' in src
    assert '"sample_defaults_source": sample_source,' in src


def test_ui_button_renamed_and_uses_model_defaults():
    html = HTML.read_text(encoding="utf-8")
    assert 'id="mcfgModelDefaults"' in html and ">Model defaults</button>" in html
    assert "mcfgQwen35" not in html
    app = APP.read_text(encoding="utf-8")
    assert "mcfgQwen35" not in app
    assert "mcfgSampleDefaults = (j && typeof j.sample_defaults" in app
    body = app[app.index('$("#mcfgModelDefaults").onclick') :][:900]
    assert '"0.7"' not in body  # no hard-coded Qwen3.5 numbers in the button
