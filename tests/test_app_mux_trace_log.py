"""ISS-152 / MX1: every mux http_req is logged on arrival, forbidden paths are logged, replies carry the id."""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

from sticklink.app_mux_bridge import AppMuxBridge  # noqa: E402
from sticklink.app_mux_bridge import b64u  # noqa: E402

SRC = (ROOT / "overlay" / "usr" / "local" / "lib" / "sticklink" / "app_mux_bridge.py").read_text(encoding="utf-8")


class _Http:
    token = "tok"
    origin = "https://127.0.0.1"

    def cookie_header(self):
        return ""

    def request(self, method, path, headers, body):
        return {"status": 200, "headers": {"content-type": "application/json"}, "body_b64": b64u(b'{"ok":true}')}


def _bridge():
    out: list[dict] = []
    logs: list[str] = []
    return AppMuxBridge(stick_https="https://127.0.0.1", bridge_http=_Http(), send_pt=out.append, log=logs.append), out, logs


def test_forbidden_path_is_answered_and_logged():
    b, out, logs = _bridge()
    asyncio.run(b.handle({"t": "http_req", "id": "rid-forbidden-1", "method": "GET", "path": "/app/chat/status?x=secret"}))
    assert [(m["t"], m["status"]) for m in out] == [("http_res", 403)]
    assert any("http_req id=rid-forbidden-1 GET /app/chat/status" in line for line in logs)
    assert any("-> 403 forbidden path" in line and "id=rid-forbidden-1" in line for line in logs)
    assert not any("secret" in line for line in logs), "query strings must not be logged"


def test_allowed_request_logs_arrival_and_reply_with_id():
    b, out, logs = _bridge()
    asyncio.run(b.handle({"t": "http_req", "id": "rid-status-2", "method": "GET", "path": "/api/chat/status"}))
    assert out and out[0]["status"] == 200
    assert logs[0] == "http_req id=rid-status-2 GET /api/chat/status"
    assert any(re.search(r"http GET /api/chat/status -> 200 \(\d+ B, up=\d+ms\) id=rid-status-2", line) for line in logs)


def test_log_lines_truncate_long_ids():
    b, _out, logs = _bridge()
    rid = "x" * 80
    asyncio.run(b.handle({"t": "http_req", "id": rid, "method": "GET", "path": "/api/chat/status"}))
    assert all(rid not in line for line in logs)
    assert any(f"id={'x' * 24}" in line for line in logs)


def test_no_alias_for_app_chat_status():
    # StickApp calls GET /api/chat/status (app.js request("GET", "/api/chat/status")); /app/* is not a stick route.
    assert '"/app/chat/status"' not in SRC
