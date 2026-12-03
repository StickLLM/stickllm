#!/usr/bin/env python3
"""Lab verification script for incremental Direct Chat streaming over StickLink.

Proves that partial assistant text (`chat_delta` events / SSE chunks) arrives
over the stick gateway -> LocalA0Bridge -> AppMuxBridge path *while* the model
is still generating, rather than being buffered until the upstream response ends.

Usage:
  1. Self-contained local proof (mock llama + real stickllm-gateway + LocalA0Bridge + AppMuxBridge):
       python3 scripts/test-direct-chat-stream-lab.py --mock

  2. Live lab stick proof (requires SSH / lab-grant or StickLink tunnel against 10.0.0.165):
       python3 scripts/test-direct-chat-stream-lab.py --url http://10.0.0.165 --token <PAIR_TOKEN>
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _load_mod(name: str, rel_path: str):
    path = REPO / rel_path
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def run_mock_sticklink_stream_proof() -> dict:
    """Run real Gateway + LocalA0Bridge + AppMuxBridge and assert mid-stream delta delivery."""
    gw = _load_mod("stickllm_gateway_lab", "overlay/usr/local/bin/stickllm-gateway")
    sys.path.insert(0, str(REPO / "overlay" / "usr" / "local" / "lib"))
    from sticklink.app_mux_bridge import AppMuxBridge
    peer_mod = _load_mod("sticklink_peer_lab", "overlay/usr/local/lib/sticklink/methodc_peer.py")

    first_delta_seen = threading.Event()
    second_chunk_released = threading.Event()
    timestamps: dict[str, float] = {}

    class MockLlama(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            ev1 = json.dumps({"choices": [{"delta": {"content": "Hello "}}]}).encode()
            self.wfile.write(b"data: " + ev1 + b"\n\n")
            self.wfile.flush()
            timestamps["llama_token1_sent"] = time.monotonic()

            # Block the second token until the StickLink client actually receives token 1!
            if not first_delta_seen.wait(timeout=5.0):
                raise RuntimeError("StickLink client did not receive token 1 while model was mid-stream")
            second_chunk_released.set()

            ev2 = json.dumps({"choices": [{"delta": {"content": "StickLink!"}}]}).encode()
            self.wfile.write(b"data: " + ev2 + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            timestamps["llama_token2_sent"] = time.monotonic()

    llama_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockLlama)
    gw_srv = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)

    tmp = Path(tempfile.mkdtemp(prefix="stickllm-stream-lab-"))
    gw.RUN_DIR = tmp
    gw.SESSION_MODE_PATH = tmp / "session-mode.json"
    gw.LLAMA = f"http://127.0.0.1:{llama_srv.server_address[1]}"
    gw.load_auth = lambda: {"require_pair": False, "paired": False}
    gw.resolve_model = lambda: ("LabModel", "/models/lab.gguf", "lab.gguf", {})
    gw.vault_health = lambda: {"mounted": False}
    gw.augment_with_web = lambda msgs, force=False: (msgs, [])

    t_llama = threading.Thread(target=llama_srv.serve_forever, daemon=True)
    t_gw = threading.Thread(target=gw_srv.serve_forever, daemon=True)
    t_llama.start()
    t_gw.start()

    try:
        async def _drive() -> dict:
            sent_frames: list[dict] = []
            done_ev = asyncio.Event()

            def _send_pt(frame: dict) -> None:
                sent_frames.append(frame)
                if frame.get("t") == "stick_event" and frame.get("event") == "chat_delta":
                    timestamps.setdefault("sticklink_first_delta", time.monotonic())
                    first_delta_seen.set()
                elif frame.get("t") == "stick_event" and frame.get("event") in ("chat_done", "chat_error"):
                    timestamps["sticklink_done"] = time.monotonic()
                    done_ev.set()

            origin = f"http://127.0.0.1:{gw_srv.server_address[1]}"
            bridge_http = peer_mod.LocalA0Bridge("", origin)
            mux = AppMuxBridge(
                stick_https=origin,
                bridge_http=bridge_http,
                send_pt=_send_pt,
                log=lambda *_: None,
            )
            req_body = json.dumps({"messages": [{"role": "user", "content": "hi"}], "stream": True}).encode()
            await mux.handle(
                {
                    "t": "http_req",
                    "id": "lab-stream-1",
                    "method": "POST",
                    "path": "/api/chat",
                    "stream": "events",
                    "stream_id": "s1",
                    "headers": {
                        "content-type": "application/json",
                        "x-stickllm-client": "ui",
                    },
                    "body_b64": base64.urlsafe_b64encode(req_body).decode("ascii").rstrip("="),
                }
            )
            await asyncio.wait_for(done_ev.wait(), timeout=8.0)
            deltas = [f.get("content") or f.get("reasoning") or "" for f in sent_frames if f.get("event") == "chat_delta"]
            done_frames = [f for f in sent_frames if f.get("event") == "chat_done"]
            return {
                "ok": bool(deltas and second_chunk_released.is_set() and done_frames),
                "deltas": deltas,
                "first_delta_before_token2": (
                    timestamps["sticklink_first_delta"] < timestamps["llama_token2_sent"]
                ),
                "lead_ms": round(
                    (timestamps["llama_token2_sent"] - timestamps["sticklink_first_delta"]) * 1000, 2
                ),
                "done": done_frames[0] if done_frames else None,
            }

        result = asyncio.run(_drive())
    finally:
        gw_srv.shutdown()
        gw_srv.server_close()
        llama_srv.shutdown()
        llama_srv.server_close()
    assert result["ok"] and result["first_delta_before_token2"], result
    return result


def run_live_sse_probe(base_url: str, token: str | None) -> dict:
    """Measure inter-token arrival times on a live stick SSE /api/chat stream."""
    url = base_url.rstrip("/") + "/api/chat"
    payload = json.dumps(
        {"messages": [{"role": "user", "content": "Count 1 to 10 slowly with spaces."}], "stream": True, "max_tokens": 64}
    ).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-StickLLM-Client": "ui",
        "Accept": "text/event-stream",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    t0 = time.monotonic()
    arrivals: list[tuple[float, str]] = []
    with urllib.request.urlopen(req, timeout=60) as resp:
        while True:
            line = resp.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("data:"):
                continue
            raw = text[5:].strip()
            try:
                ev = json.loads(raw)
            except Exception:
                continue
            if ev.get("content") or ev.get("reasoning"):
                arrivals.append((round(time.monotonic() - t0, 4), ev.get("content") or ev.get("reasoning")))
            if ev.get("done"):
                break
    span = round(arrivals[-1][0] - arrivals[0][0], 4) if len(arrivals) >= 2 else 0.0
    return {
        "ok": len(arrivals) >= 2 and span > 0.0,
        "chunk_count": len(arrivals),
        "first_chunk_s": arrivals[0][0] if arrivals else None,
        "last_chunk_s": arrivals[-1][0] if arrivals else None,
        "incremental_span_s": span,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mock", action="store_true", help="Run self-contained StickLink mock proof")
    ap.add_argument("--url", help="Live stick gateway base URL (e.g. http://10.0.0.165)")
    ap.add_argument("--token", help="Paired Bearer token for live probe")
    args = ap.parse_args()
    if args.url:
        res = run_live_sse_probe(args.url, args.token)
    else:
        res = run_mock_sticklink_stream_proof()
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
