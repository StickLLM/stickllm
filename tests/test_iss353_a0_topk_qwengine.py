"""ISS-353 / A0TOPK1: A0 LiteLLM must stay inside qwengine OpenAI accept-set."""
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
    """Exec sanitize helpers from gateway (avoid full server import)."""
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert "def sanitize_qwengine_openai_body" in src
    assert "QWENGINE_TOP_K_MAX = 20" in src
    ns: dict = {"__name__": "gw_iss353"}
    glue = '''
QWENGINE_TOP_K_MAX = 20
QWENGINE_DROP_KEYS = (
    "logit_bias", "logprobs", "top_logprobs", "user", "service_tier",
    "functions", "function_call", "grammar", "structured_outputs",
    "guided_json", "guided_regex", "guided_choice", "guided_grammar",
    "web_search_options", "moderation", "mm_processor_kwargs", "store",
    "verbosity", "modalities",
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
    if eng == "qwengine":
        out.pop("repeat_penalty", None)
    return out
'''
    start = src.index("def sanitize_qwengine_openai_body")
    end = src.index("\nCHAT_DEFAULT_MAX_TOKENS", start)
    glue += "\n" + src[start:end]
    exec(compile(glue, "<iss353_gw>", "exec"), ns)
    return ns


def test_a0_qwengine_kwargs_force_safe_accept_set():
    a = _load_agent()
    a._active_engine_id = lambda: "qwengine"  # type: ignore[method-assign]
    kw = a._model_kwargs()
    assert kw["top_k"] == 20
    assert isinstance(kw["top_k"], int)
    assert kw["extra_body"]["top_k"] == 20
    assert kw["n"] == 1
    assert kw["parallel_tool_calls"] is True
    assert kw["tool_choice"] == "auto"
    assert kw["drop_params"] is True
    assert kw["enable_thinking"] is False
    assert "min_p" not in kw
    assert "repetition_penalty" not in kw
    assert "min_p" not in (kw.get("extra_body") or {})
    preset = a.preset_text("qwen4-35b-a3b", vision=False)
    assert "top_k: 20" in preset
    assert "parallel_tool_calls: true" in preset
    assert "enable_thinking: false" in preset
    util = a._util_model_kwargs()
    assert util["top_k"] == 20
    assert util["parallel_tool_calls"] is True


def test_gateway_sanitize_a0_shaped_litellm_payload():
    """A0/LiteLLM shapes that 400 on :8080 — gateway must clamp/drop."""
    ns = _load_gateway_ns()
    sanitize = ns["sanitize_qwengine_openai_body"]
    body = {
        "model": "qwen4-35b-a3b",
        "messages": [
            {"role": "system", "name": "agent", "content": "hi"},
            {"role": "user", "content": "hi"},
        ],
        "max_tokens": 512,
        "temperature": 0.7,
        "stream": False,
        "top_k": 40,
        "min_p": 0.05,
        "n": 2,
        "repetition_penalty": 1.1,
        "parallel_tool_calls": False,
        "tool_choice": "required",
        "response_format": {"type": "json_object"},
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "hello",
                    "parameters": {"type": "object", "properties": {}},
                    "strict": True,
                },
            }
        ],
        "stream_options": {"include_usage": True},
        "enable_thinking": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "extra_body": {"top_k": 18.0, "min_p": 0.1, "repetition_penalty": 1.2},
    }
    out = sanitize(body, "qwengine")
    assert out["top_k"] == 20
    assert isinstance(out["top_k"], int)
    assert out["n"] == 1
    assert out["parallel_tool_calls"] is True
    assert out["tool_choice"] == "auto"
    assert "repetition_penalty" not in out
    assert "response_format" not in out
    assert out["tools"][0]["function"]["strict"] is False
    assert "name" not in out["messages"][0]
    assert out["extra_body"]["top_k"] == 18  # 18.0 → int 18 (in range)
    assert isinstance(out["extra_body"]["top_k"], int)
    assert "repetition_penalty" not in out["extra_body"]
    # float 18.0 alone must become int 18 (not 400 "must be an integer").
    floated = sanitize({"top_k": 18.0}, "qwengine")
    assert floated["top_k"] == 18 and isinstance(floated["top_k"], int)
    # llama.cpp must not clamp to 20.
    raw = sanitize({"top_k": 40}, "llama.cpp")
    assert raw["top_k"] == 40


def test_chat_sampling_knobs_still_clamp():
    ns = _load_gateway_ns()
    knobs = ns["_chat_sampling_knobs"]
    assert knobs({"top_k": 40, "top_p": 0.9}, "qwengine") == {"top_k": 20, "top_p": 0.9}
    # qwengine drops repeat_penalty (would 400 as repetition_penalty≠1).
    assert "repeat_penalty" not in knobs({"top_k": 10, "repeat_penalty": 1.1}, "qwengine")
