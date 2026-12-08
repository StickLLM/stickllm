"""Experimental llama.cpp engine row (Update / Set default), PQ2_0 / dflash /
short-context cant_load, and stale load-error attribution (STI-8)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import tarfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
EXP = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_experimental.py"
APP = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
OVERLAY_APP = (ROOT / "overlay" / "opt" / "stickllm" / "ui" / "app.js").read_text(encoding="utf-8")


def _load_script(path: Path, name: str):
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _load_exp():
    spec = importlib.util.spec_from_file_location("stickllm_experimental_llama", EXP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ctl():
    return _load_script(BIN / "stickllm-control", "stickllm_control_llama_state")


@pytest.fixture(scope="module")
def exp():
    return _load_exp()


def _release(tag="b12700"):
    names = [
        f"llama-{tag}-bin-ubuntu-x64.tar.gz",
        f"llama-{tag}-bin-ubuntu-vulkan-x64.tar.gz",
        f"llama-{tag}-bin-ubuntu-cuda-12.4-x64.tar.gz",
        f"llama-{tag}-bin-ubuntu-arm64.tar.gz",
        f"llama-{tag}-bin-win-cuda-12.4-x64.zip",
        f"llama-{tag}-bin-ubuntu-rocm-7.0-x64.tar.gz",
    ]
    return {
        "tag_name": tag,
        "published_at": "2026-12-01T10:00:00Z",
        "html_url": "https://example.invalid/r",
        "assets": [
            {
                "name": n,
                "browser_download_url": f"https://example.invalid/{n}",
                "size": 1000,
                "digest": "sha256:" + "ab" * 32,
            }
            for n in names
        ],
    }


# --- llama.cpp asset selection / install -------------------------------------


def test_select_assets_linux_x64_only_cuda_then_cpu(exp):
    plan = exp.select_llama_cpp_assets(_release(), backends=("cuda", "cpu"))
    assert not plan["blocked"]
    by = {a["backend"]: a["name"] for a in plan["assets"]}
    assert by["cuda"] == "llama-b12700-bin-ubuntu-cuda-12.4-x64.tar.gz"
    assert by["cpu"] == "llama-b12700-bin-ubuntu-x64.tar.gz"
    assert plan["published"] == "2026-12-01"
    assert all("arm64" not in a["name"] and "win" not in a["name"] and "rocm" not in a["name"] for a in plan["assets"])


def test_select_assets_blocks_when_required_backend_missing(exp):
    rel = _release()
    rel["assets"] = [a for a in rel["assets"] if "cuda" not in a["name"]]
    plan = exp.select_llama_cpp_assets(rel, backends=("cuda", "cpu"))
    assert plan["blocked"]


def test_select_assets_optional_backend_is_skipped_not_blocked(exp):
    rel = _release()
    rel["assets"] = [a for a in rel["assets"] if a["name"] != "llama-b12700-bin-ubuntu-x64.tar.gz"]
    plan = exp.select_llama_cpp_assets(rel, backends=("cuda", "cpu"))
    assert not plan["blocked"]
    assert "cpu" in plan["skipped_backends"]


def test_tag_helpers(exp):
    assert exp.normalize_llama_tag("B12617") == "b12617"
    assert exp.normalize_llama_tag("12617") == "b12617"
    assert exp.llama_tag_number("b12700") > exp.llama_tag_number("b12617")
    assert exp.parse_llama_version_output("version: 12617 (44c20b1c0)\nbuilt with gcc") == "b12617"
    assert exp.parse_llama_commit_output("version: 12617 (44c20b1c0)") == "44c20b1c0"


def test_baked_pin_is_b13026(exp):
    # ISS-237 / LLAMA1: shipped bake pin is b13026+ (not the older b12617).
    assert exp.LLAMA_CPP_BAKED_TAG == "b13026"
    assert exp.LLAMA_CPP_BAKED_COMMIT == "4f96610ea"
    assert exp.LLAMA_CPP_BAKED_DATE == "2026-11-21"


def test_write_and_clear_engine_env(exp, tmp_path):
    env = tmp_path / "llama-engine.env"
    exp.write_llama_engine_env({"cuda": "/x/cuda", "cpu": "/x/cpu"}, env)
    text = env.read_text(encoding="utf-8")
    assert "STICKLLM_LLAMA_CUDA=/x/cuda/llama-server" in text
    assert "STICKLLM_LIB=/x/cuda" in text
    assert "STICKLLM_LLAMA_CPU=/x/cpu/llama-server" in text
    assert "STICKLLM_LLAMA_VULKAN" not in text
    assert exp.clear_llama_engine_env(env) is True
    assert not env.exists()


def test_safe_extract_rejects_traversal(exp, tmp_path):
    arch = tmp_path / "evil.tar.gz"
    payload = tmp_path / "p.txt"
    payload.write_text("x", encoding="utf-8")
    with tarfile.open(arch, "w:gz") as tf:
        tf.add(payload, arcname="../escape.txt")
    with pytest.raises(Exception):
        exp._safe_extract_archive(arch, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="fake llama-server is a shell script")
def test_install_release_switches_only_after_probe(exp, tmp_path):
    def make(name, version_line):
        d = tmp_path / ("src-" + name)
        d.mkdir()
        srv = d / "llama-server"
        srv.write_text(f'#!/bin/sh\necho "{version_line}"\n', encoding="utf-8")
        srv.chmod(0o755)
        arch = tmp_path / f"{name}.tar.gz"
        with tarfile.open(arch, "w:gz") as tf:
            tf.add(srv, arcname="build/bin/llama-server")
        return arch

    cpu = make("cpu", "version: 12700 (abcdef123)")
    plan = {
        "tag": "b12700",
        "published": "2026-12-01",
        "assets": [{"name": "cpu.tar.gz", "backend": "cpu", "role": "payload"}],
    }
    env = tmp_path / "e.env"
    marker = tmp_path / "m.json"
    res = exp.install_llama_cpp_release(
        tmp_path / "dest", [{"name": "cpu.tar.gz", "path": str(cpu)}], plan,
        env_path=env, marker_path=marker, prune_archives=False,
    )
    assert res["ok"], res
    assert "STICKLLM_LLAMA_CPU=" in env.read_text(encoding="utf-8")
    doc = json.loads(marker.read_text(encoding="utf-8"))
    assert doc["tag"] == "b12700" and doc["previous"] == exp.LLAMA_CPP_BAKED_TAG

    bad_env = tmp_path / "bad.env"
    broken = tmp_path / "broken.tar.gz"
    d = tmp_path / "src-bad"
    d.mkdir()
    (d / "llama-server").write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    (d / "llama-server").chmod(0o755)
    with tarfile.open(broken, "w:gz") as tf:
        tf.add(d / "llama-server", arcname="llama-server")
    res2 = exp.install_llama_cpp_release(
        tmp_path / "dest2", [{"name": "cpu.tar.gz", "path": str(broken)}], plan,
        env_path=bad_env, marker_path=tmp_path / "m2.json", prune_archives=False,
    )
    assert not res2["ok"]
    assert not bad_env.exists()


def test_service_reads_engine_env_and_control_has_no_llama_delete(ctl, exp):
    unit = (ROOT / "overlay" / "etc" / "systemd" / "system" / "stickllm-llama.service").read_text(encoding="utf-8")
    assert "EnvironmentFile=-/var/lib/stickllm/experimental/llama-engine.env" in unit
    assert ctl._experimental_engine_id(exp, "llama.cpp") == ""


def test_experimental_ui_llama_row_has_update_and_default_not_delete():
    for app in (APP, OVERLAY_APP):
        assert "data-exp-llama-update" in app
        assert "data-exp-llama-default" in app
        assert "data-exp-llama-delete" not in app
        assert "experimental_llama_cpp_check" in app


# --- cant_load reasons -------------------------------------------------------


def test_pq2_0_and_dflash_cant_load(ctl):
    pq = ctl.classify_gguf_loadability("Ternary-Bonsai-2.5-27B-PQ2_0.gguf", 7.0, "qwen3", file_type=141)
    assert pq["cant_load"]
    assert "PQ2_0 needs the Prism llama.cpp fork" in pq["cant_load_reason"]
    pq_name = ctl.classify_gguf_loadability("Ternary-Bonsai-2.5-27B-PQ2_0.gguf", 7.0, "")
    assert "PQ2_0 needs the Prism llama.cpp fork" in pq_name["cant_load_reason"]
    df = ctl.classify_gguf_loadability(
        "DFlash2-Ternary-Bonsai-2.5-27B-llama.cpp-Q4_K_M-TQ8_0.gguf", 15.0, "dflash")
    assert df["cant_load"] and "dflash" in df["cant_load_reason"].lower()


def test_short_native_context_cant_load(ctl):
    r = ctl.classify_gguf_loadability("gemma-2b-it-Q4_K_M.gguf", 1.6, "gemma", native_ctx=8192)
    assert r["cant_load"] and "native context 8K" in r["cant_load_reason"]
    ok = ctl.classify_gguf_loadability("Qwen2.5-7B-Instruct-Q4_K_M.gguf", 4.7, "qwen2", native_ctx=32768)
    assert not ok["cant_load"]


def test_strata_hidden_under_llama_cpp():
    assert "strata" in {"strata", "packs", "ninfer-models"}
    for app in (APP, OVERLAY_APP):
        assert re.search(r"activeEngine\s*===\s*\"llama\.cpp\"\s*&&\s*isStrataModel", app)


# --- stale error attribution -------------------------------------------------


def test_info_banner_is_never_an_error(ctl):
    banner = "ggml_cuda_init: found 1 CUDA devices (Total VRAM: 24251 MiB):"
    assert not ctl.is_llama_error_line(banner)
    assert not ctl.is_llama_error_line("  Device 0: NVIDIA GeForce RTX 3090, compute capability 8.6")
    assert ctl.is_llama_error_line("CUDA error: out of memory")
    assert ctl.is_llama_error_line("llama-server exited (code 139) while loading x.gguf")


def test_activate_clears_previous_failure(ctl, tmp_path, monkeypatch):
    monkeypatch.setattr(ctl, "RUN", tmp_path)
    calls = []
    monkeypatch.setattr(ctl, "sh", lambda cmd, **k: calls.append(cmd) or (0, "", ""))
    (tmp_path / "llama-fail.txt").write_text("CUDA error: out of memory\n", encoding="utf-8")
    (tmp_path / "llama-fail-model").write_text("/m/a.gguf\n", encoding="utf-8")
    (tmp_path / "llama-fail-count").write_text("4\n", encoding="utf-8")
    res = ctl.clear_llama_load_state()
    assert res["ok"]
    assert not (tmp_path / "llama-fail.txt").exists()
    assert not (tmp_path / "llama-fail-model").exists()
    assert (tmp_path / "llama-fail-count").read_text(encoding="utf-8").strip() == "0"
    assert (tmp_path / "llama-load-since").exists()
    assert ["systemctl", "reset-failed", "stickllm-llama.service"] in calls


def test_activate_model_clears_before_restart():
    src = (BIN / "stickllm-control").read_text(encoding="utf-8")
    m = re.search(r"def activate_model\(.*?\n(?=def )", src, re.S)
    body = m.group(0)
    first = body.index("clear_llama_load_state()")
    assert first < body.index("stickllm-llama.service")
    assert "record_llama_restart_base(" in body


def test_gateway_hides_stale_failure(tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    ui.mkdir()
    os.environ["STICKLLM_UI"] = str(ui)
    os.environ["STICKLLM_RUN"] = str(tmp_path / "run")
    gw = _load_script(BIN / "stickllm-gateway", "gw_llama_state")
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    monkeypatch.setattr(gw, "RUN_DIR", run)
    monkeypatch.setattr(gw, "_active_experimental_engine", lambda: "llama.cpp")
    (run / "model.env").write_text("STICKLLM_MODEL=/opt/stickllm/models/b.gguf\n", encoding="utf-8")
    (run / "llama-fail.txt").write_text(
        "ggml_cuda_init: found 1 CUDA devices (Total VRAM: 24251 MiB):\nCUDA error: out of memory\n",
        encoding="utf-8")
    (run / "llama-fail-count").write_text("4\n", encoding="utf-8")
    (run / "llama-fail-model").write_text("/opt/stickllm/models/b.gguf\n", encoding="utf-8")
    cur = gw.llama_load_info()
    assert cur["error"] == "CUDA error: out of memory" and cur["fail_count"] == 4
    (run / "llama-fail-model").write_text("/opt/stickllm/models/a.gguf\n", encoding="utf-8")
    other = gw.llama_load_info()
    assert other["error"] == "" and other["fail_count"] == 0
    (run / "llama-fail-model").write_text("/opt/stickllm/models/b.gguf\n", encoding="utf-8")
    healthy = gw.llama_load_info(llama_ok=True)
    assert healthy["error"] == "" and healthy["fail_count"] == 0
    (run / "llama-fail.txt").write_text(
        "ggml_cuda_init: found 1 CUDA devices (Total VRAM: 24251 MiB):\n", encoding="utf-8")
    assert gw.llama_load_info()["error"] == ""


def test_capture_fail_records_model_and_skips_info():
    text = (BIN / "stickllm-llama-start").read_text(encoding="utf-8")
    assert "llama-fail-model" in text
    assert "llama-load-since" in text
    assert "CUDA devices" in text and "Total VRAM" in text


def test_ui_ignores_stale_error_after_new_click():
    for app in (APP, OVERLAY_APP):
        assert "const LLAMA_INFO_LINE_RE" in app
        assert "function realLlamaError" in app
        begin = app[app.index("function beginModelLoadUi"):]
        begin = begin[:begin.index("setChipLoad(true, 1, loadingModelName")]
        assert "lastLlama = null" in begin
        assert "showFewerLayers(false)" in begin
        view = app[app.index("function llamaView"):]
        view = view[:view.index("function loadPhaseText")]
        assert "guardStale" in view and "foreignSvc" in view and "realLlamaError(svc.error)" in view


def test_bonsai_q2_0_and_q1_0_are_loadable_only_pq2_0_blocked(ctl):
    """Stock llama.cpp (b12617+) loads Bonsai Q2_0 / Q1_0 / TQ* GGUFs; only PrismML PQ2_0 is blocked."""
    # Confirmed loaded on 10.0.0.165 (b12617): Ternary-Bonsai-2.5-27B-Q2_0.gguf (131072 ctx).
    for name, arch, ftype in (
        ("Ternary-Bonsai-2.5-27B-Q2_0.gguf", "qwen3", 10),
        ("Ternary Bonsai 2.5 27B Q2 0", "qwen3", 37),
        ("Ternary-Bonsai-2.5-27B-Q2_0.gguf", "llama", None),
        ("Bonsai-8B-Q1_0.gguf", "qwen3", 44),
        ("Bonsai-8B-Q1_0_g128.gguf", "qwen3", 45),
        ("Bonsai-8B-TQ1_0.gguf", "qwen3", 36),
        ("Bonsai-8B-TQ2_0.gguf", "qwen3", 37),
        ("Bonsai-8B-Q2_0.gguf", "bonsai", 142),
    ):
        res = ctl.classify_gguf_loadability(
            name, 10.0, arch, file_type=ftype, native_ctx=131072
        )
        assert res["cant_load"] is False, f"{name} (ftype={ftype}) must stay loadable: {res}"

    # PrismML PQ2_0 stays blocked via file_type=141 or token-bounded PQ2_0 in name.
    for name, ftype in (
        ("Bonsai-8B-PQ2_0.gguf", 141),
        ("Bonsai-8B-PQ2_0.gguf", None),
        ("Bonsai 8B PQ2 0", None),
        ("AnyModel-Q4.gguf", 141),
    ):
        res = ctl.classify_gguf_loadability(
            name, 5.0, "qwen3", file_type=ftype, native_ctx=131072
        )
        assert res["cant_load"] is True, f"{name} (ftype={ftype}) must be cant_load"
        assert "PQ2_0 needs the Prism llama.cpp fork" in res["cant_load_reason"]


def test_root_and_overlay_app_js_match():
    assert APP == OVERLAY_APP
