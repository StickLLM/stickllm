"""A Docker bridge is not a LAN cable (first-boot network wizard bug)."""
import importlib.machinery
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "overlay/usr/local/bin/stickllm-control"
CATALOG = ROOT / "config/models/catalog.toml"


def _load(monkeypatch):
    if "fcntl" not in sys.modules:
        sys.modules["fcntl"] = types.ModuleType("fcntl")
    monkeypatch.setenv("STICKLLM_CATALOG", str(CATALOG))
    loader = importlib.machinery.SourceFileLoader("stickllm_control_net_lan", str(CTL))
    spec = importlib.util.spec_from_loader("stickllm_control_net_lan", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_docker_bridge_alone_is_not_a_lan_connection(monkeypatch):
    ctl = _load(monkeypatch)
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=5: {
        "ok": True,
        "stdout": (
            "default dev docker0\n"
            if "route" in cmd
            else "3: docker0    inet 172.17.0.1/16\n"
        ),
    })
    monkeypatch.setattr(ctl, "ethernet_status", lambda: {
        "ok": False, "carrier": False, "up": False, "iface": "", "ip": "",
    })

    n = ctl.net_info()

    assert n["type"] == ""
    assert n["ip"] == ""
    assert n["url"] == ""
    assert n["ethernet_ok"] is False
    assert n["ethernet_carrier"] is False


def test_ethernet_status_chooses_cable_and_ignores_docker_bridge(monkeypatch):
    ctl = _load(monkeypatch)

    def fake_sh(cmd, timeout=5):
        if "link" in cmd:
            return {"ok": True, "stdout":
                    "2: enp42s0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 state UP mode DEFAULT\n"
                    "3: docker0: <BROADCAST,MULTICAST,UP> mtu 1500 state UP mode DEFAULT\n"}
        return {"ok": True, "stdout":
                "2: enp42s0    inet 10.0.0.10/24 brd 10.0.0.255 scope global enp42s0\n"
                "3: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\n"}

    monkeypatch.setattr(ctl, "sh", fake_sh)

    st = ctl.ethernet_status()

    assert st == {
        "ok": True, "carrier": True, "up": True,
        "iface": "enp42s0", "ip": "10.0.0.10",
    }


def test_ethernet_status_ignores_disconnected_cable_with_stale_address(monkeypatch):
    ctl = _load(monkeypatch)

    def fake_sh(cmd, timeout=5):
        if "link" in cmd:
            return {"ok": True, "stdout":
                    "2: enp42s0: <BROADCAST,MULTICAST> mtu 1500 state DOWN mode DEFAULT\n"
                    "3: docker0: <BROADCAST,MULTICAST,UP> mtu 1500 state UP mode DEFAULT\n"}
        return {"ok": True, "stdout":
                "2: enp42s0    inet 10.0.0.10/24 brd 10.0.0.255 scope global enp42s0\n"
                "3: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\n"}

    monkeypatch.setattr(ctl, "sh", fake_sh)

    st = ctl.ethernet_status()

    assert st == {
        "ok": False, "carrier": False, "up": False,
        "iface": "enp42s0", "ip": "10.0.0.10",
    }
