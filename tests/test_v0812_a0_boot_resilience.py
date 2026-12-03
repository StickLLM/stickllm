"""v0.8.12: Agent Zero must come up after a locked-vault boot + late unlock.

Lab finding (a0-slow-start): stickllm-agent.service crash-looped 5x while the
vault was locked (prepare-portable demanded the settings partition), hit
systemd's start limit, then the unlock path ran ``systemctl start`` without
``reset-failed`` and A0 never started.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGENT_LIB = ROOT / "overlay/usr/local/lib/stickllm_agent.py"
AGENT_SH = ROOT / "overlay/usr/local/bin/stickllm-agent"
UNIT_DIR = ROOT / "overlay/etc/systemd/system"


def _load(name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(AGENT_LIB))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def _mounts(tmp_path: Path, monkeypatch, text: str) -> None:
    f = tmp_path / "mounts"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setenv("STICKLLM_MOUNTS_FILE", str(f))


@pytest.fixture
def agent(tmp_path, monkeypatch):
    a = _load("stickllm_agent_v0812_boot")
    monkeypatch.setattr(a, "PORTABLE", tmp_path / "settings" / "agent-zero")
    monkeypatch.setattr(a, "EPHEMERAL_PORTABLE", tmp_path / "run" / "portable")
    monkeypatch.setattr(a, "VAULT_MNT", tmp_path / "vault")
    monkeypatch.setattr(a, "SETTINGS_MNT", tmp_path / "settings")
    monkeypatch.setattr(a, "llama_model_id", lambda: "m.gguf")
    for fn in ("ensure_env_file", "sync_email_credentials_env",
               "sync_hosted_keys_env", "ensure_apps_instructions",
               "_sync_plugin_model_config", "patch_a0_llama_cpp_api_base"):
        monkeypatch.setattr(a, fn, lambda *a_, **k: None)
    return a


class TestLockedVaultPrepare:
    def test_prepare_portable_locked_uses_ephemeral_root(self, agent, tmp_path, monkeypatch):
        _mounts(tmp_path, monkeypatch, "")
        agent.prepare_portable()
        assert (agent.EPHEMERAL_PORTABLE / "settings.json").is_file()
        assert (agent.EPHEMERAL_PORTABLE / "model-config" / "presets.yaml").is_file()
        assert not agent.PORTABLE.exists()

    def test_prepare_portable_vault_open_settings_closed_fails(self, agent, tmp_path, monkeypatch):
        _mounts(tmp_path, monkeypatch, f"/dev/mapper/v {agent.VAULT_MNT} ext4 rw 0 0\n")
        with pytest.raises(SystemExit, match="settings partition is not mounted"):
            agent.prepare_portable()

    def test_prepare_portable_unlocked_uses_settings(self, agent, tmp_path, monkeypatch):
        _mounts(
            tmp_path, monkeypatch,
            f"/dev/mapper/v {agent.VAULT_MNT} ext4 rw 0 0\n"
            f"/dev/mapper/s {agent.SETTINGS_MNT} ext4 rw 0 0\n",
        )
        agent.prepare_portable()
        assert (agent.PORTABLE / "settings.json").is_file()
        assert not agent.EPHEMERAL_PORTABLE.exists()

    def test_sync_model_locked_uses_ephemeral_root(self, agent, tmp_path, monkeypatch):
        _mounts(tmp_path, monkeypatch, "")
        monkeypatch.setattr(agent, "llama_model_ready_id", lambda: "m.gguf")
        res = agent.sync_model(wait=0)
        assert res["ok"], res
        assert (agent.EPHEMERAL_PORTABLE / "model-config" / "presets.yaml").is_file()
        assert not agent.PORTABLE.exists()

    def test_sync_model_vault_open_settings_closed_fails(self, agent, tmp_path, monkeypatch):
        _mounts(tmp_path, monkeypatch, f"/dev/mapper/v {agent.VAULT_MNT} ext4 rw 0 0\n")
        res = agent.sync_model(wait=0)
        assert res == {"ok": False, "error": "settings partition is not mounted"}
