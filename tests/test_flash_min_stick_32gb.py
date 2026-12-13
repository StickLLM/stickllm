"""v0.8.29: flasher refuses sticks smaller than 32 GB."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    path = ROOT / "scripts" / "flash-image-win.py"
    spec = importlib.util.spec_from_file_location("flash_image_win", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_min_stick_constant():
    m = _load()
    assert m.MIN_STICK_BYTES == 32_000_000_000


def test_refuse_below_32gb(monkeypatch):
    m = _load()

    class A:
        disk = 1
        size_bytes = 16_000_000_000  # identity size matches disk; still under 32 GB floor
        serial_suffix = "0005"
        refuse_disk = []
        allow_nonblank = True

    d = {
        "Number": 1,
        "Size": 16_000_000_000,
        "BusType": "USB",
        "SerialNumber": "0000000005",
        "UniqueId": "USB\\VID_21C4&PID_0CD1\\0000000005",
        "IsSystem": False,
        "IsBoot": False,
        "Partitions": 0,
    }
    try:
        m.check_identity(d, A(), image_size=1000)
        raised = False
        msg = ""
    except m.Refuse as exc:
        raised = True
        msg = str(exc)
    assert raised is True
    assert "32 GB or larger" in msg
