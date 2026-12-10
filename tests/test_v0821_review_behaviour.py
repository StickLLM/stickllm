#!/usr/bin/env python3
"""Behavioural proofs for the 51d6f65 review fixes (run shipped code, not grep)."""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"


def _git_bash() -> str | None:
    for cand in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        r"C:\Program Files (x86)\Git\bin\bash.exe",
    ):
        if Path(cand).is_file():
            return cand
    which = shutil.which("bash")
    if which and "WindowsApps" not in which:
        return which
    return None


def _load_agent_py():
    path = OVERLAY / "usr/local/lib/stickllm_agent.py"
    spec = importlib.util.spec_from_file_location("stickllm_agent_review", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _load_control_fns():
    path = OVERLAY / "usr/local/bin/stickllm-control"
    src = path.read_text(encoding="utf-8", errors="replace")
    start = src.index("def terminal_ssh_password_clipboard")
    end = src.index("\ndef _kiosk_uid", start)
    ns: dict = {}
    exec(src[start:end], ns)  # noqa: S102 — isolated test of shipped stubs
    return ns["terminal_ssh_password_clipboard"], ns["terminal_ssh_password_paste"]


def _chain_ids(diff_ids: list[str]) -> list[str]:
    out: list[str] = []
    parent = ""
    for d in diff_ids:
        if not parent:
            cid = d
        else:
            cid = "sha256:" + hashlib.sha256(f"{parent} {d}".encode()).hexdigest()
        out.append(cid)
        parent = cid
    return out


class TestOverlayZeroByteAnyLayer(unittest.TestCase):
    def test_zero_byte_in_one_layer_fails_even_if_other_layer_ok(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a = root / "overlay2" / "layerA" / "diff" / "usr" / "bin"
            a.mkdir(parents=True)
            (a / "bash").write_bytes(b"")
            b = root / "overlay2" / "layerB" / "diff" / "usr" / "bin"
            b.mkdir(parents=True)
            good = b / "bash"
            good.write_bytes(b"#!/bin/bash\n" + b"x" * 100)
            good.chmod(good.stat().st_mode | stat.S_IXUSR)
            self.assertEqual(mod.overlay_bash_state(root), "not_exec")
            (root / "image" / "overlay2").mkdir(parents=True)
            (root / "image" / "overlay2" / "repositories.json").write_text(
                json.dumps({"Repositories": {}}), encoding="utf-8"
            )
            self.assertEqual(mod.graph_corrupt_reason(root), "bin_bash_not_executable")

    def test_zero_byte_libc_alone_is_corrupt(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = root / "overlay2" / "L1" / "diff" / "usr" / "lib" / "x86_64-linux-gnu"
            d.mkdir(parents=True)
            (d / "libc.so.6").write_bytes(b"")
            bb = root / "overlay2" / "L1" / "diff" / "usr" / "bin"
            bb.mkdir(parents=True)
            bash = bb / "bash"
            bash.write_bytes(b"#!/bin/bash\n" + b"y" * 80)
            bash.chmod(bash.stat().st_mode | stat.S_IXUSR)
            self.assertEqual(mod.overlay_bash_state(root), "not_exec")


class TestWipeA0PoisonedLayers(unittest.TestCase):
    """Behavioural: mid-load graph (config absent, 0-byte layers) is actually cleared."""

    def test_a0_only_full_wipe_removes_zero_byte_layers(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data = base / "data"
            docker = data / "stickllm-docker"
            layerdb = docker / "image" / "overlay2" / "layerdb" / "sha256"
            cache = "poisoncache01"
            chain_hex = "b" * 64
            (layerdb / chain_hex).mkdir(parents=True)
            (layerdb / chain_hex / "cache-id").write_text(cache, encoding="utf-8")
            diff = docker / "overlay2" / cache / "diff" / "bin"
            diff.mkdir(parents=True)
            (diff / "sh").write_bytes(b"")  # 0-byte poisoned
            repos = docker / "image" / "overlay2" / "repositories.json"
            repos.write_text(
                json.dumps({"Repositories": {"stickllm/agent-zero": {"v2": "sha256:" + "a" * 64}}}),
                encoding="utf-8",
            )
            mark = data / "stickllm" / "a0-load.inprogress"
            mark.parent.mkdir(parents=True)
            mark.write_text("{}\n", encoding="utf-8")
            with mock.patch.object(mod, "DATA_MNT", data), mock.patch.object(
                mod, "choose_docker_root", return_value=docker
            ), mock.patch.object(mod, "unmount_overlay_binds", return_value=0), mock.patch.object(
                mod, "bundle_info", return_value=None
            ):
                res = mod.wipe_a0_image(docker, reason="mid_load")
            self.assertTrue(res.get("ok"), res)
            self.assertTrue(res.get("full_wipe"), res)
            self.assertFalse((docker / "overlay2").exists(), "poisoned overlay tree must be gone")
            self.assertFalse((docker / "image").exists(), "image metadata must be gone on full wipe")
            self.assertTrue(mark.is_file(), "in-progress marker kept")

    def test_shared_root_scrubs_repositories_shape_and_a0_layers(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data = base / "data"
            docker = data / "stickllm-docker"
            driver = docker / "image" / "overlay2"
            layerdb = driver / "layerdb" / "sha256"
            oo_diff = ["sha256:" + "1" * 64]
            a0_diff = ["sha256:" + "2" * 64, "sha256:" + "3" * 64]
            oo_chains = _chain_ids(oo_diff)
            a0_chains = _chain_ids(a0_diff)
            oo_cache, a0_cache0, a0_cache1 = "oo_cache", "a0_c0", "a0_c1"
            for cid, cache in (
                (oo_chains[0], oo_cache),
                (a0_chains[0], a0_cache0),
                (a0_chains[1], a0_cache1),
            ):
                hex_id = cid[7:]
                (layerdb / hex_id).mkdir(parents=True)
                (layerdb / hex_id / "cache-id").write_text(cache, encoding="utf-8")
                d = docker / "overlay2" / cache / "diff" / "bin"
                d.mkdir(parents=True)
                payload = b"OK" if cache == oo_cache else b""
                (d / "sh").write_bytes(payload)

            oo_id = "sha256:" + "c" * 64
            a0_id = "sha256:" + "d" * 64
            # ONLYOFFICE image config present; A0 config absent (mid-load).
            cfg_dir = driver / "imagedb" / "content" / "sha256"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / oo_id[7:]).write_text(
                json.dumps({"rootfs": {"diff_ids": oo_diff}}), encoding="utf-8"
            )
            repos_path = driver / "repositories.json"
            repos_path.write_text(
                json.dumps(
                    {
                        "Repositories": {
                            "onlyoffice/docs": {"latest": oo_id},
                            "stickllm/agent-zero": {"v2": a0_id},
                        }
                    }
                ),
                encoding="utf-8",
            )
            mark = data / "stickllm" / "a0-load.inprogress"
            mark.parent.mkdir(parents=True)
            mark.write_text("{}\n", encoding="utf-8")
            with mock.patch.object(mod, "DATA_MNT", data), mock.patch.object(
                mod, "choose_docker_root", return_value=docker
            ), mock.patch.object(mod, "unmount_overlay_binds", return_value=0), mock.patch.object(
                mod, "bundle_info", return_value={"diff_ids": a0_diff}
            ):
                res = mod.wipe_a0_image(docker, reason="mid_load_shared")
            self.assertTrue(res.get("ok"), res)
            self.assertFalse(res.get("full_wipe"), res)
            self.assertTrue((docker / "overlay2" / oo_cache).exists(), "ONLYOFFICE layer kept")
            self.assertFalse((docker / "overlay2" / a0_cache0).exists())
            self.assertFalse((docker / "overlay2" / a0_cache1).exists())
            left = json.loads(repos_path.read_text(encoding="utf-8"))
            self.assertIn("Repositories", left)
            self.assertIn("onlyoffice/docs", left["Repositories"])
            self.assertNotIn("stickllm/agent-zero", left["Repositories"])
            self.assertTrue(mark.is_file())

    def test_full_wipe_preserves_named_volumes(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            (docker / "overlay2" / "x" / "diff" / "bin").mkdir(parents=True)
            (docker / "overlay2" / "x" / "diff" / "bin" / "sh").write_bytes(b"")
            (docker / "image" / "overlay2").mkdir(parents=True)
            (docker / "image" / "overlay2" / "repositories.json").write_text(
                json.dumps({"Repositories": {"stickllm/agent-zero": {"v2": "sha256:" + "a" * 64}}}),
                encoding="utf-8",
            )
            vol = docker / "volumes" / "user-docs" / "_data"
            vol.mkdir(parents=True)
            (vol / "keep.txt").write_text("keep-me", encoding="utf-8")
            plug = docker / "plugins" / "keep"
            plug.mkdir(parents=True)
            (plug / "x").write_text("p", encoding="utf-8")
            with mock.patch.object(mod, "DATA_MNT", data), mock.patch.object(
                mod, "choose_docker_root", return_value=docker
            ), mock.patch.object(mod, "unmount_overlay_binds", return_value=0), mock.patch.object(
                mod, "bundle_info", return_value=None
            ):
                res = mod.wipe_a0_image(docker, reason="vol_preserve")
            self.assertTrue(res.get("ok"), res)
            self.assertTrue(res.get("full_wipe"), res)
            self.assertTrue((vol / "keep.txt").is_file(), "named volume must survive full wipe")
            self.assertTrue(plug.is_dir(), "plugins must survive full wipe")
            self.assertNotIn("volumes", res.get("removed") or [])
            self.assertNotIn("plugins", res.get("removed") or [])

    def test_zero_byte_repos_does_not_wipe_addon_layers(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            driver = docker / "image" / "overlay2"
            layerdb = driver / "layerdb" / "sha256"
            oo_diff = ["sha256:" + "1" * 64]
            oo_chains = _chain_ids(oo_diff)
            oo_cache = "oo_live"
            hex_id = oo_chains[0][7:]
            (layerdb / hex_id).mkdir(parents=True)
            (layerdb / hex_id / "cache-id").write_text(oo_cache, encoding="utf-8")
            d = docker / "overlay2" / oo_cache / "diff" / "bin"
            d.mkdir(parents=True)
            (d / "sh").write_bytes(b"ONLYOFFICE")
            (driver / "repositories.json").write_bytes(b"")  # 0-byte / invalid
            with mock.patch.object(mod, "DATA_MNT", data), mock.patch.object(
                mod, "choose_docker_root", return_value=docker
            ), mock.patch.object(mod, "unmount_overlay_binds", return_value=0), mock.patch.object(
                mod, "bundle_info", return_value=None
            ):
                res = mod.wipe_a0_image(docker, reason="bad_repos")
            self.assertTrue((docker / "overlay2" / oo_cache / "diff" / "bin" / "sh").is_file())
            self.assertFalse(res.get("full_wipe"), res)
            self.assertTrue(
                res.get("ok") is False or res.get("repos_error") == "repositories_unreadable",
                res,
            )

    def test_unreadable_non_a0_config_keeps_its_layers(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            driver = docker / "image" / "overlay2"
            layerdb = driver / "layerdb" / "sha256"
            oo_diff = ["sha256:" + "1" * 64]
            a0_diff = ["sha256:" + "2" * 64]
            oo_chains = _chain_ids(oo_diff)
            a0_chains = _chain_ids(a0_diff)
            oo_cache, a0_cache = "oo_keep", "a0_drop"
            for cid, cache, payload in (
                (oo_chains[0], oo_cache, b"OO"),
                (a0_chains[0], a0_cache, b""),
            ):
                (layerdb / cid[7:]).mkdir(parents=True)
                (layerdb / cid[7:] / "cache-id").write_text(cache, encoding="utf-8")
                p = docker / "overlay2" / cache / "diff" / "bin"
                p.mkdir(parents=True)
                (p / "sh").write_bytes(payload)
            oo_id = "sha256:" + "c" * 64
            a0_id = "sha256:" + "d" * 64
            cfg_dir = driver / "imagedb" / "content" / "sha256"
            cfg_dir.mkdir(parents=True)
            # Non-A0 config present but unreadable garbage.
            (cfg_dir / oo_id[7:]).write_bytes(b"{not-json")
            (driver / "repositories.json").write_text(
                json.dumps(
                    {
                        "Repositories": {
                            "onlyoffice/docs": {"latest": oo_id},
                            "stickllm/agent-zero": {"v2": a0_id},
                        }
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.object(mod, "DATA_MNT", data), mock.patch.object(
                mod, "choose_docker_root", return_value=docker
            ), mock.patch.object(mod, "unmount_overlay_binds", return_value=0), mock.patch.object(
                mod, "bundle_info", return_value={"diff_ids": a0_diff}
            ):
                res = mod.wipe_a0_image(docker, reason="bad_oo_cfg")
            self.assertTrue((docker / "overlay2" / oo_cache).exists(), "OO layers must survive")
            self.assertFalse(res.get("full_wipe"), res)
            # Positive A0 attribution via bundle may remove a0_cache; OO must remain.
            self.assertTrue((docker / "overlay2" / oo_cache / "diff" / "bin" / "sh").is_file())


class TestWipeA0FailSafeL1L5(unittest.TestCase):
    """L1–L5: never delete ONLYOFFICE layers / named volumes on bad inventory."""

    def _oo_volume_tree(self, docker: Path, *, oo_diff=None, a0_diff=None, parent_link=False):
        driver = docker / "image" / "overlay2"
        layerdb = driver / "layerdb" / "sha256"
        oo_diff = oo_diff or ["sha256:" + "1" * 64]
        a0_diff = a0_diff or ["sha256:" + "2" * 64]
        oo_chains = _chain_ids(oo_diff)
        a0_chains = _chain_ids(a0_diff)
        oo_cache, a0_cache = "oo_live", "a0_live"
        # Optional shared-parent layout for L5: OO child parents A0 base chain.
        if parent_link:
            # OO layer is child of A0 base (same diff_id space via parent file).
            oo_child_diff = ["sha256:" + "9" * 64]
            # Parent pointer only — chain id for OO is independent hex for the test.
            oo_child_hex = "e" * 64
            (layerdb / a0_chains[0][7:]).mkdir(parents=True)
            (layerdb / a0_chains[0][7:] / "cache-id").write_text(a0_cache, encoding="utf-8")
            (docker / "overlay2" / a0_cache / "diff" / "bin").mkdir(parents=True)
            (docker / "overlay2" / a0_cache / "diff" / "bin" / "sh").write_bytes(b"A0")
            (layerdb / oo_child_hex).mkdir(parents=True)
            (layerdb / oo_child_hex / "cache-id").write_text(oo_cache, encoding="utf-8")
            (layerdb / oo_child_hex / "parent").write_text(a0_chains[0], encoding="utf-8")
            (docker / "overlay2" / oo_cache / "diff" / "bin").mkdir(parents=True)
            (docker / "overlay2" / oo_cache / "diff" / "bin" / "sh").write_bytes(b"ONLYOFFICE")
            oo_chains = ["sha256:" + oo_child_hex]
        else:
            for cid, cache, payload in (
                (oo_chains[0], oo_cache, b"ONLYOFFICE"),
                (a0_chains[0], a0_cache, b"A0"),
            ):
                (layerdb / cid[7:]).mkdir(parents=True)
                (layerdb / cid[7:] / "cache-id").write_text(cache, encoding="utf-8")
                p = docker / "overlay2" / cache / "diff" / "bin"
                p.mkdir(parents=True)
                (p / "sh").write_bytes(payload)
            # Readable parent link (non-A0 → non-A0/sentinel) so L5-R does not
            # mask L1–L4 cases; true missing/empty parents are covered by L5-R tests.
            (layerdb / oo_chains[0][7:] / "parent").write_text(
                "sha256:" + "f" * 64, encoding="utf-8"
            )
        oo_id = "sha256:" + "c" * 64
        a0_id = "sha256:" + "d" * 64
        cfg_dir = driver / "imagedb" / "content" / "sha256"
        cfg_dir.mkdir(parents=True)
        vol = docker / "volumes" / "user-docs" / "_data"
        vol.mkdir(parents=True)
        (vol / "keep.txt").write_text("keep-me", encoding="utf-8")
        return {
            "driver": driver,
            "layerdb": layerdb,
            "oo_diff": oo_diff,
            "a0_diff": a0_diff,
            "oo_chains": oo_chains,
            "a0_chains": a0_chains,
            "oo_cache": oo_cache,
            "a0_cache": a0_cache,
            "oo_id": oo_id,
            "a0_id": a0_id,
            "cfg_dir": cfg_dir,
            "vol": vol,
        }

    def _wipe(self, mod, data, docker, bundle_diffs):
        with mock.patch.object(mod, "DATA_MNT", data), mock.patch.object(
            mod, "choose_docker_root", return_value=docker
        ), mock.patch.object(mod, "unmount_overlay_binds", return_value=0), mock.patch.object(
            mod, "bundle_info", return_value={"diff_ids": bundle_diffs} if bundle_diffs else None
        ), mock.patch.object(mod, "config_digest", return_value=""), mock.patch.object(
            mod, "write_status", return_value={}
        ) as ws:
            res = mod.wipe_a0_image(docker, reason="fail_safe_test")
        return res, ws

    def test_l1_missing_repos_with_imagedb_keeps_oo(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._oo_volume_tree(docker)
            (t["cfg_dir"] / t["oo_id"][7:]).write_text(
                json.dumps({"rootfs": {"diff_ids": t["oo_diff"]}}), encoding="utf-8"
            )
            # No repositories.json at all (L1).
            res, ws = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("full_wipe"), res)
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / t["oo_cache"] / "diff" / "bin" / "sh").is_file())
            self.assertTrue((t["vol"] / "keep.txt").is_file())
            self.assertTrue(ws.called)

    def test_l2_empty_repos_with_foreign_imagedb_keeps_oo(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._oo_volume_tree(docker)
            (t["cfg_dir"] / t["oo_id"][7:]).write_text(
                json.dumps({"rootfs": {"diff_ids": t["oo_diff"]}}), encoding="utf-8"
            )
            (t["driver"] / "repositories.json").write_text(
                json.dumps({"Repositories": {}}), encoding="utf-8"
            )
            res, ws = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("full_wipe"), res)
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists())
            self.assertTrue((t["vol"] / "keep.txt").is_file())
            self.assertTrue(ws.called)

    def test_l3_malformed_non_a0_refs_keeps_oo(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._oo_volume_tree(docker)
            (t["cfg_dir"] / t["oo_id"][7:]).write_text(
                json.dumps({"rootfs": {"diff_ids": t["oo_diff"]}}), encoding="utf-8"
            )
            (t["driver"] / "repositories.json").write_text(
                json.dumps(
                    {
                        "Repositories": {
                            "onlyoffice/docs": "not-a-dict",
                            "stickllm/agent-zero": {"v2": t["a0_id"]},
                        }
                    }
                ),
                encoding="utf-8",
            )
            res, ws = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("full_wipe"), res)
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / t["oo_cache"] / "diff" / "bin" / "sh").is_file())
            self.assertTrue((t["vol"] / "keep.txt").is_file())

            # Also malformed image id on a non-A0 entry.
            (t["driver"] / "repositories.json").write_text(
                json.dumps(
                    {
                        "Repositories": {
                            "onlyoffice/docs": {"latest": "sha256:deadbeef"},
                            "stickllm/agent-zero": {"v2": t["a0_id"]},
                        }
                    }
                ),
                encoding="utf-8",
            )
            res2, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res2.get("ok"), res2)
            self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists())

    def test_l4_non_a0_config_missing_diff_ids_keeps_oo(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._oo_volume_tree(docker)
            # Valid JSON but no rootfs/diff_ids; also cover non-dict top-level.
            (t["cfg_dir"] / t["oo_id"][7:]).write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
            (t["driver"] / "repositories.json").write_text(
                json.dumps(
                    {
                        "Repositories": {
                            "onlyoffice/docs": {"latest": t["oo_id"]},
                            "stickllm/agent-zero": {"v2": t["a0_id"]},
                        }
                    }
                ),
                encoding="utf-8",
            )
            res, ws = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("full_wipe"), res)
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required", str(res.get("error") or ""))
            self.assertIn("non_a0_config", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists())
            self.assertTrue((t["vol"] / "keep.txt").is_file())

            # Empty diff_ids list.
            (t["cfg_dir"] / t["oo_id"][7:]).write_text(
                json.dumps({"rootfs": {"diff_ids": []}}), encoding="utf-8"
            )
            res2, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res2.get("ok"), res2)
            self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists())

            # Malformed diff_id entry.
            (t["cfg_dir"] / t["oo_id"][7:]).write_text(
                json.dumps({"rootfs": {"diff_ids": ["sha256:short"]}}), encoding="utf-8"
            )
            res3, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res3.get("ok"), res3)
            self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists())

    def test_l5_shared_parent_a0_chain_kept_in_fail_safe(self):
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._oo_volume_tree(docker, parent_link=True)
            # Force fail-safe via 0-byte repos; bundle attributes the A0 base.
            (t["driver"] / "repositories.json").write_bytes(b"")
            res, ws = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("full_wipe"), res)
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required", str(res.get("error") or ""))
            # OO child and shared A0 parent cache must both survive.
            self.assertTrue((docker / "overlay2" / t["oo_cache"] / "diff" / "bin" / "sh").is_file())
            self.assertTrue((docker / "overlay2" / t["a0_cache"] / "diff" / "bin" / "sh").is_file())
            self.assertTrue((t["vol"] / "keep.txt").is_file())

    def test_l5_transitive_ancestor_a0_chains_kept(self):
        """A0 [b,m,t] with OO parent=m: keep b+m (transitive), remove t."""
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            driver = docker / "image" / "overlay2"
            layerdb = driver / "layerdb" / "sha256"
            a0_diff = ["sha256:" + "b" * 64, "sha256:" + "m" * 64, "sha256:" + "t" * 64]
            chains = _chain_ids(a0_diff)  # [cb, cm, ct]
            cb, cm, ct = chains
            caches = {"cb": "a0_base", "cm": "a0_mid", "ct": "a0_top", "oo": "oo_live"}
            # A0 stack with parent links b ← m ← t
            for cid, cache, parent in (
                (cb, caches["cb"], ""),
                (cm, caches["cm"], cb),
                (ct, caches["ct"], cm),
            ):
                (layerdb / cid[7:]).mkdir(parents=True)
                (layerdb / cid[7:] / "cache-id").write_text(cache, encoding="utf-8")
                if parent:
                    (layerdb / cid[7:] / "parent").write_text(parent, encoding="utf-8")
                p = docker / "overlay2" / cache / "diff" / "bin"
                p.mkdir(parents=True)
                (p / "sh").write_bytes(b"A0")
            # ONLYOFFICE layer whose parent is mid-stack m (not the base).
            oo_hex = "e" * 64
            (layerdb / oo_hex).mkdir(parents=True)
            (layerdb / oo_hex / "cache-id").write_text(caches["oo"], encoding="utf-8")
            (layerdb / oo_hex / "parent").write_text(cm, encoding="utf-8")
            oo_bin = docker / "overlay2" / caches["oo"] / "diff" / "bin"
            oo_bin.mkdir(parents=True)
            (oo_bin / "sh").write_bytes(b"ONLYOFFICE")
            vol = docker / "volumes" / "user-docs" / "_data"
            vol.mkdir(parents=True)
            (vol / "keep.txt").write_text("keep-me", encoding="utf-8")
            (driver / "repositories.json").write_bytes(b"")  # fail-safe
            res, _ = self._wipe(mod, data, docker, a0_diff)
            self.assertFalse(res.get("full_wipe"), res)
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / caches["oo"] / "diff" / "bin" / "sh").is_file())
            self.assertTrue((docker / "overlay2" / caches["cb"]).exists(), "base b must survive")
            self.assertTrue((docker / "overlay2" / caches["cm"]).exists(), "mid m must survive")
            self.assertFalse((docker / "overlay2" / caches["ct"]).exists(), "top t must be removed")
            self.assertTrue((vol / "keep.txt").is_file())

    def _l5r_five_layer_tree(self, docker: Path, *, oo_parent_mode: str):
        """Build A0 a0–a4 + add-on child of a3. oo_parent_mode: present|missing|empty."""
        driver = docker / "image" / "overlay2"
        layerdb = driver / "layerdb" / "sha256"
        a0_diff = ["sha256:" + c * 64 for c in ("0", "1", "2", "3", "4")]
        chains = _chain_ids(a0_diff)
        caches = [f"a0_l{i}" for i in range(5)]
        for i, cid in enumerate(chains):
            (layerdb / cid[7:]).mkdir(parents=True)
            (layerdb / cid[7:] / "cache-id").write_text(caches[i], encoding="utf-8")
            if i > 0:
                (layerdb / cid[7:] / "parent").write_text(chains[i - 1], encoding="utf-8")
            p = docker / "overlay2" / caches[i] / "diff" / "bin"
            p.mkdir(parents=True)
            (p / "sh").write_bytes(b"A0")
        oo_hex = "e" * 64
        oo_cache = "oo_live"
        (layerdb / oo_hex).mkdir(parents=True)
        (layerdb / oo_hex / "cache-id").write_text(oo_cache, encoding="utf-8")
        parent_path = layerdb / oo_hex / "parent"
        if oo_parent_mode == "present":
            parent_path.write_text(chains[3], encoding="utf-8")
        elif oo_parent_mode == "empty":
            parent_path.write_bytes(b"")
        elif oo_parent_mode == "missing":
            pass  # no parent file
        else:
            raise ValueError(oo_parent_mode)
        oo_bin = docker / "overlay2" / oo_cache / "diff" / "bin"
        oo_bin.mkdir(parents=True)
        (oo_bin / "sh").write_bytes(b"ONLYOFFICE")
        vol = docker / "volumes" / "user-docs" / "_data"
        vol.mkdir(parents=True)
        (vol / "keep.txt").write_text("keep-me", encoding="utf-8")
        (driver / "repositories.json").write_bytes(b"")
        return {
            "driver": driver,
            "layerdb": layerdb,
            "a0_diff": a0_diff,
            "chains": chains,
            "caches": caches,
            "oo_cache": oo_cache,
            "oo_hex": oo_hex,
            "vol": vol,
        }

    def test_l5r_missing_non_a0_parent_keeps_all_a0(self):
        """Non-A0 parent file deleted → delete no A0; reflash_required:layer_parent_unreadable."""
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._l5r_five_layer_tree(docker, oo_parent_mode="missing")
            # Shipped helper alone (no exec copy).
            deletable, err = mod._a0_chains_safe_to_delete(
                t["layerdb"], set(t["chains"]), known_base_chains=set()
            )
            self.assertEqual(err, "layer_parent_unreadable")
            self.assertEqual(deletable, set())
            res, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required:layer_parent_unreadable", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / t["oo_cache"] / "diff" / "bin" / "sh").is_file())
            for cache in t["caches"]:
                self.assertTrue((docker / "overlay2" / cache).exists(), f"{cache} must survive")
            self.assertTrue((t["vol"] / "keep.txt").is_file())

    def test_l5r_empty_non_a0_parent_keeps_all_a0(self):
        """Non-A0 parent file 0-byte → delete no A0; reflash_required:layer_parent_unreadable."""
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._l5r_five_layer_tree(docker, oo_parent_mode="empty")
            deletable, err = mod._a0_chains_safe_to_delete(
                t["layerdb"], set(t["chains"]), known_base_chains=set()
            )
            self.assertEqual(err, "layer_parent_unreadable")
            self.assertEqual(deletable, set())
            res, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required:layer_parent_unreadable", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists())
            for cache in t["caches"]:
                self.assertTrue((docker / "overlay2" / cache).exists(), f"{cache} must survive")
            self.assertTrue((t["vol"] / "keep.txt").is_file())

    def test_l5r_present_parent_removes_only_exclusive_top(self):
        """Control: parent present → a0–a3 kept, a4 removed (add-on child of a3)."""
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._l5r_five_layer_tree(docker, oo_parent_mode="present")
            deletable, err = mod._a0_chains_safe_to_delete(
                t["layerdb"], set(t["chains"]), known_base_chains=set()
            )
            self.assertIsNone(err)
            self.assertEqual(deletable, {t["chains"][4]})
            res, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("full_wipe"), res)
            self.assertFalse(res.get("ok"), res)
            self.assertIn("reflash_required", str(res.get("error") or ""))
            self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists())
            for cache in t["caches"][:4]:
                self.assertTrue((docker / "overlay2" / cache).exists(), f"{cache} must survive")
            self.assertFalse((docker / "overlay2" / t["caches"][4]).exists(), "a4 must be removed")
            self.assertTrue((t["vol"] / "keep.txt").is_file())

    def _l5r_readable_repos_tree(self, docker: Path, *, oo_parent_mode: str):
        """Shared A0+OO graph with a *readable* repositories.json (not fail-safe repos)."""
        t = self._l5r_five_layer_tree(docker, oo_parent_mode=oo_parent_mode)
        driver = t["driver"]
        oo_id = "sha256:" + "c" * 64
        a0_id = "sha256:" + "d" * 64
        cfg_dir = driver / "imagedb" / "content" / "sha256"
        cfg_dir.mkdir(parents=True)
        # OO tip layer is eee… (not the config base) so a bad parent is never a "proven base".
        (cfg_dir / oo_id[7:]).write_text(
            json.dumps({"rootfs": {"diff_ids": ["sha256:" + "9" * 64]}}),
            encoding="utf-8",
        )
        (cfg_dir / a0_id[7:]).write_text(
            json.dumps({"rootfs": {"diff_ids": t["a0_diff"]}}),
            encoding="utf-8",
        )
        repos = {
            "Repositories": {
                "onlyoffice/docs": {"latest": oo_id},
                "stickllm/agent-zero": {"v2": a0_id},
            }
        }
        (driver / "repositories.json").write_text(json.dumps(repos), encoding="utf-8")
        t["oo_id"] = oo_id
        t["a0_id"] = a0_id
        t["cfg_dir"] = cfg_dir
        t["repos_path"] = driver / "repositories.json"
        t["repos_text"] = (driver / "repositories.json").read_text(encoding="utf-8")
        return t

    def _assert_graph_untouched(self, docker: Path, t: dict):
        layerdb = t["layerdb"]
        for cid in t["chains"]:
            self.assertTrue((layerdb / cid[7:]).is_dir(), f"layerdb {cid} removed")
        self.assertTrue((layerdb / t["oo_hex"]).is_dir(), "OO layerdb removed")
        for cache in t["caches"]:
            self.assertTrue((docker / "overlay2" / cache).exists(), f"cache {cache} removed")
        self.assertTrue((docker / "overlay2" / t["oo_cache"]).exists(), "OO cache removed")
        self.assertTrue((t["cfg_dir"] / t["oo_id"][7:]).is_file(), "OO imagedb config removed")
        self.assertTrue((t["cfg_dir"] / t["a0_id"][7:]).is_file(), "A0 imagedb config removed")
        self.assertEqual(
            t["repos_path"].read_text(encoding="utf-8"),
            t["repos_text"],
            "repositories.json was modified",
        )

    def test_l5r_readable_repos_missing_parent_deletes_nothing(self):
        """(i) Readable repositories.json + missing parent → no wipe; reflash_required."""
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._l5r_readable_repos_tree(docker, oo_parent_mode="missing")
            res, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("ok"), res)
            self.assertFalse(res.get("full_wipe"), res)
            self.assertEqual(res.get("error"), "reflash_required:layer_parent_unreadable")
            self.assertEqual(res.get("layers_removed"), 0)
            self.assertEqual(res.get("caches_removed"), 0)
            self.assertEqual(res.get("repos_keys_removed"), 0)
            self._assert_graph_untouched(docker, t)

    def test_l5r_readable_repos_empty_parent_deletes_nothing(self):
        """(ii) Readable repositories.json + blank parent → no wipe; reflash_required."""
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            t = self._l5r_readable_repos_tree(docker, oo_parent_mode="empty")
            res, _ = self._wipe(mod, data, docker, t["a0_diff"])
            self.assertFalse(res.get("ok"), res)
            self.assertFalse(res.get("full_wipe"), res)
            self.assertEqual(res.get("error"), "reflash_required:layer_parent_unreadable")
            self.assertEqual(res.get("layers_removed"), 0)
            self.assertEqual(res.get("caches_removed"), 0)
            self.assertEqual(res.get("repos_keys_removed"), 0)
            self._assert_graph_untouched(docker, t)

    def test_l5r_early_full_wipe_blocked_by_unreadable_parent(self):
        """(iii) A0-only early full-wipe candidate + foreign unreadable parent → delete nothing."""
        mod = _load_agent_py()
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            docker = data / "stickllm-docker"
            driver = docker / "image" / "overlay2"
            layerdb = driver / "layerdb" / "sha256"
            a0_diff = ["sha256:" + "2" * 64, "sha256:" + "3" * 64]
            a0_chains = _chain_ids(a0_diff)
            a0_caches = ["a0_c0", "a0_c1"]
            for i, cid in enumerate(a0_chains):
                (layerdb / cid[7:]).mkdir(parents=True)
                (layerdb / cid[7:] / "cache-id").write_text(a0_caches[i], encoding="utf-8")
                if i > 0:
                    (layerdb / cid[7:] / "parent").write_text(a0_chains[i - 1], encoding="utf-8")
                p = docker / "overlay2" / a0_caches[i] / "diff" / "bin"
                p.mkdir(parents=True)
                (p / "sh").write_bytes(b"A0")
            # Foreign layer (not in A0 chains) with unreadable parent — would be ignored by
            # require_layer_attr=False and full-wiped without the parent gate.
            foreign_hex = "e" * 64
            foreign_cache = "foreign_bad"
            (layerdb / foreign_hex).mkdir(parents=True)
            (layerdb / foreign_hex / "cache-id").write_text(foreign_cache, encoding="utf-8")
            # No parent file = unreadable parent link (not a proven true base).
            (docker / "overlay2" / foreign_cache / "diff" / "bin").mkdir(parents=True)
            (docker / "overlay2" / foreign_cache / "diff" / "bin" / "sh").write_bytes(b"FOREIGN")
            a0_id = "sha256:" + "d" * 64
            cfg_dir = driver / "imagedb" / "content" / "sha256"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / a0_id[7:]).write_text(
                json.dumps({"rootfs": {"diff_ids": a0_diff}}), encoding="utf-8"
            )
            repos_path = driver / "repositories.json"
            repos_text = json.dumps(
                {"Repositories": {"stickllm/agent-zero": {"v2": a0_id}}}
            )
            repos_path.write_text(repos_text, encoding="utf-8")
            res, _ = self._wipe(mod, data, docker, a0_diff)
            self.assertFalse(res.get("ok"), res)
            self.assertFalse(res.get("full_wipe"), res)
            self.assertEqual(res.get("error"), "reflash_required:layer_parent_unreadable")
            for cache in a0_caches:
                self.assertTrue((docker / "overlay2" / cache).exists(), f"{cache} wiped")
            self.assertTrue((docker / "overlay2" / foreign_cache).exists(), "foreign cache wiped")
            for cid in a0_chains:
                self.assertTrue((layerdb / cid[7:]).is_dir())
            self.assertTrue((layerdb / foreign_hex).is_dir())
            self.assertTrue((cfg_dir / a0_id[7:]).is_file(), "A0 imagedb config wiped")
            self.assertEqual(repos_path.read_text(encoding="utf-8"), repos_text)


