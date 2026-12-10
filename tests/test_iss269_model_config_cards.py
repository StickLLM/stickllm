"""ISS-269: per-model config cards, allowlist, queue/mmproj/sanitize."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
LIB = ROOT / "overlay" / "usr" / "local" / "lib"


def _fcntl():
    try:
        import fcntl  # noqa: F401
    except ImportError:
        sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))


def _load_ctl(name="stickllm_control_iss269_cards"):
    _fcntl()
    loader = importlib.machinery.SourceFileLoader(name, str(BIN / "stickllm-control"))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _load_launch():
    _fcntl()
    loader = importlib.machinery.SourceFileLoader(
        "stickllm_llama_launch_iss269", str(LIB / "stickllm_llama_launch.py")
    )
    spec = importlib.util.spec_from_loader("stickllm_llama_launch_iss269", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_sanitize_download_filename_strips_space():
    c = _load_ctl()
    assert c.sanitize_download_filename("Wrench-9B-Q4_K_M-GGUF .gguf") == "Wrench-9B-Q4_K_M-GGUF.gguf"
    assert " " not in c.sanitize_download_filename("foo bar.gguf")


def test_allowlist_rejects_host_and_accepts_new_flags():
    m = _load_launch()
    bad = m.parse_allowlisted_override("--host 0.0.0.0 --temp 0.7")
    assert "--host" not in (bad.get("argv") or [])
    assert bad.get("ok") is False or bad.get("dropped")
    good = m.parse_allowlisted_override(
        "--no-mmproj-offload --temp 0.7 --top-k 20 --top-p 0.8 "
        "--min-p 0.05 --presence-penalty 1.5 --spec-type ngram-mod "
        "--mmproj /mnt/stickllm-data/models/mmproj-F16.gguf --reasoning-budget 0"
    )
    assert good["ok"] is True
    argv = good["argv"]
    assert "--no-mmproj-offload" in argv
    assert "--temp" in argv and argv[argv.index("--temp") + 1] == "0.7"
    assert "--spec-type" in argv and argv[argv.index("--spec-type") + 1] == "ngram-mod"
    assert "--mmproj" in argv
    paths = m.parse_allowlisted_override("--mmproj ../../etc/passwd")
    assert paths["ok"] is False


def test_card_save_roundtrip_and_no_bleed(tmp_path, monkeypatch):
    c = _load_ctl("ctl_card_roundtrip")
    prefs = tmp_path / "prefs"
    prefs.mkdir()
    monkeypatch.setattr(c, "_prefs_dir", lambda: prefs)
    monkeypatch.setattr(c, "vault_settings_dir", lambda: None)
    monkeypatch.setattr(c, "RUN", tmp_path / "run")
    c.RUN.mkdir()
    a = c.save_load_settings(
        "qwen35-9b",
        {
            "ctx": 65536,
            "ngl_mode": "all",
            "ctk": "q8_0",
            "ctv": "q8_0",
            "vision": "cpu",
            "spec": "off",
            "temp": 0.7,
            "top_k": 20,
            "top_p": 0.8,
            "presence_penalty": 1.5,
            "thinking": False,
        },
    )
    assert a["ok"] is True
    # Spark / other model untouched.
    assert c.load_settings_for("spark-x26") == {} or "ctx" not in c.load_settings_for("spark-x26")
    got = c.load_settings_for("qwen35-9b")
    assert got["ctx"] == 65536
    assert got["vision"] == "cpu"
    assert got["ngl_mode"] == "all"
    # Card argv includes fit-off + sampling; not speculative.
    argv = c.model_card_argv(got)
    assert "-ngl" in argv and "99" in argv
    assert "--fit" in argv and "off" in argv
    assert "--temp" in argv
    assert "ngram-mod" not in argv


def test_card_wins_over_global_override_order():
    m = _load_launch()
    # Simulate merge: global first, card last (as STICKLLM_MODEL_CARD_ARGS append).
    g = m.parse_allowlisted_override("-c 32768 --temp 0.2")["argv"]
    card = m.parse_allowlisted_override("-c 65536 --temp 0.7")["argv"]
    merged = list(g) + list(card)
    # Last occurrence of -c is the card's 65536.
    idxs = [i for i, t in enumerate(merged) if t == "-c"]
    assert len(idxs) >= 2
    assert merged[idxs[-1] + 1] == "65536"
    assert merged[merged.index("--temp", merged.index("--temp") + 1) + 1] == "0.7" 


def test_bad_card_keeps_settings_on_failure_marker(tmp_path, monkeypatch):
    c = _load_ctl("ctl_card_fail")
    prefs = tmp_path / "prefs"
    prefs.mkdir()
    monkeypatch.setattr(c, "_prefs_dir", lambda: prefs)
    monkeypatch.setattr(c, "vault_settings_dir", lambda: None)
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(c, "RUN", run)
    c.save_load_settings("big-ctx", {"ctx": 262144, "vision": "cpu"})
    (run / "model-card-failed.json").write_text(
        json.dumps({"id": "big-ctx", "fail": "out of memory", "reason": "load_failed"}) + "\n",
        encoding="utf-8",
    )
    st = c.load_settings_for("big-ctx")
    assert st.get("ctx") == 262144  # card kept
    assert "Saved config failed to load" in (st.get("last_error") or "")
    assert "out of memory" in (st.get("last_error") or "")


def test_find_mmproj_pairs_bare_f16(tmp_path):
    c = _load_ctl("ctl_mmproj_bare")
    model = tmp_path / "Qwen3.5-9B-Instruct-Q4_K_M.gguf"
    model.write_bytes(b"x" * 64)
    mm = tmp_path / "mmproj-F16.gguf"
    mm.write_bytes(b"y" * 64)
    # No family tokens in mmproj name — still pair when alone.
    assert Path(c.find_mmproj(str(model))).name == "mmproj-F16.gguf"


def test_queue_pump_advances_without_explicit_start(tmp_path, monkeypatch):
    c = _load_ctl("ctl_queue_pump")
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(c, "RUN", run)
    monkeypatch.setattr(c, "QUEUE_PATH", run / "download-queue.json")
    monkeypatch.setattr(c, "QUEUE_LOCK", __import__("threading").Lock())
    items = [
        {
            "id": "a",
            "file": "a.gguf",
            "dest": str(tmp_path),
            "state": "pending",
            "starts": 0,
            "bytes": 1,
            "repo": "org/a",
            "name": "a",
        }
    ]
    started = {}

    def fake_start(job):
        started["id"] = job.get("id")
        job["state"] = "active"

    monkeypatch.setattr(c, "_queue_load", lambda: list(items))
    monkeypatch.setattr(c, "_queue_save", lambda x: None)
    monkeypatch.setattr(c, "_start_download_job", fake_start)
    monkeypatch.setattr(c, "download_running", lambda: False)
    monkeypatch.setattr(c, "_space_error", lambda *_a, **_k: "")
    monkeypatch.setattr(c, "_drop_finished", lambda x: x)
    monkeypatch.setattr(c, "_merge_discovered", lambda x: x)
    monkeypatch.setattr(c, "_adopt_running", lambda x: x)
    monkeypatch.setattr(c, "_mark_active", lambda x: None)
    monkeypatch.setattr(c, "_order_queue", lambda x: x)
    monkeypatch.setattr(c, "_public_queue", lambda x: x)
    out = c._pump_download_queue()
    assert out.get("started") is True
    assert started.get("id") == "a"


@pytest.mark.skipif(sys.platform.startswith("win"), reason="path/control nuance")
def test_build_llama_argv_no_mmproj_offload(monkeypatch):
    m = _load_launch()
    monkeypatch.setenv("STICKLLM_NO_MMPROJ_OFFLOAD", "1")
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model="/m.gguf",
        mmproj="/mmproj-F16.gguf",
        fit_supported=False,
        n_gpu_layers=32,
        prefer_fit=False,
    )
    assert "--mmproj" in argv
    assert "--no-mmproj-offload" in argv
