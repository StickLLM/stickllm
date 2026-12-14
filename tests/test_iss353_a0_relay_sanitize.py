"""ISS-353: A0 bridge relay sanitizes LiteLLM wire bodies for qwengine."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"


def _load_agent():
    try:
        import fcntl  # noqa: F401
    except ImportError:
        sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    loader = importlib.machinery.SourceFileLoader(
        "stickllm_agent_iss353_relay", str(LIB / "stickllm_agent.py")
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_sanitize_strips_litellm_rejects():
    a = _load_agent()
    a._active_engine_id = lambda: "qwengine"  # type: ignore[method-assign]
    body = {
        "model": "qwen4-35b-a3b",
        "messages": [
            {"role": "system", "name": "agent", "content": "x"},
            {"role": "user", "content": "hi"},
        ],
        "top_k": 18.0,
        "n": 2,
        "parallel_tool_calls": False,
        "tools": [
            {
                "type": "function",
                "function": {"name": "hello", "parameters": {}, "strict": True},
            }
        ],
        "tool_choice": "required",
        "repetition_penalty": 1.1,
        "response_format": {"type": "json_object"},
    }
    out = a.sanitize_qwengine_openai_body(body, "qwengine")
    assert out["top_k"] == 18 and isinstance(out["top_k"], int)
    assert out["n"] == 1
    assert out["parallel_tool_calls"] is True
    assert out["tool_choice"] == "auto"
    assert "repetition_penalty" not in out
    assert "response_format" not in out
    assert "name" not in out["messages"][0]
    assert out["tools"][0]["function"]["strict"] is False


def test_relay_rewrites_http_chat_completions():
    a = _load_agent()
    a._active_engine_id = lambda: "qwengine"  # type: ignore[method-assign]
    body = {
        "model": "qwen4-35b-a3b",
        "messages": [{"role": "user", "name": "u", "content": "hi"}],
        "top_k": 40,
        "parallel_tool_calls": False,
        "tools": [{"type": "function", "function": {"name": "hello", "parameters": {}}}],
        "repetition_penalty": 1.1,
    }
    raw_body = json.dumps(body).encode()
    req = (
        b"POST /v1/chat/completions HTTP/1.1\r\nHost: 172.30.0.1\r\n"
        b"Content-Type: application/json\r\nContent-Length: "
        + str(len(raw_body)).encode()
        + b"\r\n\r\n"
        + raw_body
    )
    rew = a.maybe_sanitize_a0_openai_request(req)
    _h, _s, new_body = rew.partition(b"\r\n\r\n")
    doc = json.loads(new_body.decode())
    assert doc["top_k"] == 20
    assert doc["parallel_tool_calls"] is True
    assert "repetition_penalty" not in doc
    assert "name" not in doc["messages"][0]
    # llama.cpp path must not rewrite.
    a._active_engine_id = lambda: "llama.cpp"  # type: ignore[method-assign]
    assert a.maybe_sanitize_a0_openai_request(req) == req
