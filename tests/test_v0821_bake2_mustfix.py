#!/usr/bin/env python3
"""Isolated proofs for v0.8.21 bake-2 MUST-FIX + Files + add-ons (no stick required)."""
from __future__ import annotations

import ast
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"


def _load_py(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class TestHealthNoSshPassword(unittest.TestCase):
    def test_connect_info_source_omits_password(self):
        src = (OVERLAY / "usr/local/bin/stickllm-gateway").read_text(encoding="utf-8", errors="replace")
        # Function must set ssh_password to None / never assign a live passwd into out["ssh_password"] from file.
        self.assertIn('out["ssh_password"] = None', src)
        self.assertIn("Never include the password in any API", src)
        self.assertIn("def _serve_kiosk_index_with_ssh", src)
        # The loopback helper must not put passwd into the returned dict as ssh_password value from file read
        # except explicitly None.
        fn_start = src.index("def ssh_password_for_loopback")
        fn_end = src.index("\ndef ", fn_start + 1)
        body = src[fn_start:fn_end]
        self.assertIn('"ssh_password": None', body)
        self.assertNotIn('out["ssh_password"] = passwd', body)


class TestSetupStatusDriveMissing(unittest.TestCase):
    def test_drive_missing_logic_in_source(self):
        src = (OVERLAY / "usr/local/bin/stickllm-control").read_text(encoding="utf-8", errors="replace")
        self.assertIn('"drive_missing"', src)
        self.assertIn("drive_present", src)
        # vault_configured must not follow marker alone
        self.assertIn("vault_configured = bool(blob_exists or unlocked)", src)
        self.assertIn("vault_forget_location", src)


class TestFilesAdapterNoHome403(unittest.TestCase):
    def test_adapter_maps_and_probes_sources(self):
        a = (OVERLAY / "opt/stickllm/ui/apps/stickllm-files-adapter.js").read_text(encoding="utf-8")
        b = (OVERLAY / "opt/stickllm/ui/apps/files/stickllm-adapter.js").read_text(encoding="utf-8")
        self.assertEqual(a, b, "adapter copies must stay byte-identical")
        self.assertIn('data: "Data models"', a)
        self.assertIn("/apps/files/api/settings/sources", a)
        self.assertIn('item.id === "data"', a)
        # Must not prefer home first
        prefer_block = a[a.index("if (!root)") : a.index("if (!root)") + 500]
        data_pos = prefer_block.find('id === "data"')
        home_pos = prefer_block.find('id === "home"')
        self.assertGreater(data_pos, 0)
        self.assertTrue(home_pos < 0 or data_pos < home_pos)


class TestFilebrowserSyncNoStorm(unittest.TestCase):
    def test_fingerprint_sorted_and_restart_gated(self):
        mod = _load_py(OVERLAY / "usr/local/lib/stickllm_filebrowser.py", "stickllm_filebrowser")
        fp1 = mod.sources_fingerprint(
            [{"name": "Vault", "path": "/v"}, {"name": "Data models", "path": "/d"}]
        )
        fp2 = mod.sources_fingerprint(
            [{"name": "Data models", "path": "/d"}, {"name": "Vault", "path": "/v"}]
        )
        self.assertEqual(fp1, fp2)
        src = (OVERLAY / "usr/local/lib/stickllm_filebrowser.py").read_text(encoding="utf-8")
        self.assertIn("need_restart = bool(result.get(\"changed\")) or force", src)
        self.assertIn('add(home, "Home")', src)


class TestIsInstalledChecksImage(unittest.TestCase):
    def test_addons_image_present_required(self):
        src = (OVERLAY / "usr/local/lib/stickllm_addons.py").read_text(encoding="utf-8")
        self.assertIn("def image_present", src)
        self.assertIn("return image_present(app_id)", src)
        self.assertIn("needs_reinstall", src)

    def test_docs_image_present_required(self):
        src = (OVERLAY / "usr/local/lib/stickllm_docs.py").read_text(encoding="utf-8")
        self.assertIn("def image_present", src)
        self.assertIn("return image_present()", src)

    def test_addon_unit_prevents_restart_loop(self):
        unit = (OVERLAY / "etc/systemd/system/stickllm-addon@.service").read_text(encoding="utf-8")
        self.assertIn("RestartPreventExitStatus=0", unit)
        sh = (OVERLAY / "usr/local/bin/stickllm-addon").read_text(encoding="utf-8")
        # missing image must exit 0
        block = sh[sh.index("image inspect") : sh.index("image inspect") + 350]
        self.assertIn("exit 0", block)


class TestVaultForgetAndPointer(unittest.TestCase):
    def test_forget_location_and_uuid_fields(self):
        src = (OVERLAY / "usr/local/bin/stickllm-vault").read_text(encoding="utf-8")
        self.assertIn("cmd_forget_location", src)
        self.assertIn("forget-location|forget_location", src)
        self.assertIn('"fs_uuid"', src)
        self.assertIn('"part_uuid"', src)
        self.assertIn('"label"', src)
        self.assertIn("drive_missing:", src)


class TestUiDriveMissing(unittest.TestCase):
    def test_app_js_drive_missing_and_skip(self):
        js = (OVERLAY / "opt/stickllm/ui/app.js").read_text(encoding="utf-8")
        self.assertIn("openVaultDriveMissing", js)
        self.assertIn("vault_forget_location", js)
        self.assertIn("wizVaultSize", js)
        self.assertIn("never recreate stickllm-setup.json", js)
        self.assertIn("vaultUnlockErrorKind", js)
        # v5.2: kiosk password inject removed; grant is F10 / stickllm-ssh-grant only.
        self.assertIn("window.__stickllmKioskSsh removed", js)
        self.assertNotIn("window.__stickllmKioskSsh=", js)
        self.assertIn("stickllm-ssh-grant", js)
        self.assertIn("c <= 128", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
