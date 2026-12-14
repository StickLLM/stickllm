"""0.5.2 fix 4: presets follow the knobs, KV type reaches llama-server,
sampling reaches the chat upstream."""
import importlib.machinery
import importlib.util
import os
import re
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
APP = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")

if "fcntl" not in sys.modules:
    sys.modules["fcntl"] = types.ModuleType("fcntl")


def _load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _run_llama_start(tmp_path, kv):
    model = tmp_path / "m.gguf"
    model.write_bytes(b"GGUF")
    fake = tmp_path / "fake-llama"
    out = tmp_path / "args.txt"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {out}\n', encoding="utf-8")
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("STICKLLM_")}
    env.update({
        "STICKLLM_MODEL": str(model), "STICKLLM_BACKEND": "cpu", "STICKLLM_RUN": str(tmp_path / "run"),
        "STICKLLM_LLAMA_CPU": str(fake), "STICKLLM_LLAMA_CUDA": str(fake), "STICKLLM_LLAMA_VULKAN": str(fake),
        "STICKLLM_LIB_CPU": str(tmp_path / "nolib"), "STICKLLM_CTX_SIZE": "8192",
    })
    if kv is not None:
        env["STICKLLM_KV_TYPE"] = kv
    subprocess.run(["bash", str(BIN / "stickllm-llama-start")], env=env, check=True, timeout=60,
                   capture_output=True)
    return out.read_text(encoding="utf-8").split("\n")


def test_llama_start_kv_flags(tmp_path):
    a = _run_llama_start(tmp_path, "q8_0")
    assert a[a.index("--cache-type-k") + 1] == "q8_0"
    assert a[a.index("--cache-type-v") + 1] == "q8_0"
    assert a[a.index("--flash-attn") + 1] == "on"
    assert a[a.index("--ctx-size") + 1] == "8192"  # user value honoured (no 32768 floor)
    assert a[a.index("--parallel") + 1] == "1"  # single-slot default (llama.cpp is 4)
    for kv in (None, "f16", "bogus"):
        a = _run_llama_start(tmp_path, kv)
        assert "--cache-type-k" not in a and "--flash-attn" not in a


def test_llama_start_parallel_override(tmp_path):
    model = tmp_path / "m.gguf"
    model.write_bytes(b"GGUF")
    fake = tmp_path / "fake-llama"
    out = tmp_path / "args.txt"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {out}\n', encoding="utf-8")
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("STICKLLM_")}
    env.update({
        "STICKLLM_MODEL": str(model), "STICKLLM_BACKEND": "cpu", "STICKLLM_RUN": str(tmp_path / "run"),
        "STICKLLM_LLAMA_CPU": str(fake), "STICKLLM_LLAMA_CUDA": str(fake), "STICKLLM_LLAMA_VULKAN": str(fake),
        "STICKLLM_LIB_CPU": str(tmp_path / "nolib"), "STICKLLM_CTX_SIZE": "8192",
        "STICKLLM_PARALLEL": "4",
    })
    subprocess.run(["bash", str(BIN / "stickllm-llama-start")], env=env, check=True, timeout=60,
                   capture_output=True)
    a = out.read_text(encoding="utf-8").split("\n")
    assert a[a.index("--parallel") + 1] == "4"


def test_llama_start_kv_on_all_backends():
    s = (BIN / "stickllm-llama-start").read_text(encoding="utf-8")
    assert s.count('"${kv_extra[@]}"') == 3


