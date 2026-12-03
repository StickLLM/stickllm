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
import os
import re
import shutil
import subprocess
import sys
import types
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
    monkeypatch.setattr(a, "EPHEMERAL_ADDON", tmp_path / "run")
    monkeypatch.setattr(a, "EPHEMERAL_PORTABLE", tmp_path / "run" / "portable")
    monkeypatch.setattr(a, "ADDON", tmp_path / "vault" / "addons" / "agent-zero")
    for name, sub in (("PLUGINS_RO", "plugins"), ("PLUGIN_DATA", "plugin-data"),
                      ("QUARANTINE", "quarantine"), ("EMPTY_RO", "empty-ro")):
        monkeypatch.setattr(a, name, a.ADDON / sub)
    monkeypatch.setattr(a, "VAULT_MNT", tmp_path / "vault")
    monkeypatch.setattr(a, "SETTINGS_MNT", tmp_path / "settings")
    monkeypatch.setattr(a, "llama_model_id", lambda: "m.gguf")
    for fn in ("ensure_env_file", "sync_email_credentials_env",
               "sync_hosted_keys_env", "ensure_apps_instructions",
               "_sync_plugin_model_config", "patch_a0_llama_cpp_api_base"):
        monkeypatch.setattr(a, fn, lambda *a_, **k: None)
    return a


class TestLockedVaultPlugins:
    """Q1: assemble-plugins / open-app token must not need the vault or settings."""

    def test_assemble_plugins_locked_uses_ephemeral_addon(self, agent, tmp_path, monkeypatch):
        _mounts(tmp_path, monkeypatch, "")
        before = (agent.ADDON, agent.PLUGINS_RO, agent.PLUGIN_DATA, agent.QUARANTINE, agent.EMPTY_RO)
        plugins = agent.assemble_plugins()
        assert plugins == agent.EPHEMERAL_ADDON / "plugins"
        assert (plugins / "stickllm_apps" / "plugin.yaml").is_file()
        assert not agent.ADDON.exists()
        assert (agent.ADDON, agent.PLUGINS_RO, agent.PLUGIN_DATA, agent.QUARANTINE, agent.EMPTY_RO) == before

    def test_assemble_plugins_unlocked_uses_vault_addon(self, agent, tmp_path, monkeypatch):
        _mounts(tmp_path, monkeypatch, f"/dev/mapper/v {agent.VAULT_MNT} ext4 rw 0 0\n")
        plugins = agent.assemble_plugins()
        assert plugins == agent.ADDON / "plugins"
        assert (plugins / "stickllm_apps" / "plugin.yaml").is_file()

    def test_open_app_token_follows_portable_root(self, agent, tmp_path, monkeypatch):
        monkeypatch.delenv("STICKLLM_OPEN_APP_TOKEN_FILE", raising=False)
        _mounts(tmp_path, monkeypatch, "")
        assert agent.open_app_token_file() == agent.EPHEMERAL_PORTABLE / "open-app.token"
        _mounts(
            tmp_path, monkeypatch,
            f"/dev/mapper/v {agent.VAULT_MNT} ext4 rw 0 0\n"
            f"/dev/mapper/s {agent.SETTINGS_MNT} ext4 rw 0 0\n",
        )
        assert agent.open_app_token_file() == agent.PORTABLE / "open-app.token"

    def test_open_app_token_written_where_docker_mounts_it_when_locked(self, agent, tmp_path, monkeypatch):
        monkeypatch.delenv("STICKLLM_OPEN_APP_TOKEN_FILE", raising=False)
        _mounts(tmp_path, monkeypatch, "")
        dest = agent.ensure_open_app_token()
        assert dest == agent.EPHEMERAL_PORTABLE / "open-app.token"
        assert len(dest.read_text().strip()) >= 24
        assert not agent.PORTABLE.exists()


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


def _fn_src(name: str) -> str:
    sh = AGENT_SH.read_text(encoding="utf-8")
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", sh, re.S | re.M)
    assert m, f"{name}() missing from stickllm-agent"
    return m.group(0)