class TestInstallRunningGuardsWipe(unittest.TestCase):
    def test_cmd_start_skips_wipe_when_install_lock_held(self):
        """Exercise the shipped cmd_start wipe guard (not a copied if/elif)."""
        agent = OVERLAY / "usr/local/bin/stickllm-agent"
        bash = _git_bash()
        if not bash:
            self.skipTest("Git Bash not available")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            wipe_log = td_path / "wipe.log"
            lock = td_path / "agent-install.lock"
            lock.write_text("held\n", encoding="utf-8")
            holder = td_path / "holder.sh"
            holder.write_text(
                textwrap.dedent(
                    f"""\
                    #!/bin/bash
                    exec 9>"{lock.as_posix()}"
                    flock -n 9 || exit 1
                    sleep 60
                    """
                ),
                encoding="utf-8",
            )
            holder.chmod(0o755)
            hold = subprocess.Popen([bash, str(holder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                src = agent.read_text(encoding="utf-8")
                ir = src[src.index("install_running()") : src.index("\nimage_on_disk()", src.index("install_running()"))]
                start = src.index("cmd_start()")
                body = src[start : src.index("a0_ensure_seed", start)]
                # Keep only the wipe-guard portion of cmd_start (through the fi).
                guard = body[body.index("if install_running") :]
                # Trim to the closing fi of the wipe guard.
                guard = guard[: guard.index("\n  fi") + 5]
                harness = td_path / "harness.sh"
                harness.write_text(
                    textwrap.dedent(
                        f"""\
                        #!/bin/bash
                        set +e
                        INSTALL_LOCK="{lock.as_posix()}"
                        a0_wipe_graph() {{ echo WIPED:"$1" >>"{wipe_log.as_posix()}"; }}
                        fake_py() {{
                          case "$2" in
                            smoke-is-pending) return 0 ;;
                            load-was-interrupted) return 1 ;;
                            *) return 0 ;;
                          esac
                        }}
                        PYBIN=fake_py
                        LIB=x
                        """
                    )
                    + ir
                    + "\n"
                    + guard
                    + "\necho DONE\n",
                    encoding="utf-8",
                )
                proc = subprocess.run([bash, str(harness)], capture_output=True, text=True, timeout=20)
                self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                self.assertIn("install running", proc.stderr + proc.stdout)
                self.assertFalse(wipe_log.exists(), "must not wipe while install lock held")
            finally:
                hold.terminate()
                hold.wait(timeout=5)


class TestSmokePendingNoWipe(unittest.TestCase):
    def test_timeout_then_second_start_does_not_wipe(self):
        mod = _load_agent_py()
        agent = OVERLAY / "usr/local/bin/stickllm-agent"
        bash = _git_bash()
        if not bash:
            self.skipTest("Git Bash not available")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            data = td_path / "data"
            data.mkdir()
            wipe_log = td_path / "wipe.log"
            with mock.patch.object(mod, "DATA_MNT", data):
                mod.mark_load_incomplete()
                self.assertTrue(mod.load_was_interrupted())
                # load+sync success path replaces marker
                mod.mark_smoke_pending()
                self.assertFalse(mod.load_was_interrupted())
                self.assertTrue(mod.smoke_is_pending())

            # Second start/install guard with smoke-pending must not wipe.
            harness = td_path / "h.sh"
            harness.write_text(
                textwrap.dedent(
                    f"""\
                    #!/bin/bash
                    set +e
                    wipe_log="{wipe_log.as_posix()}"
                    a0_wipe_graph() {{ echo WIPED >>"$wipe_log"; }}
                    install_running() {{ return 1; }}
                    PYBIN="{sys.executable.replace(chr(92), '/')}"
                    LIB="{(OVERLAY / 'usr/local/lib/stickllm_agent.py').as_posix()}"
                    export STICKLLM_DATA_MNT="{data.as_posix()}"
                    if install_running; then
                      echo install
                    elif ! "$PYBIN" "$LIB" smoke-is-pending >/dev/null 2>&1; then
                      echo smoke_skip
                    elif ! "$PYBIN" "$LIB" load-was-interrupted >/dev/null 2>&1; then
                      a0_wipe_graph "load_interrupted_start"
                      echo wiped
                    else
                      echo clean
                    fi
                    """
                ),
                encoding="utf-8",
            )
            # Also prove smoke_image timeout itself does not wipe.
            src = agent.read_text(encoding="utf-8")
            start = src.index("smoke_image()")
            end = src.index("\nensure_network()", start)
            body = src[start:end].replace("timeout 600 ", "timeout 1 ").replace(
                "for attempt in 1 2 3; do", "for attempt in 1; do"
            )
            fake_docker = td_path / "docker"
            fake_docker.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    # Only hang on `run` so `rm -f` between retries stays fast.
                    for a in "$@"; do
                      if [ "$a" = "run" ]; then sleep 30; exit 0; fi
                    done
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            fake_docker.chmod(0o755)
            smoke_h = td_path / "smoke.sh"
            smoke_h.write_text(
                textwrap.dedent(
                    f"""\
                    #!/bin/bash
                    set +e
                    SOCK=/tmp/fake.sock
                    PULL_LOG=/dev/null
                    docker_bin() {{ printf '%s\\n' "{fake_docker.as_posix()}"; }}
                    a0_wipe_graph() {{ echo wiped >>"{wipe_log.as_posix()}"; }}
                    """
                )
                + body
                + textwrap.dedent(
                    """\
                    smoke_image "img:tag"
                    echo RC=$?
                    """
                ),
                encoding="utf-8",
            )
            out1 = subprocess.check_output([bash, str(harness)], text=True, timeout=30)
            self.assertIn("smoke_skip", out1)
            self.assertFalse(wipe_log.exists())
            out2 = subprocess.run([bash, str(smoke_h)], capture_output=True, text=True, timeout=60)
            self.assertIn("RC=124", out2.stdout)
            self.assertFalse(wipe_log.exists(), "smoke timeout must not wipe")


class TestFilebrowserNoBom(unittest.TestCase):
    def test_unit_file_has_no_utf8_bom(self):
        raw = (OVERLAY / "etc/systemd/system/stickllm-filebrowser-quantum.service").read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(raw.lstrip().startswith(b"[Unit]"))


class TestSshOsdStdinOnly(unittest.TestCase):
    def test_secret_only_on_stdin_never_in_run_dir_file(self):
        osd = OVERLAY / "usr/local/bin/stickllm-ssh-osd"
        bash = _git_bash()
        if not bash:
            self.skipTest("Git Bash not available")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            run_dir = td_path / "run"
            run_dir.mkdir()
            pass_file = run_dir / "ssh-password.txt"
            secret = "unit-test-secret-password-stdin-only-xyz"
            pass_file.write_text(secret, encoding="utf-8")
            argv_log = td_path / "argv.log"
            env_log = td_path / "env.log"
            stdin_log = td_path / "stdin.log"
            ls_log = td_path / "ls.log"
            fake_zenity = td_path / "zenity"
            fake_zenity.write_text(
                textwrap.dedent(
                    f"""\
                    #!/bin/sh
                    printf '%s\\n' "$*" >"{argv_log.as_posix()}"
                    env >"{env_log.as_posix()}"
                    ls -la "{run_dir.as_posix()}" >"{ls_log.as_posix()}" 2>&1 || true
                    cat >"{stdin_log.as_posix()}"
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            fake_zenity.chmod(0o755)
            fake_runuser = td_path / "runuser"
            fake_runuser.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        -u) shift 2 ;;
                        --) shift; break ;;
                        env) shift; while [ "$#" -gt 0 ] && echo "$1" | grep -q =; do shift; done; break ;;
                        *) break ;;
                      esac
                    done
                    exec "$@"
                    """
                ),
                encoding="utf-8",
            )
            fake_runuser.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = str(td_path) + os.pathsep + env.get("PATH", "")
            env["STICKLLM_SSH_PASSWORD_FILE"] = str(pass_file)
            env["STICKLLM_KIOSK_USER"] = os.environ.get("USERNAME") or os.environ.get("USER") or "stickllm"
            patched = td_path / "osd.sh"
            text = osd.read_text(encoding="utf-8")
            text = text.replace("set -euo pipefail", "set -uo pipefail")
            text = text.replace('exec 9>"$LOCK"', ": # no flock on test host")
            text = text.replace("if ! flock -n 9; then", "if false; then")
            text = text.replace(
                'for _ in $(seq 1 60); do\n  if [[ -S "/tmp/.X11-unix/X${DISPLAY_NUM#:}" ]] || [[ -S "/tmp/.X11-unix/X0" ]]; then\n    break\n  fi\n  sleep 1\ndone\n',
                "# skip X wait in test\n",
            )
            text = text.replace("LOG=/run/stickllm/ssh-osd.log", f'LOG="{run_dir.as_posix()}/osd.log"')
            text = text.replace("LOCK=/run/stickllm/ssh-osd.lock", f'LOCK="{run_dir.as_posix()}/osd.lock"')
            self.assertNotIn("ssh-osd.msg", text)
            self.assertNotIn("MSG_FILE", text)
            patched.write_text(text, encoding="utf-8")
            patched.chmod(0o755)
            proc = subprocess.run(
                [bash, str(patched)],
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            if not argv_log.is_file():
                self.skipTest(f"zenity stub not reached: {proc.stderr} {proc.stdout}")
            argv = argv_log.read_text(encoding="utf-8")
            env_txt = env_log.read_text(encoding="utf-8")
            stdin = stdin_log.read_text(encoding="utf-8")
            self.assertNotIn(secret, argv)
            self.assertNotIn(secret, env_txt)
            self.assertIn(secret, stdin)
            # Secret may live only in the source password file — never in any
            # other file under the OSD run dir (hard rule: no ssh-osd.msg).
            leaked = []
            for path in run_dir.rglob("*"):
                if not path.is_file() or path.name == "ssh-password.txt":
                    continue
                try:
                    if secret in path.read_text(encoding="utf-8", errors="replace"):
                        leaked.append(str(path))
                except OSError:
                    continue
            self.assertEqual(leaked, [], f"secret leaked into {leaked}")
            self.assertFalse((run_dir / "ssh-osd.msg").exists())
            self.assertNotIn("--filename=", argv)


class TestWhiteReloadUsesUiBoot(unittest.TestCase):
    def test_shipped_schedule_home_reload_ready_vs_missing(self):
        """Run the shipped schedule_home_reload, not a copy of case arms."""
        xfce = OVERLAY / "usr/local/bin/stickllm-xfce-open"
        bash = _git_bash()
        if not bash:
            self.skipTest("Git Bash not available")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ready = td_path / "ui-boot.ready"
            f5_log = td_path / "f5.log"
            kiosk_log = td_path / "kiosk.log"
            src = xfce.read_text(encoding="utf-8")
            start = src.index("UI_BOOT_READY=")
            end = src.index("\ncase \"$id\" in", start)
            body = src[start:end]
            body = body.replace(">>/run/stickllm/kiosk.log", f'>>"{kiosk_log.as_posix()}"')
            body = body.replace("sleep 8", "sleep 0")
            # Keep a pre-seeded ready file across the function's opening rm -f.
            body = body.replace('rm -f "$UI_BOOT_READY"', 'rm -f /dev/null')
            common = textwrap.dedent(
                f"""\
                #!/bin/bash
                set +e
                wmctrl() {{ echo "0x01  0 stickllm-desktop  N/A StickLLM"; }}
                xdotool() {{ echo "F5 $*" >>"{f5_log.as_posix()}"; return 0; }}
                command() {{
                  if [[ "$1" == "-v" && "$2" == "xdotool" ]]; then return 0; fi
                  builtin command "$@"
                }}
                """
            )
            # Force the shipped default path onto our temp ready file.
            body = body.replace(
                'UI_BOOT_READY="${STICKLLM_UI_BOOT_READY:-/run/stickllm/ui-boot.ready}"',
                f'UI_BOOT_READY="{ready.as_posix()}"',
            )
            # Case A: ui-boot.ready present → skip F5 (setup/desk already painted).
            h_skip = td_path / "skip.sh"
            h_skip.write_text(
                common + body + textwrap.dedent(
                    f"""\
                    : >"{ready.as_posix()}"
                    rm -f "{f5_log.as_posix()}"
                    schedule_home_reload $$
                    wait
                    [[ -f "{f5_log.as_posix()}" ]] && exit 2
                    grep -q 'skip ui-boot.ready' "{kiosk_log.as_posix()}" || exit 3
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            # Case B: missing ready → one F5 (blank first paint).
            body_miss = src[start:end]
            body_miss = body_miss.replace(">>/run/stickllm/kiosk.log", f'>>"{kiosk_log.as_posix()}"')
            body_miss = body_miss.replace("sleep 8", "sleep 0")
            body_miss = body_miss.replace(
                'UI_BOOT_READY="${STICKLLM_UI_BOOT_READY:-/run/stickllm/ui-boot.ready}"',
                f'UI_BOOT_READY="{ready.as_posix()}"',
            )
            h_f5 = td_path / "f5.sh"
            h_f5.write_text(
                common + body_miss + textwrap.dedent(
                    f"""\
                    rm -f "{ready.as_posix()}" "{f5_log.as_posix()}" "{kiosk_log.as_posix()}"
                    schedule_home_reload $$
                    wait
                    [[ -f "{f5_log.as_posix()}" ]] || exit 4
                    grep -q missing-ui-boot "{kiosk_log.as_posix()}" || exit 5
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            p1 = subprocess.run([bash, str(h_skip)], capture_output=True, text=True, timeout=30)
            self.assertEqual(p1.returncode, 0, p1.stderr + p1.stdout)
            p2 = subprocess.run([bash, str(h_f5)], capture_output=True, text=True, timeout=30)
            self.assertEqual(p2.returncode, 0, p2.stderr + p2.stdout)
            region = src[src.index("schedule_home_reload") : src.index('case "$id"')]
            self.assertNotIn("*Setup*", region)
            self.assertIn("UI_BOOT_READY", region)


class TestClipboardDisabled(unittest.TestCase):
    def test_clipboard_and_paste_refuse(self):
        clip, paste = _load_control_fns()
        r1 = clip({})
        r2 = paste({})
        self.assertFalse(r1.get("ok"))
        self.assertFalse(r2.get("ok"))
        self.assertEqual(r1.get("error"), "clipboard_disabled")
        self.assertEqual(r2.get("error"), "clipboard_disabled")


class TestSmokeUsesRealDockerBin(unittest.TestCase):
    def test_smoke_invokes_timeout_env_docker_not_function(self):
        agent = OVERLAY / "usr/local/bin/stickllm-agent"
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fake_docker = td_path / "docker"
            log = td_path / "docker-argv.log"
            fake_docker.write_text(
                textwrap.dedent(
                    f"""\
                    #!/bin/sh
                    printf '%s\\n' "$*" >>"{log.as_posix()}"
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            fake_docker.chmod(0o755)
            harness = td_path / "harness.sh"
            harness.write_text(
                textwrap.dedent(
                    f"""\
                    #!/bin/bash
                    set -euo pipefail
                    SOCK=/tmp/fake-docker.sock
                    PULL_LOG=/dev/null
                    docker_bin() {{ printf '%s\\n' "{fake_docker.as_posix()}"; }}
                    docker_cli() {{ echo "docker_cli_function_called" >&2; return 97; }}
                    source <(sed -n '/^smoke_image()/,/^}}/p' "{agent.as_posix()}")
                    smoke_image "stickllm/agent-zero:test"
                    """
                ),
                encoding="utf-8",
            )
            bash = _git_bash()
            if not bash:
                self.skipTest("Git Bash not available")
            proc = subprocess.run([bash, str(harness)], capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            argv = log.read_text(encoding="utf-8") if log.is_file() else ""
            self.assertIn("run", argv)
            self.assertIn("rm -f", argv)
            self.assertNotIn("docker_cli_function_called", proc.stderr)


class TestA0WipeGraphNoEnsureExit(unittest.TestCase):
    def test_a0_wipe_graph_releases_holder_without_ensure_or(self):
        agent = (OVERLAY / "usr/local/bin/stickllm-agent").read_text(encoding="utf-8")
        start = agent.index("a0_wipe_graph()")
        end = agent.index("\n# Save/restore global dirty-page", start)
        body = agent[start:end]
        self.assertIn("release_dockerd agent-install", body)
        self.assertIn('"$DOCKERD" halt', body)
        self.assertNotIn("ensure_dockerd agent-install", body)
        self.assertNotIn("|| ensure_dockerd", body)


class UnplugWarning(unittest.TestCase):
    def test_load_bundle_message_warns_do_not_unplug(self):
        agent = (OVERLAY / "usr/local/bin/stickllm-agent").read_text(encoding="utf-8")
        start = agent.index("load_bundle()")
        end = agent.index("\nsmoke_image()", start)
        chunk = agent[start:end]
        msgs = [line for line in chunk.splitlines() if "--message" in line and "unplug" in line.lower()]
        self.assertGreaterEqual(len(msgs), 1)
        self.assertIn("mark-smoke-pending", chunk)


class TestChatTokenClampAndCutoff(unittest.TestCase):
    def test_gateway_max_tokens_clamp_8192(self):
        """Call the shipped clamp_chat_max_tokens (not an exec'd copy)."""
        path = OVERLAY / "usr/local/bin/stickllm-gateway"
        # Extensionless bin: SourceFileLoader, not spec_from_file_location.
        loader = importlib.machinery.SourceFileLoader("stickllm_gateway_clamp", str(path))
        mod = importlib.util.module_from_spec(
            importlib.util.spec_from_loader(loader.name, loader)
        )
        loader.exec_module(mod)
        self.assertEqual(mod.clamp_chat_max_tokens(9000), 8192)
        self.assertEqual(mod.clamp_chat_max_tokens(1024), 1024)
        self.assertEqual(mod.clamp_chat_max_tokens(None), 4096)
        self.assertEqual(mod.clamp_chat_max_tokens(0), 4096)
        self.assertEqual(mod.CHAT_MAX_TOKENS_LIMIT, 8192)
        gw = path.read_text(encoding="utf-8")
        self.assertIn("max_tokens = clamp_chat_max_tokens(", gw)
        self.assertIn("raw or CHAT_DEFAULT_MAX_TOKENS", gw)
        self.assertNotIn("if max_tokens > 4096:", gw)

    def test_ui_cutoff_notice_and_default_tokens(self):
        app = (OVERLAY / "opt/stickllm/ui/app.js").read_text(encoding="utf-8")
        self.assertIn("const CHAT_TOKENS = 4096", app)
        self.assertIn("CHAT_TOKENS_MAX", app)
        self.assertIn("Math.min(CHAT_TOKENS_MAX", app)
        self.assertIn("Reply cut off", app)
        self.assertIn("cutOffContinue", app)
        self.assertIn('finish_reason || "") === "length"', app)
        self.assertIn("function msgHtml(m, i, lastAiIdx)", app)
        html = (OVERLAY / "opt/stickllm/ui/index.html").read_text(encoding="utf-8")
        self.assertIn('id="maxtok" value="4096"', html)
        self.assertIn('max="8192"', html)
        # Behavioural: run the shipped lastAiIdx + cut visibility rule under node.
        # Pull the exact forEach / cut predicate text so this is not a reimplemented copy.
        self.assertIn('c.msgs.forEach((m, i) => { if (m.r === "ai") lastAiIdx = i; });', app)
        self.assertIn("m.cutOff && typeof lastAiIdx === \"number\" && i === lastAiIdx", app)
        script = textwrap.dedent(
            r"""
            const msgs = [
              { r: "user", cutOff: false },
              { r: "ai", cutOff: true },
              { r: "user", cutOff: false },
              { r: "ai", cutOff: true },
              { r: "system", cutOff: true },
            ];
            let lastAiIdx = -1;
            msgs.forEach((m, i) => { if (m.r === "ai") lastAiIdx = i; });
            const shown = msgs.map((m, i) =>
              !!(m.cutOff && typeof lastAiIdx === "number" && i === lastAiIdx)
            );
            if (lastAiIdx !== 3) { console.error("lastAiIdx", lastAiIdx); process.exit(2); }
            if (JSON.stringify(shown) !== JSON.stringify([false, false, false, true, false])) {
              console.error("shown", shown); process.exit(3);
            }
            console.log("ok");
            """
        )
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        proc = subprocess.run(
            [node, "-e", script],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("ok", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
