"""ISS-179 / CTX1: selected context is honoured whenever it fits the Vulkan card.

Spark X2.6 4B Q8_0 on an 8 GB RX 580: 64K must plan full offload at 65536 (not
the 32K floor), the planner sees the Vulkan card when nvidia-smi has none, and a
context that genuinely cannot fit is still capped."""
import importlib.machinery
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
MiB = 1024 ** 2

SPARK_META = {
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
SPARK_BYTES = 4_375_021_824


def _load():
    try:
        import fcntl  # noqa: F401
    except ImportError:
        import sys
        import types
        sys.modules["fcntl"] = types.ModuleType("fcntl")
    loader = importlib.machinery.SourceFileLoader("stickllm_control_iss179", str(BIN / "stickllm-control"))
    spec = importlib.util.spec_from_loader("stickllm_control_iss179", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _vk(total=8192, free=7865):
    return {"index": 0, "device": "Vulkan0", "name": "AMD", "total_mib": total, "free_mib": free,
            "used_mib": total - free, "backend": "vulkan"}


def test_planning_rows_use_vulkan_when_no_nvidia(monkeypatch):
    c = _load()
    monkeypatch.setattr(c, "nvidia_gpu_rows", lambda: [])
    monkeypatch.setattr(c, "vulkan_gpu_rows", lambda *a, **k: [_vk()])
    rows = c.planning_gpu_rows()
    assert len(rows) == 1 and rows[0]["backend"] == "vulkan"
    assert rows[0]["free_mib"] == 8192


def test_spark_swa_kv_is_not_overestimated():
    c = _load()
    dims = c.gguf_arch_dims(SPARK_META)
    assert dims["n_kv_layer"] == 12
    per_tok = c.kv_bytes_per_token(dims, 36, SPARK_BYTES, "q8_0")
    assert 20_736 <= per_tok <= 30_000, per_tok


def test_64k_fits_on_8gb_vulkan_card(monkeypatch):
    c = _load()
    for free in (7865, 8192):
        plan = c.plan_gpu_fit(file_bytes=SPARK_BYTES, ctx=65536, meta=SPARK_META,
                              gpus=[_vk(free=free)], kv_type="q8_0")
        assert plan["ctx"] == 65536, plan
        assert plan["n_gpu_layers"] >= 37 or plan.get("fit") == "full", plan
        assert not plan.get("ctx_shrunk_from"), plan


def test_still_capped_when_it_cannot_fit():
    c = _load()
    plan = c.plan_gpu_fit(file_bytes=SPARK_BYTES, ctx=1048576, meta=SPARK_META,
                          gpus=[_vk()], kv_type="q8_0")
    assert plan["ctx"] < 1048576, plan
    assert plan.get("ctx_shrunk_from"), plan


def test_slider_max_is_what_planner_loads(monkeypatch):
    c = _load()
    top = c.plan_gpu_fit(file_bytes=SPARK_BYTES, ctx=262144, meta=SPARK_META,
                         gpus=[_vk()], kv_type="q8_0")
    assert top["ctx"] >= 65536
    again = c.plan_gpu_fit(file_bytes=SPARK_BYTES, ctx=int(top["ctx"]), meta=SPARK_META,
                           gpus=[_vk()], kv_type="q8_0")
    assert again["ctx"] == top["ctx"] and not again.get("ctx_shrunk_from")