def test_activate_writes_kv_type(tmp_path, monkeypatch):
    monkeypatch.setenv("STICKLLM_RUN", str(tmp_path / "run"))
    if not hasattr(os, "geteuid"):
        monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    c = _load(BIN / "stickllm-control", "stickllm_control_tune")
    g = tmp_path / "x.gguf"
    g.write_bytes(b"GGUF")
    m = {"id": "x", "installed": True, "fits": True, "path": str(g), "ctx_max": 131072, "backend": "cpu",
         "max_context": 131072, "ctx_fits_floor": True}
    monkeypatch.setattr(c, "enrich_models", lambda: [m])
    monkeypatch.setattr(c, "sh", lambda *a, **k: {"code": 0})
    monkeypatch.setattr(c, "llama_health_ok", lambda: (False, "loading"))
    monkeypatch.setattr(c, "write_offload_plan", lambda p: {})
    monkeypatch.setattr(c, "build_offload_plan", lambda: {})
    monkeypatch.setattr(c, "llama_service_snapshot", lambda **k: {})
    monkeypatch.setattr(c, "spawn_llama_warmup", lambda *a, **k: None)
    monkeypatch.setattr(c, "remember_last_model", lambda *a, **k: None)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    monkeypatch.setattr(c, "gguf_weight_bytes", lambda p: 1000)
    monkeypatch.setattr(c, "read_gguf_meta", lambda *a, **k: {})
    monkeypatch.setattr(c, "find_mmproj", lambda *a, **k: "")
    monkeypatch.setattr(c, "plan_gpu_fit", lambda **k: {"ok": True, "ctx": 32768, "ctx_unfit": False, "fit": "cpu"})
    r = c.handle("model_activate", {"id": "x", "ctx_size": 8192, "kv_type": "q4_0"})
    # Hard floor: requests below 32K are raised; never start under the floor.
    assert r["kv_type"] == "q4_0" and r["ctx_size"] == 32768 and r["ctx_requested"] == 32768
    env = (tmp_path / "run" / "model.env").read_text(encoding="utf-8")
    assert "STICKLLM_KV_TYPE=q4_0" in env
    assert "STICKLLM_CTX_SIZE=32768" in env
    assert c.active_kv_type() == "q4_0"
    assert c.active_ctx_size() == 32768
    assert c.activate_model("x", 8192, "q2")["ok"] is False
    r = c.activate_model("x", 8192, None)
    assert r["kv_type"] == "q8_0"
    assert r["ctx_size"] == 32768


def test_gateway_sampling_passthrough():
    gw = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert '_sampling_num(req.get("temperature"), 0.7, 0.0, 2.0)' in gw
    assert "def _chat_sampling_knobs(" in gw
    assert "QWENGINE_TOP_K_MAX" in gw
    assert "upstream.update(_chat_sampling_knobs(req, _active_experimental_engine()))" in gw
    for key in ("top_p", "top_k", "repeat_penalty"):
        assert f'("{key}",' in gw
    mod_src = gw[gw.index("def _sampling_num"):gw.index("class _AgentClients")]
    ns: dict = {}
    exec(mod_src, ns)
    f = ns["_sampling_num"]
    assert f("1.5", 0.7, 0, 2) == 1.5 and f(9, 0.7, 0, 2) == 2 and f("x", 0.7, 0, 2) == 0.7
    assert f(float("nan"), None, 0, 1) is None
    knobs = ns["_chat_sampling_knobs"]
    # ISS-326 / QWTOPK1: UI default top_k=40 must clamp to qwengine's [0,20].
    assert knobs({"top_k": 40, "top_p": 0.9}, "qwengine") == {"top_k": 20, "top_p": 0.9}
    assert knobs({"top_k": 40}, "llama.cpp") == {"top_k": 40}
    assert knobs({"top_k": 20}, "qwengine") == {"top_k": 20}
    assert knobs({"top_k": 0}, "qwengine") == {"top_k": 0}


def test_ui_presets_follow_knobs():
    assert "function syncPresetHighlight()" in APP
    # 0.6.1: input is rAF-throttled; the handler still repaints + re-highlights.
    assert re.search(r'\$\("#ctx"\)\.addEventListener\("input", \(\) => \{\s*if \(ctxRaf\) return;\s*ctxRaf = requestAnimationFrame\(\(\) => \{ ctxRaf = 0; paintCtxVal\(\); syncPresetHighlight\(\)', APP)
    assert 'kv_type: { f16: "f16", q8: "q8_0", q4: "q4_0" }[state.kv]' in APP
    assert "temperature: 0.7," not in APP
    assert "base.top_p = t.top_p" in APP and "base.repeat_penalty" in APP
    assert 'id="ctxNote"' in HTML and 'id="tuneApplies"' in HTML and 'id="presetCustom"' in HTML
    # QWMOD1: Advanced copy says KV is "greyed" under qwengine — that word is intentional there.
    assert "llama.cpp-only (greyed)" in APP
    assert APP.count("greyed") == APP.count("llama.cpp-only (greyed)")
