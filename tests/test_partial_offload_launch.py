"""Partial GPU offload: argv builder, retry ladder, mode labels (ISS-234 / PO1)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"


def _load():
    path = LIB / "stickllm_llama_launch.py"
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    spec = importlib.util.spec_from_file_location("stickllm_llama_launch", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_baked_b12617_supports_fit():
    m = _load()
    # Confirmed on lab stick 10.0.0.165: build 12617 --help lists --fit.
    assert m.supports_fit("b12617") is True
    assert m.supports_fit("b13026") is True
    assert m.supports_fit("12617") is True
    assert m.supports_fit("b12000") is False
    assert m.parse_llama_build("b12617") == 12617


def test_build_argv_uses_fit_on_b12617_omits_ngl():
    m = _load()
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server-vulkan",
        model="/models/qwen.gguf",
        ctx=32768,
        n_gpu_layers=24,
        kv_type="q8_0",
        device="Vulkan0",
        llama_tag="b12617",
        prefer_fit=True,
    )
    assert argv[argv.index("--fit") + 1] == "on"
    assert "--n-gpu-layers" not in argv
    assert "--n-cpu-moe" not in argv
    assert argv[argv.index("--ctx-size") + 1] == "32768"
    assert argv[argv.index("--device") + 1] == "Vulkan0"
    assert "--cache-type-k" in argv and "q8_0" in argv


def test_build_argv_fit_off_fallback_keeps_ngl():
    m = _load()
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model="/models/qwen.gguf",
        ctx=65536,
        n_gpu_layers=99,
        n_cpu_moe=12,
        llama_tag="b12617",
        prefer_fit=False,
    )
    assert "--fit" not in argv
    assert argv[argv.index("--n-gpu-layers") + 1] == "99"
    assert argv[argv.index("--n-cpu-moe") + 1] == "12"


def test_build_argv_full_gpu_3090_style_uses_fit():
    m = _load()
    # Large card: --fit on with no -ngl → full offload when VRAM allows (same speed).
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model="/models/spark.gguf",
        ctx=65536,
        n_gpu_layers=38,
        kv_type="q8_0",
        llama_tag="b12617",
        prefer_fit=True,
    )
    assert argv[argv.index("--fit") + 1] == "on"
    assert "--n-gpu-layers" not in argv


def test_retry_ladder_halve_ctx_then_kv_then_cpu():
    m = _load()
    a0 = m.initial_load_attempt(ctx=65536, kv_type="f16", plan_ngl=40, plan_fit="partial", n_layer=40)
    assert a0["stage"] == "base"
    assert m.mode_from_attempt(a0) == m.MODE_PARTIAL

    a1 = m.next_load_attempt(a0, fail_reason="out of memory")
    assert a1 is not None
    assert a1["ctx"] == 32768
    assert a1["stage"] == "ctx"
    assert "halved context" in a1["reason"]
    assert "out of memory" in a1["reason"]

    a2 = m.next_load_attempt(a1, fail_reason="failed to allocate")
    assert a2["ctx"] == 16384

    a3 = m.next_load_attempt(a2, fail_reason="oom")
    assert a3["ctx"] == 8192

    # At floor: next is q8_0 KV
    a4 = m.next_load_attempt(a3, fail_reason="still oom")
    assert a4["ctx"] == 8192
    assert a4["kv_type"] == "q8_0"
    assert a4["stage"] == "kv"

    a5 = m.next_load_attempt(a4, fail_reason="vk error")
    assert a5["force_cpu"] is True
    assert a5["ngl"] == 0
    assert a5["stage"] == "cpu"
    assert m.mode_from_attempt(a5) == m.MODE_CPU

    assert m.next_load_attempt(a5, fail_reason="cpu also failed") is None


def test_retry_skips_kv_when_already_q8():
    m = _load()
    a0 = m.initial_load_attempt(ctx=8192, kv_type="q8_0", plan_ngl=12, plan_fit="partial")
    a1 = m.next_load_attempt(a0, fail_reason="oom")
    assert a1["force_cpu"] is True
    assert a1["ngl"] == 0


def test_mode_detection_full_partial_cpu():
    m = _load()
    assert m.offload_mode_label(fit="full", n_gpu_layers=38, n_layer=37) == m.MODE_FULL
    assert m.offload_mode_label(fit="partial", n_gpu_layers=20, n_layer=40) == m.MODE_PARTIAL
    assert m.offload_mode_label(fit="moe", n_gpu_layers=99, n_cpu_moe=10) == m.MODE_PARTIAL
    assert m.offload_mode_label(fit="moe", n_gpu_layers=99, n_cpu_moe=0) == m.MODE_FULL
    assert m.offload_mode_label(fit="cpu", n_gpu_layers=0) == m.MODE_CPU
    assert m.offload_mode_label(fit="full", n_gpu_layers=38, force_cpu=True) == m.MODE_CPU


def test_rx570_style_partial_attempt_mode():
    """RX 570 + oversized MoE/dense: --fit on, mode reads partial GPU."""
    m = _load()
    a = m.initial_load_attempt(
        ctx=32768,
        kv_type="q8_0",
        plan_ngl=18,
        plan_fit="partial",
        n_layer=40,
    )
    assert m.mode_from_attempt(a) == m.MODE_PARTIAL
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server-vulkan",
        model="/models/Qwen4-35B-A3B-IQ3_S.gguf",
        ctx=a["ctx"],
        n_gpu_layers=a["ngl"],
        kv_type=a["kv_type"],
        device="Vulkan0",
        llama_tag="b12617",
        prefer_fit=True,
    )
    assert "--fit" in argv
    assert "--n-gpu-layers" not in argv


def test_llama_start_uses_launch_helper():
    text = (ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-llama-start").read_text(encoding="utf-8")
    assert "stickllm_llama_launch" in text
    assert "launch_with_retry" in text
    assert "b12617" in text
