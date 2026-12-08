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
    by_id = {r["id"]: r for r in rows}
    strata = by_id["qwen4-35b-a3b-strata-ple-q8"]
    assert strata["mtp_file"].endswith("MTP.strata")
    assert int(strata["mtp_bytes"]) > 50_000_000
    assert m.companion_has_mtp(strata) is True
    llama = by_id["qwen4-35b-a3b-ngram-bf16"]
    assert m.companion_has_mtp(llama) is False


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


def test_qwen35_not_flagged_as_qwen4_ple():
    m = _load()
    rows = m.parse_ple_catalog(catalog_path=ROOT / "config" / "models" / "catalog.toml")
    assert (
        m.match_ple_companion(
            {
                "id": "qwen35-4b-q4km",
                "name": "Qwen3.5-4B Q4_K_M",
                "engine": "llama.cpp",
                # Leaked enrich leftovers must not force a match.
                "needs_ple": True,
                "ple_file": "ngram/Qwen4-35B-A3B-ngram-BF16.gguf",
                "ple_repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
                "ple_bytes": 40960917504,
            },
            rows,
        )
        is None
    )


def test_parse_catalog_model_does_not_eat_ple_table():
    import re

    text = (ROOT / "config" / "models" / "catalog.toml").read_text(encoding="utf-8")
    blocks = re.split(r"\n\[\[model\]\]\n", text)[1:]
    assert blocks
    # Mirror stickllm-control parse_catalog truncation before key reads.
    last = re.split(r"\n\[\[?", blocks[-1], maxsplit=1)[0]
    assert "id = \"qwen35-4b-q4km\"" in last or 'id = "qwen35-4b-q4km"' in last
    assert "ple_file" not in last
    assert "needs_ple" not in last
    assert "[[ple]]" not in last


def test_strata_compact_custom_row_flagged():
    """Live Strata catalog ids like qwen4-35b-a3b-custom-qwen4-compact must badge."""
    m = _load()
    rows = m.parse_ple_catalog(catalog_path=ROOT / "config" / "models" / "catalog.toml")
    compact = m.match_ple_companion(
        {
            "id": "qwen4-35b-a3b-custom-qwen4-compact",
            "name": "Qwen4 Compact",
            "family": "custom",
            "model": "qwen4-35b-a3b-custom-qwen4-compact",
            "engine": "strata",
            "format": "strata",
            "source": "strata",
        },
        rows,
    )
    assert compact and compact["ple_file"].endswith("PLE-Q8_0.gguf")
    flash = m.match_ple_companion(
        {
            "id": "iq3_s",
            "name": "Qwen3.8-Flash-Next IQ3_S",
            "family": "qwen",
            "model": "IQ3_S",
            "engine": "strata",
            "format": "strata",
        },
        rows,
    )
    assert flash is None


def test_enrich_sets_needs_ple_on_strata_compact():
    m = _load()
    rows = m.parse_ple_catalog(catalog_path=ROOT / "config" / "models" / "catalog.toml")
    row = {
        "id": "qwen4-35b-a3b-compact",
        "name": "Qwen Qwen4-35B-A3B Compact",
        "family": "qwen4-35b-a3b",
        "model": "Compact",
        "engine": "strata",
        "format": "strata",
        "path": "",
    }
    m.enrich_model_ple_fields(row, companions=rows, model_path="")
    assert row.get("needs_ple") is True
    assert str(row.get("ple_file") or "").endswith("PLE-Q8_0.gguf")
    assert row.get("needs_mtp") is True
    assert str(row.get("mtp_file") or "").endswith("MTP.strata")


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


def test_find_mtp_beside_strata_weights(tmp_path, monkeypatch):
    m = _load()
    weights_dir = tmp_path / "mnt" / "Strata-data" / "Qwen4"
    weights_dir.mkdir(parents=True)
    weights = weights_dir / "Qwen4-35B-A3B-Compact.strata"
    weights.write_bytes(b"x" * 100)
    mtp = weights_dir / "Qwen4-35B-A3B-MTP.strata"
    mtp.write_bytes(b"m" * 51_000_000)
    cfg = tmp_path / "root" / "install" / "strata-compact.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        __import__("json").dumps(
            {"custom_source": str(weights), "args": ["--model", str(weights)]}
        ),
        encoding="utf-8",
    )
    allowed = str(weights_dir).replace("\\", "/")

    def _allow(p):
        text = str(p).replace("\\", "/")
        return text.startswith(allowed) or text.startswith("/mnt/")

    monkeypatch.setattr(m, "path_allowed_for_download", _allow)
    found = m.find_mtp_on_disk(cfg)
    assert found.replace("\\", "/").endswith("Qwen4-35B-A3B-MTP.strata")
    # Tiny stub must not count as ready.
    mtp.write_bytes(b"tiny")
    assert m.find_mtp_on_disk(cfg) == ""


def test_resolve_strata_config_json_to_mnt_weights(tmp_path, monkeypatch):
    """Strata configPath under /root must resolve dest to the .strata folder on /mnt."""
    m = _load()
    weights_dir = tmp_path / "mnt" / "stickllm-host" / "data" / "Strata-data" / "Qwen4"
    weights_dir.mkdir(parents=True)
    weights = weights_dir / "Qwen4-35B-A3B-Compact.strata"
    weights.write_bytes(b"x" * 100)
    ple = weights_dir / "Qwen4-35B-A3B-PLE-Q8_0.gguf"
    ple.write_bytes(b"y" * 2_000_000)
    cfg = tmp_path / "root" / "strata" / "install" / "strata-qwen4-compact.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        __import__("json").dumps(
            {
                "custom_source": str(weights),
                "args": [
                    "--model",
                    str(weights),
                    "--ple-gguf",
                    str(ple),
                ],
            }
        ),
        encoding="utf-8",
    )

    allowed_root = str(weights_dir).replace("\\", "/")

    def _allow(p):
        text = str(p).replace("\\", "/")
        return text.startswith(allowed_root) or text.startswith("/mnt/")

    monkeypatch.setattr(m, "path_allowed_for_download", _allow)
    anchor = m.resolve_ple_anchor(cfg)
    assert anchor["weights_path"].endswith("Compact.strata")
    assert Path(anchor["dest_dir"]) == weights_dir

    comp = {"ple_file": "Qwen4-35B-A3B-PLE-Q8_0.gguf", "ple_bytes": 2_000_000}
    found = m.find_ple_on_disk(cfg, comp)
    assert found.replace("\\", "/").endswith("Qwen4-35B-A3B-PLE-Q8_0.gguf")
    assert m.ple_ready(cfg, comp) is True

    row = {
        "id": "qwen4-35b-a3b-custom-qwen4-compact",
        "name": "Qwen4 Compact",
        "family": "custom",
        "model": "qwen4-35b-a3b-custom-qwen4-compact",
        "engine": "strata",
        "format": "strata",
        "path": str(cfg),
    }
    rows = m.parse_ple_catalog(catalog_path=ROOT / "config" / "models" / "catalog.toml")
    # Shrink catalog bytes so the tiny fixture counts as ready.
    for c in rows:
        if str(c.get("ple_file") or "").endswith("PLE-Q8_0.gguf"):
            c["ple_bytes"] = 2_000_000
            c["approx_size_gb"] = 0.002
    m.enrich_model_ple_fields(row, companions=rows, model_path=str(cfg))
    assert row.get("needs_ple") is True
    assert row.get("ple_ready") is True
    assert row.get("ple")
