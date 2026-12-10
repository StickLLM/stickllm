#!/usr/bin/env python3
"""Isolated proofs for v0.8.21 stick-test bugs (no stick / no bake required)."""
from __future__ import annotations

import ast
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"


def _load_py(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class TestA0CorruptGraphAndLoadMarker(unittest.TestCase):
    def test_agent_py_has_wipe_and_interrupt_marker(self):
        src = (OVERLAY / "usr/local/lib/stickllm_agent.py").read_text(encoding="utf-8")
        self.assertIn("def wipe_docker_graph", src)
        self.assertIn("def load_was_interrupted", src)
        self.assertIn("def clear_load_incomplete", src)
        self.assertIn('cmd == "mark-load-incomplete"', src)
        self.assertIn('cmd in ("wipe-docker-graph", "wipe-a0-image")', src)
        self.assertIn("def wipe_a0_image", src)
        self.assertIn("st_size <= 0", src)
        self.assertIn("exec format error", src)

    def test_agent_sh_sync_timeout_wipe_on_interrupt(self):
        sh = (OVERLAY / "usr/local/bin/stickllm-agent").read_text(encoding="utf-8")
        self.assertIn("a0_wipe_graph", sh)
        self.assertIn("mark-load-incomplete", sh)
        self.assertIn("load-was-interrupted", sh)
        self.assertIn("syncing docker layers to disk", sh)
        self.assertIn('timeout 600 env DOCKER_HOST="unix://${SOCK}"', sh)
        self.assertIn("dirty_bytes", sh)
        self.assertIn("do not unplug", sh.lower())
        # Interrupted marker exits 1 → wipe via `if ! …`
        self.assertIn('if ! "$PYBIN" "$LIB" load-was-interrupted', sh)

    def test_a0_seed_smoke_requires_nonempty_sh(self):
        seed = (ROOT / "scripts/lib/a0_seed.sh").read_text(encoding="utf-8")
        self.assertIn("test -s /bin/sh", seed)
        self.assertIn("timeout 120 docker", seed)
        self.assertIn("want amd64", seed)

    def test_zero_byte_bash_reported_not_exec(self):
        mod = _load_py(OVERLAY / "usr/local/lib/stickllm_agent.py", "stickllm_agent_v0821")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            layer = root / "overlay2" / "abcd1234"
            (layer / "diff" / "usr" / "bin").mkdir(parents=True)
            bash = layer / "diff" / "usr" / "bin" / "bash"
            bash.write_bytes(b"")
            self.assertEqual(mod.overlay_bash_state(root), "not_exec")
            why = mod.graph_corrupt_reason(root)
            # With empty repos/image claims may differ; empty bash alone → not_exec path
            self.assertIn(why, (None, "bin_bash_not_executable", "bin_bash_missing", "overlay2_empty"))
            # Force image claim so corrupt reason fires
            (root / "image" / "overlay2").mkdir(parents=True)
            (root / "image" / "overlay2" / "repositories.json").write_text(
                '{"Repositories":{}}', encoding="utf-8"
            )
            why2 = mod.graph_corrupt_reason(root)
            self.assertEqual(why2, "bin_bash_not_executable")


class TestWhiteKioskWaitReloadLog(unittest.TestCase):
    def test_xfce_open_wait_reload_logging(self):
        sh = (OVERLAY / "usr/local/bin/stickllm-xfce-open").read_text(encoding="utf-8")
        self.assertIn("wait_gateway_ready", sh)
        self.assertIn("schedule_home_reload", sh)
        self.assertIn("--enable-logging=stderr", sh)
        self.assertIn("CHROME_LOG_FILE", sh)
        self.assertNotIn("stickllm-ssh-osd >/dev/null", sh)  # no duplicate launcher
        self.assertIn("stickllm-ssh-osd.service only", sh)
        self.assertIn("UI_BOOT_READY", sh)
        self.assertIn("ui-boot.ready", sh)
        self.assertIn("xdotool key --window", sh)


class TestSshPasswordNotInHttp(unittest.TestCase):
    def test_gateway_inject_null_password(self):
        src = (OVERLAY / "usr/local/bin/stickllm-gateway").read_text(encoding="utf-8", errors="replace")
        fn = src.index("def _serve_kiosk_index_with_ssh")
        body = src[fn : src.index("\n    def ", fn + 1)]
        # v5.2: no password payload; strip stale inject marker on upgrade.
        self.assertIn("__stickllmKioskSshRemoved", body)
        self.assertNotIn("passwd or None", body)
        self.assertNotIn("ssh-password.txt", body)
        self.assertIn("never put the password", body)

    def test_loopback_helper_null(self):
        src = (OVERLAY / "usr/local/bin/stickllm-gateway").read_text(encoding="utf-8", errors="replace")
        fn = src.index("def ssh_password_for_loopback")
        body = src[fn : src.index("\ndef ", fn + 1)]
        self.assertIn('"ssh_password": None', body)
        self.assertNotIn("passwd", body)

    def test_osd_unit_and_script(self):
        unit = (OVERLAY / "etc/systemd/system/stickllm-ssh-osd.service").read_text(encoding="utf-8")
        script = (OVERLAY / "usr/local/bin/stickllm-ssh-osd").read_text(encoding="utf-8")
        # v5.2: legacy OSD is not enabled at boot; grant UI shows the password.
        self.assertNotIn("WantedBy=", unit)
        self.assertIn("ConditionPathExists=/run/stickllm/ssh-password.txt", unit)
        self.assertIn("stdout/journal", script)
        self.assertIn("osd_message_stream", script)
        self.assertNotIn("ssh-osd.msg", script)
        hook_text = (ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot").read_text(encoding="utf-8")
        self.assertIn("stickllm-ssh-osd", hook_text)
        self.assertIn("systemctl disable stickllm-ssh-osd.service", hook_text)
        self.assertIn("stickllm-ssh-grant", hook_text)
        self.assertIn("/usr/local/bin/stickllm-ssh-osd", hook_text)

    def test_ui_never_reads_password_from_inject(self):
        js = (OVERLAY / "opt/stickllm/ui/app.js").read_text(encoding="utf-8")
        self.assertIn("password is never in /api/health, page source, or clipboard", js)
        self.assertNotIn("bridgeSshPasswordClipboard", js)
        self.assertIn("On this screen only (OSD)", js)
        # Must not assign from kioskSsh.ssh_password into DOM
        self.assertNotIn("kioskSsh.ssh_password", js)
        self.assertNotIn("c.ssh_password", js.split("paintSshDetails")[1][:2500])
        self.assertIn("stickllm-ssh-grant", js)


class TestFilebrowserNoEarlyWorkingDirectory(unittest.TestCase):
    def test_unit_mkdir_before_start_no_workdir(self):
        unit = (OVERLAY / "etc/systemd/system/stickllm-filebrowser-quantum.service").read_text(
            encoding="utf-8"
        )
        self.assertIn("RequiresMountsFor=/mnt/stickllm-data", unit)
        self.assertIn("ExecStartPre=/bin/mkdir -p /mnt/stickllm-data/stickllm/filebrowser-quantum", unit)
        self.assertNotIn("WorkingDirectory=", unit)
        self.assertIn(
            "Do NOT set WorkingDirectory to the DATA path",
            unit,
        )


class TestWifiVaultDesignComment(unittest.TestCase):
    """Product path: psk only in live NM (RAM) + LUKS vault — no code change required."""

    def test_wifi_apply_writes_vault_and_nm(self):
        path = OVERLAY / "usr/local/bin/stickllm-wifi-apply"
        if not path.is_file():
            self.skipTest("stickllm-wifi-apply missing")
        src = path.read_text(encoding="utf-8", errors="replace")
        self.assertIn("psk=", src)
        self.assertTrue(
            "vault" in src.lower() or "/var/lib/stickllm/vault" in src,
            "wifi-apply should mention vault persistence",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
