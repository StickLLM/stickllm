"""v0.8.25 items 31/32: self-test judges (SUDO-06 allow-list, SUDO-09 via sudo -l, BOOT-03 build
version, BOOT-07 ordering cycles, BOOT-08 boot-to-UI time, KIOSK-07 white page)."""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools/selftest/run-selftest.py"
YAML = ROOT / "docs/NEW-STICK-SELFTEST.yaml"


@pytest.fixture(scope="module")
def rs():
    spec = importlib.util.spec_from_file_location("run_selftest_0825", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(RUNNER.parent))
    spec.loader.exec_module(mod)
    return mod


def _good_listing(rs, wrap=False):
    cmds = sorted(rs.SUDO_ALLOWED)
    body = ", ".join(cmds)
    if wrap:
        body = body.replace(", /usr/local", ",\n        /usr/local")
    return ("Matching Defaults entries for stickllm-test on stickllm:\n"
            "    env_reset, timestamp_timeout=0, logfile=/var/log/stickllm-sudo.log\n\n"
            "User stickllm-test may run the following commands on stickllm:\n"
            "    (root) NOPASSWD: " + body + "\n")


def test_sudo06_passes_only_the_allow_list(rs):
    assert rs.judge("SUDO-06", 0, _good_listing(rs), "", {})[0] == "PASS"
    assert rs.judge("SUDO-06", 0, _good_listing(rs, wrap=True), "", {})[0] == "PASS"


@pytest.mark.parametrize("extra", [
    "    (ALL : ALL) ALL\n",
    "    (root) ALL\n",
    "    (root) NOPASSWD: /bin/bash\n",
    "    (root) NOPASSWD: /usr/bin/systemctl restart sshd\n",
    "    (root) NOPASSWD: /usr/local/bin/stickllm-hotfix\n",
    "    (stickllm) NOPASSWD: /usr/local/sbin/stickllm-livepatch\n",
])
def test_sudo06_fails_on_all_or_anything_else(rs, extra):
    res, note = rs.judge("SUDO-06", 0, _good_listing(rs) + extra, "", {})
    assert res == "FAIL", note


def test_sudo06_fails_without_rule_list(rs):
    assert rs.judge("SUDO-06", 1, "User stickllm-test is not allowed to run sudo on stickllm.\n", "", {})[0] == "FAIL"
    assert rs.judge("SUDO-06", 1, "", "sudo: a password is required\n", {})[0] == "FAIL"


