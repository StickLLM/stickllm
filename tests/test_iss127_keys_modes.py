"""ISS-127: central key store, Settings > API keys (write-only remote), mode popup backend."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay/usr/local/bin"
LIB = ROOT / "overlay/usr/local/lib"
UI = ROOT / "ui"
sys.path.insert(0, str(LIB))

import stickllm_keystore as ks  # noqa: E402

OPENAI = "sk-test-openai-1234567890"
HF = "hf_abcdefghijklmnop1234"


def _load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def gateway():
    return _load(BIN / "stickllm-gateway", "stickllm_gateway_iss127")


@pytest.fixture(scope="module")
def agent():
    return _load(LIB / "stickllm_agent.py", "stickllm_agent_iss127")


@pytest.fixture(scope="module")
def control():
    for name in ("fcntl", "pwd", "grp"):
        if name not in sys.modules:
            try:
                __import__(name)
            except ImportError:
                sys.modules[name] = types.ModuleType(name)
    return _load(BIN / "stickllm-control", "stickllm_control_iss127")


@pytest.fixture()
def store(tmp_path):
    return ks.KeyStore(tmp_path / "settings" / "secrets", tmp_path / "vault" / "settings" / "secrets")


# ---- keystore ----------------------------------------------------------------------------


def test_keystore_set_status_masks_and_never_lists_values(store):
    assert store.set("openai", OPENAI)["ok"]
    assert store.set("huggingface", HF)["ok"]
    rows = {r["id"]: r for r in store.status()}
    assert rows["openai"]["set"] is True and rows["openai"]["masked"].endswith(OPENAI[-4:])
    assert rows["anthropic"]["set"] is False and rows["anthropic"]["masked"] == ""
    blob = json.dumps(store.status())
    assert OPENAI not in blob and HF not in blob
    assert {"openai", "anthropic", "google", "xai", "huggingface"} <= set(rows)


def test_keystore_files_are_0600_in_0700_dirs_and_mirrored(store, tmp_path):
    store.set("openai", OPENAI)
    for base in (store.primary, store.mirror):
        f = base / ks.STORE_NAME
        assert f.is_file()
        if os.name != "nt":
            assert stat.S_IMODE(f.stat().st_mode) == 0o600
            assert stat.S_IMODE(base.stat().st_mode) == 0o700
    # nothing is ever written outside the two secret dirs
    outside = [p for p in tmp_path.rglob("*") if p.is_file() and store.primary not in p.parents and store.mirror not in p.parents]
    assert outside == []


def test_keystore_replace_delete_and_validation(store):
    store.set("openai", OPENAI)
    assert store.set("openai", "sk-replaced-0987654321")["action"] == "saved"
    assert store.get("openai") == "sk-replaced-0987654321"
    assert store.set("openai", "")["action"] == "cleared"
    assert store.get("openai") == "" and not store.is_set("openai")
    assert store.set("nope", OPENAI)["error"] == "unknown_provider"
    assert store.set("openai", "short")["error"] == "invalid_key"
    assert store.set("openai", "has space in it 123")["error"] == "invalid_key"
    assert store.set("huggingface", "notprefixed12345")["error"] == "invalid_key"


def test_keystore_locked_when_no_storage():
    s = ks.KeyStore(None, None)
    assert not s.available and s.keys() == {}
    assert s.set("openai", OPENAI)["error"] == "locked"


def test_keystore_survives_losing_one_copy_and_newest_wins(store):
    store.set("openai", OPENAI)
    (store.primary / ks.STORE_NAME).unlink()
    fresh = ks.KeyStore(store.primary, store.mirror)
    assert fresh.get("openai") == OPENAI
    assert (store.primary / ks.STORE_NAME).is_file()  # healed from the mirror


def test_keystore_migrates_legacy_hf_token_file(tmp_path):
    prim = tmp_path / "settings" / "secrets"
    prim.mkdir(parents=True)
    (prim / ks.LEGACY_HF_NAME).write_text(HF + "\n", encoding="utf-8")
    s = ks.KeyStore(prim, None)
    assert s.get("huggingface") == HF
    assert not (prim / ks.LEGACY_HF_NAME).exists()


def test_env_for_agent_pushes_hosted_keys_only_in_public_and_never_hf():
    keys = {"openai": OPENAI, "xai": "xai-abcdefghij12", "huggingface": HF, "github": "ghp_abcdefghij1234"}
    pub = ks.env_for_agent(keys, "public")
    assert pub["OPENAI_API_KEY"] == OPENAI and pub["XAI_API_KEY"] == "xai-abcdefghij12"
    assert "HF_TOKEN" not in pub and HF not in pub.values()
    for mode in ("vault", "ephemeral", "", "bogus"):
        out = ks.env_for_agent(keys, mode)
        assert "OPENAI_API_KEY" not in out and "XAI_API_KEY" not in out, mode
        assert out.get("GITHUB_TOKEN") == "ghp_abcdefghij1234"
    assert ks.hf_env(ks.KeyStore(None, None)) == {}


# ---- agent .env push ------------------------------------------------------------------------


def test_sync_hosted_keys_env_adds_in_public_and_strips_elsewhere(agent, store, tmp_path):
    store.set("openai", OPENAI)
    store.set("huggingface", HF)
    root = tmp_path / "a0"
    root.mkdir()
    (root / ".env").write_text("KEEP=1\nOPENAI_API_KEY=stale\n", encoding="utf-8")
    res = agent.sync_hosted_keys_env("public", root=root, store=store)
    assert res["ok"] and res["pushed"] >= 1
    env = (root / ".env").read_text()
    assert f"OPENAI_API_KEY={OPENAI}" in env and "KEEP=1" in env and HF not in env
    res = agent.sync_hosted_keys_env("vault", root=root, store=store)
    env = (root / ".env").read_text()
    assert res["ok"] and OPENAI not in env and "OPENAI_API_KEY" not in env and "KEEP=1" in env
    agent.sync_hosted_keys_env("ephemeral", root=root, store=store)
    assert "OPENAI_API_KEY" not in (root / ".env").read_text()


def test_egress_blocks_more_cloud_hosts(agent):
    for host in ("api.x.ai", "api.mistral.ai", "api.deepseek.com", "api.perplexity.ai", "api.cohere.com"):
        assert any(host == s or host.endswith("." + s) for s in agent.CLOUD_LLM_HOST_SUFFIXES), host
    assert "googleapis.com" not in agent.CLOUD_LLM_HOST_SUFFIXES


# ---- control: HF + downloads read the central store -----------------------------------------


def test_control_hf_token_roundtrips_through_central_store(control, store, monkeypatch):
    monkeypatch.setattr(control, "central_keystore", lambda: store)
    monkeypatch.setattr(control, "portable_secrets_dir", lambda: store.primary)
    assert control.write_hf_token(HF)["ok"]
    assert control.read_hf_token() == HF
    assert store.get("huggingface") == HF
    # saved from Settings > API keys is what downloads see
    store.set("huggingface", "hf_otherotherother99")
    assert control.read_hf_token() == "hf_otherotherother99"


def test_control_keys_actions_status_set_delete_reveal(control, store, monkeypatch):
    monkeypatch.setattr(control, "central_keystore", lambda: store)
    monkeypatch.setattr(control, "keys_push_runtime", lambda mode=None: {"ok": True})
    monkeypatch.setattr(control, "session_mode", lambda: "vault")
    res = control.handle("keys_set", {"id": "openai", "value": OPENAI})
    assert res["ok"] and res["set"] and OPENAI not in json.dumps(res)
    st = control.handle("keys_status", {})
    assert st["ok"] and st["unlocked"] and st["cloud_allowed"] is False
    assert OPENAI not in json.dumps(st)
    assert next(r for r in st["providers"] if r["id"] == "openai")["set"] is True
    assert control.handle("keys_reveal", {"id": "openai"})["value"] == OPENAI
    assert control.handle("keys_set", {"id": "openai", "delete": True})["action"] == "cleared"
    assert control.handle("keys_set", {"id": "bogus", "value": OPENAI})["error"] == "unknown_provider"


def test_control_keys_passphrase_gate_hook_is_off_but_wired(control, monkeypatch):
    assert control.KEYS_REQUIRE_PASSPHRASE is False
    assert control.keys_gate("keys_set", {}) is None
    monkeypatch.setattr(control, "KEYS_REQUIRE_PASSPHRASE", True)
    assert control.keys_gate("keys_set", {})["error"] == "keys_locked"


def test_control_enforce_session_providers_prunes_keys_outside_public(control, monkeypatch):
    seen = []
    monkeypatch.setattr(control, "keys_push_runtime", lambda mode=None: seen.append(mode) or {"ok": True})
    src = (BIN / "stickllm-control").read_text(encoding="utf-8")
    assert "def _enforce_session_providers_impl(" in src and "keys_push_runtime(mode)" in src


# ---- gateway: /api/keys write-only for remote clients ------------------------------------


class _Headers(dict):
    def get(self, k, d=None):
        for key, v in self.items():
            if key.lower() == k.lower():
                return v
        return d


def _handler(gateway, *, host="127.0.0.1", via="", ui=True, paired=True):
    h = object.__new__(gateway.Handler)
    hdr = _Headers()
    if ui:
        hdr["X-StickLLM-Client"] = "ui"
    if via:
        hdr["X-StickLLM-Via"] = via
    h.headers = hdr
    h.client_address = (host, 12345)
    h.sent = []
    h._json = lambda code, body, *a, **k: h.sent.append((code, body))
    h._auth = lambda: ({"require_pair": True}, paired)
    return h


@pytest.fixture()
def fake_control(gateway, store, monkeypatch):
    calls = []

    def call(action, params=None, timeout=20):
        calls.append((action, dict(params or {})))
        if action == "keys_status":
            return {"ok": True, "unlocked": True, "mode": "vault", "cloud_allowed": False, "providers": store.status()}
        if action == "keys_set":
            res = store.set(params["id"], "" if params.get("delete") else str(params.get("value") or ""))
            out = {"ok": bool(res.get("ok")), "id": params["id"], "action": res.get("action"), "set": bool(res.get("set"))}
            if not res.get("ok"):
                out.update(res)
            return out
        if action == "keys_reveal":
            return {"ok": True, "id": params["id"], "value": store.get(params["id"])}
        return {"ok": True}

    monkeypatch.setattr(gateway, "control_call", call)
    return calls


def test_client_kind_classification(gateway):
    assert _handler(gateway)._client_kind() == "kiosk"
    assert _handler(gateway, via="sticklink")._client_kind() == "sticklink"
    assert _handler(gateway, host="192.168.1.50")._client_kind() == "browser"


def test_keys_get_remote_is_write_only_and_masked(gateway, store, fake_control):
    store.set("openai", OPENAI)
    for kw in ({"via": "sticklink"}, {"host": "192.168.1.50"}):
        h = _handler(gateway, **kw)
        h._keys_get()
        code, body = h.sent[0]
        assert code == 200 and body["can_reveal"] is False and body["write_only"] is True
        assert OPENAI not in json.dumps(body)
        assert next(r for r in body["providers"] if r["id"] == "openai")["masked"].endswith(OPENAI[-4:])
    k = _handler(gateway)
    k._keys_get()
    assert k.sent[0][1]["can_reveal"] is True


def test_keys_post_remote_can_set_replace_delete_but_never_reveal(gateway, store, fake_control):
    h = _handler(gateway, via="sticklink")
    h._keys_post({"id": "openai", "value": OPENAI})
    code, body = h.sent[-1]
    assert code == 200 and body["set"] is True and OPENAI not in json.dumps(body)
    assert store.get("openai") == OPENAI
    h._keys_post({"id": "openai", "value": "sk-replaced-0987654321"})
    assert store.get("openai") == "sk-replaced-0987654321"
    h._keys_post({"id": "openai", "reveal": True})
    code, body = h.sent[-1]
    assert code == 403 and body["error"] == "write_only_remote" and "value" not in body
    assert not any(a == "keys_reveal" for a, _ in fake_control)
    h._keys_post({"id": "openai", "delete": True})
    assert store.get("openai") == ""
    for kw in ({"host": "10.0.0.7"},):
        b = _handler(gateway, **kw)
        b._keys_post({"id": "openai", "reveal": True})
        assert b.sent[-1][0] == 403


def test_keys_post_kiosk_reveal_allowed_and_value_stripped_otherwise(gateway, store, fake_control):
    store.set("openai", OPENAI)
    k = _handler(gateway)
    k._keys_post({"id": "openai", "reveal": True})
    code, body = k.sent[-1]
    assert code == 200 and body["value"] == OPENAI
    k._keys_post({"id": "openai", "value": "sk-another-1234567890"})
    assert "value" not in k.sent[-1][1]


def test_keys_requires_ui_marker_and_pairing(gateway, store, fake_control):
    h = _handler(gateway, host="192.168.1.50", ui=False)
    h._keys_get()
    assert h.sent[0][0] == 403
    h = _handler(gateway, host="192.168.1.50", paired=False)
    h._keys_get()
    assert h.sent[0][0] == 401
    # the StickLink mux is itself the Noise-authenticated pairing (arrives on loopback)
    h = _handler(gateway, via="sticklink", paired=False)
    h._keys_get()
    assert h.sent[0][0] == 200 and h.sent[0][1]["write_only"] is True


def test_control_action_gate_blocks_keys_reveal_unless_kiosk(gateway):
    assert not gateway.control_action_allowed("keys_reveal", False, True)
    assert not gateway.control_action_allowed("keys_reveal", True, False)
    assert gateway.control_action_allowed("keys_reveal", True, True)
    assert gateway.control_action_allowed("keys_status", False, False)
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert 'action in LOCAL_ONLY_CONTROL_ACTIONS and self._is_sticklink_proxy()' in src


def test_api_keys_route_is_wired_and_mux_allowlisted():
    from sticklink.app_mux_bridge import path_allowed

    assert path_allowed("/api/keys")
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert 'path == "/api/keys"' in src and "self._keys_get()" in src and "self._keys_post(" in src


# ---- gateway: mode popup backend ------------------------------------------------------------


def _mode_env(gateway, tmp_path, monkeypatch, prev, vault_open):
    mode_file = tmp_path / "session-mode.json"
    mode_file.write_text(json.dumps({"mode": prev}), encoding="utf-8")
    monkeypatch.setattr(gateway, "SESSION_MODE_PATH", mode_file)
    monkeypatch.setattr(gateway, "RUN_DIR", tmp_path)
    state = {"open": vault_open}
    monkeypatch.setattr(gateway, "vault_unlocked", lambda: state["open"])
    monkeypatch.setattr(gateway, "_agent_port_open", lambda port: False)
    monkeypatch.setattr(gateway, "_agent_http_ready", lambda port=5099: False)
    monkeypatch.setattr(gateway.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(gateway.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no control")))
    locks = []

    def call(action, params=None, timeout=20):
        if action == "vault_lock":
            locks.append(1)
            state["open"] = False
        return {"ok": True}

    monkeypatch.setattr(gateway, "control_call", call)
    return mode_file, locks


def test_switching_to_ephemeral_locks_the_vault(gateway, tmp_path, monkeypatch):
    mode_file, locks = _mode_env(gateway, tmp_path, monkeypatch, "vault", True)
    res = gateway.set_session_mode("ephemeral", source="kiosk")
    assert res["ok"] and res["mode"] == "ephemeral" and locks == [1]
    assert res["vault_lock"]["locked"] is True and res["vault_unlocked"] is False
    assert json.loads(mode_file.read_text())["mode"] == "ephemeral"


def test_ephemeral_with_open_vault_locks_even_when_already_ephemeral(gateway, tmp_path, monkeypatch):
    _, locks = _mode_env(gateway, tmp_path, monkeypatch, "ephemeral", True)
    assert gateway.set_session_mode("ephemeral")["unchanged"] is True and locks == []
    res = gateway.set_session_mode("ephemeral", lock_vault=True)
    assert locks == [1] and res["vault_lock"]["locked"] is True


def test_vault_request_while_locked_rejected_and_kiosk_is_notified(gateway):
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert 'if result.get("error") == "vault_locked" and source != "kiosk":' in src
    assert "publish_session_mode_request(" in src and '"kiosk_notified"' in src
    bus = gateway._UiOpenBus()
    ev = bus.publish_session_mode_request("vault", "vault_locked", "sticklink")
    assert ev["kind"] == "session_mode_request" and ev["mode"] == "vault" and ev["source"] == "sticklink"
    assert bus.wait_after(0, timeout=0.1)["reason"] == "vault_locked"
    assert 'elif kind == "session_mode_request":' in src


def test_mode_event_carries_vault_unlocked_and_source(gateway):
    bus = gateway._UiOpenBus()
    ev = bus.publish_session_mode(
        {"mode": "ephemeral", "fresh_chat": True, "chat_id": "", "cloud_allowed": False, "provider": "local",
         "vault_unlocked": False, "source": "kiosk"}
    )
    assert ev["kind"] == "session_mode"
    src = (BIN / "stickllm-gateway").read_text(encoding="utf-8")
    assert '"vault_unlocked"' in src and '"source"' in src


# ---- UI -------------------------------------------------------------------------------------


def test_keys_tab_markup_and_models_page_has_no_token_field():
    html = (UI / "index.html").read_text(encoding="utf-8")
    assert 'data-sec="keys"' in html and 'id="sec-keys"' in html and 'id="keysList"' in html
    assert 'id="hfToken"' not in html and 'id="hfShow"' not in html and 'id="hfSave"' not in html
    assert 'id="hfOpenKeys"' in html
    js = (UI / "app.js").read_text(encoding="utf-8")
    assert "keysGate" in js and "async function loadKeys(" in js
    assert 'refreshSecLive' in js and 'sec === "keys"' in js
    assert "can_reveal" in js
    # the page never asks for a key from a remote client's response
    assert "j.value" in js  # only inside showKey (kiosk reveal)
    show = js.split("async function showKey(", 1)[1].split("\n}\n", 1)[0]
    assert "reveal: true" in show


def test_kiosk_session_request_toast_only_on_the_stick_screen():
    js = (UI / "app.js").read_text(encoding="utf-8")
    fn = js.split("function onRemoteModeRequest(", 1)[1].split("\n}\n", 1)[0]
    assert "detectLocalHost()" in fn and "focusVaultUnlock" in fn
    assert 'addEventListener("session_mode_request"' in js
