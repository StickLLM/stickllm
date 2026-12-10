"""FIX 14: health caption shows measured prompt/generation tok/s from the last real request."""
from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"


@pytest.fixture()
def gw(tmp_path, monkeypatch):
    loader = importlib.machinery.SourceFileLoader("stickllm_gateway_fix14", str(GATEWAY))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    monkeypatch.setattr(mod, "RUN_DIR", tmp_path)
    monkeypatch.setattr(mod, "_active_experimental_engine", lambda: "llama.cpp")
    (tmp_path / "model.env").write_text("STICKLLM_MODEL=/dev/shm/stickllm-model-stage/Spark-X2.6-4B-Q8_0.gguf\n", encoding="utf-8")
    (tmp_path / "llama-plan.env").write_text(
        "STICKLLM_PLAN_CAPTION=1 GPU, full offload, about 128 tok/s\nSTICKLLM_PLAN_FIT=full\n", encoding="utf-8"
    )
    mod._LAST_LLAMA_TIMINGS.clear()
    return mod


def _timings(prompt: float, gen: float, n: int = 64) -> dict:
    return {"timings": {"prompt_n": 30, "prompt_per_second": prompt, "predicted_n": n, "predicted_per_second": gen}}


def test_no_request_yet_drops_the_guess(gw):
    cap = gw.llama_load_info(llama_ok=True)["caption"]
    assert cap == "1 GPU, full offload"
    assert "128" not in cap


def test_measured_after_real_request(gw):
    gw.record_llama_timings(_timings(412.6, 33.2))
    cap = gw.llama_load_info(llama_ok=True)["caption"]
    assert cap == "1 GPU, full offload — Prompt: ~413 tok/s · Generation: ~33 tok/s"


def test_last_request_wins_and_cached_prompt_keeps_prompt_rate(gw):
    gw.record_llama_timings(_timings(400.0, 30.0))
    gw.record_llama_timings(_timings(0.0, 8.44))
    cap = gw.llama_load_info(llama_ok=True)["caption"]
    assert cap.endswith("Prompt: ~400 tok/s · Generation: ~8.4 tok/s")


def test_empty_reply_ignored(gw):
    gw.record_llama_timings(_timings(500.0, 0.0, n=0))
    assert gw.llama_load_info(llama_ok=True)["caption"] == "1 GPU, full offload"


def test_other_model_does_not_borrow_speed(gw, tmp_path):
    gw.record_llama_timings(_timings(400.0, 30.0))
    (tmp_path / "model.env").write_text("STICKLLM_MODEL=/opt/stickllm/models/Other-9B.gguf\n", encoding="utf-8")
    assert gw.llama_load_info(llama_ok=True)["caption"] == "1 GPU, full offload"


def test_stream_and_non_stream_paths_record():
    src = GATEWAY.read_text(encoding="utf-8")
    assert 'if isinstance(ev.get("timings"), dict):\n                    record_llama_timings(ev)' in src
    assert "record_llama_timings(data)\n                _strip_choice_tool_calls(data)" in src
