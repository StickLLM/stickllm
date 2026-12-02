"""ISS-111: Enter in a Wi-Fi field acts like Continue / Join."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_setup_wizard_enter_in_wifi_fields_clicks_continue():
    a = (ROOT / "ui/app.js").read_text(encoding="utf-8")
    wire = a[a.index("const wireWifi = () => {"):]
    block = wire[:8000]
    assert '["#wizSsid", "#wizWpass"].forEach((sel) => {' in block
    assert 'n.addEventListener("keydown", (e) => {' in block
    assert 'e.key !== "Enter"' in block
    assert 'const btn = $("#setupNext");' in block
    assert 'if (btn && !btn.disabled) btn.click();' in block


def test_settings_enter_in_wifi_fields_clicks_join():
    a = (ROOT / "ui/app.js").read_text(encoding="utf-8")
    block = a[a.index('$("#wifiBtn").onclick'):]
    assert '["#ssid", "#wpass"].forEach((sel) => {' in block
    assert 'n.dataset.stickEnterWifi = "1";' in block
    assert 'const btn = $("#wifiBtn");' in block
    assert 'if (btn && !btn.disabled) btn.click();' in block


def test_overlay_ui_matches_for_enter_handlers():
    a = (ROOT / "ui/app.js").read_text(encoding="utf-8")
    b = (ROOT / "overlay/opt/stickllm/ui/app.js").read_text(encoding="utf-8")
    for needle in ('["#wizSsid", "#wizWpass"]', '["#ssid", "#wpass"]', 'const btn = $("#setupNext");', 'const btn = $("#wifiBtn");'):
        assert needle in a
        assert needle in b
