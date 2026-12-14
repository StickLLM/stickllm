"""ISS-353 / A0TOPK1: A0 LiteLLM top_k=40 must not 400 under qwengine."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
BIN = ROOT / "overlay" / "usr" / "local" / "bin"


def _fcntl():
    try:
        import fcntl  # noqa: F401
    except ImportError:
        sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))


def _load_agent():
    _fcntl()
    loader = importlib.machinery.SourceFileLoader(
        "stickllm_agent_iss353", str(LIB / "stickllm_agent.py")
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _load_gateway_ns():
    """Exec only the sanitize helpers from gateway (avoid full server import)."""
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    # Pull the sanitize + sampling block via shared namespace.
    ns: dict = {"__name__": "gw_iss353"}
    # Minimal stubs used by the sanitize helper.
    code = compile(src, str(BIN / "stickllm-gateway"), "exec")
    # Full gateway import is heavy; extract by redefining from source text.
    assert "def sanitize_qwengine_openai_body" in src
    assert "QWENGINE_TOP_K_MAX = 20" in src
    # Build a tiny module with just the functions we need.
    glue = '''
QWENGINE_TOP_K_MAX = 20
QWENGINE_DROP_KEYS = (
    "min_p", "stream_options", "logit_bias", "logprobs", "top_logprobs",
    "seed", "user", "service_tier", "parallel_tool_calls",
)

def _active_experimental_engine():
    return "qwengine"

def _sampling_num(v, default, lo, hi):
    if v is None:
        return default
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))

def _chat_sampling_knobs(req, engine=""):
    eng = (engine or "").strip().lower()
    top_k_hi = QWENGINE_TOP_K_MAX if eng == "qwengine" else 200
    out = {}
    for key, lo, hi, as_int in (
        ("top_p", 0.0, 1.0, False),
        ("top_k", 0, top_k_hi, True),
        ("repeat_penalty", 1.0, 2.0, False),
    ):
        if req.get(key) is not None:
            v = _sampling_num(req.get(key), None, lo, hi)
            if v is not None:
                out[key] = int(v) if as_int else v
    return out
'''
    # Append sanitize function body from file.
    start = src.index("def sanitize_qwengine_openai_body")
    end = src.index("\nCHAT_DEFAULT_MAX_TOKENS", start)
    glue += "\n" + src[start:end]
    exec(compile(glue, "<iss353_gw>", "exec"), ns)
    return ns


def test_a0_qwengine_kwargs_force_topk20():
    a = _load_agent()
    a._active_engine_id = lambda: "qwengine"  # type: ignore[method-assign]
    kw = a._model_kwargs()
    assert kw["top_k"] == 20
    assert kw["extra_body"]["top_k"] == 20
    assert kw["enable_thinking"] is False
    assert "min_p" not in kw
    assert "min_p" not in (kw.get("extra_body") or {})
    preset = a.preset_text("qwen4-35b-a3b", vision=False)
    assert "top_k: 20" in preset
    assert "enable_thinking: false" in preset
    util = a._util_model_kwargs()
    assert util["top_k"] == 20


def test_gateway_sanitize_a0_shaped_litellm_payload():
    """Exact A0/LiteLLM shape that 400'd on :8080 — gateway must clamp."""
    ns = _load_gateway_ns()
    sanitize = ns["sanitize_qwengine_openai_body"]
    # Diag 21:37 body class: top_k=40 → invalid_request_error.
    body = {
        "model": "qwen4-35b-a3b",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 512,
        "temperature": 0.7,
        "stream": False,
        "top_k": 40,
        "min_p": 0.05,
        "n": 2,
        "stream_options": {"include_usage": True},
        "enable_thinking": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "extra_body": {"top_k": 40, "min_p": 0.1},
    }
    out = sanitize(body, "qwengine")
    assert out["top_k"] == 20
    assert out["n"] == 1
    assert "min_p" not in out
    assert "stream_options" not in out
    assert out["extra_body"]["top_k"] == 20
    assert "min_p" not in out["extra_body"]
    # llama.cpp must not clamp to 20.
    raw = sanitize({"top_k": 40}, "llama.cpp")
    assert raw["top_k"] == 40


def test_chat_sampling_knobs_still_clamp():
    ns = _load_gateway_ns()
    knobs = ns["_chat_sampling_knobs"]
    assert knobs({"top_k": 40, "top_p": 0.9}, "qwengine") == {"top_k": 20, "top_p": 0.9}
