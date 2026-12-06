"""Test/Terminal SSH: random per-boot password (shown on READY / F10)."""
from pathlib import Path
import math
import re

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"
STATUS = ROOT / "overlay/usr/local/bin/stickllm-bootstatus"
SHOW = ROOT / "overlay/usr/local/bin/stickllm-show-secrets"
UI = ROOT / "ui/app.js"
BIP39 = ROOT / "overlay/usr/local/lib/stickllm_bip39.py"
WORDLIST = ROOT / "overlay/usr/local/share/stickllm/bip39-english.txt"


def test_bootstrap_mints_password_always():
    text = BOOT.read_text(encoding="utf-8")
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


def test_bootstrap_prefers_bip39_word_phrase():
    text = BOOT.read_text(encoding="utf-8")
    assert "ssh_word_phrase" in text
    assert BIP39.is_file()
    assert WORDLIST.is_file()
    words = [w for w in WORDLIST.read_text(encoding="utf-8").splitlines() if w.strip()]
    assert len(words) == 2048
    # Fallback OCR alphabet still present for broken images.
    assert "ALPHABET=" in text
    m = re.search(r"ALPHABET='([^']+)'", text)
    assert m
    alphabet = m.group(1)
    assert alphabet == alphabet.lower()
    for ch in "0oO1lIiSs5Bb8Zz2Gg6UuVv":
        assert ch not in alphabet
    bits = 10 * math.log2(2048)
    assert bits >= 100


def test_bootstatus_prints_password_not_empty_label():
    text = STATUS.read_text(encoding="utf-8")
    assert "ssh_password_display" in text
    assert "password: ${pass_show}" in text
    assert "password: (empty — Test mode)" not in text


def test_show_secrets_and_ui_format_groups():
    show = SHOW.read_text(encoding="utf-8")
    assert "ssh_password_display" in show
    # Display must not insert spaces around dashes (photo / agent readability).
    assert 'raw//-/  -  ' not in show
    assert "${raw//-/  -  }" not in STATUS.read_text(encoding="utf-8")
    ui = UI.read_text(encoding="utf-8")
    assert "formatSshPasswordDisplay" in ui
    assert 'parts.join("  -  ")' not in ui
    assert 'parts.join("  -  ")' not in (ROOT / "overlay/opt/stickllm/ui/app.js").read_text(
        encoding="utf-8"
    )
    css = (ROOT / "overlay/opt/stickllm/ui/style.css").read_text(encoding="utf-8")
    assert "#sshPassShow" in css
    # ISS-234 / DP1: restore normal Settings font (PW1 briefly used 22px).
    assert "font-size:13px" in css
    assert "font-size:22px" not in css
    html = (ROOT / "ui/index.html").read_text(encoding="utf-8")
    ov_html = (ROOT / "overlay/opt/stickllm/ui/index.html").read_text(encoding="utf-8")
    assert html == ov_html
    assert 'id="sshViewPass"' in html
    # StickLink QR card before LAN / Wi-Fi pair card.
    assert html.index('class="pairCard sticklinkPairCard"') < html.index('id="lanWifiPairCard"')
    assert "setSshPassReveal" in ui
    assert "sshPassRevealed" in ui
