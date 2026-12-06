"""ISS-234 / DP1: Devices & Pairing layout + SSH View/Hide."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
OV = ROOT / "overlay/opt/stickllm/ui"


def _read(name: str) -> str:
    a = (UI / name).read_text(encoding="utf-8")
    b = (OV / name).read_text(encoding="utf-8")
    assert a == b, f"{name} out of sync with overlay/opt/stickllm/ui"
    return a


def test_sticklink_qr_card_before_lan_wifi_card():
    html = _read("index.html")
    qr = html.index('class="pairCard sticklinkPairCard"')
    wifi = html.index('id="lanWifiPairCard"')
    assert qr < wifi
    # Cross-references match the new order.
    assert "uses the F9 LAN code below" in html
    assert "Internet pair (StickLink)</b> above" in html


def test_ssh_password_view_hide_and_normal_font():
    html = _read("index.html")
    css = _read("style.css")
    app = _read("app.js")
    assert 'id="sshViewPass"' in html
    assert "font-size:13px" in css
    assert "font-size:22px" not in css
    assert "setSshPassReveal" in app
    assert "sshPassRevealed" in app
    assert 'paintSshDetails(c, { reveal: true })' in app
    # Copy/paste must use dataset, not visible text (works while masked).
    assert "el.dataset.sshPass" in app
