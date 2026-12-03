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


def _bash() -> str | None:
    for cand in (
        shutil.which("bash"),
        r"C:\Program Files\Git\bin\bash.exe",
        "/bin/bash",
    ):
        if not cand or not Path(cand).exists():
            continue
        try:
            r = subprocess.run([cand, "-c", "echo ok"], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0 and r.stdout.strip() == "ok":
            return cand
    return None


def _start_agent_unit_src() -> str:
    sh = AGENT_SH.read_text(encoding="utf-8")
    m = re.search(r"^start_agent_unit\(\) \{\n.*?^\}\n", sh, re.S | re.M)
    assert m, "start_agent_unit() missing from stickllm-agent"
    return m.group(0)


FAKE_SYSTEMD = r"""
# Models systemd's start-limit: `start` is refused until `reset-failed`.
FAILS_LEFT=$(cat fails_left 2>/dev/null || echo 0)
sleep() { :; }
systemctl() {
  case "$1" in
    reset-failed) rm -f limit_hit; echo reset >>calls ;;
    start)
      echo start >>calls
      if [[ -f limit_hit ]]; then
        echo "Failed to start: Start request repeated too quickly." >&2
        return 1
      fi
      FAILS_LEFT=$(cat fails_left 2>/dev/null || echo 0)
      if (( FAILS_LEFT > 0 )); then
        echo $((FAILS_LEFT - 1)) >fails_left
        return 1
      fi
      touch started
      ;;
  esac
}
"""


def _run_unlock(tmp_path: Path, *, limit_hit: bool, fails: int = 0):
    bash = _bash()
    if bash is None:
        pytest.skip("no usable bash")
    if limit_hit:
        (tmp_path / "limit_hit").write_text("1")
    (tmp_path / "fails_left").write_text(str(fails))
    script = "set -euo pipefail\n" + FAKE_SYSTEMD + _start_agent_unit_src() + "\nstart_agent_unit\n"
    (tmp_path / "t.sh").write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run([bash, "t.sh"], cwd=tmp_path, capture_output=True, text=True, timeout=60)


class TestUnlockAfterStartLimit:
    def test_locked_boot_prepares_then_unlock_after_start_limit_starts_a0(
        self, agent, tmp_path, monkeypatch
    ):
        """Whole story: crash-free locked boot, 60s+ later the unit sits in
        start-limit-hit, vault unlock still brings A0 up."""
        _mounts(tmp_path, monkeypatch, "")
        for _ in range(6):
            agent.prepare_portable()
        r = _run_unlock(tmp_path, limit_hit=True)
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "started").is_file()
        assert (tmp_path / "calls").read_text().split()[:2] == ["reset", "start"]

    def test_unlock_start_does_not_depend_on_unit_state(self, tmp_path):
        r = _run_unlock(tmp_path, limit_hit=False)
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "started").is_file()

    def test_unlock_start_retries_a_transient_failure(self, tmp_path):
        r = _run_unlock(tmp_path, limit_hit=True, fails=2)
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "started").is_file()
        assert (tmp_path / "calls").read_text().split().count("reset") == 3

    def test_unlock_start_is_bounded(self, tmp_path):
        r = _run_unlock(tmp_path, limit_hit=True, fails=99)
        assert r.returncode == 1
        assert not (tmp_path / "started").exists()
        assert (tmp_path / "calls").read_text().split().count("start") == 3

    def test_cmd_start_uses_reset_failed_helper(self):
        sh = AGENT_SH.read_text(encoding="utf-8")
        body = sh[sh.index("cmd_start() {"): sh.index("cmd_sync_model() {")]
        assert "start_agent_unit" in body
        assert "systemctl start stickllm-agent.service" not in body
        helper = _start_agent_unit_src()
        assert helper.index("reset-failed") < helper.index("systemctl start")
