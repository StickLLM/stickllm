"""ISS-147: Setup Wizard must read find-vault's { best, candidates } schema."""
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPS = [ROOT / "ui/app.js", ROOT / "overlay/opt/stickllm/ui/app.js"]
LEGACY_ONLY = "found.vaults || found.hits || found.paths"


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_ui_and_overlay_app_js_are_identical():
    assert _src(APPS[0]) == _src(APPS[1])


def test_find_vault_backend_schema_is_best_and_candidates():
    s = (ROOT / "overlay/usr/local/bin/stickllm-vault").read_text(encoding="utf-8")
    body = s.split("cmd_find_vault()", 1)[1].split("cmd_use()", 1)[0]
    assert '"best": best' in body and '"candidates": ranked' in body
    for legacy in ('"hits"', '"vaults"', '"exists"', '"paths"'):
        assert legacy not in body, "schema changed: update vaultFindList and this test"


def test_every_vault_find_caller_uses_the_schema_helpers_or_best_candidates():
    for app in APPS:
        s = _src(app)
        assert "function vaultFindList(found)" in s
        assert "function vaultFindMatch(found, dirs)" in s
        assert LEGACY_ONLY not in s.replace("for (const k of", ""), app
        calls = [m.start() for m in re.finditer(r'control\("vault_find"[,)]', s)]
        assert len(calls) == 6, "new vault_find caller: audit it for { best, candidates }"
        for pos in calls:
            window = s[pos:pos + 1800]
            assert re.search(r"vaultFind(List|Match)\(|\.candidates|\.best\b", window), (
                f"{app}: vault_find caller at char {pos} ignores best/candidates"
            )


def test_wizard_steps_and_boot_probe_use_the_helpers():
    for app in APPS:
        s = _src(app)
        probe = s.split("async function probeBootVault() {", 1)[1].split("/** Prior vault found but locked", 1)[0]
        assert 'control("vault_find", {})' in probe and "vaultFindMatch(found" in probe
        stor = s.split('wiz.vaultPath = ($("#wizVault")?.value', 1)[1].split("if (step === STEP_RECOVERY) {", 1)[0]
        assert "vaultFindMatch(found, [wiz.vaultPath])" in stor
        assert 'wiz.vaultMode = hit ? "unlock" : "create"' in stor
        vault = s.split('control("vault_find", { path })', 1)[1][:300]
        assert "vaultFindMatch(found, [path])" in vault


def test_node_behaviour_for_nink_ssd_payload():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node not installed")
    r = subprocess.run([node, str(ROOT / "tests/vault_find_schema.test.js")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("ok ") == 2
