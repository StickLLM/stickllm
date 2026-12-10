"""DM1 / ISS-177 decisions 2-4: 64K default context with safe fallbacks, Apache-2.0 attribution for the baked model."""
import hashlib
import re
from pathlib import Path

import test_ctx_honour_iss179 as t

ROOT = Path(__file__).resolve().parents[1]
APPS = [ROOT / "overlay/opt/stickllm/ui/app.js", ROOT / "ui/app.js"]
HTMLS = [ROOT / "overlay/opt/stickllm/ui/index.html", ROOT / "ui/index.html"]
LIC = ROOT / "licenses" / "Spark-X2.6-4B-GGUF-LICENSE.txt"
LIC_SHA = "525c465ab952779d2d360a9ff36f7f49ae018a23d80302ff839a850a77784c36"
SPARK_SHA = "145c2aa606820663f26ad530b8fc141ed885e2e9ca29f9be7c3bfe8931d58b81"


def _txt(p):
    return p.read_text(encoding="utf-8")


def test_default_ctx_is_64k_on_gpu_and_floor_on_cpu(monkeypatch):
    c = t._load()
    assert c.LLAMA_CTX_DEFAULT == 65536
    assert c.LLAMA_CTX_DEFAULT_CPU == c.LLAMA_CTX_FLOOR == 32768
    monkeypatch.setattr(c, "planning_gpu_rows", lambda: [t._vk()])
    assert c.default_ctx_for({"backend": "vulkan"}) == 65536
    assert c.default_ctx_for({"backend": "cpu"}) == 32768
    monkeypatch.setattr(c, "planning_gpu_rows", lambda: [])
    assert c.default_ctx_for({}) == 32768


def test_default_ctx_falls_back_if_gpu_probe_fails(monkeypatch):
    c = t._load()

    def boom():
        raise RuntimeError("probe failed")

    monkeypatch.setattr(c, "planning_gpu_rows", boom)
    assert c.default_ctx_for({}) == 32768


def test_activate_uses_default_ctx_when_none_given():
    src = _txt(ROOT / "overlay/usr/local/bin/stickllm-control")
    assert re.search(r"if ctx_size is None:\n\s+ctx = default_ctx_for\(m\)", src)


def test_64k_request_caps_safely_on_small_cards():
    c = t._load()
    # 4 GB: still lands on the 32K floor (ISS-179). 6 GB: ISS-269's smaller
    # compute buffer may fit between floor and 64K — must shrink, never stay 64K.
    cases = (
        (4096, 3800, 37, c.LLAMA_CTX_FLOOR, c.LLAMA_CTX_FLOOR),
        (6144, 5800, 37, c.LLAMA_CTX_FLOOR, 65535),
    )
    for total, free, layers_lt, ctx_lo, ctx_hi in cases:
        p = c.plan_gpu_fit(file_bytes=t.SPARK_BYTES, ctx=65536, meta=t.SPARK_META,
                           gpus=[t._vk(total=total, free=free)], kv_type="q8_0")
        assert p["ok"] and not p.get("ctx_unfit"), (total, p)
        assert ctx_lo <= p["ctx"] <= ctx_hi, (total, p)
        assert p["ctx_shrunk_from"] == 65536, (total, p)
        assert p["fit"] == "partial" and 0 < p["n_gpu_layers"] < layers_lt, (total, p)


def test_64k_is_honoured_on_8gb_and_up():
    c = t._load()
    for total, free in ((8192, 7865), (12288, 11800), (24576, 24000)):
        p = c.plan_gpu_fit(file_bytes=t.SPARK_BYTES, ctx=65536, meta=t.SPARK_META,
                           gpus=[t._vk(total=total, free=free)], kv_type="q8_0")
        assert p["ctx"] == 65536 and p["fit"] == "full", (total, p)


def test_cpu_only_plan_runs_on_cpu():
    c = t._load()
    p = c.plan_gpu_fit(file_bytes=t.SPARK_BYTES, ctx=32768, meta=t.SPARK_META, gpus=[], kv_type="q8_0")
    assert p["ok"] and p["fit"] == "cpu" and p["n_gpu_layers"] == 0, p


def test_ui_defaults_to_64k_with_cpu_floor():
    for app in APPS:
        s = _txt(app)
        assert "const DEFAULT_CTX = 65536;" in s, app
        assert "const DEFAULT_CTX_CPU = LLAMA_CTX_FLOOR;" in s, app
        assert 'ctx_size: +($("#ctx")?.value || defaultCtx())' in s, app
        assert 'else applyPreset("balanced")' in s, app
        assert 'else applyPreset("fast")' not in s, app
        assert "cpuOnlyHost() && !localStorage.getItem(TUNE_KEY)" in s, app
    for h in HTMLS:
        assert re.search(r'id="ctx" min="32768" max="131072" step="1024" value="65536"', _txt(h)), h
    assert _txt(HTMLS[0]) == _txt(HTMLS[1])


def test_licence_is_verbatim_apache_with_copyright():
    b = LIC.read_bytes()
    assert hashlib.sha256(b).hexdigest() == LIC_SHA
    s = b.decode("utf-8")
    assert "Apache License" in s and "Version 2.0, January 2004" in s
    assert "Copyright 2026 XHToken" in s


def test_notices_credit_spark_in_the_existing_places():
    n = _txt(ROOT / "THIRD_PARTY_NOTICES.md")
    for needle in (
        "## Spark X2.6 4B", "https://huggingface.co/XHToken/Spark-X2.6-4B-GGUF",
        "Apache License 2.0", "Copyright 2026 XHToken", "Modifications: none", SPARK_SHA, LIC_SHA,
        "LICENSE-Spark-X2.6-4B-GGUF.txt",
    ):
        assert needle in n, needle
    assert "Spark X2.6 4B Q8_0" in _txt(ROOT / "README.md") and "Apache-2.0" in _txt(ROOT / "README.md")
    for h in HTMLS:
        assert 'href="/THIRD_PARTY_NOTICES.md"' in _txt(h), h


def test_source_note_matches_catalog_and_model_card():
    s = _txt(ROOT / "licenses" / "Spark-X2.6-4B-GGUF-SOURCE.txt")
    assert SPARK_SHA in s and "XHToken" in s and "Apache" in s and "None." in s
    cat = _txt(ROOT / "config/models/catalog.toml")
    assert SPARK_SHA in cat


def test_build_ships_licence_next_to_model_and_in_ui():
    b = _txt(ROOT / "scripts/lib/docker-build-live.sh")
    assert LIC_SHA in b and "sha256sum -c" in b
    assert "appagent/LICENSE-Spark-X2.6-4B-GGUF.txt" in b
    assert "ui/licenses/${SPARK_LIC}" in b
    assert "SOURCE-Spark-X2.6-4B-GGUF.txt" in b
    assert (ROOT / "licenses" / "Spark-X2.6-4B-GGUF-SOURCE.txt").is_file()
    assert "licenses/*.txt -text" in _txt(ROOT / ".gitattributes")
