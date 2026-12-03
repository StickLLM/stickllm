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


def test_wifi_apply_persists_to_vault_when_mounted():
    text = WIFI_APPLY.read_text(encoding="utf-8")
    assert 'VAULT="${STICKLLM_VAULT_MNT:-/var/lib/stickllm/vault}"' in text
    assert 'mountpoint -q "$VAULT"' in text
    assert '$VAULT/settings/network' in text
    assert 'install -m 600 "$tmpdir/${CONN_NAME}.nmconnection"' in text


def test_vault_unlock_defines_and_calls_sync_vault_wifi():
    text = VAULT_SCRIPT.read_text(encoding="utf-8")
    assert "sync_vault_wifi() {" in text
    m = re.search(r"start_agent_addon\(\)\s*\{(.*?)\n\}", text, re.S)
    assert m, "start_agent_addon() not found in stickllm-vault"
    assert "sync_vault_wifi" in m.group(1)
    assert "nmcli connection reload" in text
    assert "nmcli connection up stickllm-wifi" in text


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


def test_sync_vault_wifi_restore_and_backup_behavior(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")

    # Syntax-check all four modified shell scripts.
    for script in (WIFI_APPLY, VAULT_SCRIPT, ENTRYPOINT, BOOTSTATUS):
        res = subprocess.run([bash, "-n", _posix_path(bash, script)], capture_output=True, text=True)
        assert res.returncode == 0, f"bash -n failed for {script.name}: {res.stderr}"

    # Extract sync_vault_wifi() from stickllm-vault and exercise both directions.
    vault_txt = VAULT_SCRIPT.read_text(encoding="utf-8")
    m = re.search(r"(sync_vault_wifi\(\)\s*\{.*?\n\})", vault_txt, re.S)
    assert m, "could not extract sync_vault_wifi()"
    fn_src = m.group(1)

    vault_mnt = tmp_path / "vault"
    (vault_mnt / "settings" / "network").mkdir(parents=True)
    nm_dir = tmp_path / "nm"
    nm_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    nmcli_log = tmp_path / "nmcli.log"

    (fake_bin / "nmcli").write_text(
        f'#!/bin/sh\necho "nmcli $*" >> "{_posix_path(bash, nmcli_log)}"\nexit 0\n',
        encoding="utf-8",
    )
    (fake_bin / "systemctl").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "mountpoint").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "stickllm-lan-ip").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for name in ("nmcli", "systemctl", "mountpoint", "stickllm-lan-ip"):
        os.chmod(fake_bin / name, 0o755)

    sample_prof = "[connection]\nid=stickllm-wifi\n[wifi]\nssid=HomeNet\n"
    (vault_mnt / "settings" / "network" / "stickllm-wifi.nmconnection").write_text(
        sample_prof, encoding="utf-8"
    )

    harness = tmp_path / "run_restore.sh"
    harness.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
export PATH="{_posix_path(bash, fake_bin)}:$PATH"
MNT_POINT="{_posix_path(bash, vault_mnt)}"
export STICKLLM_NM_SYS_DIR="{_posix_path(bash, nm_dir)}"
export STICKLLM_DATA_MNT="{_posix_path(bash, data_dir)}"
export STICKLLM_RUN="{_posix_path(bash, tmp_path / 'run')}"
{fn_src}
sync_vault_wifi
""",
        encoding="utf-8",
    )
    res = subprocess.run([bash, _posix_path(bash, harness)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert (nm_dir / "stickllm-wifi.nmconnection").read_text(encoding="utf-8") == sample_prof
    assert (data_dir / "network" / "stickllm-wifi.nmconnection").read_text(encoding="utf-8") == sample_prof
    logged = nmcli_log.read_text(encoding="utf-8")
    assert "nmcli connection reload" in logged
    assert "nmcli connection up stickllm-wifi" in logged

    # Case 2: fresh live profile entered before unlock must NOT be clobbered,
    # and must back up into the vault when newer.
    newer_prof = "[connection]\nid=stickllm-wifi\n[wifi]\nssid=NewNet\n"
    live_file = nm_dir / "stickllm-wifi.nmconnection"
    live_file.write_text(newer_prof, encoding="utf-8")
    vault_file = vault_mnt / "settings" / "network" / "stickllm-wifi.nmconnection"
    os.utime(vault_file, (1_700_000_000, 1_700_000_000))
    os.utime(live_file, (1_700_000_100, 1_700_000_100))

    res2 = subprocess.run([bash, _posix_path(bash, harness)], capture_output=True, text=True)
    assert res2.returncode == 0, res2.stderr
    assert live_file.read_text(encoding="utf-8") == newer_prof
    assert vault_file.read_text(encoding="utf-8") == newer_prof