def _start_agent_unit_src() -> str:
    return _fn_src("start_agent_unit")


FAKE_SYSTEMD = r"""
# Models systemd's start-limit: `start` is refused until `reset-failed`.
FAILS_LEFT=$(cat fails_left 2>/dev/null || echo 0)
sleep() { :; }
AGENT_PROFILE_FILE=profile_have
desired_profile() { cat profile_want 2>/dev/null || echo ephemeral; }
systemctl() {
  case "$1" in
    show) cat active_state 2>/dev/null || echo inactive ;;
    reset-failed) rm -f limit_hit; echo reset >>calls ;;
    start|restart)
      echo "$1" >>calls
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
        assert helper.index("reset-failed") < helper.index('systemctl "$verb"')


class TestUnlockMovesEphemeralAgentToVault:
    """Q2: an A0 that booted ephemeral is already active; unlock must restart it."""

    def _run(self, tmp_path, *, state, have, want):
        (tmp_path / "active_state").write_text(state)
        if have is not None:
            (tmp_path / "profile_have").write_text(have)
        (tmp_path / "profile_want").write_text(want)
        r = _run_unlock(tmp_path, limit_hit=False)
        assert r.returncode == 0, r.stderr
        return (tmp_path / "calls").read_text().split()

    def test_active_ephemeral_agent_is_restarted_on_unlock(self, tmp_path):
        assert self._run(tmp_path, state="active", have="ephemeral", want="vault") == ["reset", "restart"]

    def test_activating_ephemeral_agent_is_restarted_on_unlock(self, tmp_path):
        assert self._run(tmp_path, state="activating", have="ephemeral", want="vault") == ["reset", "restart"]

    def test_active_agent_already_on_vault_is_not_restarted(self, tmp_path):
        assert self._run(tmp_path, state="active", have="vault", want="vault") == ["reset", "start"]

    def test_inactive_agent_is_started(self, tmp_path):
        assert self._run(tmp_path, state="inactive", have="ephemeral", want="vault") == ["reset", "start"]

    def test_unknown_running_profile_is_not_restarted(self, tmp_path):
        assert self._run(tmp_path, state="active", have=None, want="vault") == ["reset", "start"]

    def test_run_container_records_its_profile(self):
        sh = AGENT_SH.read_text(encoding="utf-8")
        body = sh[sh.index("cmd_run_container() {"): sh.index("cmd_run() {")]
        assert 'desired_profile >"$AGENT_PROFILE_FILE"' in body
        assert body.index('desired_profile >"$AGENT_PROFILE_FILE"') < body.index("assemble-plugins")


GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"


def _gw_method(name: str) -> str:
    gw = GATEWAY.read_text(encoding="utf-8")
    return gw.split(f"    def {name}(", 1)[1].split("\n    def ", 1)[0]


class TestLockedVaultIsNotAGate:
    """Q3: ISS-076 says a locked vault runs A0 ephemeral; Retry/Install/UI must agree."""

    def test_agent_restart_and_install_have_no_vault_gate(self):
        for name in ("_agent_restart", "_agent_install"):
            body = _gw_method(name)
            assert "vault_unlocked()" not in body.split("status_document", 1)[0], name
            assert "vault_needed" not in body, name

    def test_agent_restart_still_resets_failed_state(self):
        body = _gw_method("_agent_restart")
        assert body.index("reset-failed") < body.index('"restart"')

    def test_desktop_does_not_gate_agent_on_vault_open(self):
        desk = (ROOT / "ui/desktop.js").read_text(encoding="utf-8")
        assert "needsUnlock" not in desk
        assert "Unlock the vault to use Agent Zero." not in desk
        open_now = desk.split("function openAppNow", 1)[1].split("\n  function ", 1)[0]
        assert "if (!vaultOpen)" not in open_now
        assert "Vault locked / mid-lock" not in open_now
        poll = desk.split("function startChatAgentPoll", 1)[1].split("\n  function ", 1)[0]
        assert "vaultOpen" not in poll

    def test_overlay_ui_copy_is_in_sync(self):
        assert (ROOT / "ui/desktop.js").read_bytes() == (ROOT / "overlay/opt/stickllm/ui/desktop.js").read_bytes()


@pytest.fixture(scope="module")
def gateway():
    sys.path.insert(0, str(ROOT / "overlay/usr/local/lib"))
    loader = importlib.machinery.SourceFileLoader("stickllm_gateway_v0812_boot", str(GATEWAY))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestEphemeralSwitchSerialization:
    """Q4: Vault -> Ephemeral locks first, then starts A0 ephemeral; never races."""

    def _env(self, gateway, tmp_path, monkeypatch, *, prev, vault_open, a0_up):
        mode_file = tmp_path / "session-mode.json"
        mode_file.write_text(json.dumps({"mode": prev}), encoding="utf-8")
        monkeypatch.setattr(gateway, "SESSION_MODE_PATH", mode_file)
        monkeypatch.setattr(gateway, "RUN_DIR", tmp_path)
        state = {"vault_open": vault_open}
        monkeypatch.setattr(gateway, "vault_unlocked", lambda: state["vault_open"])
        monkeypatch.setattr(gateway, "_agent_http_ready", lambda port=5099: a0_up)
        monkeypatch.setattr(gateway.urllib.request, "urlopen",
                            lambda *a, **k: (_ for _ in ()).throw(OSError("no control")))
        monkeypatch.setattr(gateway.UI_OPEN, "publish_session_mode", lambda doc: None)
        monkeypatch.setattr(gateway.UI_OPEN, "publish_vault_locked", lambda doc: None)
        events: list[str] = []

        def control_call(action, params=None, timeout=20):
            if action == "vault_lock":
                events.append(f"lock:{json.dumps(params, sort_keys=True)}")
                state["vault_open"] = False
                return {"ok": True}
            return {"ok": True, "provider": "openai"}

        def run(cmd, *a, **k):
            if cmd and cmd[0] == "systemctl":
                events.append("systemctl:" + " ".join(cmd[1:]))
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        monkeypatch.setattr(gateway, "control_call", control_call)
        monkeypatch.setattr(gateway.subprocess, "run", run)
        return events

    def test_lock_completes_before_ephemeral_agent_start(self, gateway, tmp_path, monkeypatch):
        events = self._env(gateway, tmp_path, monkeypatch, prev="vault", vault_open=True, a0_up=True)
        res = gateway.set_session_mode("ephemeral")
        assert res["ok"] and res["mode"] == "ephemeral"
        lock = next(i for i, e in enumerate(events) if e.startswith("lock:"))
        restart = next(i for i, e in enumerate(events) if "restart" in e)
        assert lock < restart, events
        assert not any("try-restart" in e for e in events), events
        assert "systemctl:reset-failed stickllm-agent.service" in events[:restart + 1]
        assert res["agent_chats_remount"] is True

    def test_lock_does_not_halt_dockerd(self, gateway, tmp_path, monkeypatch):
        events = self._env(gateway, tmp_path, monkeypatch, prev="vault", vault_open=True, a0_up=True)
        gateway.set_session_mode("ephemeral")
        assert 'lock:{"keep_dockerd": true}' in events

    def test_agent_not_running_is_not_started_by_the_switch(self, gateway, tmp_path, monkeypatch):
        events = self._env(gateway, tmp_path, monkeypatch, prev="vault", vault_open=True, a0_up=False)
        gateway.set_session_mode("ephemeral")
        assert not [e for e in events if e.startswith("systemctl:")], events

    def test_switch_to_vault_still_try_restarts_for_chat_remount(self, gateway, tmp_path, monkeypatch):
        events = self._env(gateway, tmp_path, monkeypatch, prev="ephemeral", vault_open=True, a0_up=True)
        res = gateway.set_session_mode("vault")
        assert res["ok"]
        assert "systemctl:try-restart --no-block stickllm-agent.service" in events

    def test_vault_lock_keep_dockerd_plumbing(self):
        vault = (ROOT / "overlay/usr/local/bin/stickllm-vault").read_text(encoding="utf-8")
        stop = vault[vault.index("stop_vault_addons() {"): vault.index("drop_gateway_vault_view() {")]
        assert 'KEEP_DOCKERD:-0}" != 1' in stop
        lock = vault[vault.index("cmd_lock() {"): vault.index("clear_config_after_destroy() {")]
        assert "--keep-dockerd" in lock
        # Kept-warm dockerd must not turn a busy umount into a failed lock.
        assert lock.index("dockerd halt") < lock.index("lock failed: vault busy")
        control = (ROOT / "overlay/usr/local/bin/stickllm-control").read_text(encoding="utf-8")
        assert 'params.get("keep_dockerd")' in control


class TestStatusAndReadinessChecks:
    """Q6: atomic agent-status.json; no raw TCP :5099 readiness in the gateway."""

    def test_write_status_is_atomic(self, agent, tmp_path, monkeypatch):
        status = tmp_path / "run" / "agent-status.json"
        monkeypatch.setattr(agent, "STATUS_PATH", status)
        replaced: list[tuple[Path, Path]] = []
        real_replace = os.replace

        def spy(src, dst):
            assert json.loads(Path(src).read_text())["state"] == "starting"
            replaced.append((Path(src), Path(dst)))
            return real_replace(src, dst)

        monkeypatch.setattr(agent.os, "replace", spy)
        agent.write_status("starting", step=4)
        assert replaced and replaced[0][1] == status and replaced[0][0] != status
        assert json.loads(status.read_text()) == {"state": "starting", "step": 4}
        assert [p.name for p in status.parent.iterdir()] == [status.name]

    def test_write_status_failure_leaves_previous_document(self, agent, tmp_path, monkeypatch):
        status = tmp_path / "agent-status.json"
        status.write_text('{"state": "running"}\n')
        monkeypatch.setattr(agent, "STATUS_PATH", status)

        def boom(src, dst):
            raise OSError("disk full")

        monkeypatch.setattr(agent.os, "replace", boom)
        agent.write_status("error")
        assert json.loads(status.read_text()) == {"state": "running"}
        assert [p.name for p in tmp_path.iterdir()] == ["agent-status.json"]

    def test_gateway_has_no_raw_tcp_readiness_checks(self):
        gw = GATEWAY.read_text(encoding="utf-8")
        assert gw.count("_agent_port_open(") == 1, "only the helper definition may remain"
        for name in ("set_session_mode", "set_chat_store", "a0_speech"):
            body = gw.split(f"\ndef {name}(", 1)[1].split("\ndef ", 1)[0]
            assert "_agent_port_open" not in body, name
        assert "_agent_port_open" not in _gw_method("_agent_chat")


class TestSystemdUnits:
    LIMIT_KEYS = ("StartLimitIntervalSec", "StartLimitBurst", "StartLimitInterval")

    @staticmethod
    def _sections(path: Path) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        cur = ""
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line[0] in "#;":
                continue
            if line.startswith("[") and line.endswith("]"):
                cur = line[1:-1]
                out.setdefault(cur, [])
            else:
                out.setdefault(cur, []).append(line)
        return out

    def test_no_unit_has_start_limits_outside_unit_section(self):
        """systemd ignores them in [Service] ("Unknown key"), so units never give up."""
        bad = []
        for path in sorted(UNIT_DIR.rglob("*")):
            if not path.is_file() or path.suffix not in {".service", ".conf", ".socket", ".timer"}:
                continue
            for sec, lines in self._sections(path).items():
                if sec == "Unit":
                    continue
                for line in lines:
                    if line.split("=", 1)[0] in self.LIMIT_KEYS:
                        bad.append(f"{path.relative_to(ROOT)} [{sec}] {line}")
        assert not bad, bad

    def test_agent_unit_ordered_after_usb_claim(self):
        unit = self._sections(UNIT_DIR / "stickllm-agent.service")["Unit"]
        after = [ln for ln in unit if ln.startswith("After=")]
        assert any("stickllm-usb.service" in ln for ln in after)

    def test_agent_unit_does_not_respawn_after_a_clean_early_exit(self):
        """Q5: settings_missing / needs_install / no_ssd / smoke error all
        `exit 0`. Restart=always respawned each every 5 s, burned the start
        limit and parked the unit; on-failure leaves it inactive instead."""
        svc = self._sections(UNIT_DIR / "stickllm-agent.service")["Service"]
        assert "Restart=on-failure" in svc
        assert "Restart=always" not in svc
        sh = AGENT_SH.read_text(encoding="utf-8")
        body = sh[sh.index("cmd_run_container() {"): sh.index("cmd_run() {")]
        for state in ("settings_missing", "needs_install"):
            i = body.index(f"--state {state}")
            assert "exit 0" in body[i: i + 400], state

    def test_exp_engine_does_not_respawn_without_a_model(self):
        sec = self._sections(UNIT_DIR / "stickllm-exp-engine.service")
        svc = "\n".join(sec["Service"])
        assert "RestartPreventExitStatus=78" in svc
        assert "SuccessExitStatus=78" in svc
        serve = (ROOT / "overlay/usr/local/bin/stickllm-experimental-serve").read_text(encoding="utf-8")
        assert "EX_NO_MODEL = 78" in serve

    def test_exp_engine_serve_exits_78_without_a_model(self, monkeypatch):
        serve = ROOT / "overlay/usr/local/bin/stickllm-experimental-serve"
        loader = importlib.machinery.SourceFileLoader("stickllm_exp_serve_v0812", str(serve))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        monkeypatch.setattr(mod, "_load", lambda: object())
        monkeypatch.setattr(mod, "_plan", lambda m: {"ok": False, "no_model": True, "error": "none"})
        assert mod.main([]) == 78
        monkeypatch.setattr(mod, "_plan", lambda m: {"ok": False, "error": "boom"})
        assert mod.main([]) == 1


class TestSeedPerformance:
    def _seed(self, tmp_path: Path):
        seed = tmp_path / "seed"
        (seed / "image").mkdir(parents=True)
        for n in ("aaa", "bbb"):
            (seed / "overlay2" / n / "diff").mkdir(parents=True)
            (seed / "overlay2" / n / "link").write_text("x", encoding="utf-8")
        (seed / "overlay2" / "l").mkdir()
        (seed / "stickllm-docker.json").write_text(
            json.dumps({"format": 1, "config_digest": "sha256:a", "amd64_digest": "sha256:b"}),
            encoding="utf-8",
        )
        return seed

    def test_second_ensure_seeded_is_a_fast_noop_when_binds_exist(self, tmp_path, monkeypatch):
        a = _load("stickllm_agent_v0812_seed")
        seed = self._seed(tmp_path)
        root = tmp_path / "docker"
        (root / "image").mkdir(parents=True)
        monkeypatch.setattr(a, "SEED_DIR", seed)
        monkeypatch.setattr(a, "seed_ready", lambda: True)
        monkeypatch.setattr(a, "seed_matches_pin", lambda: True)
        mounts = "".join(f"x {(root / 'overlay2' / n / 'diff').as_posix()} ext4 ro 0 0\n" for n in ("aaa", "bbb"))
        _mounts(tmp_path, monkeypatch, mounts)
        monkeypatch.setattr(a, "seed_layers_executable", lambda *x, **k: pytest.fail("re-walked layers"))
        monkeypatch.setattr(a, "_bind_ro", lambda *x: pytest.fail("rebound"))
        res = a.ensure_seeded(root)
        assert res["ok"] and res["already_attached"] and res["mounts"] == 2

    def test_partial_attach_is_not_a_noop(self, tmp_path, monkeypatch):
        a = _load("stickllm_agent_v0812_seed2")
        seed = self._seed(tmp_path)
        root = tmp_path / "docker"
        monkeypatch.setattr(a, "SEED_DIR", seed)
        mounts = f"x {(root / 'overlay2' / 'aaa' / 'diff').as_posix()} ext4 ro 0 0\n"
        _mounts(tmp_path, monkeypatch, mounts)
        assert a.seed_binds_attached(root) == 0

    def _writable_root(self, tmp_path, monkeypatch, name, *, sentinel_ok, no_layers=False):
        a = _load(name)
        seed = self._seed(tmp_path)
        bash = seed / "overlay2" / "aaa" / "diff" / "usr" / "bin" / "bash"
        bash.parent.mkdir(parents=True)
        bash.write_text("#!/bin/sh\n")
        monkeypatch.setattr(a, "_layer_file_executable", lambda p: sentinel_ok)
        monkeypatch.setattr(a, "SEED_DIR", seed)
        monkeypatch.setattr(a, "seed_ready", lambda: True)
        monkeypatch.setattr(a, "seed_matches_pin", lambda: True)
        monkeypatch.setattr(a, "_bind_ro", lambda src, dst: dst.mkdir(parents=True, exist_ok=True))
        monkeypatch.setattr(a, "seed_binds_attached", lambda *x, **k: 0)
        if no_layers:
            # chmod of the writable root is only reachable with zero RO binds.
            for n in ("aaa", "bbb"):
                shutil.rmtree(seed / "overlay2" / n)
        calls: list = []
        monkeypatch.setattr(a, "chmod_overlay_exec", lambda p: calls.append(p) or 0)
        _mounts(tmp_path, monkeypatch, "")
        return a, calls

    def test_sentinel_ok_means_no_overlay_walk(self, tmp_path, monkeypatch):
        a, calls = self._writable_root(tmp_path, monkeypatch, "stickllm_agent_v0812_sent1", sentinel_ok=True, no_layers=True)
        sentinel_calls = []
        real = a.seed_layers_executable
        monkeypatch.setattr(a, "seed_layers_executable", lambda *x, **k: sentinel_calls.append(x) or real(*x, **k))
        a.ensure_seeded(tmp_path / "docker")
        assert calls == []
        assert sentinel_calls, "the sentinel check must run"

    def test_materialize_seed_skips_walk_when_sentinels_executable(self, tmp_path, monkeypatch):
        a, calls = self._writable_root(tmp_path, monkeypatch, "stickllm_agent_v0812_sent2", sentinel_ok=True)
        root = tmp_path / "mat"
        def fake_rsync(cmd, **k):
            shutil.copytree(a.SEED_DIR, root, dirs_exist_ok=True)
            return types.SimpleNamespace(returncode=0, stderr="")

        monkeypatch.setattr(a.subprocess, "run", fake_rsync)
        res = a.materialize_seed(root)
        assert res["ok"] and res["chmod_fixed"] == 0 and calls == []

    def test_walk_runs_only_when_a_sentinel_fails(self, tmp_path, monkeypatch):
        a, calls = self._writable_root(tmp_path, monkeypatch, "stickllm_agent_v0812_sent3", sentinel_ok=False, no_layers=True)
        # The seed itself is fine; only the writable data-root layers fail the sentinel.
        monkeypatch.setattr(a, "seed_layers_executable", lambda root=None: root is None)
        a.ensure_seeded(tmp_path / "docker")
        assert calls

    def test_chmod_skipped_when_layers_are_ro_binds(self, tmp_path, monkeypatch):
        a = _load("stickllm_agent_v0812_seed3")
        seed = self._seed(tmp_path)
        root = tmp_path / "docker"
        monkeypatch.setattr(a, "SEED_DIR", seed)
        monkeypatch.setattr(a, "seed_ready", lambda: True)
        monkeypatch.setattr(a, "seed_matches_pin", lambda: True)
        monkeypatch.setattr(a, "seed_layers_executable", lambda *x, **k: True)
        monkeypatch.setattr(a, "_bind_ro", lambda src, dst: dst.mkdir(parents=True, exist_ok=True))
        _mounts(tmp_path, monkeypatch, "")
        calls = []
        monkeypatch.setattr(a, "chmod_overlay_exec", lambda p: calls.append(p) or 0)
        res = a.ensure_seeded(root)
        assert res["ok"] and res["mounted"]
        assert calls == []
