"""Tests for v0.8.12 StickApp contract gaps:
(a) Direct Chat model selection, typed errors, local-only Vault/Ephemeral,
    Public provider disclosure, mid-reply mode-change cancellation, Stop, and
    real incremental streaming over StickLink (LocalA0Bridge + AppMuxBridge).
(b) Session mode state (pending/confirmed, allowed_transitions, Public
    confirm_public requirement, cloud key validation blocked in Vault/Ephemeral,
    Vault lock event clearing private state & revoking attachments).
(c) Structured A0 attachments (allowlist, metadata, Range streaming, open-time
    mode/vault/pairing enforcement, A0 poll/embed & /api/docs registration).
(d) Read-only /api/update/status stub + update_status stick_event + blocked writes.
"""

from __future__ import annotations

import asyncio
import base64
import importlib.machinery
import importlib.util
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "overlay" / "usr" / "local" / "lib"))


def _load(name: str, rel: str):
    path = REPO / rel
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def _http_req(url: str, method: str = "GET", body: dict | None = None, headers: dict | None = None) -> tuple[int, dict, bytes]:
    raw = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"X-StickLLM-Client": "ui"}
    if raw is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=raw, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


@pytest.fixture()
def isolated_gateway(tmp_path, monkeypatch):
    gw = _load(f"gw_gaps_{tmp_path.name}", "overlay/usr/local/bin/stickllm-gateway")
    files_mod = _load(f"files_gaps_{tmp_path.name}", "overlay/usr/local/lib/stickllm_files.py")
    monkeypatch.setattr(gw, "RUN_DIR", tmp_path / "run")
    monkeypatch.setattr(gw, "SESSION_MODE_PATH", tmp_path / "run" / "session-mode.json")
    monkeypatch.setattr(gw, "VAULT_MNT", tmp_path / "vault")
    monkeypatch.setattr(gw, "FILES_LIB", files_mod, raising=False)
    monkeypatch.setattr(gw, "_FILES_LIB", files_mod)
    monkeypatch.setattr(gw, "_ATTACHMENT_REGISTRY", files_mod.AttachmentRegistry())
    monkeypatch.setattr(gw, "load_auth", lambda: {"require_pair": False, "paired": True})
    monkeypatch.setattr(gw, "resolve_model", lambda: ("Qwen3-8B", "/models/qwen3-8b.gguf", "qwen3-8b.gguf", {}))
    monkeypatch.setattr(gw, "_active_experimental_engine", lambda: "llama.cpp")
    monkeypatch.setattr(gw, "augment_with_web", lambda msgs, force=False: (msgs, []))
    return gw, files_mod


