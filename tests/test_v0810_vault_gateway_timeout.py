"""ISS-098 / VT1: gateway vault create/unlock budgets must cover control."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _control_api_timeout_block() -> str:
    gw = (ROOT / "overlay/usr/local/bin/stickllm-gateway").read_text(encoding="utf-8")
    return gw.split('if path == "/api/control":', 1)[1].split("def ", 1)[0]


def test_gateway_vault_setup_timeout_covers_control_budget():
    """Lab: create ~5 min; control was 600s; gateway default 180s broke the UI."""
    block = _control_api_timeout_block()
    assert '"vault_setup"' in block
    assert '"vault_create_file"' in block
    # Budget lives in the vault_setup action group (not the lock/delete 480s group).
    setup_group = block.split('"vault_setup"', 1)[1].split('"vault_lock"', 1)[0]
    assert "timeout = 1800" in setup_group
    assert "timeout = 1800" in block


def test_gateway_vault_unlock_shares_long_budget():
    block = _control_api_timeout_block()
    setup_group = block.split('"vault_setup"', 1)[1].split('"vault_lock"', 1)[0]
    assert '"vault_unlock"' in setup_group
    assert "timeout = 1800" in setup_group


def test_control_setup_timeout_aligned():
    ctl = (ROOT / "overlay/usr/local/bin/stickllm-control").read_text(encoding="utf-8")
    setup = ctl.split('if cmd == "setup":', 1)[1].split('if cmd == "grow":', 1)[0]
    # ISS-120: control kills the setup process group at 1740 s, before the gateway's 1800 s.
    assert "_run_vault_setup_bounded([script,\"setup\",path,size_gb],env,1740,input_text=pass_lines)" in setup.replace(" ", "")
