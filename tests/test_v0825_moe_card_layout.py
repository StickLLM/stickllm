"""v0.8.25 items 27/28: MoE expert-cache flags + card section + per-GPU model defaults; config
card layout (column, 90vh, scrolling body, pinned actions) and the UI-01 self-test judge."""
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
BIN = ROOT / "overlay/usr/local/bin"
LIB = ROOT / "overlay/usr/local/lib"
DEFAULTS = ROOT / "overlay/opt/stickllm/model-defaults.toml"


def _load(name: str, path: Path):
    try:
        import fcntl  # noqa: F401
    except ImportError:
        sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ctl():
    return _load("stickllm_control_v0825_moe", BIN / "stickllm-control")


@pytest.fixture(scope="module")
def launch():
    return _load("stickllm_llama_launch_v0825", LIB / "stickllm_llama_launch.py")


@pytest.fixture(scope="module")
def md():
    return _load("stickllm_model_defaults_v0825", LIB / "stickllm_model_defaults.py")


# ---- item 27: flags -------------------------------------------------------------------

def test_override_accepts_moe_flags(launch):
    r = launch.parse_allowlisted_override("-ngl 99 --fit off -cmoe --moe-cache-mib 3500 --moe-cache-cpu-share 0.9 --spec-type draft-mtp --spec-draft-n-max 2")
    assert r["ok"], r
    assert r["argv"] == ["-ngl", "99", "--fit", "off", "-cmoe", "--moe-cache-mib", "3500",
                         "--moe-cache-cpu-share", "0.9", "--spec-type", "draft-mtp", "--spec-draft-n-max", "2"]


@pytest.mark.parametrize("bad", [
    "--moe-cache-mib -5", "--moe-cache-mib lots", "--moe-cache-mib 999999",
    "--moe-cache-cpu-share 1.5", "--moe-cache-cpu-share x", "--spec-draft-n-max 0", "--moe-cache-mib",
])
def test_override_rejects_bad_moe_values(launch, bad):
    assert not launch.parse_allowlisted_override(bad)["ok"], bad


def test_card_settings_validate_and_build_argv(ctl):
    s = ctl.clean_load_settings({"ngl_mode": "all", "moe_cache": True, "moe_cache_mib": "3500",
                                 "moe_cache_cpu_share": "0.9", "spec": "draft-mtp", "spec_n_max": "2"})
    assert s["moe_cache"] is True and s["moe_cache_mib"] == 3500 and s["moe_cache_cpu_share"] == 0.9
    argv = ctl.model_card_argv(s)
    assert argv[:4] == ["-ngl", "99", "--fit", "off"]
    assert argv[argv.index("-cmoe"):argv.index("-cmoe") + 5] == ["-cmoe", "--moe-cache-mib", "3500", "--moe-cache-cpu-share", "0.9"]
    assert argv[-4:] == ["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"]
    off = ctl.model_card_argv(ctl.clean_load_settings({"moe_cache": False, "moe_cache_mib": 3500}))
    assert "-cmoe" not in off and "--moe-cache-mib" not in off
    for bad in ({"moe_cache_mib": -1}, {"moe_cache_cpu_share": 2}, {"spec_n_max": 99}):
        with pytest.raises(ValueError):
            ctl.clean_load_settings(bad)


def test_card_argv_passes_launcher_allowlist(ctl, launch):
    s = ctl.clean_load_settings({"ngl_mode": "all", "moe_cache": True, "moe_cache_mib": 3500,
                                 "moe_cache_cpu_share": 0.9, "spec": "draft-mtp", "spec_n_max": 2, "threads": 6})
    r = launch.parse_allowlisted_override(" ".join(ctl.model_card_argv(s)))
    assert r["ok"] and not r["dropped"], r


def test_card_last_measured_gpu_backend_sanitized(ctl):
    s = ctl.clean_load_settings({"last_gpu": "Radeon RX 570; rm -rf /", "last_backend": "vulkan"})
    assert s["last_backend"] == "vulkan" and ";" not in s["last_gpu"]
    assert "last_backend" not in ctl.clean_load_settings({"last_backend": "rocm"})


# ---- item 27: per-GPU defaults ----------------------------------------------------------

def test_defaults_rx570_row_matches_measured_recipe(md):
    t = md.load_table(DEFAULTS)
    r = md.pick_defaults("Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf", backend="vulkan", vram_mib=8192, is_moe=True, table=t)
    assert r["kind"] == "row" and "RX 570" in r["name"] and "24.2 tok/s" in r["measured"]
    assert r["settings"] == {"ngl_mode": "all", "moe_cache": True, "moe_cache_mib": 3500, "moe_cache_cpu_share": 0.9,
                             "spec": "draft-mtp", "spec_n_max": 2, "ctx": 65536, "ctk": "q8_0", "ctv": "q8_0", "threads": 6}


def test_defaults_24gb_no_expert_cache(md):
    t = md.load_table(DEFAULTS)
    r = md.pick_defaults("qwen4-35b-a3b-q4_k_m.gguf", backend="cuda", vram_mib=24576, is_moe=True, table=t)
    assert r["kind"] == "row" and r["settings"]["moe_cache"] is False and r["settings"]["spec_n_max"] == 2


def test_defaults_scale_between_and_fit_below(md):
    t = md.load_table(DEFAULTS)
    r12 = md.pick_defaults("Qwen4-35B-A3B.gguf", backend="cuda", vram_mib=12288, is_moe=True, table=t)
    assert r12["kind"] == "scale" and r12["settings"]["moe_cache"] is True
    want = round(3500 * (12288 - 800) / (8192 - 800) / 50) * 50
    assert r12["settings"]["moe_cache_mib"] == want  # ~5450 MiB on 12 GB
    r4 = md.pick_defaults("Qwen4-35B-A3B.gguf", backend="vulkan", vram_mib=2048, is_moe=True, table=t)
    assert r4["kind"] == "fit" and r4["settings"]["ngl_mode"] == "auto"
    assert md.pick_defaults("Llama-3-8B.gguf", backend="cuda", vram_mib=24576, is_moe=False, table=t) is None


