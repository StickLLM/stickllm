"""VKEY2 (ISS-314): no key material on the plain DATA partition, and the
"Secure my vaults" wiring (control, gateway, Settings panel, self-test)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "overlay/usr/local/bin/stickllm-vault"
SETTINGS = ROOT / "overlay/usr/local/bin/stickllm-usb-settings"
CONTROL = ROOT / "overlay/usr/local/bin/stickllm-control"
GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"
MIGRATE = ROOT / "overlay/usr/local/lib/stickllm_vault_migrate.py"


def _fn(src: str, name: str) -> str:
    return src.split(f"{name}() {{", 1)[1].split("\n}\n", 1)[0]


def _code(text: str) -> str:
    """Shell source without comment lines."""
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def test_setup_creates_no_key_file_and_no_phrase_digest():
    vault = _code(VAULT.read_text(encoding="utf-8"))
    setup = _fn(vault, "cmd_setup")
    assert "vault.key" not in setup and "stick_keyfile_path" not in vault
    assert "openssl rand -out" not in setup
    assert "recovery.sha256" not in setup
    assert ".rec.key" not in setup, "the phrase key never lands in a file on DATA"
    assert 'luksAddKey --batch-mode "$blob" <(printf \'%s\' "$rec_key")' in setup
    assert 'write_recovery_escrow "$rec_key"' in setup


def test_grow_takes_the_passcode_only():
    grow = _fn(_code(VAULT.read_text(encoding="utf-8")), "cmd_grow")
    assert "keyfile" not in grow and "vault.key" not in grow
    assert 'die "grow needs the vault passcode (stdin); nothing changed"' in grow
    assert grow.index("read_pass_line pass") < grow.index('truncate -s "$new"'), \
        "refuse before the file is extended"


def test_unlock_paths_never_use_a_key_file():
    vault = _code(VAULT.read_text(encoding="utf-8"))
    for fn in ("cmd_unlock", "cmd_attach"):
        if f"{fn}() {{" in vault:
            body = _fn(vault, fn)
            assert "--key-file \"" not in body and "vault.key" not in body, fn
    boot = (ROOT / "overlay/usr/local/bin/stickllm-vault-boot").read_text(encoding="utf-8")
    assert "vault.key" not in boot and "cryptsetup" not in boot


def test_settings_init_never_adds_vault_key_or_a_temp_file():
    s = _code(SETTINGS.read_text(encoding="utf-8"))
    fn = _fn(s, "add_existing_key_slots")
    assert "vault.key" not in s and "stick_keyfile_path" not in s
    assert ".settings-rec" not in fn and "chmod" not in fn and "rm -f" not in fn
    assert '<(printf \'%s\' "$key")' in fn


@pytest.mark.skipif(sys.platform != "linux" or shutil.which("bash") is None, reason="runs the bash function")
@pytest.mark.parametrize("escrow,legacy,expect", [
    (True, True, "vault"),     # stored phrase key wins over the legacy digest
    (False, True, "legacy"),   # pre-0.8.27 main vault never stored the key
    (False, False, None),
])
def test_settings_init_slot_material(tmp_path, escrow, legacy, expect):
    s = SETTINGS.read_text(encoding="utf-8")
    fns = "vault_phrase_key() {" + _fn(s, "vault_phrase_key") + "\n}\n" + \
        "add_existing_key_slots() {" + _fn(s, "add_existing_key_slots") + "\n}\n"
    mnt, meta, data = tmp_path / "vault", tmp_path / "meta", tmp_path / "data"
    for d in (mnt, meta, data):
        d.mkdir()
    rk = hashlib.sha256(b"x").hexdigest()
    rs = hashlib.sha256(b"x\n").hexdigest()
    if escrow:
        (mnt / ".stickllm-keys").mkdir()
        (mnt / ".stickllm-keys/recovery.json").write_text(json.dumps({"version": 1, "key": rk}))
    if legacy:
        (meta / "recovery.sha256").write_text(rs + "\n")
    (data / "vault.key").write_bytes(b"\x01" * 64)
    log = tmp_path / "log"
    script = fns + f'''
findmnt() {{ return 0; }}
luks_pass() {{ local p="$1"; shift; printf 'ARGS %s\\n' "$*" >>"{log}"; printf 'KEY %s\\n' "$(cat "${{@: -1}}")" >>"{log}"; }}
VAULT_MNT="{mnt}"; META_DIR="{meta}"; DATA_MNT="{data}"
add_existing_key_slots "pw-not-logged" /dev/fake
'''
    subprocess.run(["bash", "-c", script], check=True)
    out = log.read_text() if log.exists() else ""
    keys = [ln[4:] for ln in out.splitlines() if ln.startswith("KEY ")]
    if expect is None:
        assert keys == []
    else:
        assert keys == [rk if expect == "vault" else rs]
    args = [ln for ln in out.splitlines() if ln.startswith("ARGS ")]
    assert all("vault.key" not in ln and rk not in ln and rs not in ln for ln in args), "key via pipe only"
    assert sorted(p.name for p in meta.iterdir()) == (["recovery.sha256"] if legacy else []), \
        "no temp file left on DATA"


def test_migrate_fresh_format_adds_no_key_file_slot():
    src = MIGRATE.read_text(encoding="utf-8")
    body = src.split("def _fresh_format(", 1)[1].split("\n    def ", 1)[0]
    assert "luksAddKey" not in body and "keyfile" not in body


def test_control_and_gateway_expose_secure_keys_with_stdin_passcode():
    ctl = CONTROL.read_text(encoding="utf-8")
    assert '"vault_secure_keys"' in ctl.split("VAULTS_ACTIONS = (", 1)[1].split(")", 1)[0]
    body = ctl.split("def vaults_action(", 1)[1].split("\ndef ", 1)[0]
    sec = body.split('if action == "vault_secure_keys":', 1)[1].split("if not vid:", 1)[0]
    assert '"secure-keys"' in sec and "[passcode]" in sec and "--confirm" in sec and "dry" in sec
    assert "--passcode" not in sec
    grow = ctl.split('if cmd == "grow":', 1)[1].split("if cmd ==", 1)[0]
    assert 'input=passcode + "\\n"' in grow and 'env["STICKLLM_VAULT_PASS_STDIN"] = "1"' in grow
    assert "STICKLLM_VAULT_PASS\"]" not in grow
    gw = GATEWAY.read_text(encoding="utf-8")
    assert '"vault_secure_keys"' in gw


def test_ui_secure_panel_and_grow_passcode_wired_and_mirrored():
    html = (ROOT / "ui/index.html").read_text(encoding="utf-8")
    js = (ROOT / "ui/app.js").read_text(encoding="utf-8")
    for el in ("securePanel", "skPass", "skCheck", "skGo", "skMsg", "growPass"):
        assert f'id="{el}"' in html, el
    assert '<details class="adv" id="securePanel" hidden>' in html, "hidden until offered"
    assert "skShowOffer(!!(res && res.secure_keys_offer))" in js
    assert 'control("vault_secure_keys", { passcode, dry_run: true })' in js
    assert 'control("vault_secure_keys", { passcode, confirm: "SECURE-KEYS" })' in js
    assert 'typeWord: "SECURE-KEYS"' in js
    assert 'control("vault_grow", { add_gb: gb, confirm: "GROW-VAULT", passcode })' in js
    assert 'hardenVaultPassFields($("#skPass"), $("#growPass"))' in js
    for name in ("app.js", "index.html"):
        assert (ROOT / "ui" / name).read_bytes() == (ROOT / "overlay/opt/stickllm/ui" / name).read_bytes()


def _selftest_runner():
    runner = ROOT / "tools/selftest/run-selftest.py"
    spec = importlib.util.spec_from_file_location("run_selftest_vkey2", runner)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(runner.parent))
    spec.loader.exec_module(mod)
    return mod


def test_selftest_vault_07_to_09():
    rs = _selftest_runner()
    checks = {c["id"]: c for c in rs.load_yaml(str(ROOT / "docs/NEW-STICK-SELFTEST.yaml"))["checks"]}
    c7 = checks["VAULT-07"]
    assert rs.skip_reason(c7) is None, "VAULT-07 runs automatically (read-only)"
    assert "cat " not in c7["cmd"] and "sudo" not in c7["cmd"], "names only, never contents"
    assert rs.skip_reason(checks["VAULT-08"]) and rs.skip_reason(checks["VAULT-09"])
    assert rs.judge("VAULT-07", 0, "VKEY2_DONE\n", "", {})[0] == "PASS"
    weak = "WEAK /mnt/stickllm-data/vault.key\nVKEY2_DONE\n"
    assert rs.judge("VAULT-07", 0, weak, "", {})[0] == "FAIL"
    assert rs.judge("VAULT-07", 0, "UNREADABLE\nVKEY2_DONE\n", "", {})[0] == "FAIL"
    assert rs.judge("VAULT-07", 0, "", "", {})[0] == "FAIL"


@pytest.mark.skipif(sys.platform != "linux" or shutil.which("bash") is None, reason="runs the check")
def test_selftest_vault_07_command_on_a_fake_data_dir(tmp_path):
    rs = _selftest_runner()
    c7 = {c["id"]: c for c in rs.load_yaml(str(ROOT / "docs/NEW-STICK-SELFTEST.yaml"))["checks"]}["VAULT-07"]
    cmd = c7["cmd"].replace("/mnt/stickllm-data", str(tmp_path))
    (tmp_path / "vault-meta").mkdir()
    out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout
    assert rs.judge("VAULT-07", 0, out, "", {})[0] == "PASS"
    (tmp_path / "vault.key").write_bytes(b"\x02" * 64)
    out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout
    assert rs.judge("VAULT-07", 0, out, "", {})[0] == "FAIL" and "\x02" not in out
