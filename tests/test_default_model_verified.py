"""0.8.16 DM1: the default model (Spark X2.6 4B Q8_0) is manifest-driven and gated on a verified record.

Runbook: docs/CHANGE-DEFAULT-MODEL.md.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import re
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"
CATALOG = ROOT / "config" / "models" / "catalog.toml"
BUILD_LIVE = ROOT / "scripts" / "lib" / "docker-build-live.sh"
APP = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "app.js"
INDEX = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "index.html"
DEFAULT_ID = "spark-x26-4b-q8"
DEFAULT_FILE = "Spark-X2.6-4B-Q8_0.gguf"


def _ctl(monkeypatch):
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    monkeypatch.setenv("STICKLLM_CATALOG", str(CATALOG))
    loader = importlib.machinery.SourceFileLoader("stickllm_control_dm1", str(CTL))
    spec = importlib.util.spec_from_loader("stickllm_control_dm1", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _gate_source() -> str:
    return BUILD_LIVE.read_text(encoding="utf-8").split("<<'PYV'\n", 1)[1].split("\nPYV\n", 1)[0]


def test_default_row_carries_verified_record(monkeypatch):
    ctl = _ctl(monkeypatch)
    rows = {m["id"]: m for m in ctl.parse_catalog()}
    m = rows[DEFAULT_ID]
    v = m["verified"]
    assert v["verified"] is True
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", v["date"])
    assert v["tester"]
    assert any("8 GB" in h and "RX 580" in h for h in v["hardware"])
    assert any("24 GB" in h and "3090" in h for h in v["hardware"])
    joined = " ".join(v["checks"]).lower()
    assert "looping" in joined and "tool" in joined and "chat" in joined
    assert v["evidence"]
    evidence_file = v["evidence"].split(";")[-1].strip()
    assert (ROOT / evidence_file).is_file(), "verified_evidence must point at a file that exists"
    assert m["license"] == "apache-2.0"
    assert ctl.BAKED_BASE.name == DEFAULT_FILE and ctl.BAKED_BASE_ID == DEFAULT_ID


def test_every_catalog_row_parses_cleanly(monkeypatch):
    """A missing newline once glued `id = ...` and `name = ...` together; ids must be plain slugs."""
    ctl = _ctl(monkeypatch)
    rows = ctl.parse_catalog()
    assert len(rows) >= 10
    for m in rows:
        assert re.fullmatch(r"[a-z0-9][a-z0-9._-]*", m["id"]), m["id"]
        assert m.get("name"), m["id"]
    assert not re.search(r'^id = ".*"\w', CATALOG.read_text(encoding="utf-8"), re.M)


def test_unverified_rows_have_no_verified_record(monkeypatch):
    ctl = _ctl(monkeypatch)
    rows = {m["id"]: m for m in ctl.parse_catalog()}
    assert rows["qwen25-7b-q4km"]["verified"] == {}, "old default must not claim Verified"


def test_build_gate_requires_verified_default(tmp_path):
    gate = tmp_path / "gate.py"
    gate.write_text(_gate_source(), encoding="utf-8")

    def run(path: Path):
        return subprocess.run([sys.executable, str(gate), str(path)], capture_output=True, text=True)

    ok = run(CATALOG)
    assert ok.returncode == 0, ok.stderr
    assert DEFAULT_ID in ok.stdout

    text = CATALOG.read_text(encoding="utf-8")
    bad = tmp_path / "unverified.toml"
    bad.write_text(re.sub(r"^verified = true$", "verified = false", text, count=1, flags=re.M), encoding="utf-8")
    r = run(bad)
    assert r.returncode != 0 and "not verified" in r.stderr

    missing = tmp_path / "nodate.toml"
    missing.write_text(re.sub(r"^verified_date\s*=.*\n", "", text, count=1, flags=re.M), encoding="utf-8")
    r = run(missing)
    assert r.returncode != 0 and "verified_date" in r.stderr

    swapped = tmp_path / "swapped.toml"
    swapped.write_text(
        re.sub(r'^base_model_id\s*=.*$', 'base_model_id = "qwen25-7b-q4km"', text, count=1, flags=re.M),
        encoding="utf-8",
    )
    r = run(swapped)
    assert r.returncode != 0, "switching the default to an unverified model must fail the build"


def test_is_default_flag_only_on_default(monkeypatch, tmp_path):
    ctl = _ctl(monkeypatch)
    baked = tmp_path / DEFAULT_FILE
    baked.write_bytes(b"GGUF" + b"\0" * 16)
    monkeypatch.setattr(ctl, "BAKED_BASE", baked)
    monkeypatch.setattr(ctl, "find_file", lambda name: baked if name == DEFAULT_FILE else None)
    monkeypatch.setattr(ctl, "gguf_weight_bytes", lambda p: int(4.07 * 1024**3))
    monkeypatch.setattr(ctl, "discover_local_ggufs", lambda: [])
    monkeypatch.setattr(ctl, "detect_vram_gb", lambda: 8.0)
    monkeypatch.setattr(ctl, "detect_ram_gb", lambda: 16.0)
    monkeypatch.setattr(ctl, "has_nvidia", lambda: False)
    monkeypatch.setattr(ctl, "active_model_path", lambda: "")
    monkeypatch.setattr(ctl, "llama_health_ok", lambda: (False, "down"))
    monkeypatch.setattr(ctl, "active_ctx_size", lambda: None)
    monkeypatch.setattr(ctl, "read_gguf_meta", lambda p: {})
    monkeypatch.setattr(ctl, "find_mmproj", lambda p: "")
    rows = ctl.enrich_models()
    flagged = [m["id"] for m in rows if m.get("is_default")]
    assert flagged == [DEFAULT_ID]
    d = next(m for m in rows if m["id"] == DEFAULT_ID)
    assert d["installed"] and d["deletable"] is False
    assert d["verified"]["verified"] is True


def test_default_pinned_consistently_across_build_chain():
    cat = CATALOG.read_text(encoding="utf-8")
    sha = re.search(r'AA_SHA_1="([0-9a-f]{64})"', BUILD_LIVE.read_text(encoding="utf-8")).group(1)
    assert sha in cat
    assert sha in (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
    assert sha in (ROOT / "config" / "profiles" / "amd-rtx3090.toml").read_text(encoding="utf-8")
    env = (ROOT / "overlay" / "etc" / "stickllm" / "default-model.env").read_text(encoding="utf-8")
    assert DEFAULT_FILE in env and DEFAULT_ID in env
    hook = (ROOT / "live-build" / "hooks" / "normal" / "0100-stickllm-setup.hook.chroot").read_text(encoding="utf-8")
    assert DEFAULT_FILE in hook and DEFAULT_ID in hook
    unit = (ROOT / "overlay/etc/systemd/system/stickllm-appagent-llm.service").read_text(encoding="utf-8")
    assert DEFAULT_FILE in unit


def test_wizard_asks_before_loading_and_shows_verified_from_manifest():
    js = APP.read_text(encoding="utf-8")
    assert 'STARTER_MODEL_ID = "spark-x26-4b-q8"' in js
    assert "Load the default model?" in js
    assert "function modelVerified" in js and "function verifiedWhat" in js and "function verifiedPill" in js
    i = js.index('"Load the default model?"')
    block = js[i : i + 2500]
    assert "modelVerified(m)" in block and "verifiedWhat(v)" in block
    assert "can change the model any time in Settings" in block
    assert 'textContent = "Skip"' in js and 'textContent = "Load it"' in js
    assert 'control("model_activate"' in js
    for stale in ("Our default installed model is", "Open now", "Qwen2.5-7B Q4 is on the stick"):
        assert stale not in js
    # No hard-coded "tested on 8GB RX 580" text: it must come from the manifest record.
    helpers = js[js.index("function modelVerified") : js.index("function renderModelsList")]
    assert "RX 580" not in block and "RTX 3090" not in block
    assert "RX 580" not in helpers and "RTX 3090" not in helpers


def test_wizard_rereads_the_catalog_when_it_arrives_late():
    for path in (APP, ROOT / "ui" / "app.js"):
        js = path.read_text(encoding="utf-8")
        i = js.index("if (step === STEP_MODEL) {\n      // The catalog can arrive after the wizard opens")
        block = js[i : i + 900]
        assert "wiz.catalogTries" in block and "< 8" in block and "refreshModels({ fresh: true })" in block
        assert "render()" in block
        assert "Reading the model manifest" in js and 'm ? "Not verified in the manifest."' in js


def test_verified_label_in_catalog_settings_and_about():
    js = APP.read_text(encoding="utf-8")
    html = INDEX.read_text(encoding="utf-8")
    assert "${verifiedPill(m)}" in js, "model rows show the Verified pill"
    assert "pills.push(verifiedPill(m))" in js, "model detail pills show the Verified pill"
    assert 'id="aboutModel"' in html and 'id="advDefaultModel"' in html
    assert '"#aboutModel"' in js and '"#advDefaultModel"' in js
    assert "paintDefaultModelRows();" in js
    assert "baked Qwen2.5-7B" not in html


def test_ui_twin_matches_overlay_for_dm1():
    for rel in ("app.js",):
        twin = (ROOT / "ui" / rel).read_text(encoding="utf-8")
        assert "Load the default model?" in twin and "function verifiedPill" in twin
    assert (ROOT / "ui" / "index.html").read_text(encoding="utf-8") == INDEX.read_text(encoding="utf-8")


def test_runbook_exists_with_required_sections():
    doc = (ROOT / "docs" / "CHANGE-DEFAULT-MODEL.md").read_text(encoding="utf-8")
    for needle in (
        "Verification gate",
        "Audit checklist",
        "Verification list",
        "Update-the-doc rule",
        "custom llama.cpp",
        "CHANGE-DEFAULT-MODEL",
    ):
        assert needle in doc, needle
    assert (ROOT / "docs" / "evidence" / "default-model-spark-x26.md").is_file()
