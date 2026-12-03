"""ISS-091 / ISS-125 (PM2, RM1): Public | Vault | Ephemeral selector, backend enforcement, remote switch."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay/usr/local/bin"
LIB = ROOT / "overlay/usr/local/lib"
UI = ROOT / "ui"
sys.path.insert(0, str(LIB))


def _load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def agent():
    return _load(LIB / "stickllm_agent.py", "stickllm_agent_iss091")


@pytest.fixture(scope="module")
def control():
    import types

    for name in ("fcntl", "pwd", "grp"):
        if name not in sys.modules:
            try:
                __import__(name)
            except ImportError:
                sys.modules[name] = types.ModuleType(name)
    return _load(BIN / "stickllm-control", "stickllm_control_iss091")


@pytest.fixture(scope="module")
def gateway():
    return _load(BIN / "stickllm-gateway", "stickllm_gateway_iss091")


def _set_mode(tmp_path, monkeypatch, mode: str) -> Path:
    p = tmp_path / "session-mode.json"
    p.write_text(json.dumps({"mode": mode}), encoding="utf-8")
    monkeypatch.setenv("STICKLLM_SESSION_MODE_PATH", str(p))
    return p


# ---- A0 proxy: cloud key writes / validation blocked outside Public -------------------


@pytest.mark.parametrize("mode", ["ephemeral", "vault"])
def test_agent_blocks_cloud_key_provider_and_validation(agent, tmp_path, monkeypatch, mode):
    _set_mode(tmp_path, monkeypatch, mode)
    blocked = "cloud_blocked_in_mode"
    key_body = json.dumps({"settings": {"chat_model_api_key": "sk-test-1234567890"}}).encode()
    assert agent.agent_request_denied("POST", "/api/settings_set", key_body) == blocked
    assert agent.agent_request_denied("POST", "/settings_set", key_body) == blocked
    prov = json.dumps({"chat_model_provider": "openai"}).encode()
    assert agent.agent_request_denied("POST", "/api/settings_set", prov) == blocked
    base = json.dumps({"util_model_api_base": "https://api.openai.com/v1"}).encode()
    assert agent.agent_request_denied("POST", "/api/settings_set", base) == blocked
    nested = json.dumps({"settings": {"api_keys": {"openai": "sk-abcdefghij"}}}).encode()
    assert agent.agent_request_denied("POST", "/api/settings_set", nested) == blocked
    for path in ("/api/test_model", "/api/validate_api_key", "/api/plugins/x/test_connection"):
        assert agent.agent_request_denied("POST", path, b"{}") == blocked
    # %2e / double-slash tricks normalise first
    assert agent.agent_request_denied("POST", "//api/%2e/settings_set", key_body) == blocked


@pytest.mark.parametrize("mode", ["ephemeral", "vault"])
def test_agent_still_allows_local_settings_and_reads(agent, tmp_path, monkeypatch, mode):
    _set_mode(tmp_path, monkeypatch, mode)
    local = json.dumps(
        {
            "chat_model_provider": "llama_cpp",
            "chat_model_api_base": "http://172.30.0.1:8080/v1",
            "chat_model_api_key": "************",
            "embed_model_provider": "huggingface",
            "chat_model_ctx_length": 8192,
        }
    ).encode()
    assert agent.agent_request_denied("POST", "/api/settings_set", local) == ""
    assert agent.agent_request_denied("GET", "/api/settings_get", None) == ""
    assert agent.agent_request_denied("GET", "/api/test_model", None) == ""


def test_agent_allows_cloud_settings_in_public(agent, tmp_path, monkeypatch):
    _set_mode(tmp_path, monkeypatch, "public")
    body = json.dumps({"chat_model_provider": "openai", "chat_model_api_key": "sk-test-1234567890"}).encode()
    assert agent.agent_request_denied("POST", "/api/settings_set", body) == ""
    assert agent.agent_request_denied("POST", "/api/test_model", b"{}") == ""


def test_agent_blocks_when_session_mode_file_missing(agent, tmp_path, monkeypatch):
    monkeypatch.setenv("STICKLLM_SESSION_MODE_PATH", str(tmp_path / "missing.json"))
    body = json.dumps({"chat_model_api_key": "sk-test-1234567890"}).encode()
    assert agent.agent_request_denied("POST", "/api/settings_set", body) == "cloud_blocked_in_mode"


def test_gateway_maps_cloud_denial_to_cloud_error(gateway):
    body = gateway._agent_denied_body("cloud_blocked_in_mode", "x")
    assert body["error"] == "cloud_blocked_in_mode" and body["ok"] is False
    assert gateway._agent_denied_body("plugins_locked", "x")["error"] == "plugins_locked"
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert src.count("_agent_denied_body(") >= 3


# ---- control: cloud_config_* gated by mode, even with the local engine down ---------------


def _control_cfg(control, tmp_path, monkeypatch, mode: str):
    mode_file = tmp_path / "session-mode.json"
    mode_file.write_text(json.dumps({"mode": mode}), encoding="utf-8")
    monkeypatch.setattr(control, "SESSION_MODE_PATH", mode_file)
    monkeypatch.setenv("STICKLLM_CLOUD_CONFIG", str(tmp_path / "cloud-config.json"))
    return mode_file


@pytest.mark.parametrize("mode", ["ephemeral", "vault"])
def test_control_cloud_config_blocked_outside_public(control, tmp_path, monkeypatch, mode):
    _control_cfg(control, tmp_path, monkeypatch, mode)
    res = control.handle("cloud_config_set", {"provider": "openai", "api_key": "sk-test-1234567890"})
    assert res["ok"] is False and res["error"] == "cloud_blocked_in_mode"
    assert control.handle("cloud_config_validate", {})["error"] == "cloud_blocked_in_mode"
    got = control.handle("cloud_config_get", {})
    assert got["allowed"] is False and got["provider"] == "" and "api_key" not in got
    assert not (tmp_path / "cloud-config.json").exists()


def _central_store(control, tmp_path, monkeypatch):
    import stickllm_keystore as ks

    store = ks.KeyStore(tmp_path / "settings-secrets", tmp_path / "vault-secrets")
    monkeypatch.setattr(control, "central_keystore", lambda: store)
    monkeypatch.setattr(control, "keys_push_runtime", lambda mode=None: {"ok": True})
    return store


def test_control_cloud_config_public_roundtrip_preserves_key(control, tmp_path, monkeypatch):
    mode_file = _control_cfg(control, tmp_path, monkeypatch, "public")
    store = _central_store(control, tmp_path, monkeypatch)
    res = control.handle("cloud_config_set", {"provider": "openai", "model": "gpt-x", "api_key": "sk-test-1234567890"})
    assert res["ok"] and res["key_present"] and "sk-test" not in json.dumps(res)
    got = control.handle("cloud_config_get", {})
    assert got["allowed"] and got["provider"] == "openai" and got["key_present"]
    assert "sk-test" not in json.dumps(got)
    assert control.handle("cloud_config_validate", {})["ok"] is True
    cfg_path = tmp_path / "cloud-config.json"
    # the key lives only in the central store, never in cloud-config.json
    assert "api_key" not in json.loads(cfg_path.read_text())
    assert "sk-test" not in cfg_path.read_text()
    assert store.get("openai") == "sk-test-1234567890"
    # leaving Public keeps the saved key but hides provider/model
    mode_file.write_text(json.dumps({"mode": "vault"}), encoding="utf-8")
    hidden = control.handle("cloud_config_get", {})
    assert hidden["key_present"] is True and hidden["provider"] == "" and hidden["allowed"] is False
    assert store.get("openai") == "sk-test-1234567890"
    mode_file.write_text(json.dumps({"mode": "public"}), encoding="utf-8")
    again = control.handle("cloud_config_get", {})
    assert again["provider"] == "openai" and again["key_present"]
    # switching provider without a key does not erase the other provider's key
    control.handle("cloud_config_set", {"provider": "anthropic"})
    assert store.get("openai") == "sk-test-1234567890"
    assert control.handle("cloud_config_get", {})["key_present"] is False


def test_control_cloud_config_migrates_legacy_plaintext_key(control, tmp_path, monkeypatch):
    _control_cfg(control, tmp_path, monkeypatch, "public")
    store = _central_store(control, tmp_path, monkeypatch)
    cfg_path = tmp_path / "cloud-config.json"
    cfg_path.write_text(json.dumps({"provider": "openai", "api_key": "sk-legacy-1234567890"}), encoding="utf-8")
    assert control.handle("cloud_config_get", {})["key_present"] is True
    control.handle("cloud_config_set", {"provider": "openai", "model": "m"})
    assert store.get("openai") == "sk-legacy-1234567890"
    assert "sk-legacy" not in cfg_path.read_text()

def test_control_cloud_config_rejects_unknown_provider(control, tmp_path, monkeypatch):
    _control_cfg(control, tmp_path, monkeypatch, "public")
    res = control.handle("cloud_config_set", {"provider": "not-a-provider"})
    assert res["ok"] is False and res["error"] == "unknown_provider"


# ---- gateway: canonical mode, vault_locked, event publish, direct chat stays local -------


def _gateway_env(gateway, tmp_path, monkeypatch, prev: str, vault_open: bool):
    mode_file = tmp_path / "session-mode.json"
    mode_file.write_text(json.dumps({"mode": prev}), encoding="utf-8")
    monkeypatch.setattr(gateway, "SESSION_MODE_PATH", mode_file)
    monkeypatch.setattr(gateway, "RUN_DIR", tmp_path)
    monkeypatch.setattr(gateway, "vault_unlocked", lambda: vault_open)
    monkeypatch.setattr(gateway, "_agent_port_open", lambda port: False)
    monkeypatch.setattr(gateway, "_agent_http_ready", lambda port=5099: False)
    monkeypatch.setattr(gateway.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(gateway.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no control")))
    monkeypatch.setattr(gateway, "control_call", lambda action, params=None, timeout=20: {"ok": True, "provider": "openai"})
    events = []
    monkeypatch.setattr(gateway.UI_OPEN, "publish_session_mode", lambda doc: events.append(dict(doc)))
    return mode_file, events


def test_gateway_vault_locked_is_rejected_and_mode_unchanged(gateway, tmp_path, monkeypatch):
    mode_file, events = _gateway_env(gateway, tmp_path, monkeypatch, "ephemeral", vault_open=False)
    res = gateway.set_session_mode("vault")
    assert res["ok"] is False and res["error"] == "vault_locked" and res["mode"] == "ephemeral"
    assert json.loads(mode_file.read_text())["mode"] == "ephemeral"
    assert events == []


def test_gateway_entering_public_returns_effective_mode_fresh_chat_and_publishes(gateway, tmp_path, monkeypatch):
    mode_file, events = _gateway_env(gateway, tmp_path, monkeypatch, "ephemeral", vault_open=False)
    res = gateway.set_session_mode("public")
    assert res["ok"] and res["mode"] == "public" and res["fresh_chat"] is True
    assert res["cloud_allowed"] is True and res["provider"] == "openai"
    assert re.fullmatch(r"[0-9a-f]{16}", res["chat_id"])
    assert "a0_context_id" in res and "a0_restarting" in res
    saved = json.loads(mode_file.read_text())
    assert saved["mode"] == "public" and saved["chat_id"] == res["chat_id"]
    assert len(events) == 1 and events[0]["mode"] == "public"


def test_gateway_leaving_public_is_fresh_and_local_provider(gateway, tmp_path, monkeypatch):
    _, events = _gateway_env(gateway, tmp_path, monkeypatch, "public", vault_open=True)
    res = gateway.set_session_mode("vault")
    assert res["ok"] and res["mode"] == "vault" and res["fresh_chat"] is True
    assert res["cloud_allowed"] is False and res["provider"] == "local"
    assert events and events[0]["mode"] == "vault"


def test_gateway_same_mode_is_idempotent_no_event(gateway, tmp_path, monkeypatch):
    _, events = _gateway_env(gateway, tmp_path, monkeypatch, "ephemeral", vault_open=False)
    res = gateway.set_session_mode("ephemeral")
    assert res["ok"] and res["unchanged"] is True and res["mode"] == "ephemeral"
    assert events == []


def test_session_mode_event_reaches_sse_stream_shape(gateway):
    bus = gateway._UiOpenBus()
    ev = bus.publish_session_mode(
        {"mode": "public", "fresh_chat": True, "chat_id": "abc", "cloud_allowed": True, "provider": "openai"}
    )
    assert ev["kind"] == "session_mode" and ev["target"] == "" and ev["seq"] == 1
    assert bus.wait_after(0, timeout=0.1)["mode"] == "public"
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert 'elif kind == "session_mode":' in src


def test_gateway_cloud_config_routes_gate_on_public_and_post_returns_409_for_vault_lock():
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert 'if path == "/api/cloud-config":' in src
    block = src[src.index('if path in ("/api/cloud-config", "/api/cloud-config/validate"):'):]
    block = block[: block.index('if path == "/api/web-mode":')]
    assert 'get_session_mode() != "public"' in block and "cloud_blocked_in_mode" in block and "403" in block
    assert '409 if result.get("error") == "vault_locked"' in src


def test_direct_chat_never_routes_to_cloud_or_reads_keys():
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    start = src.index('if path != "/api/chat":')
    chat = src[start : start + 20000]
    for needle in ("CLOUD_KEYS_SIDECAR", "cloud-keys.json", "cloud-config.json", "cloud_config", "openai.com", "anthropic.com"):
        assert needle not in chat
    assert "http_json_llama(LLAMA" in src


# ---- Remote switching: mux allowlist + Noise stick_event --------------------------------


def test_mux_allows_session_mode_and_direct_chat_but_not_cloud_config():
    from sticklink.app_mux_bridge import path_allowed

    assert path_allowed("/api/session-mode")
    assert path_allowed("/api/keys")  # write-only for remote clients (ISS-127)
    assert path_allowed("/api/chat")
    assert path_allowed("/api/chat/stop")
    assert path_allowed("/api/chat/status")
    assert path_allowed("/api/chats")
    assert not path_allowed("/api/cloud-config")
    assert not path_allowed("/api/system")
    assert not path_allowed("/api/control")


def test_peer_session_mode_watcher_emits_stick_event_on_change(tmp_path):
    src = (LIB / "sticklink" / "methodc_peer.py").read_text(encoding="utf-8")
    start = src.index("class SessionModeWatcher")
    end = src.index("def kiosk_join_url", start)
    ns = {"json": json, "os": __import__("os"), "Path": Path}
    exec("from __future__ import annotations\n" + src[start:end], ns)  # noqa: S102
    p = tmp_path / "session-mode.json"
    p.write_text(json.dumps({"mode": "ephemeral", "updated": 1}), encoding="utf-8")
    w = ns["SessionModeWatcher"](p)
    assert w.poll() is None  # baseline
    assert w.poll() is None  # unchanged
    p.write_text(json.dumps({"mode": "public", "updated": 2, "fresh_chat": True, "chat_id": "c0ffee", "provider": "openai"}), encoding="utf-8")
    evt = w.poll()
    assert evt == {
        "t": "stick_event",
        "event": "session_mode",
        "mode": "public",
        "fresh_chat": True,
        "chat_id": "c0ffee",
        "cloud_allowed": True,
        "provider": "openai",
        "vault_unlocked": False,
        "source": "",
    }
    assert w.poll() is None
    p.write_text(json.dumps({"mode": "vault", "updated": 4, "vault_unlocked": True, "source": "kiosk"}), encoding="utf-8")
    evt = w.poll()
    assert evt["mode"] == "vault" and evt["vault_unlocked"] is True and evt["source"] == "kiosk"
    assert evt["cloud_allowed"] is False
    p.write_text("not json", encoding="utf-8")
    assert w.poll() is None
    p.write_text(json.dumps({"mode": "bogus", "updated": 3}), encoding="utf-8")
    assert w.poll() is None


def test_peer_loop_polls_watcher_and_sends_frames():
    src = (LIB / "sticklink" / "methodc_peer.py").read_text(encoding="utf-8")
    assert "mode_watch = SessionModeWatcher()" in src
    assert "send_pt(mode_evt)" in src


def test_pair_status_still_exposes_session_mode():
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert src.count('"session_mode": get_session_mode()') >= 2


# ---- Kiosk UI ----------------------------------------------------------------------------


def test_status_bar_has_single_three_way_selector():
    desk = (UI / "desktop.js").read_text(encoding="utf-8")
    for m in ("ephemeral", "vault", "public"):
        assert f'data-tmode="{m}"' in desk
    assert 'sm === "vault" || sm === "public"' in desk
    # ISS-127: ONE tray item (active mode) opens ONE popup holding all three choices.
    assert 'id="trayVault"' not in desk and "tmCur" in desk and "mpOpts" in desk
    assert "chooseMode(" in desk and "lockVault()" in desk
    html = (UI / "index.html").read_text(encoding="utf-8")
    assert "modeSeg2" not in html and "modeSeg3" not in html
    assert 'id="modeNow"' in html and 'id="cloudForm"' in html
    settings = html[html.index('id="sec-general"') :]
    assert 'data-mode="' not in settings
    css = (UI / "desktop.css").read_text(encoding="utf-8")
    assert 'data-tmode="public"' in css


def test_set_session_mode_applies_backend_confirmed_mode():
    js = (UI / "app.js").read_text(encoding="utf-8")
    fn = js[js.index("async function setSessionMode("):]
    fn = fn[: fn.index("\n}\n")]
    assert "j.mode" in fn and "applyModeUi(confirmed)" in fn
    assert fn.count("applyModeUi(next);") == 1  # only the already-in-this-mode early return
    assert 'j.error === "vault_locked"' in fn
    assert 'addEventListener("session_mode"' in js
    assert "function onRemoteSessionMode(" in js


def test_cloud_panel_disabled_outside_public_and_never_prefilled():
    js = (UI / "app.js").read_text(encoding="utf-8")
    fn = js[js.index("function paintCloudPanel("):]
    fn = fn[: fn.index("\n}\n")]
    assert 'm === "public"' in fn and "n.disabled = !on" in fn
    assert 'cloudKey")' not in js and "cloudKey" not in (UI / "index.html").read_text(encoding="utf-8")
    assert "/api/cloud-config" in js


def test_overlay_ui_mirrors_stay_identical():
    for name in ("app.js", "index.html", "style.css"):
        assert (UI / name).read_bytes() == (ROOT / "overlay/opt/stickllm/ui" / name).read_bytes(), name
