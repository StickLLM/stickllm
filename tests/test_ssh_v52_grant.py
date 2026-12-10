#!/usr/bin/env python3
"""Unit tests for SSH-ACCESS-PLAN v5.2 grant logic (no real cryptsetup/sshd)."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
EFF = ROOT / "overlay/usr/local/share/stickllm/eff_large_wordlist.txt"


def _load():
    path = ROOT / "overlay/usr/local/lib/stickllm_ssh_grant.py"
    spec = importlib.util.spec_from_file_location("stickllm_ssh_grant_v52", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class TestSshV52Grant(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.grant_dir = base / "ssh-grant"
        self.grant_dir.mkdir()
        self.data = base / "data"
        self.data.mkdir()
        self.patches = [
            mock.patch.object(self.mod, "GRANT_DIR", self.grant_dir),
            mock.patch.object(self.mod, "GRANT_FILE", self.grant_dir / "grant.json"),
            mock.patch.object(self.mod, "PASS_RATE_FILE", self.grant_dir / "passcode-rate.json"),
            mock.patch.object(self.mod, "SHADOW_HASH_FILE", self.grant_dir / "shadow.hash"),
            mock.patch.object(self.mod, "DATA_MNT", self.data),
            mock.patch.object(self.mod, "SETUP_FILE", self.data / "stickllm-setup.json"),
            mock.patch.object(self.mod, "META_DIR", self.data / "vault-meta"),
            mock.patch.object(self.mod, "LOCATION_FILE", self.data / "stickllm-vault-location.json"),
            mock.patch.object(self.mod, "production_ignores_ssh", return_value=False),
            mock.patch.object(self.mod, "maintenance_boot", return_value=True),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_eff_password_five_lowercase_words(self):
        if not EFF.is_file():
            self.skipTest("EFF wordlist missing")
        words = self.mod.load_eff_words(EFF)
        self.assertEqual(len(words), 7776)
        pw = self.mod.generate_password(words)
        parts = pw.split("-")
        self.assertEqual(len(parts), 5)
        for w in parts:
            self.assertTrue(w.islower())
            self.assertIn(w, words)
        pw2 = self.mod.generate_password(words)
        self.assertNotEqual(pw, pw2)

    def test_local_console_refuses_ssh_and_pipe(self):
        ok, why = self.mod.is_local_console(ssh_conn="10.0.0.1 22 10.0.0.2 4000", stdin_isatty=True)
        self.assertFalse(ok)
        self.assertIn("SSH", why)
        ok, why = self.mod.is_local_console(ssh_conn="", stdin_isatty=False, display="")
        self.assertFalse(ok)
        self.assertIn("pipe", why.lower())
        ok, _ = self.mod.is_local_console(ssh_conn="", stdin_isatty=True, display="")
        self.assertTrue(ok)
        ok, _ = self.mod.is_local_console(ssh_conn="", stdin_isatty=False, display=":0")
        self.assertTrue(ok)

    def test_fresh_requires_confirm(self):
        (self.data / "stickllm-setup.json").write_text(
            json.dumps({"setup_complete": False, "provisioning": True}), encoding="utf-8"
        )
        state, blob = self.mod.vault_blob_status()
        self.assertEqual(state, "fresh")
        self.assertIsNone(blob)
        with self.assertRaises(self.mod.GrantError) as ctx:
            self.mod.issue_grant_flow(passcode=None, confirm_fresh=False, local_ok=True, runner=lambda *a, **k: (0, "", ""))
        self.assertEqual(ctx.exception.code, "fresh_confirm")

    def test_missing_vault_denies(self):
        (self.data / "stickllm-setup.json").write_text(
            json.dumps({"setup_complete": True, "vault_path": "/mnt/missing"}), encoding="utf-8"
        )
        (self.data / "stickllm-vault-location.json").write_text(
            json.dumps({"vault_path": "/mnt/missing"}), encoding="utf-8"
        )
        state, _ = self.mod.vault_blob_status()
        self.assertEqual(state, "missing")

    def test_single_use_atomic_consume(self):
        calls = {"chpasswd": 0, "start": 0}

        def runner(argv, input_bytes=None, timeout=30):
            if argv[:1] == ["chpasswd"]:
                calls["chpasswd"] += 1
                return 0, "", ""
            if argv[:2] == ["systemctl", "start"]:
                calls["start"] += 1
                return 0, "", ""
            if argv[:1] == ["ssh-keygen"]:
                return 0, "256 SHA256:abcd root@h (ED25519)\n", ""
            if argv[:2] == ["systemctl", "stop"] or argv[:1] == ["pkill"] or argv[:1] == ["usermod"]:
                return 0, "", ""
            return 0, "", ""

        with mock.patch.object(self.mod, "load_eff_words", return_value=["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]):
            with mock.patch.object(self.mod, "vault_blob_status", return_value=("fresh", None)):
                res = self.mod.issue_grant_flow(
                    passcode=None, confirm_fresh=True, local_ok=True, runner=runner
                )
        self.assertTrue(res["ok"])
        self.assertEqual(calls["chpasswd"], 1)
        ok1, why1 = self.mod.consume_grant_atomic(conn_id="a")
        ok2, why2 = self.mod.consume_grant_atomic(conn_id="b")
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        self.assertEqual(why2, "consumed")

    def test_passcode_throttle(self):
        now = 1_000_000.0
        for _ in range(3):
            st = self.mod.record_passcode_failure(now)
        self.assertTrue(st["blocked"])
        self.assertGreater(st["lock_until"], now)
        # Reopen dialog does not reset (same file).
        st2 = self.mod.passcode_rate_state(now + 1)
        self.assertTrue(st2["blocked"])

    def test_full_lock_revokes(self):
        self.mod._atomic_write_json(
            self.mod.GRANT_FILE,
            {"id": "g1", "login_until": 9e12, "consumed": False, "revoked": False},
        )

        def runner(argv, input_bytes=None, timeout=30):
            return 0, "", ""

        out = self.mod.full_lock(runner=runner, reason="lock_now")
        self.assertTrue(out["ok"])
        self.assertFalse(self.mod.GRANT_FILE.exists())

    def test_keep_open_caps(self):
        with mock.patch.object(self.mod, "load_eff_words", return_value=["a"] * 10):
            with mock.patch.object(self.mod, "set_account_password"):
                with mock.patch.object(self.mod, "hostkey_fingerprint_ed25519", return_value="SHA256:x"):
                    with mock.patch.object(self.mod, "start_sshd"):
                        with mock.patch.object(self.mod, "drop_sessions"):
                            doc = self.mod.create_grant(
                                keep_open=True,
                                keep_seconds=99_999,
                                now=1000.0,
                                runner=lambda *a, **k: (0, "", ""),
                            )
        # Hard cap 12h.
        self.assertLessEqual(doc["keep_until"] - 1000.0, self.mod.KEEP_HARD_CAP_S)

    def test_production_ignores(self):
        with mock.patch.object(self.mod, "production_ignores_ssh", return_value=True):
            with self.assertRaises(self.mod.GrantError) as ctx:
                self.mod.issue_grant_flow(passcode="x", local_ok=True)
            self.assertEqual(ctx.exception.code, "production")

    def test_no_kiosk_ssh_inject_in_gateway_source(self):
        src = (ROOT / "overlay/usr/local/bin/stickllm-gateway").read_text(encoding="utf-8", errors="replace")
        self.assertIn("__stickllmKioskSshRemoved", src)
        self.assertNotIn("window.__stickllmKioskSsh=", src)

    def test_grub_safe_has_ssh_flag(self):
        grub = (ROOT / "boot/grub-ab.cfg").read_text(encoding="utf-8")
        # Extract menuentry 4 block roughly
        i = grub.index('menuentry "4 Safe boot')
        block = grub[i : grub.index("menuentry ", i + 10) if "menuentry " in grub[i + 10 :] else i + 800]
        # next menuentry may not exist — take 40 lines
        block = "\n".join(grub[i:].splitlines()[:40])
        self.assertIn("stickllm.ssh", block)


if __name__ == "__main__":
    unittest.main()
