"""v0.8.21 bake2: A0 skill seed, calculator, audio prefs, open_app guards."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"
UI = ROOT / "ui"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_skill_has_no_30_cap_and_version_seed():
    skill = _read(
        OVERLAY
        / "usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md"
    )
    act = _read(
        OVERLAY
        / "usr/local/share/stickllm/agent-zero-skills/stickllm-apps/prompts"
        / "agent.system.tool.app_act.md"
    )
    assert "At most 30 actions" not in skill
    assert "At most 30 actions" not in act
    ver = _read(
        OVERLAY
        / "usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SEED_VERSION"
    ).strip()
    assert ver.startswith("v0.8.21")
    agent = _read(OVERLAY / "usr/local/lib/stickllm_agent.py")
    assert "def sync_baked_apps_seed" in agent
    assert "SEED_VERSION" in agent
    assert "def seed_a0_kokoro_offline" in agent
    assert "hide_paradee_without_model" in agent


def test_calculator_clears_before_expr():
    calc = _read(UI / "apps/calculator/stickllm-adapter.js")
    assert 'pressKey("C")' in calc or "pressKey('C')" in calc


def test_audio_mute_muted_timeout_and_sink_name():
    ctrl = _read(OVERLAY / "usr/local/bin/stickllm-control")
    assert 'params.get("muted")' in ctrl or "mute_val" in ctrl
    assert "sink_name" in ctrl
    assert "source_name" in ctrl
    assert "timeout 3 speaker-test" in ctrl
    mixer = _read(OVERLAY / "usr/local/bin/stickllm-audio-mixer")
    assert "audio_apply" in mixer


def test_open_app_refuses_missing_catalog_and_dedupes():
    gw = _read(OVERLAY / "usr/local/bin/stickllm-gateway")
    idx = gw.find('path == "/api/ui/open-app"')
    assert idx >= 0
    chunk = gw[idx : idx + 12000]
    assert '"error": "not_installed"' in chunk
    assert '"error": "not_running"' in chunk
    assert "_open_app_dedupe" in gw


def test_usb_settings_rekey_wired():
    usb = _read(OVERLAY / "usr/local/bin/stickllm-usb-settings")
    assert "rekey-vault-pass" in usb
    ctrl = _read(OVERLAY / "usr/local/bin/stickllm-control")
    assert "usb_settings_rekey_vault_pass" in ctrl
    assert "usb_settings_rekey_offer" in ctrl
    app = _read(OVERLAY / "opt/stickllm/ui/app.js")
    assert "usb_settings_rekey_vault_pass" in app
    assert "loadControlBurstAt" in app