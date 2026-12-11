"""ISS-097 / VS1+AZS1: vault create shrink + A0 Move-to-SSD free-space refuse."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "overlay/usr/local/bin/stickllm-vault"
CTL = ROOT / "overlay/usr/local/bin/stickllm-control"
AGENT = ROOT / "overlay/usr/local/lib/stickllm_agent.py"
APP = ROOT / "ui/app.js"


def _load_agent(name="stickllm_agent_v0810"):
    spec = importlib.util.spec_from_file_location(name, AGENT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_vault_setup_shrinks_instead_of_space_ok():
    s = VAULT.read_text(encoding="utf-8")
    chunk = s.split("cmd_setup()", 1)[1].split("cmd_grow()", 1)[0]
    assert "Shrinking vault create size" in chunk
    assert "SIZE_GB:" in chunk
    assert "usable vault" in chunk
    # No SPACE-OK confirm on shortage — shrink or refuse.
    assert 'confirm_phrase "SPACE-OK"' not in chunk
    # bash -n skipped when WSL/bash is unavailable on this Windows host.


def test_control_does_not_auto_inject_space_ok():
    src = CTL.read_text(encoding="utf-8")
    setup = src.split('if cmd == "setup":', 1)[1].split('if cmd == "grow":', 1)[0]
    assert 'SPACE-OK" if space_ok in ("", "SPACE-OK")' not in setup
    assert 'env.pop("STICKLLM_VAULT_CONFIRM_SPACE"' in setup
    assert "size_shrunk" in setup
    assert 'params.get("size_gb") or "32"' in setup


def test_vault_setup_control_timeout_iss098():
    """ISS-098 / VT1: gateway + control must wait long enough for LUKS create."""
    gw = (ROOT / "overlay/usr/local/bin/stickllm-gateway").read_text(encoding="utf-8")
    ctl = CTL.read_text(encoding="utf-8")
    assert '"vault_setup"' in gw
    assert "timeout = 1800" in gw.split('if path == "/api/control":', 1)[1].split(
        'if path == "/v1/chat/completions":', 1
    )[0]
    setup = ctl.split('if cmd == "setup":', 1)[1].split('if cmd == "grow":', 1)[0]
    # ISS-120: control kills the process group at 1740 s, just before the gateway's 1800 s.
    assert "_run_vault_setup_bounded([script,\"setup\",path,size_gb],env,1740,input_text=pass_lines)" in setup.replace(" ", "")


def test_ui_suggests_shrink_and_omits_space_ok():
    app = APP.read_text(encoding="utf-8")
    assert "function suggestVaultSizeGiB" in app
    assert "VAULT_DEFAULT_GIB = 32" in app
    create = app.split('$("#createVault").onclick', 1)[1].split('$("#growBtn").onclick', 1)[0]
    assert 'space_confirm: "SPACE-OK"' not in create
    assert "suggestVaultSizeGiB" in create
    wiz = app.split("const setupP = control(\"vault_setup\"", 1)[1].split(".then((r) => ({ kind: \"setup\", r }))", 1)[0]
    assert 'space_confirm: "SPACE-OK"' not in wiz
    assert "size_gb: String(sizeN)" in wiz
    assert "ssd_space_error" in app
    assert "Not enough SSD space" in app


def test_move_ssd_space_check_refuses_short(tmp_path, monkeypatch):
    a = _load_agent()
    ssd = tmp_path / "ssd" / "stickllm-docker"
    ssd.parent.mkdir(parents=True)
    monkeypatch.setattr(a, "move_ssd_need_bytes", lambda: 10 * 1024**3)
    monkeypatch.setattr(a, "free_bytes", lambda p: 2 * 1024**3)
    out = a.move_ssd_space_check(ssd)
    assert out["ok"] is False
    assert out["error"] == "insufficient_ssd_space"
    assert "Not enough free space" in out["message"]


def test_move_agent_root_ssd_refuses_before_materialize(tmp_path, monkeypatch):
    a = _load_agent("stickllm_agent_v0810_move")
    ssd = tmp_path / "ssd" / "stickllm-docker"
    ssd.parent.mkdir(parents=True)
    calls = []

    def fake_mat(root):
        calls.append(root)
        return {"ok": True, "copied": True}

    monkeypatch.setattr(a, "materialize_seed", fake_mat)
    monkeypatch.setattr(a, "docker_data_root", lambda use_env=False: ssd)
    monkeypatch.setattr(a, "usb_data_mounted", lambda *a, **k: False)
    monkeypatch.setattr(a, "write_move_status", lambda doc: None)
    monkeypatch.setattr(a, "read_move_status", lambda: {})
    monkeypatch.setattr(
        a,
        "move_ssd_space_check",
        lambda root: {
            "ok": False,
            "error": "insufficient_ssd_space",
            "message": "Not enough free space to move Agent Zero to the SSD (1.0 GiB free; need about 12.0 GiB).",
            "free_bytes": 1024**3,
            "need_bytes": 12 * 1024**3,
        },
    )
    res = a.move_agent_root("ssd")
    assert res["ok"] is False
    assert res["error"] == "insufficient_ssd_space"
    assert "Not enough free space" in res["message"]
    assert calls == []


def test_drive_status_gates_can_move_on_space(tmp_path, monkeypatch):
    a = _load_agent("stickllm_agent_v0810_drive")
    ssd = tmp_path / "ssd" / "stickllm-docker"
    (ssd / "image").mkdir(parents=True)
    monkeypatch.setattr(a, "docker_drive_pref", lambda: "usb")
    monkeypatch.setattr(a, "choose_docker_root", lambda **k: None)
    monkeypatch.setattr(a, "docker_data_root", lambda use_env=False: ssd)
    monkeypatch.setattr(a, "usb_data_mounted", lambda *a, **k: False)
    monkeypatch.setattr(a, "seed_ready", lambda: True)
    monkeypatch.setattr(a, "read_move_status", lambda: {})
    monkeypatch.setattr(
        a,
        "move_ssd_space_check",
        lambda root: {
            "ok": False,
            "message": "Not enough free space to move Agent Zero to the SSD.",
            "error": "insufficient_ssd_space",
            "free_bytes": 1,
            "need_bytes": 99,
        },
    )
    st = a.drive_status()
    assert st["can_move_to_ssd"] is False
    assert st["ssd_space_ok"] is False
    assert "Not enough free space" in st["ssd_space_error"]
