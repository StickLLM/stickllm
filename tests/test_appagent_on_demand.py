"""FIX 13: stickllm-appagent stays on demand (not enabled at boot); acceptance D starts it."""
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


def test_not_enabled_at_boot():
    hook = HOOK.read_text(encoding="utf-8")
    assert "systemctl disable stickllm-appagent.service" in hook
    assert "systemctl enable stickllm-appagent.service" not in hook
    unit = UNIT.read_text(encoding="utf-8")
    assert "127.0.0.1:8795" in unit
    assert "DynamicUser=yes" in unit


def test_control_load_starts_and_waits_for_port():
    src = CONTROL.read_text(encoding="utf-8")
    fn = src[src.index("def appagent_set(") : src.index("_IGNORED_NETWORK_IFACES")]
    assert '["systemctl", "start" if on else "stop", APPAGENT_UNIT]' in fn
    assert "_appagent_port_open()" in fn
    assert 'action == "appagent_load"' in src


def test_health_route_exists():
    assert 'u.path == "/health"' in SERVICE.read_text(encoding="utf-8")


def test_acceptance_d_starts_app_agent_first():
    text = ACCEPT.read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| D |"))
    assert "App agent: on" in row
    assert "8795/health" in row
    sel = SELFTEST.read_text(encoding="utf-8")
    block = sel[sel.index("id: SVC-08") : sel.index("id: SVC-10")]
    assert "systemctl restart stickllm-appagent" in block
    assert "8795/health" in block


def test_testmode_sudo_can_start_it():
    # Acceptance D over SSH relies on the FIX 9 allow-list (restart stickllm-*).
    assert "/usr/bin/systemctl restart stickllm-*" in BOOT.read_text(encoding="utf-8")
