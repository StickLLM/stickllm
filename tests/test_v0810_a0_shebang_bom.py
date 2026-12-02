"""ISS-099 / AZ4: stickllm-agent must not start with a UTF-8 BOM."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-agent"
HOTFIX = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-hotfix"


def test_stickllm_agent_shebang_has_no_utf8_bom():
    raw = AGENT.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM breaks Linux #! exec"
    assert raw.startswith(b"#!/bin/bash\n") or raw.startswith(b"#!/usr/bin/env bash\n")


def test_stickllm_hotfix_strips_bin_bom():
    text = HOTFIX.read_text(encoding="utf-8")
    assert "ISS-099" in text
    assert "efbbbf" in text
    assert "stripped UTF-8 BOM" in text


def test_health_subshell_does_not_use_local():
    text = AGENT.read_text(encoding="utf-8")
    # The background health poller is a `(...)` subshell, not a function.
    assert "ready=0" in text
    assert "local ready=0" not in text
    assert "Do not use `local` in this subshell" in text
