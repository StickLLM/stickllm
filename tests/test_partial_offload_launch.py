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


def test_tag_heuristic_and_help_probe():
    m = _load()
    # Tag heuristic (Vulkan wrappers may report build 1 — do not trust alone).
    assert m.supports_fit("b12617") is True
    assert m.supports_fit("b12000") is False
    assert m.parse_llama_build("b12617") == 12617
    # Authoritative: --help text (stock 0.8.17 ISO CUDA/Vulkan both list --fit).
    sample = (
        "  -ngl,  --n-gpu-layers N\n"
        "  -fit,  --fit [on|off]                   whether to adjust unset arguments\n"
        "  -fitc, --fit-ctx N\n"
    )
    assert m.help_lists_fit(sample) is True
    assert m.help_lists_fit("-ngl, --n-gpu-layers N\n") is False
    assert m.resolve_use_fit(fit_supported=True, force_cpu=False) is True
    assert m.resolve_use_fit(fit_supported=False, llama_tag="b12617") is False
    assert m.resolve_use_fit(fit_supported=True, force_cpu=True) is False


def test_build_argv_uses_fit_when_supported_omits_ngl():
    m = _load()
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server-vulkan",
        model="/models/qwen.gguf",
        ctx=32768,
        n_gpu_layers=24,
        kv_type="q8_0",
        device="Vulkan0",
        llama_tag="b1",  # misleading Vulkan-style tag
        prefer_fit=True,
        fit_supported=True,
    )
    assert argv[argv.index("--fit") + 1] == "on"
    assert "--n-gpu-layers" not in argv
    assert "--n-cpu-moe" not in argv
    assert argv[argv.index("--device") + 1] == "Vulkan0"


def test_build_argv_stock_without_fit_uses_planner_ngl():
    """Older / stripped binary: no --fit → planner -ngl path."""
    m = _load()
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model="/models/qwen.gguf",
        ctx=65536,
        n_gpu_layers=24,
        n_cpu_moe=0,
        llama_tag="b12617",
        prefer_fit=True,
        fit_supported=False,
    )
    assert "--fit" not in argv
    assert argv[argv.index("--n-gpu-layers") + 1] == "24"


def test_build_argv_prefer_fit_false_keeps_ngl_even_if_supported():
    m = _load()
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model="/models/qwen.gguf",
        ctx=65536,
        n_gpu_layers=99,
        n_cpu_moe=12,
        llama_tag="b12617",
        prefer_fit=False,
        fit_supported=True,
    )
    assert "--fit" not in argv
    assert argv[argv.index("--n-gpu-layers") + 1] == "99"
    assert argv[argv.index("--n-cpu-moe") + 1] == "12"


def test_build_argv_full_gpu_3090_style_uses_fit_when_supported():
    m = _load()
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model="/models/spark.gguf",
        ctx=65536,
        n_gpu_layers=38,
        kv_type="q8_0",
        llama_tag="b12617",
        prefer_fit=True,
        fit_supported=True,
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
        llama_tag="b1",
        prefer_fit=True,
        fit_supported=True,
    )
    assert "--fit" in argv
    assert "--n-gpu-layers" not in argv
    argv_plan = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server-vulkan",
        model="/models/Qwen4-35B-A3B-IQ3_S.gguf",
        ctx=a["ctx"],
        n_gpu_layers=a["ngl"],
        kv_type=a["kv_type"],
        device="Vulkan0",
        fit_supported=False,
    )
    assert "--fit" not in argv_plan
    assert argv_plan[argv_plan.index("--n-gpu-layers") + 1] == "18"


def test_llama_start_uses_launch_helper():
    text = (ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-llama-start").read_text(encoding="utf-8")
    assert "stickllm_llama_launch" in text
    assert "launch_with_retry" in text
    assert "b12617" in text


def test_ple_and_draft_mtp_when_ngram_present(tmp_path):
    m = _load()
    model = tmp_path / "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
    ngram_dir = tmp_path / "ngram"
    ngram_dir.mkdir()
    ngram = ngram_dir / "Qwen4-35B-A3B-ngram-BF16.gguf"
    model.write_bytes(b"0" * 2_000_000)
    ngram.write_bytes(b"1" * 2_000_000)
    assert m.find_ngram_ple(model).endswith("Qwen4-35B-A3B-ngram-BF16.gguf")
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server-vulkan",
        model=str(model),
        ctx=32768,
        fit_supported=True,
        kv_type="q8_0",
    )
    assert argv[argv.index("--ple") + 1] == str(ngram.resolve())
    assert argv[argv.index("--spec-type") + 1] == "draft-mtp"
    assert argv[argv.index("--spec-draft-n-max") + 1] == "3"
    # Spark-style: separate dir with no ngram → no --ple / draft-MTP.
    spark_dir = tmp_path / "spark"
    spark_dir.mkdir()
    spark = spark_dir / "Spark-X2.6-4B-Q8_0.gguf"
    spark.write_bytes(b"2" * 2_000_000)
    argv_s = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server-vulkan",
        model=str(spark),
        ctx=32768,
        fit_supported=True,
        kv_type="q8_0",
    )
    assert "--ple" not in argv_s
    assert "--spec-type" not in argv_s