def test_direct_chat_selects_model_and_returns_typed_errors(isolated_gateway, monkeypatch):
    gw, _ = isolated_gateway
    captured_models: list[str] = []

    class FakeLlama(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            captured_models.append(str(req.get("model") or ""))
            body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv_llama = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlama)
    srv_gw = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    monkeypatch.setattr(gw, "LLAMA", f"http://127.0.0.1:{srv_llama.server_address[1]}")
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": False})
    monkeypatch.setattr(gw, "get_session_mode", lambda: "ephemeral")

    t1 = threading.Thread(target=srv_llama.serve_forever, daemon=True)
    t2 = threading.Thread(target=srv_gw.serve_forever, daemon=True)
    t1.start()
    t2.start()
    base = f"http://127.0.0.1:{srv_gw.server_address[1]}"
    try:
        # 1) Stick selects configured model (ignores client-supplied model name)
        st, _, raw = _http_req(
            base + "/api/chat",
            method="POST",
            body={"model": "client-override-ignored", "messages": [{"role": "user", "content": "hi"}], "stream": False},
        )
        assert st == 200
        doc = json.loads(raw.decode())
        assert captured_models == ["qwen3-8b.gguf"]
        assert doc["stickllm_session"]["model"] == "qwen3-8b.gguf"
        assert doc["stickllm_session"]["local_only"] is True

        # 2) Busy -> 409 {error: "busy", code: "busy"}
        assert gw._CHAT_GATE.acquire(blocking=False)
        try:
            st, _, raw = _http_req(
                base + "/api/chat",
                method="POST",
                body={"messages": [{"role": "user", "content": "hi"}], "stream": False},
            )
            assert st == 409
            assert json.loads(raw.decode())["code"] == "busy"
        finally:
            gw._CHAT_GATE.release()

        # 3) Unsupported build -> 501 {error: "unsupported", code: "unsupported"}
        monkeypatch.setenv("STICKLLM_DIRECT_CHAT_SUPPORTED", "0")
        st, _, raw = _http_req(
            base + "/api/chat",
            method="POST",
            body={"messages": [{"role": "user", "content": "hi"}], "stream": False},
        )
        assert st == 501
        assert json.loads(raw.decode())["code"] == "unsupported"
        monkeypatch.setenv("STICKLLM_DIRECT_CHAT_SUPPORTED", "1")

        # 4) Public mode reports provider before first cloud request, and rejects cloud Direct Chat as unsupported
        monkeypatch.setattr(gw, "get_session_mode", lambda: "public")
        monkeypatch.setattr(gw, "_session_cloud_provider", lambda allow: "openai" if allow else "local")
        st, _, raw = _http_req(base + "/api/chat/status")
        assert st == 200
        status_doc = json.loads(raw.decode())
        assert status_doc["cloud_provider"] == "openai"
        assert status_doc["session_provider"] == "openai"
        st, _, raw = _http_req(
            base + "/api/chat",
            method="POST",
            body={"cloud": True, "messages": [{"role": "user", "content": "hi"}]},
        )
        assert st == 501
        assert json.loads(raw.decode())["code"] == "unsupported"
    finally:
        srv_gw.shutdown()
        srv_gw.server_close()
        srv_llama.shutdown()
        srv_llama.server_close()

    # 5) Local engine down in Vault or Ephemeral -> 503 engine_unavailable (never falls back to cloud)
    srv_gw2 = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    monkeypatch.setattr(gw, "LLAMA", "http://127.0.0.1:1")
    monkeypatch.setattr(gw, "get_session_mode", lambda: "vault")
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": True})
    t3 = threading.Thread(target=srv_gw2.serve_forever, daemon=True)
    t3.start()
    try:
        st, _, raw = _http_req(
            f"http://127.0.0.1:{srv_gw2.server_address[1]}/api/chat",
            method="POST",
            body={"messages": [{"role": "user", "content": "hi"}], "stream": True},
        )
        assert st == 503
        err = json.loads(raw.decode())
        assert err["code"] == "engine_unavailable"
        assert err["local_only"] is True
        assert err["mode"] == "vault"
    finally:
        srv_gw2.shutdown()
        srv_gw2.server_close()


