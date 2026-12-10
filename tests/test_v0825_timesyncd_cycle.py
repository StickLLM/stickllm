"""v0.8.25 item 30: no After=network.target drop-in on systemd-timesyncd (ordering cycle)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_drop_in_gone_from_overlay():
    assert not (ROOT / "overlay/etc/systemd/system/systemd-timesyncd.service.d").exists()
    for f in (ROOT / "overlay/etc/systemd/system").rglob("*"):
        if f.is_file() and "timesyncd.service.d" in f.as_posix():
            raise AssertionError(f)


def test_kick_unit_orders_after_network_not_timesyncd_itself():
    unit = (ROOT / "overlay/etc/systemd/system/stickllm-timesync-kick.service").read_text(encoding="utf-8")
    assert "After=network.target" in unit and "Type=oneshot" in unit
    assert "try-restart systemd-timesyncd.service" in unit and "--no-block" in unit
    assert "WantedBy=multi-user.target" in unit


def test_build_and_hotfix_remove_stale_drop_in_and_enable_kick():
    hook = (ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot").read_text(encoding="utf-8")
    assert "rm -f /etc/systemd/system/systemd-timesyncd.service.d/stickllm-network.conf" in hook
    assert "systemctl enable stickllm-timesync-kick.service" in hook
    hotfix = (ROOT / "overlay/usr/local/bin/stickllm-hotfix").read_text(encoding="utf-8")
    assert "rm -f /etc/systemd/system/systemd-timesyncd.service.d/stickllm-network.conf" in hotfix


def test_dispatcher_and_clock_sync_still_resync():
    disp = (ROOT / "overlay/etc/NetworkManager/dispatcher.d/99-stickllm-clock").read_text(encoding="utf-8")
    assert "stickllm-clock-sync" in disp
    sync = (ROOT / "overlay/usr/local/bin/stickllm-clock-sync").read_text(encoding="utf-8")
    assert "systemctl restart systemd-timesyncd.service" in sync
