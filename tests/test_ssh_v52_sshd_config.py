#!/usr/bin/env python3
"""SSH v5.2 follow-up: KEX prefer list, PerSource*, dedicated stickllm-test."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "overlay/etc/ssh/sshd_config.d/stickllm.conf"
HOOK = ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot"
BOOT = ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap"
GRANT = ROOT / "overlay/usr/local/lib/stickllm_ssh_grant.py"
SSHD_LIB = ROOT / "overlay/usr/local/lib/stickllm_ssh_sshd.py"


def _load_sshd():
    spec = importlib.util.spec_from_file_location("stickllm_ssh_sshd_test", SSHD_LIB)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class TestSshV52SshdConfig(unittest.TestCase):
    def setUp(self):
        self.sshd = _load_sshd()

    def test_sntrup_first_when_mlkem_absent(self):
        # Debian 12 OpenSSH 9.2 style availability (no mlkem).
        available = [
            "curve25519-sha256",
            "curve25519-sha256@libssh.org",
            "ecdh-sha2-nistp256",
            "diffie-hellman-group14-sha256",
            "sntrup761x25519-sha512@openssh.com",
            "sntrup761x25519-sha512",
        ]
        kex = self.sshd.build_kex_algorithms(available)
        parts = kex.split(",")
        self.assertEqual(parts[0], "sntrup761x25519-sha512@openssh.com")
        self.assertNotIn("mlkem768x25519-sha256", parts)
        self.assertNotIn("diffie-hellman-group14-sha256", parts)
        self.assertNotIn("ecdh-sha2-nistp256", parts)
        self.assertEqual(
            parts,
            [
                "sntrup761x25519-sha512@openssh.com",
                "curve25519-sha256",
                "curve25519-sha256@libssh.org",
            ],
        )

    def test_mlkem_first_when_listed(self):
        available = [
            "mlkem768x25519-sha256",
            "sntrup761x25519-sha512@openssh.com",
            "curve25519-sha256",
            "curve25519-sha256@libssh.org",
        ]
        kex = self.sshd.build_kex_algorithms(available)
        self.assertTrue(kex.startswith("mlkem768x25519-sha256,"))
        self.assertIn("sntrup761x25519-sha512@openssh.com", kex)

    def test_persource_maxstartups_in_dropin(self):
        text = CONF.read_text(encoding="utf-8")
        self.assertIn("PerSourceMaxStartups 3", text)
        self.assertIn("PerSourceNetBlockSize 32:128", text)
        self.assertIn("MaxAuthTries 3", text)
        self.assertIn("MaxStartups 3:50:6", text)
        self.assertIn("LoginGraceTime 20", text)
        # Penalties stay conditional (not hard-coded into the static drop-in).
        self.assertNotIn("PerSourcePenalties", text)

    def test_allowusers_only_test_account(self):
        text = CONF.read_text(encoding="utf-8")
        self.assertIn("AllowUsers stickllm-test", text)
        self.assertNotIn("AllowUsers stickllm\n", text)
        self.assertNotRegex(text, r"(?m)^AllowUsers(?! stickllm-test$).*")
        # Grant module default matches.
        grant = GRANT.read_text(encoding="utf-8")
        self.assertIn('STICKLLM_SSH_USER", "stickllm-test"', grant)
        self.assertNotIn('STICKLLM_SSH_USER", "stickllm"', grant)

    def test_test_account_not_kiosk_or_service(self):
        self.assertTrue(self.sshd.is_dedicated_test_account("stickllm-test"))
        self.assertFalse(self.sshd.is_dedicated_test_account("stickllm"))
        self.assertFalse(self.sshd.is_dedicated_test_account("stickllm-llama"))
        self.assertFalse(self.sshd.is_dedicated_test_account("root"))
        hook = HOOK.read_text(encoding="utf-8")
        # Created as dedicated account; stripped from video/render/audio/sudo.
        self.assertIn("stickllm-test", hook)
        self.assertIn('gpasswd -d stickllm-test video', hook)
        self.assertIn('gpasswd -d stickllm-test render', hook)
        self.assertIn('gpasswd -d stickllm-test audio', hook)
        self.assertIn('gpasswd -d stickllm-test sudo', hook)
        # Kiosk stickllm still gets video/render/audio — separate from test account.
        self.assertIn("usermod -aG video,render,audio stickllm", hook)
        # Build-time render from sshd -Q kex.
        self.assertIn("stickllm-ssh-render-config", hook)

    def test_shipped_shadow_locked_helpers_and_hook(self):
        # Helper recognizes locked password fields.
        self.assertTrue(
            self.sshd.shadow_locked_for_user(
                "stickllm-test:!:1:0:99999:7:::\n", "stickllm-test"
            )
        )
        self.assertTrue(
            self.sshd.shadow_locked_for_user(
                "stickllm-test:!!:1:0:99999:7:::\n", "stickllm-test"
            )
        )
        self.assertFalse(
            self.sshd.shadow_locked_for_user(
                "stickllm-test:$y$j9T$abc$def:1:0:99999:7:::\n", "stickllm-test"
            )
        )
        hook = HOOK.read_text(encoding="utf-8")
        self.assertIn("passwd -l stickllm-test", hook)
        self.assertIn("usermod -L stickllm-test", hook)
        boot = BOOT.read_text(encoding="utf-8")
        self.assertIn('TEST_USER="${STICKLLM_SSH_USER:-stickllm-test}"', boot)
        self.assertIn('passwd -l "$TEST_USER"', boot)
        self.assertIn('usermod -L "$TEST_USER"', boot)
        self.assertIn("timestamp_timeout=0", boot)
        self.assertIn("${TEST_USER} ALL=(ALL:ALL) ALL", boot)
        self.assertNotIn("stickllm ALL=(ALL:ALL) ALL", boot)

    def test_render_body_includes_required_directives(self):
        body = self.sshd.render_main_dropin_body(
            kex="sntrup761x25519-sha512@openssh.com,curve25519-sha256",
            test_user="stickllm-test",
        )
        self.assertIn("AllowUsers stickllm-test", body)
        self.assertIn("PerSourceMaxStartups 3", body)
        self.assertIn("PerSourceNetBlockSize 32:128", body)
        self.assertIn(
            "KexAlgorithms sntrup761x25519-sha512@openssh.com,curve25519-sha256", body
        )
        self.assertIn("MaxAuthTries 3", body)


if __name__ == "__main__":
    unittest.main()
