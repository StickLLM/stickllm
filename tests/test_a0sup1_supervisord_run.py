"""ISS-345 / A0SUP1: entrypoint ensures supervisord pidfile parent exists."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-agent-entrypoint"


def test_a0sup1_entrypoint_ensures_var_run_and_wraps_supervisord():
    text = ENTRY.read_text(encoding="utf-8")
    assert "A0SUP1" in text or "ISS-345" in text
    assert "pidfile=/tmp/supervisord.pid" in text
    assert "/stickllm-bin/supervisord" in text
    assert "mkdir -p /run /var/run" in text
    assert "/per/var/run" in text
    # Wrapper must exec real binary after mkdir (survives /per overlay wipe).
    assert 'exec "$REAL" "$@"' in text
    # Absolute-path callers get the wrap via /usr/bin + /per/usr/bin.
    assert "/per/usr/bin/supervisord" in text