def test_direct_chat_mode_change_mid_reply_cancels_and_streams_incrementally_over_sticklink(isolated_gateway, monkeypatch):
    gw, _ = isolated_gateway
    from sticklink.app_mux_bridge import AppMuxBridge
    peer_mod = _load("peer_gaps", "overlay/usr/local/lib/sticklink/methodc_peer.py")

    first_delta = threading.Event()
    allow_second_or_wait = threading.Event()
    saw_mode_change = threading.Event()
    mode_state = {"mode": "ephemeral", "vault_open": True}

    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": mode_state["vault_open"]})
    monkeypatch.setattr(gw, "vault_unlocked", lambda: mode_state["vault_open"])
    monkeypatch.setattr(gw, "control_call", lambda action, params=None, timeout=20: {"ok": True, "provider": "openai"})
    monkeypatch.setattr(gw, "_agent_port_open", lambda port=5099: False)
    monkeypatch.setattr(gw, "_agent_http_ready", lambda port=5099: False)

    class SlowLlama(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": "chunk1"}}]}).encode() + b"\n\n")
            self.wfile.flush()
            first_delta.wait(timeout=5.0)
            allow_second_or_wait.wait(timeout=3.0)

    srv_llama = ThreadingHTTPServer(("127.0.0.1", 0), SlowLlama)
    srv_gw = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    monkeypatch.setattr(gw, "LLAMA", f"http://127.0.0.1:{srv_llama.server_address[1]}")

    t1 = threading.Thread(target=srv_llama.serve_forever, daemon=True)
    t2 = threading.Thread(target=srv_gw.serve_forever, daemon=True)
    t1.start()
    t2.start()
    origin = f"http://127.0.0.1:{srv_gw.server_address[1]}"

    try:
        async def _run():
            frames: list[dict] = []
            done_ev = asyncio.Event()

            def _send(frame: dict) -> None:
                frames.append(frame)
                if frame.get("event") == "chat_delta":
                    first_delta.set()
                elif frame.get("event") in ("chat_done", "chat_error"):
                    done_ev.set()

            bridge = peer_mod.LocalA0Bridge("", origin)
            mux = AppMuxBridge(stick_https=origin, bridge_http=bridge, send_pt=_send, log=lambda *_: None)

            body = json.dumps({"messages": [{"role": "user", "content": "hi"}], "stream": True}).encode()
            await mux.handle(
                {
                    "t": "http_req",
                    "id": "r-stream",
                    "method": "POST",
                    "path": "/api/chat",
                    "stream": "events",
                    "stream_id": "s-mode",
                    "headers": {"content-type": "application/json", "x-stickllm-client": "ui"},
                    "body_b64": base64.urlsafe_b64encode(body).decode("ascii").rstrip("="),
                }
            )
            assert await asyncio.to_thread(first_delta.wait, 5.0)

            # Switch mode mid-reply via HTTP POST /api/session-mode with confirm_public=True
            st, _, raw = await asyncio.to_thread(
                _http_req,
                origin + "/api/session-mode",
                "POST",
                {"mode": "public", "confirm_public": True},
            )
            assert st == 200
            mode_doc = json.loads(raw.decode())
            assert mode_doc["mode"] == "public" and mode_doc["state"] == "confirmed"
            assert mode_doc["fresh_chat"] is True and mode_doc["chat_id"]
            saw_mode_change.set()

            await asyncio.wait_for(done_ev.wait(), timeout=5.0)
            allow_second_or_wait.set()
            done_frames = [f for f in frames if f.get("event") == "chat_done"]
            assert done_frames and done_frames[0]["stopped"] is True
            assert done_frames[0]["reason"] == "mode_changed"

        asyncio.run(_run())
        assert saw_mode_change.is_set()
    finally:
        allow_second_or_wait.set()
        srv_gw.shutdown()
        srv_gw.server_close()
        srv_llama.shutdown()
        srv_llama.server_close()


def test_mode_confirmation_cloud_key_block_and_vault_lock_event(isolated_gateway, monkeypatch):
    gw, files_mod = isolated_gateway
    peer_mod = _load("peer_modes_gaps", "overlay/usr/local/lib/sticklink/methodc_peer.py")

    state = {"vault_open": True}
    monkeypatch.setattr(gw, "vault_unlocked", lambda: state["vault_open"])
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": state["vault_open"]})
    monkeypatch.setattr(gw, "_agent_port_open", lambda port=5099: False)
    monkeypatch.setattr(gw, "_agent_http_ready", lambda port=5099: False)

    def _ctl(action, params=None, timeout=20):
        if action == "vault_lock":
            state["vault_open"] = False
            return {"ok": True, "locked": True}
        if action == "cloud_config_get":
            return {"ok": True, "provider": "anthropic"}
        if action == "cloud_config_validate":
            raise AssertionError("cloud validation must be blocked outside public")
        return {"ok": True}

    monkeypatch.setattr(gw, "control_call", _ctl)
    # Force HTTP /api/control to use our mock _ctl as well by pointing CONTROL to dead port?
    # Better: mock http_json inside stickllm-gateway handler for /api/control.
    orig_http_json = gw.http_json

    def _mock_http_json(url, data=None, timeout=20):
        if str(url).endswith("/action") and isinstance(data, dict):
            return _ctl(data.get("action"), data.get("params"), timeout=timeout)
        return orig_http_json(url, data=data, timeout=timeout)

    monkeypatch.setattr(gw, "http_json", _mock_http_json)

    # Create a vault attachment to verify lock revokes it
    v_work = gw.VAULT_MNT / "addons" / "agent-zero" / "work"
    v_work.mkdir(parents=True)
    secret_png = v_work / "chart.png"
    secret_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"A" * 64)

    srv_gw = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    t = threading.Thread(target=srv_gw.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv_gw.server_address[1]}"
    try:
        # 1) Allowed transitions while vault unlocked
        st, _, raw = _http_req(base + "/api/session-mode")
        assert st == 200
        doc = json.loads(raw.decode())
        assert doc["state"] == "confirmed"
        assert set(doc["allowed_transitions"]) == {"vault", "public"}

        # 2) Public entry without confirmation -> 409 confirmation_required (pending)
        st, _, raw = _http_req(base + "/api/session-mode", "POST", {"mode": "public"})
        assert st == 409
        pending = json.loads(raw.decode())
        assert pending["code"] == "confirmation_required"
        assert pending["state"] == "pending"
        assert pending["provider"] == "anthropic"

        # 3) Switch to Vault, register attachment, verify cloud key validation blocked independent of local engine
        st, _, raw = _http_req(base + "/api/session-mode", "POST", {"mode": "vault"})
        assert st == 200 and json.loads(raw.decode())["mode"] == "vault"

        st, _, raw = _http_req(
            base + "/api/keys",
            "POST",
            {"id": "openai", "validate": True},
        )
        assert st == 403 and json.loads(raw.decode())["code"] == "cloud_blocked_in_mode"

        st, _, raw = _http_req(
            base + "/api/files/attachments/register",
            "POST",
            {"root": "a0work", "path": "chart.png"},
        )
        assert st == 200
        att = json.loads(raw.decode())["attachment"]
        fid = att["file_id"]

        # 4) Lock vault via /api/control -> emits session_mode + vault_locked & revokes open file access
        st, _, raw = _http_req(base + "/api/control", "POST", {"action": "vault_lock", "params": {}})
        assert st == 200 and json.loads(raw.decode())["ok"] is True
        assert gw.get_session_mode() == "ephemeral"

        st, _, raw = _http_req(base + f"/api/files/attachments/{fid}/content")
        assert st in (403, 423)

        # 5) SessionModeWatcher emits session_mode AND vault_locked stick_event frames
        watcher = peer_mod.SessionModeWatcher(gw.SESSION_MODE_PATH)
        assert watcher.poll_events() == []  # baseline
        (gw.SESSION_MODE_PATH).write_text(
            json.dumps(
                {
                    "mode": "ephemeral",
                    "updated": int(time.time()) + 10,
                    "vault_unlocked": False,
                    "vault_locked_event": True,
                    "vault_locked_at": int(time.time()) + 10,
                    "clear_private_state": True,
                }
            ),
            encoding="utf-8",
        )
        events = watcher.poll_events()
        names = [e["event"] for e in events]
        assert "session_mode" in names
        assert "vault_locked" in names
        vl = [e for e in events if e["event"] == "vault_locked"][0]
        assert vl["clear_private_chat"] is True and vl["clear_attachments"] is True
    finally:
        srv_gw.shutdown()
        srv_gw.server_close()


