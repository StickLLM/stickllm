"""Direct Chat restoration (ISS-078 / CW1): kiosk UI, gateway, and StickLink streaming."""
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

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
UI = ROOT / "ui"
OVERLAY_UI = ROOT / "overlay" / "opt" / "stickllm" / "ui"

sys.path.insert(0, str(LIB))

from sticklink.app_mux_bridge import AppMuxBridge, path_allowed  # noqa: E402
from sticklink.methodc_peer import LocalA0Bridge  # noqa: E402


def _b64u_dec(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _b64u_enc(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _load_gateway():
    loader = importlib.machinery.SourceFileLoader("stickllm_gateway_dc", str(BIN / "stickllm-gateway"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. Gateway: /api/chat/status, cloud guard, session metadata, Vault/Ephemeral history
# ---------------------------------------------------------------------------


def test_gateway_direct_chat_cloud_guard_and_status(monkeypatch):
    gw = _load_gateway()

    monkeypatch.setattr(gw, "get_session_mode", lambda: "ephemeral")
    assert gw._direct_chat_cloud_rejected({"messages": [{"role": "user", "content": "hi"}]}) is None
    assert gw._direct_chat_cloud_rejected({"provider": "local"}) is None
    assert gw._direct_chat_cloud_rejected({"provider": "llama.cpp"}) is None
    assert gw._direct_chat_cloud_rejected({"provider": "strata"}) is None
    err = gw._direct_chat_cloud_rejected({"cloud": True})
    assert err is not None and err["error"] == "cloud_blocked_in_mode" and err["mode"] == "ephemeral"
    err2 = gw._direct_chat_cloud_rejected({"provider": "openai"})
    assert err2 is not None and err2["error"] == "cloud_blocked_in_mode"

    monkeypatch.setattr(gw, "get_session_mode", lambda: "vault")
    assert gw._direct_chat_cloud_rejected({"provider": "anthropic"})["mode"] == "vault"

    monkeypatch.setattr(gw, "get_session_mode", lambda: "public")
    assert gw._direct_chat_cloud_rejected({"cloud": True}) is None

    # direct_chat_status reports active model/engine without needing A0 or vault
    monkeypatch.setattr(gw, "get_session_mode", lambda: "ephemeral")
    monkeypatch.setattr(gw, "http_json", lambda url, timeout=3: {"status": "ok"})
    monkeypatch.setattr(gw, "resolve_model", lambda: ("Qwen3-14B", "/models/qwen3-14b.gguf", "qwen3-14b.gguf", {}))
    monkeypatch.setattr(gw, "_active_experimental_engine", lambda: "llama.cpp")
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": False})
    monkeypatch.setattr(gw, "chats_available", lambda: (False, "ephemeral"))
    st = gw.direct_chat_status()
    assert st["ok"] is True
    assert st["ready"] is True
    assert st["engine"] == "llama.cpp"
    assert st["model"] == "Qwen3-14B"
    assert st["provider"] == "local"
    assert st["session_mode"] == "ephemeral"
    assert st["cloud_allowed"] is False
    assert st["history_saved"] is False
    assert st["vault_unlocked"] is False
    # Zero secret keys exposed
    for forbidden in ("api_key", "key", "secret", "passcode", "token"):
        assert forbidden not in st


def test_gateway_direct_chat_status_vault_and_public(monkeypatch):
    gw = _load_gateway()
    monkeypatch.setattr(gw, "http_json", lambda url, timeout=3: {"status": "ok"})
    monkeypatch.setattr(gw, "resolve_model", lambda: ("Mistral", "/models/mistral.gguf", "mistral.gguf", {}))
    monkeypatch.setattr(gw, "_active_experimental_engine", lambda: "strata")

    monkeypatch.setattr(gw, "get_session_mode", lambda: "vault")
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": True})
    monkeypatch.setattr(gw, "chats_available", lambda: (True, ""))
    st_v = gw.direct_chat_status()
    assert st_v["engine"] == "strata"
    assert st_v["history_saved"] is True
    assert st_v["vault_unlocked"] is True
    assert st_v["cloud_allowed"] is False

    monkeypatch.setattr(gw, "get_session_mode", lambda: "public")
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": False})
    monkeypatch.setattr(gw, "chats_available", lambda: (False, "public"))
    st_p = gw.direct_chat_status()
    assert st_p["history_saved"] is False
    assert st_p["cloud_allowed"] is True
    assert st_p["provider"] == "local"


def test_gateway_live_direct_chat_stream_stop_and_history_modes(monkeypatch, tmp_path):
    """End-to-end HTTP test against the real gateway Handler + mock local :8080 engine."""
    gw = _load_gateway()

    tokens_to_send = ["Hello", " from", " local", " model!"]
    release_tail = threading.Event()
    slow_mode = {"slow": False}

    class FakeLlama(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def do_GET(self):
            if self.path == "/health":
                body = json.dumps({"status": "ok"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "test-local-7b.gguf"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or "0")
            _ = json.loads(self.rfile.read(n).decode("utf-8"))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for idx, tok in enumerate(tokens_to_send):
                if slow_mode["slow"] and idx == 1:
                    release_tail.wait(timeout=3.0)
                frame = json.dumps({"choices": [{"delta": {"content": tok}}]})
                try:
                    self.wfile.write(f"data: {frame}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except OSError:
                    return
            try:
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except OSError:
                return

    llama_srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlama)
    llama_port = llama_srv.server_address[1]
    threading.Thread(target=llama_srv.serve_forever, daemon=True).start()

    session_state = {"mode": "ephemeral", "vault_open": False}
    class _PosixStrPath(type(tmp_path)):
        def __str__(self):
            return super().__str__().replace("\\", "/")

    vault_mnt = _PosixStrPath(tmp_path / "vault")
    vault_dir = _PosixStrPath(vault_mnt / "chats")
    vault_dir.mkdir(parents=True)

    monkeypatch.setattr(gw, "LLAMA", f"http://127.0.0.1:{llama_port}")
    monkeypatch.setattr(gw, "get_session_mode", lambda: session_state["mode"])
    monkeypatch.setattr(gw, "resolve_model", lambda: ("Test-7B", "/models/test-local-7b.gguf", "test-local-7b.gguf", {}))
    monkeypatch.setattr(gw, "_active_experimental_engine", lambda: "llama.cpp")
    monkeypatch.setattr(gw, "vault_health", lambda: {"mounted": session_state["vault_open"]})
    monkeypatch.setattr(gw, "VAULT_MNT", vault_mnt)
    monkeypatch.setattr(gw, "_store_mounted", lambda p: bool(session_state["vault_open"]))
    monkeypatch.setattr(gw, "_chat_sync_bg", lambda: None)
    monkeypatch.setattr(
        gw,
        "chats_available",
        lambda: (True, "") if (session_state["mode"] == "vault" and session_state["vault_open"]) else (False, "ephemeral"),
    )
    monkeypatch.setattr(
        gw,
        "active_chats_root",
        lambda: (vault_dir, "ssd") if (session_state["mode"] == "vault" and session_state["vault_open"]) else (None, None),
    )

    gw_srv = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    gw_port = gw_srv.server_address[1]
    threading.Thread(target=gw_srv.serve_forever, daemon=True).start()

    try:
        base = f"http://127.0.0.1:{gw_port}"

        # 1) GET /api/chat/status works without A0 or vault
        with urllib.request.urlopen(f"{base}/api/chat/status", timeout=5) as r:
            st = json.loads(r.read().decode())
        assert st["ok"] is True and st["ready"] is True
        assert st["engine"] == "llama.cpp" and st["model"] == "Test-7B"
        assert st["session_mode"] == "ephemeral" and st["history_saved"] is False

        # 2) POST /api/chat rejects explicit cloud request in Ephemeral mode
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps({"messages": [{"role": "user", "content": "hi"}], "cloud": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req, timeout=5)
        assert ei.value.code == 403
        err_body = json.loads(ei.value.read().decode())
        assert err_body["error"] == "cloud_blocked_in_mode"

        # 3) POST /api/chat streams SSE tokens + stickllm_session meta + done
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps({"messages": [{"role": "user", "content": "hello"}], "stream": True, "web": "off"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        events = []
        with urllib.request.urlopen(req, timeout=5) as r:
            assert "text/event-stream" in (r.headers.get("Content-Type") or "")
            for raw in r:
                line = raw.decode("utf-8").strip()
                if line.startswith("data:"):
                    events.append(json.loads(line[5:].strip()))
        assert events[0]["stickllm_session"]["mode"] == "ephemeral"
        assert events[0]["stickllm_session"]["provider"] == "local"
        assert events[0]["stickllm_session"]["history_saved"] is False
        deltas = "".join(e.get("content", "") for e in events if not e.get("done"))
        assert deltas == "Hello from local model!"
        assert events[-1].get("done") is True

        # 4) Ephemeral mode refuses POST /api/chats persistence
        req = urllib.request.Request(
            f"{base}/api/chats",
            data=json.dumps({"title": "temp", "messages": [{"role": "user", "content": "x"}]}).encode(),
            headers={"Content-Type": "application/json", "X-StickLLM-Client": "ui"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as ei2:
            urllib.request.urlopen(req, timeout=5)
        assert ei2.value.code == 400
        assert list(vault_dir.iterdir()) == []

        # 5) Vault mode saves and lists chats
        session_state["mode"] = "vault"
        session_state["vault_open"] = True
        req = urllib.request.Request(
            f"{base}/api/chats",
            data=json.dumps(
                {
                    "title": "Saved direct chat",
                    "messages": [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hi"}],
                }
            ).encode(),
            headers={"Content-Type": "application/json", "X-StickLLM-Client": "ui"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            saved = json.loads(r.read().decode())
        assert saved["ok"] is True and saved.get("id")
        with urllib.request.urlopen(f"{base}/api/chats", timeout=5) as r:
            listed = json.loads(r.read().decode())
        assert listed["ok"] is True and any(c["id"] == saved["id"] for c in listed["chats"])

        # 6) POST /api/chat/stop cancels an in-flight stream
        slow_mode["slow"] = True
        release_tail.clear()
        stream_events = []

        def _run_slow():
            r_req = urllib.request.Request(
                f"{base}/api/chat",
                data=json.dumps({"messages": [{"role": "user", "content": "slow"}], "stream": True, "web": "off"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(r_req, timeout=8) as resp:
                for raw in resp:
                    line = raw.decode("utf-8").strip()
                    if line.startswith("data:"):
                        stream_events.append(json.loads(line[5:].strip()))

        t = threading.Thread(target=_run_slow, daemon=True)
        t.start()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and len(stream_events) < 2:
            time.sleep(0.02)
        stop_req = urllib.request.Request(f"{base}/api/chat/stop", data=b"{}", method="POST")
        threading.Timer(0.05, release_tail.set).start()
        with urllib.request.urlopen(stop_req, timeout=5) as r:
            stopped = json.loads(r.read().decode())
        assert stopped["ok"] is True
        t.join(timeout=5.0)
        assert any(e.get("done") and e.get("stopped") for e in stream_events)
    finally:
        release_tail.set()
        gw_srv.shutdown()
        llama_srv.shutdown()


# ---------------------------------------------------------------------------
# 2. StickLink mux: allowlist, stick_event streaming, incremental http_chunk, stop/cancel
# ---------------------------------------------------------------------------


def test_mux_allowlist_direct_chat_routes():
    for p in (
        "/api/chat",
        "/api/chat/stop",
        "/api/chat/status",
        "/api/chats",
        "/api/chats/abc123",
        "/api/chat-store",
    ):
        assert path_allowed(p), f"expected {p} allowed"
    for p in ("/api/cloud-config", "/api/system", "/api/control", "/api/vault"):
        assert not path_allowed(p), f"expected {p} denied"


class _FakeStreamResp:
    """Line-yielding mock HTTPResponse gated by an event so tests prove true streaming before EOF."""

    def __init__(self, chunks: list[bytes], gate: threading.Event | None = None, gate_after: int = 1):
        self._chunks = list(chunks)
        self._idx = 0
        self._gate = gate
        self._gate_after = gate_after
        self.closed = False

    def readline(self) -> bytes:
        if self.closed or self._idx >= len(self._chunks):
            return b""
        if self._gate is not None and self._idx == self._gate_after:
            self._gate.wait(timeout=4.0)
        if self.closed:
            return b""
        out = self._chunks[self._idx]
        self._idx += 1
        return out

    def close(self) -> None:
        self.closed = True
        if self._gate is not None:
            self._gate.set()


class _FakeBridge:
    def __init__(self, stream_resp_factory=None, req_handler=None):
        self._stream_resp_factory = stream_resp_factory
        self._req_handler = req_handler
        self.calls: list[tuple[str, str]] = []

    def request(self, method, path, headers=None, body=None):
        self.calls.append((method, path))
        if self._req_handler:
            return self._req_handler(method, path, headers, body)
        return {"status": 200, "headers": {"content-type": "application/json"}, "body_b64": _b64u_enc(b'{"ok":true}')}

    def open_stream(self, method, path, headers=None, body=None, timeout=300):
        self.calls.append(("STREAM:" + method, path))
        if self._stream_resp_factory:
            return self._stream_resp_factory(method, path, headers, body)
        return {"status": 500, "headers": {}, "body": b"no factory", "stream": None}


def _make_mux(bridge: _FakeBridge, frames: list[dict]) -> AppMuxBridge:
    return AppMuxBridge(
        stick_https="https://127.0.0.1:8443",
        bridge_http=bridge,
        send_pt=lambda f: frames.append(f),
        log=lambda _m: None,
    )


def test_mux_stick_event_streaming_emits_before_eof_and_allows_concurrent_stop():
    gate = threading.Event()
    sse_lines = [
        b'data: {"stickllm_web":{"used":false,"results":[]},"stickllm_session":{"mode":"ephemeral","provider":"local","cloud_allowed":false,"history_saved":false}}\n',
        b"\n",
        b'data: {"content":"First "}\n',
        b"\n",
        b'data: {"content":"Second"}\n',
        b"\n",
        b'data: {"done":true,"stopped":false,"content":"First Second","reasoning":"","usage":{"total_tokens":5}}\n',
        b"\n",
    ]
    fake_resp = _FakeStreamResp(sse_lines, gate=gate, gate_after=4)
    stop_called = threading.Event()

    def on_req(method, path, headers, body):
        if path == "/api/chat/stop":
            stop_called.set()
            gate.set()
            return {
                "status": 200,
                "headers": {"content-type": "application/json"},
                "body_b64": _b64u_enc(b'{"ok":true,"stopped":true}'),
            }
        return {"status": 200, "headers": {"content-type": "application/json"}, "body_b64": _b64u_enc(b'{"ok":true}')}

    bridge = _FakeBridge(
        stream_resp_factory=lambda *a: {
            "status": 200,
            "headers": {"content-type": "text/event-stream; charset=utf-8"},
            "body": b"",
            "stream": fake_resp,
        },
        req_handler=on_req,
    )

    async def _run():
        frames: list[dict] = []
        mux = _make_mux(bridge, frames)
        req_body = json.dumps(
            {
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
                "stream_events": True,
                "stream_id": "dc-test-1",
            }
        ).encode()

        # handle() returns immediately without blocking on stream completion
        await mux.handle(
            {
                "t": "http_req",
                "id": "r1",
                "method": "POST",
                "path": "/api/chat",
                "headers": {"Content-Type": "application/json"},
                "body_b64": _b64u_enc(req_body),
            }
        )

        # Wait until 202 ACK + chat_meta + first chat_delta arrive BEFORE gate is released
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if any(f.get("event") == "chat_delta" and f.get("content") == "First " for f in frames):
                break
            await asyncio.sleep(0.01)

        ack = next(f for f in frames if f.get("t") == "http_res" and f.get("id") == "r1")
        assert ack["status"] == 202
        ack_json = json.loads(_b64u_dec(ack["body_b64"]).decode())
        assert ack_json == {"ok": True, "streaming": True, "stream_id": "dc-test-1"}

        meta = next(f for f in frames if f.get("event") == "chat_meta")
        assert meta["stream_id"] == "dc-test-1"
        assert meta["session"]["mode"] == "ephemeral"
        assert meta["session"]["provider"] == "local"

        assert any(f.get("event") == "chat_delta" and f.get("content") == "First " for f in frames)
        assert not any(f.get("event") == "chat_done" for f in frames)

        # While still streaming, send POST /api/chat/stop concurrently through the SAME mux
        await mux.handle({"t": "http_req", "id": "r-stop", "method": "POST", "path": "/api/chat/stop"})
        assert stop_called.is_set()
        assert any(f.get("t") == "http_res" and f.get("id") == "r-stop" and f.get("status") == 200 for f in frames)

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if any(f.get("event") == "chat_done" for f in frames):
                break
            await asyncio.sleep(0.01)

        done = next(f for f in frames if f.get("event") == "chat_done")
        assert done["stream_id"] == "dc-test-1"
        assert done["done"] is True
        assert done["content"] == "First Second"
        assert done["usage"] == {"total_tokens": 5}

        seqs = [f["seq"] for f in frames if f.get("t") == "stick_event" and f.get("stream_id") == "dc-test-1"]
        assert seqs == list(range(len(seqs)))
        mux.close()

    asyncio.run(_run())


def test_mux_stick_event_large_content_omitted_in_done_to_stay_under_box_limit():
    big = "A" * 40000
    sse_lines = [
        f'data: {{"done":true,"stopped":false,"content":"{big}","reasoning":""}}\n'.encode(),
        b"\n",
    ]
    bridge = _FakeBridge(
        stream_resp_factory=lambda *a: {
            "status": 200,
            "headers": {"content-type": "text/event-stream"},
            "body": b"",
            "stream": _FakeStreamResp(sse_lines),
        }
    )

    async def _run():
        frames: list[dict] = []
        mux = _make_mux(bridge, frames)
        await mux.handle(
            {
                "t": "http_req",
                "id": "r-big",
                "method": "POST",
                "path": "/api/chat",
                "headers": {"Content-Type": "application/json", "X-StickLink-Stream": "events"},
                "body_b64": _b64u_enc(b'{"messages":[{"role":"user","content":"long"}],"stream":true}'),
            }
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not any(f.get("event") == "chat_done" for f in frames):
            await asyncio.sleep(0.01)
        done = next(f for f in frames if f.get("event") == "chat_done")
        assert done.get("content_omitted") is True
        assert "content" not in done
        assert len(json.dumps(done).encode("utf-8")) < 1024
        mux.close()

    asyncio.run(_run())


def test_mux_incremental_http_chunk_sse_and_http_cancel():
    gate = threading.Event()
    sse_lines = [
        b'data: {"delta":{"content":"Tok1"}}\n',
        b"\n",
        b'data: {"delta":{"content":"Tok2"}}\n',
        b"\n",
    ]
    fake_resp = _FakeStreamResp(sse_lines, gate=gate, gate_after=2)
    bridge = _FakeBridge(
        stream_resp_factory=lambda *a: {
            "status": 200,
            "headers": {"content-type": "text/event-stream; charset=utf-8"},
            "body": b"",
            "stream": fake_resp,
        }
    )

    async def _run():
        frames: list[dict] = []
        mux = _make_mux(bridge, frames)
        await mux.handle(
            {
                "t": "http_req",
                "id": "r-sse",
                "method": "POST",
                "path": "/api/chat",
                "headers": {"Content-Type": "application/json"},
                "body_b64": _b64u_enc(b'{"messages":[{"role":"user","content":"hi"}],"stream":true}'),
            }
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if any(f.get("t") == "http_chunk" and f.get("id") == "r-sse" and not f.get("eof") for f in frames):
                break
            await asyncio.sleep(0.01)

        head = next(f for f in frames if f.get("t") == "http_res" and f.get("id") == "r-sse")
        assert head["status"] == 200
        assert head.get("stream") is True
        assert "body_len" not in head
        assert head["headers"]["x-sticklink-stream"] == "1"

        first_chunk = next(f for f in frames if f.get("t") == "http_chunk" and f.get("id") == "r-sse")
        assert b"Tok1" in _b64u_dec(first_chunk["body_b64"])
        assert first_chunk["eof"] is False

        # Cancel mid-stream via http_cancel
        await mux.handle({"t": "http_cancel", "id": "r-sse"})
        assert fake_resp.closed is True

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if any(f.get("t") == "http_chunk" and f.get("id") == "r-sse" and f.get("eof") is True for f in frames):
                break
            await asyncio.sleep(0.01)
        assert any(f.get("t") == "http_chunk" and f.get("id") == "r-sse" and f.get("eof") is True for f in frames)
        mux.close()

    asyncio.run(_run())


def test_mux_stream_upstream_error_passes_through_without_events():
    bridge = _FakeBridge(
        stream_resp_factory=lambda *a: {
            "status": 403,
            "headers": {"content-type": "application/json"},
            "body": b'{"ok":false,"error":"cloud_blocked_in_mode"}',
            "stream": None,
        }
    )

    async def _run():
        frames: list[dict] = []
        mux = _make_mux(bridge, frames)
        await mux.handle(
            {
                "t": "http_req",
                "id": "r-err",
                "method": "POST",
                "path": "/api/chat",
                "headers": {"Content-Type": "application/json"},
                "body_b64": _b64u_enc(b'{"messages":[],"stream":true,"stream_events":true,"cloud":true}'),
            }
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not any(f.get("t") == "http_res" for f in frames):
            await asyncio.sleep(0.01)
        res = next(f for f in frames if f.get("t") == "http_res" and f.get("id") == "r-err")
        assert res["status"] == 403
        assert json.loads(_b64u_dec(res["body_b64"]).decode())["error"] == "cloud_blocked_in_mode"
        assert not any(f.get("t") == "stick_event" for f in frames)
        mux.close()

    asyncio.run(_run())


def test_local_bridge_open_stream_real_http():
    class FakeSSE(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or "0")
            _ = self.rfile.read(n)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'data: {"delta":{"content":"live"}}\n\n')
            self.wfile.flush()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeSSE)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        br = LocalA0Bridge(token="tok", origin=f"http://127.0.0.1:{port}")
        res = br.open_stream("POST", "/api/chat", {"Content-Type": "application/json"}, b'{"stream":true}')
        assert res["status"] == 200
        assert res["stream"] is not None
        line = res["stream"].readline()
        assert b"live" in line
        res["stream"].close()
    finally:
        srv.shutdown()


# ---------------------------------------------------------------------------
# 3. Kiosk UI: Direct Chat desktop app separate from Agent Zero + overlay mirror sync
# ---------------------------------------------------------------------------


def test_kiosk_ui_direct_chat_app_and_separation_from_agent_zero():
    djs = (UI / "desktop.js").read_text(encoding="utf-8")
    dcss = (UI / "desktop.css").read_text(encoding="utf-8")
    ajs = (UI / "app.js").read_text(encoding="utf-8")

    # Separate desktop app id ("directchat"), distinct from Agent Zero ("agent" / "chat")
    assert 'const DIRECT_CHAT = "directchat";' in djs
    assert 'directchat: { title: "Direct Chat"' in djs
    assert 'if (id === DIRECT_CHAT)' in djs
    # Does NOT call Agent Zero or lock behind vault
    dc_block = djs[djs.index("if (id === DIRECT_CHAT)"):]
    dc_block = dc_block[: dc_block.index('if (id === "settings")')]
    assert "agentZero" not in dc_block
    assert "openVaultModal" not in dc_block
    assert "loadVaultChats" in dc_block

    # CSS reveals #app inside Direct Chat WinBox while keeping Agent Zero / App Agent toggles hidden
    assert "body.deskMode .dk-directchat .wb-body > #app" in dcss
    assert "body.deskMode #app #a0Toggle" in dcss

    # app.js keeps sidebar/thread/composer visible inside Direct Chat (no longer display:none !important on #app children)
    hide_fn = ajs[ajs.index("function hideStickllmChatChrome()"):]
    hide_fn = hide_fn[: hide_fn.index("})();")]
    assert "#app .sidebar" not in hide_fn
    assert "#app .composer" not in hide_fn


def test_ui_mirrors_are_byte_identical():
    for name in ("index.html", "app.js", "style.css", "desktop.js"):
        assert (UI / name).read_bytes() == (OVERLAY_UI / name).read_bytes(), f"{name} out of sync with overlay/opt/stickllm/ui"
