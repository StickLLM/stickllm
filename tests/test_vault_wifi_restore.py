"""Regression tests for vault-backed Wi-Fi persistence/restore (ISS-155)
and stickllm-agent-entrypoint $A0_PY SearXNG patch (ISS-156).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WIFI_APPLY = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-wifi-apply"
VAULT_SCRIPT = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-vault"
ENTRYPOINT = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-agent-entrypoint"
BOOTSTATUS = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-bootstatus"
NM_CONF = ROOT / "overlay" / "etc" / "NetworkManager" / "conf.d" / "stickllm-no-block.conf"


def _find_bash() -> str | None:
    for cand in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        shutil.which("bash"),
    ):
        if cand and Path(cand).is_file() and "WindowsApps" not in cand:
            return cand
    return None


def _posix_path(bash: str, p: Path) -> str:
    if os.name != "nt":
        return str(p)
    out = subprocess.check_output([bash, "-lc", f'cygpath -u "{p}"'], text=True).strip()
    return out


def test_wifi_apply_vault_or_ram_only_never_data():
    text = WIFI_APPLY.read_text(encoding="utf-8")
    assert 'VAULT="${STICKLLM_VAULT_MNT:-/var/lib/stickllm/vault}"' in text
    assert 'mountpoint -q "$VAULT"' in text
    assert '$VAULT/settings/network' in text
    assert 'PENDING_DIR="$RUN/wifi-pending"' in text
    # Credentials are never persisted on STICKLLM-DATA (only legacy copies are shredded).
    assert 'install -m 600 "$tmpdir/${CONN_NAME}.nmconnection" \\\n    "$DATA/network' not in text
    assert 'install -d -m 700 "$DATA/network"' not in text


def test_vault_sync_wifi_runs_on_every_mount_refresh():
    text = VAULT_SCRIPT.read_text(encoding="utf-8")
    assert "sync_vault_wifi() {" in text
    assert "purge_legacy_wifi_on_data() {" in text
    m = re.search(r"refresh_gateway_vault_view\(\)\s*\{(.*?)\n\}", text, re.S)
    assert m, "refresh_gateway_vault_view() not found in stickllm-vault"
    assert "sync_vault_wifi" in m.group(1)
    assert "nmcli connection reload" in text
    assert 'nmcli connection up "$id"' in text


def test_bootstatus_never_restores_wifi_from_data():
    text = BOOTSTATUS.read_text(encoding="utf-8")
    assert "/mnt/stickllm-data/network" not in text

def test_entrypoint_searxng_uses_a0_py_not_bare_python3():
    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert '"$A0_PY" - "$searx" <<\'PYSEARX\' || true' in text
    assert not re.search(r"^\s*python3\s+-\s+\"\$searx\"", text, re.M)


def test_entrypoint_downloads_numpy_before_uninstall_iss158():
    text = ENTRYPOINT.read_text(encoding="utf-8")
    dl_idx = text.find('pip download --no-deps --dest "$_np_wdir" "numpy>=2.0,<2.3"')
    un_idx = text.find("/opt/venv-a0/bin/pip uninstall -y numpy")
    assert dl_idx != -1, "pip download guard missing"
    assert un_idx != -1, "pip uninstall missing"
    assert dl_idx < un_idx, "must download numpy wheel BEFORE uninstalling existing numpy"
    assert '--no-index --find-links "$_np_wdir"' in text


def test_entrypoint_reinstalls_a_missing_numpy_iss158_selfheal():
    text = ENTRYPOINT.read_text(encoding="utf-8")
    probe = text.find('/opt/venv-a0/bin/python -c "import numpy" >/dev/null 2>&1')
    install = text.find('pip install --no-cache-dir --no-deps "numpy>=2.0,<2.3"')
    abi = text.find('python -c "import scipy.special"')
    assert probe != -1 and install != -1, "missing-numpy self-heal absent"
    assert probe < install < abi, "self-heal runs before the scipy ABI repair"
    block = text[probe:abi]
    assert "uninstall" not in block, "the missing-numpy path must never uninstall anything"
    assert "numpy missing and PyPI unreachable" in block, "offline case must be logged, not silent"


def test_nm_and_bootstatus_never_hijack_veth_iss157():
    nm_txt = NM_CONF.read_text(encoding="utf-8")
    assert "[keyfile]" in nm_txt
    for pat in ("interface-name:veth*", "interface-name:docker*", "interface-name:stickllm-a0", "interface-name:br-*"):
        assert pat in nm_txt

    bs_txt = BOOTSTATUS.read_text(encoding="utf-8")
    assert "is_physical_eth()" in bs_txt
    assert "veth*|docker*|br-*|virbr*|stickllm-*" in bs_txt
    assert 'is_physical_eth "$dev" || continue' in bs_txt
    assert 'nmcli connection up stickllm-ethernet ifname "$phys_eth"' in bs_txt
    # Never run unbounded "connection up stickllm-ethernet" without ifname
    assert not re.search(r"nmcli connection up stickllm-ethernet\s*>", bs_txt)


def _wifi_env(bash: str, tmp_path: Path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    nmcli_log = tmp_path / "nmcli.log"
    (fake_bin / "nmcli").write_text(
        f'#!/bin/sh\necho "nmcli $*" >> "{_posix_path(bash, nmcli_log)}"\nexit 0\n', encoding="utf-8"
    )
    (fake_bin / "systemctl").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "stickllm-lan-ip").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    # mountpoint -q <dir>: treated as a mount only when <dir>/.is-mount exists.
    (fake_bin / "mountpoint").write_text(
        '#!/bin/sh\nfor a; do p="$a"; done\n[ -e "$p/.is-mount" ]\n', encoding="utf-8"
    )
    for name in ("nmcli", "systemctl", "mountpoint", "stickllm-lan-ip"):
        os.chmod(fake_bin / name, 0o755)
    env = {
        "PATH": f"{_posix_path(bash, fake_bin)}:" + os.environ.get("PATH", ""),
        "STICKLLM_NM_SYS_DIR": _posix_path(bash, tmp_path / "nm"),
        "STICKLLM_DATA_MNT": _posix_path(bash, tmp_path / "data"),
        "STICKLLM_RUN": _posix_path(bash, tmp_path / "run"),
        "STICKLLM_VAULT_MNT": _posix_path(bash, tmp_path / "vault"),
    }
    (tmp_path / "nm").mkdir(exist_ok=True)
    (tmp_path / "data").mkdir(exist_ok=True)
    return env, nmcli_log


def _run_sync(bash: str, tmp_path: Path, env: dict) -> subprocess.CompletedProcess:
    vault_txt = VAULT_SCRIPT.read_text(encoding="utf-8")
    fns = []
    for name in ("sync_vault_wifi", "purge_legacy_wifi_on_data", "write_wifi_vault_state"):
        m = re.search(rf"({name}\(\)\s*\{{.*?\n\}})", vault_txt, re.S)
        assert m, f"could not extract {name}()"
        fns.append(m.group(1))
    harness = tmp_path / "run_sync.sh"
    harness.write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\n"
        f'MNT_POINT="{env["STICKLLM_VAULT_MNT"]}"\n' + "\n".join(fns) + "\nsync_vault_wifi\n",
        encoding="utf-8",
    )
    return subprocess.run(
        [bash, _posix_path(bash, harness)], capture_output=True, text=True, env={**os.environ, **env}
    )


def _run_apply(bash: str, env: dict, ssid: str, pw: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [bash, _posix_path(bash, WIFI_APPLY), ssid, pw],
        capture_output=True, text=True, env={**os.environ, **env},
    )


def _tree_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


def _profiles(root: Path) -> dict:
    """ssid -> profile path for every stickllm-wifi*.nmconnection under root."""
    out = {}
    for p in sorted(root.glob("stickllm-wifi*.nmconnection")) if root.exists() else []:
        m = re.search(r"^ssid=(.*)$", p.read_text(encoding="utf-8"), re.M)
        if m:
            out[m.group(1)] = p
    return out


def test_sync_vault_wifi_restore_and_backup_behavior(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    for script in (WIFI_APPLY, VAULT_SCRIPT, ENTRYPOINT, BOOTSTATUS):
        res = subprocess.run([bash, "-n", _posix_path(bash, script)], capture_output=True, text=True)
        assert res.returncode == 0, f"bash -n failed for {script.name}: {res.stderr}"

    env, nmcli_log = _wifi_env(bash, tmp_path)
    vault = tmp_path / "vault"
    (vault / "settings" / "network").mkdir(parents=True)
    (vault / ".is-mount").write_text("", encoding="utf-8")
    nm_dir, data_dir = tmp_path / "nm", tmp_path / "data"
    sample_prof = "[connection]\nid=stickllm-wifi\n[wifi]\nssid=HomeNet\n"
    vault_file = vault / "settings" / "network" / "stickllm-wifi.nmconnection"
    vault_file.write_text(sample_prof, encoding="utf-8")

    # Reflash: vault copy restores into NM; nothing is written to STICKLLM-DATA.
    res = _run_sync(bash, tmp_path, env)
    assert res.returncode == 0, res.stderr
    assert (nm_dir / "stickllm-wifi.nmconnection").read_text(encoding="utf-8") == sample_prof
    assert not _tree_files(data_dir / "network")
    logged = nmcli_log.read_text(encoding="utf-8")
    assert "nmcli connection reload" in logged
    assert "nmcli connection up stickllm-wifi" in logged

    # A profile entered earlier in the same boot is not clobbered and backs up newer.
    newer_prof = "[connection]\nid=stickllm-wifi\n[wifi]\nssid=NewNet\n"
    live_file = nm_dir / "stickllm-wifi.nmconnection"
    live_file.write_text(newer_prof, encoding="utf-8")
    os.utime(vault_file, (1_700_000_000, 1_700_000_000))
    os.utime(live_file, (1_700_000_100, 1_700_000_100))
    res2 = _run_sync(bash, tmp_path, env)
    assert res2.returncode == 0, res2.stderr
    assert live_file.read_text(encoding="utf-8") == newer_prof
    assert vault_file.read_text(encoding="utf-8") == newer_prof
    assert not _tree_files(data_dir / "network")
    assert "saved=1" in (tmp_path / "run" / "wifi-vault.state").read_text(encoding="utf-8")


def test_wifi_entered_before_vault_is_ram_only_then_moves_into_vault(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, _ = _wifi_env(bash, tmp_path)
    vault = tmp_path / "vault"          # no vault yet: not a mountpoint
    vault.mkdir()
    nm_dir, data_dir, run = tmp_path / "nm", tmp_path / "data", tmp_path / "run"
    data_dir.joinpath(".is-mount").write_text("", encoding="utf-8")

    res = _run_apply(bash, env, "HomeNet", "s3cret-pass")
    assert res.returncode == 0, res.stderr
    assert "stored=ram" in res.stdout
    pending = _profiles(run / "wifi-pending")["HomeNet"]
    assert pending.is_file() and "HomeNet" in pending.read_text(encoding="utf-8")
    assert "HomeNet" in _profiles(nm_dir)
    # Never on STICKLLM-DATA, never in the (not yet existing) vault.
    assert not _tree_files(data_dir / "network")
    assert not _tree_files(vault / "settings")
    for p in _tree_files(data_dir):
        assert "s3cret-pass" not in p.read_text(encoding="utf-8", errors="ignore")
    if os.name != "nt":
        assert (pending.stat().st_mode & 0o777) == 0o600
        assert ((run / "wifi-pending").stat().st_mode & 0o777) == 0o700

    # Vault is created/unlocked in the next step: pending moves into it, RAM copy is cleared.
    (vault / ".is-mount").write_text("", encoding="utf-8")
    res2 = _run_sync(bash, tmp_path, env)
    assert res2.returncode == 0, res2.stderr
    vfile = _profiles(vault / "settings" / "network")["HomeNet"]
    assert vfile.is_file() and "s3cret-pass" in vfile.read_text(encoding="utf-8")
    assert not pending.exists()
    assert not _tree_files(data_dir / "network")

    # Simulated reflash/reboot: RAM state gone, vault persists -> restored automatically.
    _profiles(nm_dir)["HomeNet"].unlink()
    res3 = _run_sync(bash, tmp_path, env)
    assert res3.returncode == 0, res3.stderr
    assert "s3cret-pass" in _profiles(nm_dir)["HomeNet"].read_text(encoding="utf-8")


def test_wifi_entered_with_unlocked_vault_saves_straight_into_vault(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, _ = _wifi_env(bash, tmp_path)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / ".is-mount").write_text("", encoding="utf-8")
    run = tmp_path / "run"
    res = _run_apply(bash, env, "OfficeNet", "pw-12345")
    assert res.returncode == 0, res.stderr
    assert "stored=vault" in res.stdout
    assert "OfficeNet" in _profiles(vault / "settings" / "network")
    assert not (run / "wifi-pending").exists()
    assert not _tree_files(tmp_path / "data" / "network")


def test_legacy_plaintext_wifi_on_data_is_migrated_and_removed(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, _ = _wifi_env(bash, tmp_path)
    vault = tmp_path / "vault"
    (vault / "settings").mkdir(parents=True)
    (vault / ".is-mount").write_text("", encoding="utf-8")
    legacy_dir = tmp_path / "data" / "network"
    legacy_dir.mkdir(parents=True)
    legacy = legacy_dir / "stickllm-wifi.nmconnection"
    legacy.write_text("[connection]\nid=stickllm-wifi\n[wifi]\nssid=OldNet\n", encoding="utf-8")
    res = _run_sync(bash, tmp_path, env)
    assert res.returncode == 0, res.stderr
    assert "OldNet" in (vault / "settings" / "network" / "stickllm-wifi.nmconnection").read_text(encoding="utf-8")
    assert "OldNet" in (tmp_path / "nm" / "stickllm-wifi.nmconnection").read_text(encoding="utf-8")
    assert not legacy.exists()

    # wifi-apply also scrubs legacy copies.
    legacy.write_text("[wifi]\nssid=OldNet\n", encoding="utf-8")
    assert _run_apply(bash, env, "N2", "pw-12345").returncode == 0
    assert not legacy.exists()

def test_state_says_unsaved_when_vault_has_no_wifi(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, _ = _wifi_env(bash, tmp_path)
    vault = tmp_path / "vault"
    (vault / "settings").mkdir(parents=True)
    (vault / ".is-mount").write_text("", encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    (run / "wifi-vault.state").write_text("saved=1\n", encoding="utf-8")  # stale from an earlier unlock
    res = _run_sync(bash, tmp_path, env)
    assert res.returncode == 0, res.stderr
    state = (run / "wifi-vault.state").read_text(encoding="utf-8")
    assert "saved=0" in state
    assert "ssid" not in state.lower() and "psk" not in state.lower()
    assert not (tmp_path / "nm" / "stickllm-wifi.nmconnection").exists()

    # The normal Wi-Fi entry then saves straight into the vault and flips the state.
    assert _run_apply(bash, env, "CafeNet", "pw-99999").returncode == 0
    assert "saved=1" in (run / "wifi-vault.state").read_text(encoding="utf-8")
    assert "CafeNet" in _profiles(vault / "settings" / "network")


def _load_ctl(monkeypatch):
    import importlib.machinery
    import importlib.util
    import sys
    import types

    if "fcntl" not in sys.modules:
        sys.modules["fcntl"] = types.ModuleType("fcntl")
    monkeypatch.setenv("STICKLLM_CATALOG", str(ROOT / "config/models/catalog.toml"))
    loader = importlib.machinery.SourceFileLoader("stickllm_control_wifi_vault", str(ROOT / "overlay/usr/local/bin/stickllm-control"))
    spec = importlib.util.spec_from_loader("stickllm_control_wifi_vault", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_net_info_reports_wifi_vault_saved(monkeypatch, tmp_path: Path):
    ctl = _load_ctl(monkeypatch)
    monkeypatch.setattr(ctl, "sh", lambda cmd, timeout=5: {"ok": True, "stdout": ""})
    monkeypatch.setattr(ctl, "ethernet_status", lambda: {"ok": False})
    monkeypatch.setattr(ctl, "RUN", tmp_path)
    assert ctl.net_info()["wifi_vault_saved"] is None
    (tmp_path / "wifi-vault.state").write_text("saved=0\nupdated=x\n", encoding="utf-8")
    assert ctl.net_info()["wifi_vault_saved"] is False
    (tmp_path / "wifi-vault.state").write_text("saved=1\nupdated=x\n", encoding="utf-8")
    assert ctl.net_info()["wifi_vault_saved"] is True


def test_ui_prompts_existing_wifi_section_only_when_offline_and_unsaved(tmp_path: Path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    src = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    m = re.search(r"(let wifiVaultPromptBusy = false;.*?\n\}\n)", src, re.S)
    assert m, "maybePromptWifiAfterUnlock not found"
    assert 'window.addEventListener("stickllm:vault-unlocked"' in src
    # Prompt style is the existing Settings > Network section, not a new dialog.
    assert 'openSettings("network")' in m.group(1)
    js = tmp_path / "t.js"
    js.write_text(
        "const calls=[];let nets=[];let opened=[];let toasts=[];\n"
        "global.setTimeout=(f)=>{f();return 0;};\n"
        "const control=async()=>({net:nets.shift()||nets.last||{}});\n"
        "const openSettings=(s)=>opened.push(s);const toast=(m)=>toasts.push(m);\n"
        + m.group(1)
        + "\n(async()=>{\n"
        "const run=async(seq)=>{nets=seq.slice();opened=[];toasts=[];await maybePromptWifiAfterUnlock();return opened.slice();};\n"
        "const out={};\n"
        "out.offline_unsaved=await run([{wifi_vault_saved:null},{wifi_vault_saved:false}]);\n"
        "out.offline_saved=await run([{wifi_vault_saved:true}]);\n"
        "out.has_ip=await run([{ip:'10.0.0.5',wifi_vault_saved:false}]);\n"
        "out.ethernet=await run([{ethernet_carrier:true,wifi_vault_saved:false}]);\n"
        "console.log(JSON.stringify(out));})();\n",
        encoding="utf-8",
    )
    res = subprocess.run([node, str(js)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    import json

    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out == {"offline_unsaved": ["network"], "offline_saved": [], "has_ip": [], "ethernet": []}

JOURNAL_PERSIST = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-journal-persist"
CONTROL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"
WIFI_SETUP = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-wifi-setup"
SECRET = "Zq9-test-PSK-7731"


def _all_text(root: Path) -> str:
    return "".join(p.read_text(encoding="utf-8", errors="ignore") for p in _tree_files(root))


def test_wifi_password_never_in_argv_iss166():
    ctl = CONTROL.read_text(encoding="utf-8")
    m = re.search(r"def wifi_connect\(.*?\n    r = sh\(cmd[^\n]*\n", ctl, re.S)
    assert m, "wifi_connect() not found"
    body = m.group(0)
    assert '"--pass-stdin"' in body and "input_text=stdin_text" in body
    assert "password or" not in body
    setup = WIFI_SETUP.read_text(encoding="utf-8")
    assert "--pass-stdin" in setup
    assert '"$APPLY" "$ssid" "$pass"' not in setup
    apply_txt = WIFI_APPLY.read_text(encoding="utf-8")
    assert 'password "$PASS"' not in apply_txt, "nmcli must not take the password in argv"


def test_wifi_apply_stdin_password_stays_off_data_and_argv(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, nmcli_log = _wifi_env(bash, tmp_path)
    res = subprocess.run(
        [bash, _posix_path(bash, WIFI_APPLY), "HomeNet", "--pass-stdin"],
        input=SECRET + "\n", capture_output=True, text=True, env={**os.environ, **env},
    )
    assert res.returncode == 0, res.stderr
    prof = _profiles(tmp_path / "nm")["HomeNet"].read_text(encoding="utf-8")
    assert f"psk={SECRET}" in prof and "ssid=HomeNet" in prof
    assert SECRET not in nmcli_log.read_text(encoding="utf-8")
    assert SECRET not in res.stdout and SECRET not in res.stderr
    assert not _tree_files(tmp_path / "data")
    assert SECRET not in _all_text(tmp_path / "run").replace(f"psk={SECRET}", "")


def test_boot_quarantine_moves_legacy_data_copy_to_ram_then_vault_iss166(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, nmcli_log = _wifi_env(bash, tmp_path)
    legacy = tmp_path / "data" / "network"
    legacy.mkdir(parents=True)
    prof = f"[connection]\nid=stickllm-wifi\n[wifi]\nssid=HomeNet\n[wifi-security]\npsk={SECRET}\n"
    (legacy / "stickllm-wifi.nmconnection").write_text(prof, encoding="utf-8")

    vault_txt = VAULT_SCRIPT.read_text(encoding="utf-8")
    m = re.search(r"(cmd_wifi_quarantine_legacy\(\)\s*\{.*?\n\})", vault_txt, re.S)
    assert m, "cmd_wifi_quarantine_legacy() not found"
    harness = tmp_path / "quarantine.sh"
    harness.write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\nneed_root() { :; }\n" + m.group(1) + "\ncmd_wifi_quarantine_legacy\n",
        encoding="utf-8",
    )
    res = subprocess.run([bash, _posix_path(bash, harness)], capture_output=True, text=True, env={**os.environ, **env})
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "quarantined"
    assert not _tree_files(tmp_path / "data"), "no plaintext may remain on STICKLLM-DATA after boot"
    assert (tmp_path / "run" / "wifi-pending" / "stickllm-wifi.nmconnection").is_file()
    assert (tmp_path / "nm" / "stickllm-wifi.nmconnection").is_file()
    assert "quarantined-legacy-data-copy" in (tmp_path / "run" / "vault-wifi-restore.log").read_text(encoding="utf-8")
    assert SECRET not in (tmp_path / "run" / "vault-wifi-restore.log").read_text(encoding="utf-8")

    vault = tmp_path / "vault"
    (vault / "settings" / "network").mkdir(parents=True)
    (vault / ".is-mount").write_text("", encoding="utf-8")
    res2 = _run_sync(bash, tmp_path, env)
    assert res2.returncode == 0, res2.stderr
    assert (vault / "settings" / "network" / "stickllm-wifi.nmconnection").read_text(encoding="utf-8") == prof
    assert not (tmp_path / "run" / "wifi-pending").exists()
    assert not _tree_files(tmp_path / "data")


def test_journal_persist_redacts_wifi_secrets_iss166(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    lines = (
        f"sudo: user : COMMAND=/usr/local/bin/stickllm-wifi-apply HomeNet {SECRET}\\n"
        f"nm: wifi-sec.psk={SECRET}\\n"
        f"cmd nmcli device wifi connect HomeNet password {SECRET} hidden yes\\n"
        "ordinary line stays\\n"
    )
    (fake_bin / "journalctl").write_text(f"#!/bin/sh\nprintf '{lines}'\n", encoding="utf-8")
    (fake_bin / "findmnt").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "dmesg").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for n in ("journalctl", "findmnt", "dmesg"):
        os.chmod(fake_bin / n, 0o755)
    data = tmp_path / "data"
    data.mkdir()
    env = {
        "PATH": f"{_posix_path(bash, fake_bin)}:" + os.environ.get("PATH", ""),
        "STICKLLM_DATA_MNT": _posix_path(bash, data),
    }
    res = subprocess.run([bash, _posix_path(bash, JOURNAL_PERSIST)], capture_output=True, text=True, env={**os.environ, **env})
    assert res.returncode == 0, res.stderr
    out = (data / "logs" / "journal-current.txt").read_text(encoding="utf-8")
    assert SECRET not in out
    assert "ordinary line stays" in out
    assert "[redacted]" in out or "[args redacted]" in out

def _nmcli_env(bash: str, tmp_path: Path, fail_ssids=()):
    """Fake nmcli: `connection up <id>` fails when that profile's ssid is in fail_ssids
    (a wrong password). `connection show --active` reports $ACTIVE_FILE content."""
    env, nmcli_log = _wifi_env(bash, tmp_path)
    fake_bin = tmp_path / "bin"
    active = tmp_path / "active"
    active.write_text("", encoding="utf-8")
    nm = _posix_path(bash, tmp_path / "nm")
    fails = "|".join(fail_ssids) or "__none__"
    (fake_bin / "nmcli").write_text(
        "#!/bin/bash\n"
        f'echo "nmcli $*" >> "{_posix_path(bash, nmcli_log)}"\n'
        'args=" $* "\n'
        'if [[ "$args" == *" show --active "* ]]; then cat "' + _posix_path(bash, active) + '"; exit 0; fi\n'
        'if [[ "$args" == *" connection up "* ]]; then\n'
        '  id="${*: -1}"\n'
        f'  if grep -qE "^ssid=({fails})$" "{nm}/$id.nmconnection" 2>/dev/null; then exit 4; fi\n'
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    os.chmod(fake_bin / "nmcli", 0o755)
    env["STICKLLM_WIFI_RETRY_SLEEP"] = "0"
    return env, nmcli_log, active


def _vault_ready(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / ".is-mount").write_text("", encoding="utf-8")
    return vault


def test_wifi_apply_multiple_ssids_keep_one_profile_each_iss168(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, _, _ = _nmcli_env(bash, tmp_path)
    vault = _vault_ready(tmp_path)
    vnet, nm = vault / "settings" / "network", tmp_path / "nm"
    assert _run_apply(bash, env, "HomeNet", "home-pass-1").returncode == 0
    assert _run_apply(bash, env, "OfficeNet", "office-pass-2").returncode == 0
    v = _profiles(vnet)
    assert set(v) == {"HomeNet", "OfficeNet"} and v["HomeNet"].name != v["OfficeNet"].name
    assert set(_profiles(nm)) == {"HomeNet", "OfficeNet"}
    assert "home-pass-1" in v["HomeNet"].read_text(encoding="utf-8")
    # Same SSID updates its profile in place; the other one is untouched.
    office_before = v["OfficeNet"].read_text(encoding="utf-8")
    assert _run_apply(bash, env, "HomeNet", "home-pass-NEW").returncode == 0
    v2 = _profiles(vnet)
    assert len(v2) == 2 and v2["HomeNet"].name == v["HomeNet"].name
    assert "home-pass-NEW" in v2["HomeNet"].read_text(encoding="utf-8")
    assert v2["OfficeNet"].read_text(encoding="utf-8") == office_before
    assert not _tree_files(tmp_path / "data" / "network")


def test_wifi_apply_failed_connect_keeps_old_profile_and_vault_iss169(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, nmcli_log, active = _nmcli_env(bash, tmp_path, fail_ssids=("HomeNet", "NewNet"))
    vault = _vault_ready(tmp_path)
    vnet, nm, run = vault / "settings" / "network", tmp_path / "nm", tmp_path / "run"
    # A working HomeNet is saved first (fake nmcli only fails while ssid is in fail_ssids,
    # so write it directly instead of through a successful apply).
    good = "[connection]\nid=stickllm-wifi-aaaaaaaaaaaa\nuuid=u\n[wifi]\nssid=HomeNet\n[wifi-security]\npsk=good-pass-1\n"
    vnet.mkdir(parents=True)
    for d in (vnet, nm):
        (d / "stickllm-wifi-aaaaaaaaaaaa.nmconnection").write_text(good, encoding="utf-8")
    active.write_text("stickllm-wifi-aaaaaaaaaaaa:802-11-wireless\n", encoding="utf-8")
    (run).mkdir(exist_ok=True)
    (run / "wifi.json").write_text("ssid=HomeNet\nupdated=x\n", encoding="utf-8")

    # 1) Wrong password for a NEW ssid: nothing saved, nothing removed, old network re-activated.
    res = _run_apply(bash, env, "NewNet", "wrong-pass-1")
    assert res.returncode != 0 and "FAIL" in res.stderr
    assert set(_profiles(vnet)) == {"HomeNet"}
    assert set(_profiles(nm)) == {"HomeNet"}
    assert _profiles(vnet)["HomeNet"].read_text(encoding="utf-8") == good
    assert not (run / "wifi-pending").exists()
    assert "ssid=HomeNet" in (run / "wifi.json").read_text(encoding="utf-8")
    assert "connection up stickllm-wifi-aaaaaaaaaaaa" in nmcli_log.read_text(encoding="utf-8")
    assert "wrong-pass-1" not in res.stdout + res.stderr + nmcli_log.read_text(encoding="utf-8")

    # 2) Wrong password for the SAME ssid: its previous good profile is restored, vault copy unchanged.
    res2 = _run_apply(bash, env, "HomeNet", "wrong-pass-2")
    assert res2.returncode != 0
    assert _profiles(nm)["HomeNet"].read_text(encoding="utf-8") == good
    assert _profiles(vnet)["HomeNet"].read_text(encoding="utf-8") == good
    assert set(_profiles(vnet)) == {"HomeNet"}


def test_wifi_apply_failed_first_connect_leaves_no_profile_anywhere_iss169(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, _, _ = _nmcli_env(bash, tmp_path, fail_ssids=("FirstNet",))
    res = _run_apply(bash, env, "FirstNet", "wrong-pass-3")
    assert res.returncode != 0
    assert not _profiles(tmp_path / "nm")
    assert not _tree_files(tmp_path / "run" / "wifi-pending")
    assert not _tree_files(tmp_path / "data")
    assert "wrong-pass-3" not in _all_text(tmp_path / "run") + res.stdout + res.stderr


def test_wifi_apply_rejects_invalid_wpa_passphrase_before_touching_anything_iss169(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, nmcli_log, _ = _nmcli_env(bash, tmp_path)
    vault = _vault_ready(tmp_path)
    for bad in ("short", "x" * 64, "y" * 70):
        res = _run_apply(bash, env, "AnyNet", bad)
        assert res.returncode == 2, (bad, res.stderr)
        assert not _profiles(tmp_path / "nm")
        assert not _tree_files(vault / "settings")
    assert not nmcli_log.exists() or "connection up" not in nmcli_log.read_text(encoding="utf-8")
    assert _run_apply(bash, env, "AnyNet", "g" * 64).returncode == 2
    assert _run_apply(bash, env, "AnyNet", "ab12" * 16).returncode == 0
    assert _run_apply(bash, env, "AnyNet2", "eightchr").returncode == 0


def test_sync_vault_wifi_restores_every_saved_network_and_keeps_live_iss168(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    env, nmcli_log, _ = _nmcli_env(bash, tmp_path)
    vault = _vault_ready(tmp_path)
    vnet, nm = vault / "settings" / "network", tmp_path / "nm"
    vnet.mkdir(parents=True)
    mk = lambda name, ssid, psk: f"[connection]\nid={name}\n[wifi]\nssid={ssid}\n[wifi-security]\npsk={psk}\n"
    (vnet / "stickllm-wifi.nmconnection").write_text(mk("stickllm-wifi", "OldNet", "old-pass-11"), encoding="utf-8")
    (vnet / "stickllm-wifi-bbbbbbbbbbbb.nmconnection").write_text(mk("stickllm-wifi-bbbbbbbbbbbb", "WorkNet", "work-pass-22"), encoding="utf-8")
    # A different profile already live this boot must not be overwritten by the vault copy.
    live_work = mk("stickllm-wifi-bbbbbbbbbbbb", "WorkNet", "live-pass-33")
    (nm / "stickllm-wifi-bbbbbbbbbbbb.nmconnection").write_text(live_work, encoding="utf-8")
    os.utime(vnet / "stickllm-wifi-bbbbbbbbbbbb.nmconnection", (1_700_000_100, 1_700_000_100))
    os.utime(nm / "stickllm-wifi-bbbbbbbbbbbb.nmconnection", (1_700_000_000, 1_700_000_000))
    res = _run_sync(bash, tmp_path, env)
    assert res.returncode == 0, res.stderr
    assert "OldNet" in _profiles(nm)
    assert (nm / "stickllm-wifi-bbbbbbbbbbbb.nmconnection").read_text(encoding="utf-8") == live_work
    assert "saved=1" in (tmp_path / "run" / "wifi-vault.state").read_text(encoding="utf-8")
    assert "connection up stickllm-wifi" in nmcli_log.read_text(encoding="utf-8")
    assert not _tree_files(tmp_path / "data" / "network")


def test_bootstatus_tries_every_saved_wifi_profile_iss168():
    text = BOOTSTATUS.read_text(encoding="utf-8")
    assert 'stickllm-wifi-*' in text and 'nmcli connection up "$_wid"' in text