"""Item 33: Recovery phrase panel in Settings and the VAULT-04/05 self-test checks."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_ui_recovery_panel_wired_and_mirrored():
    html = (ROOT / "ui/index.html").read_text(encoding="utf-8")
    js = (ROOT / "ui/app.js").read_text(encoding="utf-8")
    for el in ("recoveryPanel", "rcPhrase", "rcNew1", "rcNew2", "rcPass", "rcGo", "rcEnroll",
               "rcReset", "rcEnrollHint"):
        assert f'id="{el}"' in html, el
    assert 'control("vault_recover"' in js and 'control("vault_recovery_enroll"' in js
    assert 'control("vault_reset_phrase", { passcode, confirm: "NEW-PHRASE" })' in js
    assert "showRecoveryPhraseOnce(res.recovery_phrase" in js
    assert 'hardenVaultPassFields($("#rcPhrase")' in js
    assert "rcShowEnrollHint(!!(res && res.recovery_needs_phrase))" in js
    for name in ("app.js", "index.html"):
        assert (ROOT / "ui" / name).read_bytes() == (ROOT / "overlay/opt/stickllm/ui" / name).read_bytes()


def _selftest_runner():
    runner = ROOT / "tools/selftest/run-selftest.py"
    spec = importlib.util.spec_from_file_location("run_selftest_item33", runner)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(runner.parent))
    spec.loader.exec_module(mod)
    return mod


def test_selftest_vault_key_checks_are_listed_and_not_auto_run():
    rs = _selftest_runner()
    checks = {c["id"]: c for c in rs.load_yaml(str(ROOT / "docs/NEW-STICK-SELFTEST.yaml"))["checks"]}
    assert checks["VAULT-04"]["cmd"].endswith("verify-keys --no-secrets")
    assert "sudo" not in checks["VAULT-04"]["cmd"], "test-mode sudo is not widened"
    assert rs.skip_reason(checks["VAULT-04"]) and rs.skip_reason(checks["VAULT-05"])
    assert rs.skip_reason(checks["VAULT-06"])
    assert "PASSCODE" in checks["VAULT-05"]["cmd"] and "never type them" in checks["VAULT-05"]["cmd"]


def test_selftest_judges_verify_keys_output(tmp_path):
    pytest.importorskip("fcntl", reason="stickllm_vaults is Linux-only (fcntl)")
    spec = importlib.util.spec_from_file_location(
        "item33_unit", ROOT / "tests/test_vault_one_recovery_phrase.py")
    t = importlib.util.module_from_spec(spec)
    sys.modules["item33_unit"] = t
    spec.loader.exec_module(t)
    rs = _selftest_runner()
    vs, runner, tmp, _ = t.make_env(tmp_path)
    t.with_escrow(vs, runner, tmp)
    vs.add(str(tmp / "a"), 1, "a", "models", "ADD-VAULT", t.OLD)
    good = json.dumps(vs.verify_keys())
    assert rs.judge("VAULT-04", 0, good + "\n", "", {})[0] == "PASS"
    assert rs.judge("VAULT-05", 0, good + "\n", "", {})[0] == "FAIL", "05 needs the passcode too"
    assert rs.judge("VAULT-05", 0, json.dumps(vs.verify_keys(t.OLD, t.PHRASE)), "", {})[0] == "PASS"
    t.legacy_extra(vs, runner, tmp, "leg")
    assert rs.judge("VAULT-04", 1, json.dumps(vs.verify_keys()), "", {})[0] == "FAIL"
    runner.mounts.clear()
    assert rs.judge("VAULT-04", 1, json.dumps(vs.verify_keys()), "", {})[0] == "FAIL"
    assert rs.judge("VAULT-04", 1, "", "", {})[0] == "FAIL"
