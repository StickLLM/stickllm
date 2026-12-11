"""Maintenance SSH v5.2: no boot password; grant via F10 / stickllm-ssh-grant."""
from pathlib import Path
import math

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"
STATUS = ROOT / "overlay/usr/local/bin/stickllm-bootstatus"
SHOW = ROOT / "overlay/usr/local/bin/stickllm-show-secrets"
UI = ROOT / "ui/app.js"
GRANT = ROOT / "overlay/usr/local/lib/stickllm_ssh_grant.py"
EFF = ROOT / "overlay/usr/local/share/stickllm/eff_large_wordlist.txt"
BIP39 = ROOT / "overlay/usr/local/lib/stickllm_bip39.py"
WORDLIST = ROOT / "overlay/usr/local/share/stickllm/bip39-english.txt"


def test_bootstrap_no_boot_password():
    text = BOOT.read_text(encoding="utf-8")
    assert 'TEST_USER="${STICKLLM_SSH_USER:-stickllm-test}"' in text
    assert 'usermod -L "$TEST_USER"' in text
    assert "chpasswd" not in text
    assert "ssh_word_phrase" not in text
    # Avoid matching `gpasswd -d` — require a real unlock/delete-password command.
    assert "\npasswd -d " not in text and "passwd -d stickllm" not in text
    assert "PermitEmptyPasswords" not in text
    assert "99-stickllm-test-empty.conf" in text
    assert "/etc/sudoers.d/stickllm-ssh" in text
    assert "timestamp_timeout=0" in text
    assert "${TEST_USER} ALL=(ALL:ALL) ALL" in text
    assert "stickllm ALL=(ALL:ALL) ALL" not in text
    assert "NOPASSWD: ALL" not in text
    assert "stickllm-ssh-render-config" in text
    # FIX 9: narrow NOPASSWD for the SSH user (livepatch) — not ALL, not kiosk stickllm.
    assert "/etc/sudoers.d/stickllm-testmode" in text
    assert "/usr/local/sbin/stickllm-livepatch" in text


def test_eff_wordlist_for_grant_password():
    assert GRANT.is_file()
    assert EFF.is_file()
    words = []
    for line in EFF.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        words.append(line.split()[-1].lower())
    assert len(words) == 7776
    bits = 5 * math.log2(7776)
    assert bits >= 60
    # Vault BIP39 still present for vault recovery (separate from SSH).
    assert BIP39.is_file()
    assert WORDLIST.is_file()


def test_bootstatus_no_password_on_screen():
    text = STATUS.read_text(encoding="utf-8")
    assert "stickllm-ssh-grant" in text
    assert "No password at boot" in text or "no password until F10" in text.lower()
    # Must not print a live password line from ssh-password.txt anymore.
    assert 'password: ${pass_show}' not in text


def test_show_secrets_and_ui_no_kiosk_inject():
    ui = UI.read_text(encoding="utf-8")
    assert "window.__stickllmKioskSsh" not in ui or "__stickllmKioskSshRemoved" in (
        ROOT / "overlay/usr/local/bin/stickllm-gateway"
    ).read_text(encoding="utf-8", errors="replace")
    assert "browser cannot show the SSH password" in ui or "Physical F10" in ui
    assert "formatSshPasswordDisplay" in ui
    css = (ROOT / "overlay/opt/stickllm/ui/style.css").read_text(encoding="utf-8")
    assert "#sshPassShow" in css
    assert "font-size:13px" in css
    assert "font-size:22px" not in css
    html = (ROOT / "ui/index.html").read_text(encoding="utf-8")
    ov_html = (ROOT / "overlay/opt/stickllm/ui/index.html").read_text(encoding="utf-8")
    assert html == ov_html
    assert "stickllm-ssh-grant" in html or "Physical F10" in html
    # StickLink QR card before LAN / Wi-Fi pair card.
    assert html.index('class="pairCard sticklinkPairCard"') < html.index('id="lanWifiPairCard"')
