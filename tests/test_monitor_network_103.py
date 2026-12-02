"""ISS-103: System monitor network block (Wi-Fi/Ethernet, signal, rx/tx rates, errors)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_system.py"

WIRELESS = (
    "Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE\n"
    " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n"
    "wlp41s0: 0000   56.  -54.  -256        0      0      0      0      0        0\n"
)
ROUTE = (
    "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
    "wlp41s0\t00000000\t0100000A\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
    "wlp41s0\t0000000A\t00000000\t0001\t0\t0\t600\t00FFFFFF\t0\t0\t0\n"
)


def _load():
    spec = importlib.util.spec_from_file_location("stickllm_system_net103", SYSTEM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iface(root: Path, name, state, rx, tx, wireless=False, carrier="1", errs=("0", "0", "0", "0"), speed=None):
    base = root / name
    (base / "statistics").mkdir(parents=True)
    (base / "operstate").write_text(state + "\n")
    (base / "carrier").write_text(carrier + "\n")
    if wireless:
        (base / "wireless").mkdir()
    if speed:
        (base / "speed").write_text(str(speed) + "\n")
    st = base / "statistics"
    (st / "rx_bytes").write_text(str(rx))
    (st / "tx_bytes").write_text(str(tx))
    for key, val in zip(("rx_errors", "tx_errors", "rx_dropped", "tx_dropped"), errs):
        (st / key).write_text(val)


def test_parse_proc_wireless_and_default_route():
    m = _load()
    w = m.parse_proc_wireless(WIRELESS)
    assert w["wlp41s0"] == {"link": 56.0, "level": -54.0, "noise": -256.0}
    assert m.default_iface(ROUTE) == "wlp41s0"
    assert m.default_iface("Iface\tDestination\n") == ""


def test_network_block_wifi_ethernet_rates_and_skips(tmp_path):
    m = _load()
    m._LAST_NET.clear()
    net = tmp_path / "net"
    _iface(net, "wlp41s0", "up", 1_000_000, 500_000, wireless=True, errs=("2", "0", "5", "1"))
    _iface(net, "enp42s0", "down", 0, 0, carrier="0")
    _iface(net, "lo", "unknown", 9, 9)
    _iface(net, "docker0", "up", 9, 9)
    kw = dict(sys_net=net, wireless_text=WIRELESS, route_text=ROUTE,
              ipv4=lambda n: "10.0.0.165" if n == "wlp41s0" else "", ssid=lambda n: "HomeNet")
    first = m.network_block(now=100.0, **kw)
    assert [i["name"] for i in first["interfaces"]] == ["wlp41s0", "enp42s0"]
    assert first["primary"] == "wlp41s0"
    assert first["interfaces"][0]["rx_bps"] is None  # first sample has no rate

    (net / "wlp41s0" / "statistics" / "rx_bytes").write_text(str(1_000_000 + 4_000_000))
    (net / "wlp41s0" / "statistics" / "tx_bytes").write_text(str(500_000 + 1_000_000))
    out = m.network_block(now=102.0, **kw)
    wifi, eth = out["interfaces"]
    assert wifi["kind"] == "wifi" and wifi["default"] is True and wifi["state"] == "up"
    assert wifi["ipv4"] == "10.0.0.165" and wifi["ssid"] == "HomeNet"
    assert wifi["signal_dbm"] == -54 and wifi["link_quality"] == 80
    assert "noise_dbm" not in wifi  # -256 is the driver's "unknown"
    assert wifi["rx_bps"] == 2_000_000 and wifi["tx_bps"] == 500_000
    assert (wifi["rx_errors"], wifi["tx_errors"], wifi["rx_dropped"], wifi["tx_dropped"]) == (2, 0, 5, 1)
    assert eth["kind"] == "ethernet" and eth["state"] == "down" and eth["carrier"] is False
    assert eth["ipv4"] == "" and eth["default"] is False and "speed_mbps" not in eth


def test_network_block_ethernet_speed_and_quick_resample(tmp_path):
    m = _load()
    m._LAST_NET.clear()
    net = tmp_path / "net"
    _iface(net, "enp42s0", "up", 100, 100, speed=1000)
    kw = dict(sys_net=net, wireless_text="", route_text="", ipv4=lambda n: "10.0.0.9")
    m.network_block(now=10.0, **kw)
    (net / "enp42s0" / "statistics" / "rx_bytes").write_text("2100")
    a = m.network_block(now=12.0, **kw)["interfaces"][0]
    assert a["speed_mbps"] == 1000 and a["rx_bps"] == 1000
    (net / "enp42s0" / "statistics" / "rx_bytes").write_text("999999")
    b = m.network_block(now=12.1, **kw)["interfaces"][0]  # <0.5 s: repeat, no spike
    assert b["rx_bps"] == 1000


def test_network_block_empty_is_unavailable(tmp_path):
    m = _load()
    out = m.network_block(sys_net=tmp_path / "missing", wireless_text="", route_text="")
    assert out["available"] is False and out["interfaces"] == []
