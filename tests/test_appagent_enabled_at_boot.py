"""Item 14 (supersedes FIX 13 / item 8): stickllm-appagent is enabled at boot."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNIT = ROOT / "overlay/etc/systemd/system/stickllm-appagent.service"
HOOK = ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot"
CONTROL = ROOT / "overlay/usr/local/bin/stickllm-control"
SERVICE = ROOT / "overlay/usr/local/lib/stickllm_appagent/service.py"
ACCEPT = ROOT / "docs/APP-PATCH-ACCEPTANCE.md"
SELFTEST = ROOT / "docs/NEW-STICK-SELFTEST.yaml"
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"


def test_enabled_at_boot_helper_model_stays_off():
    hook = HOOK.read_text(encoding="utf-8")
    assert "systemctl enable stickllm-appagent.service\n" in hook
    assert "systemctl disable stickllm-appagent.service" not in hook
    assert "systemctl disable stickllm-appagent-llm.service" in hook
    assert "systemctl enable stickllm-appagent-llm.service" not in hook
    unit = UNIT.read_text(encoding="utf-8")
    assert "WantedBy=multi-user.target" in unit
    assert "127.0.0.1:8795" in unit
    assert "DynamicUser=yes" in unit


def test_chat_toggle_still_starts_and_stops_it():
    src = CONTROL.read_text(encoding="utf-8")
    fn = src[src.index("def appagent_set(") : src.index("_IGNORED_NETWORK_IFACES")]
    assert '["systemctl", "start" if on else "stop", APPAGENT_UNIT]' in fn
    assert 'action == "appagent_load"' in src


def test_health_route_exists():
    assert 'u.path == "/health"' in SERVICE.read_text(encoding="utf-8")


def test_selftest_and_acceptance_expect_active():
    sel = SELFTEST.read_text(encoding="utf-8")
    block = sel[sel.index("id: SVC-08") : sel.index("id: SVC-10")]
    assert 'cmd: "systemctl is-active stickllm-appagent"' in block
    assert "8795/health" in block
    text = ACCEPT.read_text(encoding="utf-8")
    m = next(line for line in text.splitlines() if line.startswith("| M |"))
    assert "enabled" in m and "8795/health" in m


def test_testmode_sudo_can_restart_it():
    assert "stickllm-appagent stickllm-appagent-llm" in BOOT.read_text(encoding="utf-8")