def test_structured_attachments_allowlist_ranges_and_a0_poll_registration(isolated_gateway, monkeypatch):
    gw, files_mod = isolated_gateway
    from sticklink.app_mux_bridge import AppMuxBridge, path_allowed

    # Allowlisted A0 files in ephemeral workdir
    eph_work = gw.RUN_DIR / "a0-ephemeral" / "work"
    eph_work.mkdir(parents=True)
    monkeypatch.setattr(files_mod, "EPHEMERAL_A0_WORK", eph_work)
    (eph_work / "plot.png").write_bytes(b"\x89PNG\r\n\x1a\n0123456789ABCDEF")
    (eph_work / "deck.pptx").write_bytes(b"PK\x03\x04pptx-content-0123456789")
    (eph_work / "sheet.xlsx").write_bytes(b"PK\x03\x04xlsx-content")
    (eph_work / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (eph_work / "report.pdf").write_bytes(b"%PDF-1.4\n")
    (eph_work / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0")
    (eph_work / "unsafe.html").write_text("<script>alert(1)</script>", encoding="utf-8")

    monkeypatch.setattr(gw, "vault_unlocked", lambda: False)
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": False})
    monkeypatch.setattr(gw, "get_session_mode", lambda: "ephemeral")
    monkeypatch.setattr(gw, "_agent_port_open", lambda port=5099: True)
    monkeypatch.setattr(gw, "_agent_http_ready", lambda port=5099: True)

    class FakeA0Client:
        def poll(self, ctx, log_from=0):
            return {
                "context": ctx,
                "logs": [
                    {
                        "no": 1,
                        "type": "agent",
                        "content": "Generated img:///a0/usr/workdir/plot.png and /a0/usr/workdir/deck.pptx and /a0/usr/workdir/unsafe.html",
                    }
                ],
            }

    monkeypatch.setattr(gw, "a0client", lambda: FakeA0Client())

    srv_gw = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    t = threading.Thread(target=srv_gw.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv_gw.server_address[1]}"
    try:
        # 1) /api/agent/poll attaches plot.png and deck.pptx, never unsafe.html
        st, _, raw = _http_req(base + "/api/agent/poll", "POST", {"context": "ctx-1", "from": 0})
        assert st == 200
        polled = json.loads(raw.decode())
        atts = polled["attachments"]
        names = [a["display_name"] for a in atts]
        assert "plot.png" in names and "deck.pptx" in names
        assert "unsafe.html" not in names
        png_att = [a for a in atts if a["display_name"] == "plot.png"][0]
        assert png_att["mime_type"] == "image/png"
        assert png_att["ext"] == "png"
        assert png_att["size"] == 24
        assert png_att["accept_ranges"] is True
        assert png_att["file_id"]

        # 2) Metadata endpoint
        st, _, raw = _http_req(base + png_att["meta_url"])
        assert st == 200
        assert json.loads(raw.decode())["display_name"] == "plot.png"

        # 3) Byte-range request returns 206 Partial Content
        st, hdrs, part = _http_req(base + png_att["url"], headers={"Range": "bytes=8-15"})
        assert st == 206
        assert hdrs.get("accept-ranges") == "bytes"
        assert hdrs.get("content-range") == "bytes 8-15/24"
        assert part == b"01234567"

        # 4) Register xlsx, csv, pdf, jpg — all allowlisted
        for fname in ("sheet.xlsx", "data.csv", "report.pdf", "photo.jpg"):
            st, _, _ = _http_req(
                base + "/api/files/attachments/register",
                "POST",
                {"root": "ephemeral_a0work", "path": fname},
            )
            assert st == 200, fname

        # Unsafe .html rejected
        st, _, raw = _http_req(
            base + "/api/files/attachments/register",
            "POST",
            {"root": "ephemeral_a0work", "path": "unsafe.html"},
        )
        assert st == 403 and json.loads(raw.decode())["code"] == "unsupported_file_type"

        # 5) Mode switch revokes previously issued attachment IDs at open time
        monkeypatch.setattr(gw, "get_session_mode", lambda: "public")
        st, _, raw = _http_req(base + png_att["url"])
        assert st == 403 and json.loads(raw.decode())["code"] == "access_revoked"

        # 6) Mux path allowlist + download header
        assert path_allowed(png_att["url"], "GET")
        assert path_allowed(png_att["meta_url"], "GET")
    finally:
        srv_gw.shutdown()
        srv_gw.server_close()


def test_read_only_update_status_stub_watcher_and_write_blocks(isolated_gateway, monkeypatch):
    gw, _ = isolated_gateway
    from sticklink.app_mux_bridge import AppMuxBridge, path_allowed
    peer_mod = _load("peer_upd_gaps", "overlay/usr/local/lib/sticklink/methodc_peer.py")

    monkeypatch.setattr(gw, "stickllm_version", lambda: "0.8.12")
    upd_file = gw.RUN_DIR / "update-status.json"
    monkeypatch.setenv("STICKLLM_UPDATE_STATUS_PATH", str(upd_file))

    assert path_allowed("/api/update/status", "GET")
    assert path_allowed("/api/update/status", "HEAD")
    assert not path_allowed("/api/update/status", "POST")
    assert not path_allowed("/api/update/start", "POST")
    assert not path_allowed("/api/update/apply", "PUT")
    assert not path_allowed("/api/update/rollback", "DELETE")

    srv_gw = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    t = threading.Thread(target=srv_gw.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv_gw.server_address[1]}"
    try:
        st, _, raw = _http_req(base + "/api/update/status")
        assert st == 200
        doc = json.loads(raw.decode())
        assert doc["running_version"] == "0.8.12"
        assert doc["update_in_progress"] is False
        assert doc["state"] == "idle"
        assert doc["read_only"] is True
        assert doc["updater_implemented"] is False
        assert doc["last_trial_boot"] is None
        assert doc["last_rollback"] is None

        # Remote / StickLink write attempt -> 403 update_write_blocked
        st, _, raw = _http_req(
            base + "/api/update/start",
            "POST",
            {"version": "0.8.13"},
            headers={"X-StickLLM-Via": "sticklink"},
        )
        assert st == 403
        assert json.loads(raw.decode())["code"] == "update_write_blocked"

        # Mux bridge blocks POST /api/update/* before hitting gateway
        sent: list[dict] = []
        bridge = peer_mod.LocalA0Bridge("", base)
        mux = AppMuxBridge(stick_https=base, bridge_http=bridge, send_pt=sent.append, log=lambda *_: None)
        asyncio.run(
            mux.handle(
                {
                    "t": "http_req",
                    "id": "u-block",
                    "method": "POST",
                    "path": "/api/update/start",
                    "headers": {},
                    "body_b64": "",
                }
            )
        )
        assert sent and sent[0]["status"] == 403
        res_doc = json.loads(base64.urlsafe_b64decode(sent[0]["body_b64"] + "==").decode())
        assert res_doc["code"] == "update_write_blocked"

        # UpdateStatusWatcher emits read-only update_status stick_event
        uw = peer_mod.UpdateStatusWatcher(upd_file)
        assert uw.poll() is None  # baseline
        upd_file.parent.mkdir(parents=True, exist_ok=True)
        upd_file.write_text(
            json.dumps(
                {
                    "running_version": "0.8.12",
                    "update_in_progress": True,
                    "state": "staging",
                    "last_trial_boot": {"version": "0.8.11", "ok": True},
                }
            ),
            encoding="utf-8",
        )
        evt = uw.poll()
        assert evt is not None
        assert evt["t"] == "stick_event" and evt["event"] == "update_status"
        assert evt["read_only"] is True and evt["state"] == "staging" and evt["update_in_progress"] is True
    finally:
        srv_gw.shutdown()
        srv_gw.server_close()
