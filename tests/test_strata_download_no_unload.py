"""ISS-248: Strata install/download must not unload a running model."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"


def _load_control():
    # stickllm-control imports fcntl (Linux-only); stub on Windows hosts.
    if "fcntl" not in sys.modules:
        import types

        sys.modules["fcntl"] = types.SimpleNamespace(
            LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=lambda *a, **k: None
        )
    name = "stickllm_control_iss248"
    loader = importlib.machinery.SourceFileLoader(name, str(CTL))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        # Full control import can fail without Linux runtime; fall back to source tests.
        pytest.skip(f"stickllm-control import unavailable: {e}")
    return mod


def test_refuse_install_while_loaded_helpers():
    ctl = _load_control()
    nat = {
        "instances": [
            {
                "id": "abc",
                "model": "qwen4-35b-a3b-ud-iq4_xs",
                "label": "Qwen Qwen4-35B-A3B UD-IQ4_XS",
                "status": "ready",
            }
        ],
        "requests": [{"state": "generating", "instanceId": "abc"}],
    }
    held = ctl._strata_loaded_instances(nat)
    assert len(held) == 1
    assert ctl._strata_requests_busy(nat) is True
    blocked = ctl._strata_refuse_install_while_loaded(nat, display="Qwen4 Compact")
    assert blocked and blocked["ok"] is False
    assert blocked.get("unload_blocked") is True
    assert "stays loaded" in blocked["error"]
    assert "generating" in blocked["error"].lower() or blocked.get("generation_busy")
    assert "UD-IQ4_XS" in blocked["kept_model"]


def test_refuse_install_idle_when_nothing_loaded():
    ctl = _load_control()
    assert ctl._strata_refuse_install_while_loaded({"instances": []}) is None
    assert ctl._strata_refuse_install_while_loaded(None) is None


def test_download_and_activate_call_refuse_guard():
    src = CTL.read_text(encoding="utf-8")
    dl = re.search(
        r"def experimental_strata_model_download\(.*?\n(?=def )", src, re.S
    )
    act = re.search(
        r"def experimental_strata_model_activate\(.*?\n(?=def experimental_ninfer)",
        src,
        re.S,
    )
    assert dl, "experimental_strata_model_download missing"
    assert act, "experimental_strata_model_activate missing"
    dl_body = dl.group(0)
    act_body = act.group(0)
    assert "_strata_refuse_install_while_loaded" in dl_body
    assert dl_body.index("_strata_refuse_install_while_loaded") < dl_body.index(
        '"kind": "install"'
    )
    assert "_strata_refuse_install_while_loaded" in act_body
    assert "generation_busy" in act_body
    assert "reload_deferred" in act_body


def test_ple_download_does_not_post_strata_install():
    """PLE badge path must stay on HF enqueue — never Strata install/unload."""
    src = CTL.read_text(encoding="utf-8")
    m = re.search(r"def download_ple\(.*?\n(?=def )", src, re.S)
    assert m
    body = m.group(0)
    assert "enqueue_download" in body
    assert "/api/native/operations" not in body
    assert '"kind": "install"' not in body