def test_runner_units_match_bootstrap(rs):
    boot = (ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap").read_text(encoding="utf-8")
    units = re.search(r"_units=\(([^)]*)\)", boot).group(1).split()
    assert tuple(units) == rs.SUDO_UNITS
    for verb in ("check", "install", "commit", "status"):
        assert f"/usr/local/bin/stickllm-updater {verb}" in boot


def test_sudo09_reads_sudo_l_not_root_only_file(rs):
    chk = next(c for c in rs.load_yaml(str(YAML))["checks"] if c["id"] == "SUDO-09")
    assert chk["cmd"].startswith("sudo -n -l") and "/etc/sudoers.d" not in chk["cmd"]
    assert rs.judge("SUDO-09", 0, "0\nrc=1\n", "", {})[0] == "PASS"
    assert rs.judge("SUDO-09", 0, "1\nrc=0\n", "", {})[0] == "FAIL"


def test_boot03_uses_build_version(rs, tmp_path):
    a = SimpleNamespace(expect_version="")
    (tmp_path / "EXPECTED_VERSION").write_text("0.8.25\n")
    assert rs.expected_version(a, str(tmp_path)) == "0.8.25"
    assert rs.expected_version(SimpleNamespace(expect_version="v1.2.3"), str(tmp_path)) == "1.2.3"
    repo_ver = rs.expected_version(a, str(RUNNER.parent))
    import json
    assert repo_ver == json.loads((ROOT / "overlay/opt/stickllm/ui/stickllm.json").read_text())["version"]
    assert rs.judge("BOOT-03", 0, "0.8.25\n", "", {"version": "0.8.25"})[0] == "PASS"
    assert rs.judge("BOOT-03", 0, "0.8.24\n", "", {"version": "0.8.25"})[0] == "FAIL"
    titles = {c["id"]: c["title"] for c in rs.load_yaml(str(YAML))["checks"]}
    assert "0.8.23" not in titles["BOOT-03"]
    build = (ROOT / "scripts/lib/docker-build-live.sh").read_text(encoding="utf-8")
    assert "EXPECTED_VERSION" in build


def test_boot07_ordering_cycles(rs):
    assert rs.judge("BOOT-07", 0, "0\nyes\n", "", {})[0] == "PASS"
    assert rs.judge("BOOT-07", 0, "2\nyes\n", "", {})[0] == "FAIL"
    assert rs.judge("BOOT-07", 0, "0\nno\n", "", {})[0] == "FAIL"
    assert rs.judge("BOOT-07", 0, "NOJOURNAL\nyes\n", "", {})[0] == "FAIL"


def test_boot08_boot_to_ui(rs):
    ok = "STICKLLM_KIOSK_T phase=ui-painted up=41.27 sw_gl=0\n"
    assert rs.judge("BOOT-08", 0, ok, "", {})[0] == "PASS"
    assert rs.judge("BOOT-08", 0, ok.replace("41.27", "73.90"), "", {})[0] == "FAIL"
    assert rs.judge("BOOT-08", 0, "NOPAINT\n", "", {})[0] == "FAIL"


def test_kiosk07_white_page(rs):
    assert rs.judge("KIOSK-07", 0, "0\n0\n", "", {})[0] == "PASS"
    assert rs.judge("KIOSK-07", 0, "3\n0\n", "", {})[0] == "FAIL"
    assert rs.judge("KIOSK-07", 0, "0\n1\n", "", {})[0] == "FAIL"
    assert rs.judge("KIOSK-07", 0, "NOLOG\n", "", {})[0] == "FAIL"


def test_yaml_has_new_checks_automated(rs):
    checks = {c["id"]: c for c in rs.load_yaml(str(YAML))["checks"]}
    for cid in ("BOOT-07", "BOOT-08", "KIOSK-07"):
        assert str(checks[cid]["automated"]).startswith("yes"), cid
    assert "ordering cycle" in checks["BOOT-07"]["cmd"]
    assert "phase=ui-painted" in checks["BOOT-08"]["cmd"]
    xfce = (ROOT / "overlay/usr/local/bin/stickllm-xfce-open").read_text(encoding="utf-8")
    gpu_re = re.search(r"^GPU_FAIL_RE='([^']*)'", xfce, re.M).group(1)
    assert gpu_re in checks["KIOSK-07"]["cmd"]


def test_vault_and_data_judges(rs):
    assert rs.judge("VAULT-01", 0, "VAULTS_OK\n", "", {})[0] == "PASS"
    assert rs.judge("VAULT-02", 0, "rc=1\n", "", {})[0] == "PASS"
    assert rs.judge("VAULT-02", 0, "/usr/local/bin/stickllm-vault\nrc=0\n", "", {})[0] == "FAIL"
    assert rs.judge("DATA-01", 0, "data=sda boot=sda tail_free_sectors=2014\n", "", {})[0] == "PASS"
    assert rs.judge("DATA-01", 0, "data=sdb boot=sda tail_free_sectors=0\n", "", {})[0] == "FAIL"
    assert rs.judge("DATA-01", 0, "data=sda boot=sda tail_free_sectors=900000000\n", "", {})[0] == "FAIL"
    assert rs.judge("DATA-01", 0, "", "", {})[0] == "FAIL"


def test_yaml_lists_vault_and_data_checks():
    text = YAML.read_text(encoding="utf-8")
    for cid in ("VAULT-01", "VAULT-02", "VAULT-03", "DATA-01"):
        assert f"- id: {cid}\n" in text
