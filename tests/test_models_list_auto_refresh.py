"""ISS-148 / MR1: models list must refresh itself after vault unlock, SSD select/mount and setup.

Lab (v0.8.13): after unlocking and choosing the SSD the Models list was empty until
"Refresh models" ({fresh:true} -> gguf index invalidate) was clicked.
"""
import importlib.machinery
import importlib.util
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "overlay/usr/local/bin/stickllm-control"
APPS = [ROOT / "ui/app.js", ROOT / "overlay/opt/stickllm/ui/app.js"]


def _load_control(name):
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    loader = importlib.machinery.SourceFileLoader(name, str(CONTROL))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_app_js_copies_identical():
    assert APPS[0].read_text(encoding="utf-8") == APPS[1].read_text(encoding="utf-8")


def test_storage_actions_invalidate_gguf_index():
    ctrl = _load_control("stickllm_control_models_auto")
    for a in ("vault_unlock", "vault_mount", "mount_host_partition", "set_models_dir",
              "set_session_mode", "vault_attach", "vault_use", "vault_lock"):
        assert a in ctrl._GGUF_INVALIDATE_ACTIONS, a


def test_gguf_index_invalidated_after_action_not_only_before(tmp_path, monkeypatch):
    """A status poll mid-unlock re-fills the cache from the old mounts; it must not stick."""
    ctrl = _load_control("stickllm_control_models_auto2")
    models = tmp_path / "ssd-models"
    models.mkdir()
    monkeypatch.setattr(ctrl, "_gguf_search_roots", lambda: [models])
    ctrl.gguf_index_invalidate()

    def fake_action(action, params):
        assert ctrl.gguf_index()[models] == []  # concurrent status poll, mount not visible yet
        (models / "qwen.gguf").write_bytes(b"x")  # unlock/mount finishes
        return {"ok": True}

    monkeypatch.setattr(ctrl, "_handle_action", fake_action)
    for action in ("vault_unlock", "mount_host_partition", "set_models_dir"):
        (models / "qwen.gguf").unlink(missing_ok=True)
        ctrl.gguf_index_invalidate()
        assert ctrl.handle(action, {}) == {"ok": True}
        assert [p.name for p in ctrl.gguf_index()[models]] == ["qwen.gguf"], action

    # Non-storage actions keep the cache (no needless full walks).
    (models / "qwen.gguf").unlink()
    monkeypatch.setattr(ctrl, "_handle_action", lambda a, p: {"ok": True})
    ctrl.gguf_index_invalidate()
    ctrl.gguf_index()
    (models / "late.gguf").write_bytes(b"x")
    ctrl.handle("health", {})
    assert ctrl.gguf_index()[models] == []


def _between(s, a, b):
    i = s.index(a)
    return s[i:s.index(b, i)]


def test_ui_refreshes_models_fresh_on_unlock_mount_select_and_setup():
    for app in APPS:
        s = app.read_text(encoding="utf-8")
        chrome = _between(s, "const vaultChanged = !!open !== wasOpen;", "// The mode tabs follow the vault")
        assert "refreshModels({ fresh: true })" in chrome, app

        enter = _between(s, "async function enterVaultModeNow(opts) {", "function fmtBytes(")
        assert enter.index('setSessionMode("vault"') < enter.index("refreshModels({ fresh: true })"), app

        dismiss = _between(s, "function dismissSetupWizard() {", "/** Unstick create/unlock wizard")
        assert "refreshModels({ fresh: true })" in dismiss, app

        pick = _between(s, 'if (purpose === "models_dir" && kind !== "vault") {', "pickerPurpose = \"vault\";")
        assert "refreshModels({ fresh: true })" in pick, app

        mount = _between(s, 'confirm: "MOUNT-HOST",', "const mp = res.mount_path")
        assert "refreshModels({ fresh: true })" in mount, app

        wiz_mount = _between(s, 'control("mount_host_partition", { device: b.dataset.mount', "} catch (e) { showErr")
        assert "refreshModels({ fresh: true })" in wiz_mount, app

        stor = _between(s, 'control("set_models_dir", { path: wiz.modelsPath })', "if ($(\"#vaultPath\")) $(\"#vaultPath\").value = wiz.vaultPath;")
        assert "refreshModels({ fresh: true })" in stor, app

        starter = _between(s, "body.appendChild(statusEl);", "const m = starterModel();")
        assert "refreshModels({ fresh: true })" in starter, app

        # Opening the Models / Downloads tab never serves a stale list.
        for m in re.finditer(r'if \(sec === "models" \|\| sec === "downloads"\) refreshModels\((.*?)\)', s):
            assert m.group(1) == "{ fresh: true }", app
