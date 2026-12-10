"""Items 10 + 12 (ISS-280 ADVMERGE1, ISS-279 CTXSHOW1): Advanced merged, loaded context shown."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "ui/index.html").read_text(encoding="utf-8")
JS = (ROOT / "ui/app.js").read_text(encoding="utf-8")


def _section(html: str, sid: str) -> str:
    return html.split(f'id="{sid}"', 1)[1].split("</section>", 1)[0]


def test_advanced_panel_is_gone():
    assert 'data-sec="advanced"' not in HTML and 'id="sec-advanced"' not in HTML
    assert '<details class="adv" id="advanced">' not in HTML and "<summary>Advanced</summary>" not in HTML
    assert "loadAdvModel" not in JS and "saveAdvModel" not in JS and 'sec === "advanced"' not in JS


def test_every_old_setting_has_a_home():
    models = _section(HTML, "sec-models")
    cfg = HTML.split('id="modelCfg"', 1)[1].split("<!-- Fixed bottom load bar", 1)[0]
    # Models page: Model card (quick pick + ctx slider + KV + sampling) and the all-models card.
    for el in ("presets", "ctx", "kvSeg", "temp", "topp", "topk", "rep", "maxtok", "resetPreset",
               "advGpus", "advPin", "advGpuSave", "advDefaultModel", "advOverride", "advOverrideSave",
               "advOverrideReset", "advAppAgent"):
        assert f'id="{el}"' in models, el
    # Per-model (old Advanced per-model block) -> Config card.
    for el in ("mcfgCtx", "mcfgNglMode", "mcfgCtk", "mcfgCtv", "mcfgPar", "mcfgOt", "mcfgGpuPin",
               "mcfgMmap", "mcfgMlock", "mcfgCtxLoaded"):
        assert f'id="{el}"' in cfg, el


def test_ui_copies_identical():
    for f in ("index.html", "app.js"):
        assert (ROOT / "ui" / f).read_bytes() == (ROOT / "overlay/opt/stickllm/ui" / f).read_bytes(), f


def _collect(fields: dict) -> dict:
    start = JS.index("function mcfgNum(v)")
    end = JS.index("let mcfgSampleDefaults")
    script = (
        "const vals = " + json.dumps(fields) + ";\n"
        "const $ = (sel) => (sel.slice(1) in vals ? { value: vals[sel.slice(1)] } : null);\n"
        + JS[start:end]
        + "\nprocess.stdout.write(JSON.stringify(mcfgCollect()));\n"
    )
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_config_card_saves_old_advanced_fields():
    import shutil

    if not shutil.which("node"):
        import pytest

        pytest.skip("node not installed")
    got = _collect({
        "mcfgCtx": "custom", "mcfgCtxCustom": "49152", "mcfgNglMode": "number", "mcfgNgl": "30",
        "mcfgCtk": "q8_0", "mcfgCtv": "q4_0", "mcfgPar": "2", "mcfgOt": "exps=CPU", "mcfgGpuPin": "1",
        "mcfgMmap": "0", "mcfgMlock": "1", "mcfgSpec": "off",
    })
    assert got["ctx"] == 49152 and got["ngl"] == 30 and got["ctk"] == "q8_0" and got["ctv"] == "q4_0"
    assert got["parallel"] == 2 and got["override_tensor"] == "exps=CPU" and got["gpu_pin"] == 1
    assert got["mmap"] is False and got["mlock"] is True
    blank = _collect({"mcfgPar": "", "mcfgOt": "", "mcfgGpuPin": "", "mcfgMmap": "", "mcfgMlock": ""})
    for k in ("parallel", "override_tensor", "gpu_pin", "mmap", "mlock"):
        assert k not in blank


def _control():
    pytest.importorskip("fcntl")
    ld = importlib.machinery.SourceFileLoader("stickllm_control_t", str(ROOT / "overlay/usr/local/bin/stickllm-control"))
    spec = importlib.util.spec_from_loader("stickllm_control_t", ld)
    mod = importlib.util.module_from_spec(spec)
    ld.exec_module(mod)
    return mod


def test_ctx_status_reports_fit_drop(monkeypatch):
    mod = _control()
    monkeypatch.setattr(mod, "active_ctx_size", lambda: 65536)
    props = {"default_generation_settings": {"n_ctx": 8192}}
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(props), stderr=""))
    cs = mod.ctx_status_for("m", active=True)
    assert cs["requested"] == 65536 and cs["loaded"] == 8192 and "8K" in cs["note"] and "--fit" in cs["note"]
    props = {"default_generation_settings": {"n_ctx": 65536}}
    cs = mod.ctx_status_for("m", active=True)
    assert cs["loaded"] == 65536 and "note" not in cs
    assert mod.ctx_status_for("m", active=False) == {"active": False, "default": 65536, "floor": 32768}


def test_profile_ctx_matches_control_default():
    mod = _control()
    for rel in ("overlay/etc/stickllm/profile.toml", "config/profiles/amd-rtx3090.toml"):
        prof = tomllib.loads((ROOT / rel).read_text(encoding="utf-8"))
        assert prof["inference"]["ctx_size"] == mod.LLAMA_CTX_DEFAULT == 65536, rel
    assert re.search(r'<input type="range" id="ctx"[^>]*value="65536"', HTML)
