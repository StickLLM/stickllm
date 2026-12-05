"""Test/Terminal SSH: random per-boot password (shown on READY / F10)."""
from pathlib import Path
import math
import re

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"
STATUS = ROOT / "overlay/usr/local/bin/stickllm-bootstatus"
SHOW = ROOT / "overlay/usr/local/bin/stickllm-show-secrets"
UI = ROOT / "ui/app.js"


def test_bootstrap_mints_password_always():
    text = BOOT.read_text(encoding="utf-8")
    assert "ALPHABET=" in text
    assert "chpasswd" in text
    assert "ssh-password.txt" in text
    # Empty-password lab path must stay gone (no OCR shortcut).
    assert "passwd -d stickllm" not in text
    assert "PermitEmptyPasswords" not in text
    assert "99-stickllm-test-empty.conf" in text  # cleanup of stale drop-in only
    # Terminal/Test: password-required sudo (not NOPASSWD:ALL).
    assert "/etc/sudoers.d/stickllm-ssh" in text
    assert "stickllm ALL=(ALL:ALL) ALL" in text
    assert "NOPASSWD: ALL" not in text


def test_bootstrap_ocr_friendly_single_case_grouped():
    text = BOOT.read_text(encoding="utf-8")
    m = re.search(r"ALPHABET='([^']+)'", text)
    assert m, "ALPHABET assignment missing"
    alphabet = m.group(1)
    # Single case only (lowercase).
    assert alphabet == alphabet.lower()
    assert alphabet != alphabet.upper() or alphabet.islower()
    # Ambiguous glyphs excluded (ISS-209).
    for ch in "0oO1lIiSs5Bb8Zz2Gg6UuVv":
        assert ch not in alphabet, f"ambiguous {ch!r} still in alphabet"
    # Grouped form aaaa-bbbb-cccc-dddd → 16 alphabet chars.
    assert 'PASS="${g1}-${g2}-${g3}-${g4}"' in text
    bits = 16 * math.log2(len(alphabet))
    assert bits >= 60, f"entropy {bits:.1f} bits < 60 (alphabet size {len(alphabet)})"


def test_bootstatus_prints_password_not_empty_label():
    text = STATUS.read_text(encoding="utf-8")
    assert "ssh_password_display" in text
    assert "password: ${pass_show}" in text
    assert "password: (empty — Test mode)" not in text


def test_show_secrets_and_ui_format_groups():
    show = SHOW.read_text(encoding="utf-8")
    assert "ssh_password_display" in show
    ui = UI.read_text(encoding="utf-8")
    assert "formatSshPasswordDisplay" in ui
