"""FIX 6: no app adapter under ui/apps may call window.confirm (freezes agent)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPS = ROOT / "ui" / "apps"


def test_no_adapter_calls_window_confirm():
    offenders = []
    for path in APPS.rglob("stickllm-adapter.js"):
        text = path.read_text(encoding="utf-8")
        if "window.confirm(" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], "adapters must not call window.confirm: %s" % offenders


def test_files_legacy_adapter_synced_with_files():
    legacy = APPS / "files-legacy" / "stickllm-adapter.js"
    live = APPS / "files" / "stickllm-adapter.js"
    assert legacy.is_file()
    assert live.read_bytes() == legacy.read_bytes()
    assert "confirm_required" in legacy.read_text(encoding="utf-8")
    assert "window.confirm(" not in legacy.read_text(encoding="utf-8")
