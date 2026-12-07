"""Catalog-driven PLE companions (badge + download + load gate)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"


def _load():
    sys.path.insert(0, str(LIB))
    path = LIB / "stickllm_ple.py"
    spec = importlib.util.spec_from_file_location("stickllm_ple_test", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_catalog_ple_rows_parse():
    m = _load()
    rows = m.parse_ple_catalog(catalog_path=ROOT / "config" / "models" / "catalog.toml")
    ids = {r["id"] for r in rows}
    assert "qwen4-35b-a3b-ngram-bf16" in ids
    assert "qwen4-35b-a3b-strata-ple-q8" in ids


def test_match_iq3s_and_compact():
    m = _load()
    rows = m.parse_ple_catalog(catalog_path=ROOT / "config" / "models" / "catalog.toml")
    iq3 = m.match_ple_companion(
        {
            "id": "local-qwen4",
            "name": "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf",
            "path": "/models/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf",
            "engine": "llama.cpp",
        },
        rows,
    )
    assert iq3 and "ngram" in iq3["ple_file"]
    compact = m.match_ple_companion(
        {
            "id": "qwen4-compact",
            "name": "Qwen4-35B-A3B Compact",
            "path": "/data/Qwen4-35B-A3B-Compact.strata",
            "engine": "strata",
            "format": "strata",
            "family": "qwen4-35b-a3b",
        },
        rows,
    )
    assert compact and compact["ple_file"].endswith("PLE-Q8_0.gguf")


def test_spark_unflagged():
    m = _load()
    rows = m.parse_ple_catalog(catalog_path=ROOT / "config" / "models" / "catalog.toml")
    assert (
        m.match_ple_companion(
            {"id": "spark", "name": "Spark X2.6 4B Q8_0.gguf", "engine": "llama.cpp"},
            rows,
        )
        is None
    )


def test_ple_ready_on_disk(tmp_path):
    m = _load()
    model = tmp_path / "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
    model.write_bytes(b"GGUF" + b"\0" * 64)
    ngram_dir = tmp_path / "ngram"
    ngram_dir.mkdir()
    ngram = ngram_dir / "Qwen4-35B-A3B-ngram-BF16.gguf"
    ngram.write_bytes(b"x" * 2_000_000)
    comp = {
        "ple_file": "ngram/Qwen4-35B-A3B-ngram-BF16.gguf",
        "ple_bytes": 2_000_000,
    }
    assert m.ple_ready(model, comp) is True
    assert "ngram" in m.find_ple_on_disk(model, comp).replace("\\", "/")