def test_defaults_rows_pass_card_validation(ctl, md):
    t = md.load_table(DEFAULTS)
    for e in (t.get("row") or []) + (t.get("scale") or []):
        ctl.clean_load_settings(e.get("settings") or {})


def test_load_settings_get_exposes_defaults_and_moe(ctl):
    src = (BIN / "stickllm-control").read_text(encoding="utf-8")
    body = src.split('if action == "load_settings_get":', 1)[1].split('if action == "load_settings_set":', 1)[0]
    for key in ('"is_moe"', '"card_defaults"', '"hw"'):
        assert key in body
    assert '"moe_cache", "spec_n_max"' in src  # card_has keys


# ---- item 28: layout ------------------------------------------------------------------

UI = ROOT / "ui"
OV = ROOT / "overlay/opt/stickllm/ui"


@pytest.mark.parametrize("f", ["index.html", "app.js", "style.css"])
def test_ui_and_overlay_copies_identical(f):
    assert (UI / f).read_bytes() == (OV / f).read_bytes(), f


def test_card_markup():
    html = (UI / "index.html").read_text(encoding="utf-8")
    card = html.split('id="modelCfg"', 1)[1].split("<!-- Fixed bottom load bar", 1)[0]
    assert "max-width:560px" not in card
    assert 'id="mcfgFile"' in card and 'class="bd" tabindex="0"' in card
    assert re.search(r'<div id="mcfgMoeWrap" hidden>', card) and 'id="mcfgMoeMib"' in card and 'id="mcfgMoeShare"' in card
    hd = card.index('class="hd"')
    assert hd < card.index('id="mcfgClose"') < card.index('class="bd"')
    assert card.index('id="mcfgMsg"') > card.index('class="actions"')


def test_card_css_column_scroll_pinned():
    css = (UI / "style.css").read_text(encoding="utf-8")
    rule = lambda sel: re.search(re.escape(sel) + r"\{([^}]*)\}", css).group(1)
    m = rule("#modelCfg .modal")
    assert "flex-direction:column" in m and "max-height:90vh" in m and "width:min(720px,96vw)" in m
    assert "overflow-y:auto" in rule("#modelCfg .modal>.bd") and "min-height:0" in rule("#modelCfg .modal>.bd")
    assert "width:12px" in rule("#modelCfg .modal>.bd::-webkit-scrollbar")
    assert "position:sticky" in rule("#modelCfg .actions") and "bottom:0" in rule("#modelCfg .actions")
    assert "repeat(2,minmax(0,1fr))" in rule("#modelCfg .row2")
    assert "text-overflow:ellipsis" in rule("#modelCfg #mcfgTitle")


def test_card_js_short_name_defaults_label_measured():
    js = (UI / "app.js").read_text(encoding="utf-8")
    assert '.replace(/-\\d{5}-of-\\d{5}$/i, "")' in js
    assert 'mcfgCardDefaults.name || "Model defaults"' in js
    assert "last_backend" in js and "last_gpu" in js and "(on ${where})" in js
    assert 'e.key === "Escape"' in js
    assert "/[?&]selftest=mcfg\\b/" in js


# ---- item 32: UI-01 judge with real probe output (headless Chrome, this run) -------------

OLD = [  # f7cd5a2 card (inline max-width:560px, .modal flex row)
    '{"scrollbar_css_px":0,"vw":1904,"vh":985,"modal_w":560,"modal_h":800,"bd_scroll":991,"bd_client":798,"scrollbar_w":0,"overflow_y":"visible","hd_above_bd":false,"actions_visible":false}',
    '{"scrollbar_css_px":0,"vw":1264,"vh":505,"modal_w":560,"modal_h":457,"bd_scroll":991,"bd_client":455,"scrollbar_w":0,"overflow_y":"visible","hd_above_bd":false,"actions_visible":false}',
]
NEW = [
    '{"scrollbar_css_px":12,"vw":1904,"vh":985,"modal_w":720,"modal_h":887,"bd_scroll":1219,"bd_client":822,"scrollbar_w":0,"overflow_y":"auto","hd_above_bd":true,"actions_visible":true}',
    '{"scrollbar_css_px":12,"vw":1264,"vh":505,"modal_w":720,"modal_h":455,"bd_scroll":1219,"bd_client":390,"scrollbar_w":0,"overflow_y":"auto","hd_above_bd":true,"actions_visible":true}',
]


@pytest.fixture(scope="module")
def rs():
    sys.path.insert(0, str(ROOT / "tools/selftest"))
    return _load("run_selftest_v0825_ui", ROOT / "tools/selftest/run-selftest.py")


def test_ui01_judge_old_fails_new_passes(rs):
    out = lambda rows: "\n".join("MCFG_LAYOUT " + r for r in rows)
    res, note = rs.judge("UI-01", 0, out(OLD), "", {})
    assert res == "FAIL" and "header beside the body" in note and "does not scroll" in note
    res, note = rs.judge("UI-01", 0, out(NEW), "", {})
    assert res == "PASS", note
    assert rs.judge("UI-01", 0, "MCFG_LAYOUT none size=1920,1080\n", "", {})[0] == "FAIL"
    nosb = NEW[1].replace('"scrollbar_css_px":12', '"scrollbar_css_px":0')
    assert rs.judge("UI-01", 0, out([NEW[0], nosb]), "", {})[0] == "FAIL"
