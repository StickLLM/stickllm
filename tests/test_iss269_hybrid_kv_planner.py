"""ISS-269: hybrid-model KV + compute buffer + mmproj GPU charge in the planner.

Qwen3.5 / Gated-DeltaNet hybrids only grow KV on full-attention layers. The
old planner counted every layer and charged a flat 1.5 GiB buffer plus the full
mmproj even on CPU — that forced Qwen3.5-9B+mmproj to 32K on an 8 GB RX 570.
Measured on stick: 64K q8_0 + all layers + mmproj on CPU fits (~6.5 GB).
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay" / "usr" / "local" / "bin"

# Synthetic Qwen3.5-9B Q4_K_M-ish dims (32 layers, interval 4 → 8 KV layers).
QWEN35_META = {
    "general.architecture": "qwen3next",
    "qwen3next.block_count": 32,
    "qwen3next.context_length": 262144,
    "qwen3next.embedding_length": 4096,
    "qwen3next.attention.head_count": 32,
    "qwen3next.attention.head_count_kv": 8,
    "qwen3next.attention.key_length": 128,
    "qwen3next.attention.value_length": 128,
    # No full_attention_interval — force HYBRID_FULL_ATTENTION_INTERVAL default.
}
QWEN35_BYTES = 5_500_000_000  # ~5.1 GiB Q4_K_M-ish
MMPROJ_BYTES = 700_000_000  # ~0.65 GiB F16 projector


def _load():
    try:
        import fcntl  # noqa: F401
    except ImportError:
        sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    name = "stickllm_control_iss269_planner"
    loader = importlib.machinery.SourceFileLoader(name, str(BIN / "stickllm-control"))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _vk(total=8192, free=8192):
    return {
        "index": 0,
        "device": "Vulkan0",
        "name": "RX 570",
        "total_mib": total,
        "free_mib": free,
        "used_mib": total - free,
        "backend": "vulkan",
    }


def test_hybrid_kv_counts_only_attention_layers():
    c = _load()
    dims = c.gguf_arch_dims(QWEN35_META)
    assert dims["n_layer"] == 32
    assert dims["n_kv_layer"] == 8  # default interval 4
    assert dims["recurrent_state_bytes"] > 0
    per_tok = c.kv_bytes_per_token(dims, 32, QWEN35_BYTES, "q8_0")
    # Full 32-layer q8 would be 4× this; hybrid must stay near 8-layer size.
    fullish = c.kv_bytes_per_token(
        {**dims, "n_kv_layer": 32}, 32, QWEN35_BYTES, "q8_0"
    )
    assert per_tok * 3 <= fullish
    assert 8_000 <= per_tok <= 20_000, per_tok


def test_hybrid_kv_from_layer_types_array():
    c = _load()
    # 1 = full attn, 0 = linear — 4 of 16 attention layers.
    meta = {
        "general.architecture": "qwen3next",
        "qwen3next.block_count": 16,
        "qwen3next.embedding_length": 2048,
        "qwen3next.attention.head_count": 16,
        "qwen3next.attention.head_count_kv": 4,
        "qwen3next.attention.key_length": 128,
        "qwen3next.attention.layer_types": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0],
    }
    dims = c.gguf_arch_dims(meta)
    assert dims["n_kv_layer"] == 4


def test_compute_buffer_scales_with_ctx_not_flat_1_5gib():
    c = _load()
    b32 = c.compute_buffer_bytes(32768)
    b64 = c.compute_buffer_bytes(65536)
    assert b32 < 1024**3
    assert b64 < 1024**3
    assert b64 > b32
    assert getattr(c, "GPU_BUFFER_BYTES", 0) < 512 * 1024 * 1024


def test_mmproj_charged_only_when_offloaded():
    c = _load()
    gpus = [_vk()]
    with_gpu = c.plan_gpu_fit(
        file_bytes=QWEN35_BYTES,
        ctx=65536,
        meta=QWEN35_META,
        gpus=gpus,
        kv_type="q8_0",
        extra_gpu_bytes=MMPROJ_BYTES,
        mmproj_on_gpu=True,
    )
    with_cpu = c.plan_gpu_fit(
        file_bytes=QWEN35_BYTES,
        ctx=65536,
        meta=QWEN35_META,
        gpus=gpus,
        kv_type="q8_0",
        extra_gpu_bytes=MMPROJ_BYTES,
        mmproj_on_gpu=False,
    )
    assert with_cpu["need_mib"] < with_gpu["need_mib"]
    assert with_cpu.get("mmproj_on_gpu") is False
    assert with_gpu["need_mib"] - with_cpu["need_mib"] >= (MMPROJ_BYTES // (1024 * 1024)) - 1


def test_qwen35_mmproj_cpu_gets_64k_on_8gb():
    c = _load()
    plan = c.plan_gpu_fit(
        file_bytes=QWEN35_BYTES,
        ctx=65536,
        meta=QWEN35_META,
        gpus=[_vk()],
        kv_type="q8_0",
        extra_gpu_bytes=MMPROJ_BYTES,
        mmproj_on_gpu=False,
    )
    assert plan["ctx"] == 65536, plan
    assert not plan.get("ctx_shrunk_from"), plan
    assert plan.get("ok", True)
    # Full offload (32 layers → ngl >= 32) on the 8 GB card.
    assert plan["n_gpu_layers"] >= 32 or plan.get("fit") == "full", plan


def test_honor_saved_ctx_does_not_silently_shrink():
    c = _load()
    # 256K on 8 GB overshoots; without honor_saved_ctx the planner shrinks.
    plain = c.plan_gpu_fit(
        file_bytes=QWEN35_BYTES,
        ctx=262144,
        meta=QWEN35_META,
        gpus=[_vk()],
        kv_type="q8_0",
        mmproj_on_gpu=False,
    )
    assert int(plain.get("ctx_shrunk_from") or 0) > 0 or plain["ctx"] < 262144, plain
    plan = c.plan_gpu_fit(
        file_bytes=QWEN35_BYTES,
        ctx=262144,
        meta=QWEN35_META,
        gpus=[_vk()],
        kv_type="q8_0",
        mmproj_on_gpu=False,
        honor_saved_ctx=True,
    )
    assert plan["ctx"] == 262144, plan
    assert int(plan.get("ctx_shrunk_from") or 0) == 0, plan
    assert plan.get("fit_warn") or plan.get("ctx_warn"), plan


@pytest.mark.skipif(sys.platform.startswith("win"), reason="fcntl/control skip on Windows where needed")
def test_spark_still_gets_64k_unchanged():
    """No global bleed: Spark SWA estimate must still fit 64K on 8 GB."""
    c = _load()
    spark = {
        "general.architecture": "spark2_5",
        "spark2_5.block_count": 36,
        "spark2_5.context_length": 1048576,
        "spark2_5.embedding_length": 2560,
        "spark2_5.attention.head_count": 16,
        "spark2_5.attention.head_count_kv": 4,
        "spark2_5.attention.key_length": 256,
        "spark2_5.attention.value_length": 256,
        "spark2_5.attention.sliding_window": 512,
    }
    plan = c.plan_gpu_fit(
        file_bytes=4_375_021_824,
        ctx=65536,
        meta=spark,
        gpus=[_vk()],
        kv_type="q8_0",
    )
    assert plan["ctx"] == 65536, plan
    assert not plan.get("ctx_shrunk_from"), plan
