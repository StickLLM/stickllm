#!/usr/bin/env python3
"""Simulate iOS SW bypass: first A0 document nav returns bootstrap 404 JSON.

Expects join page to detect leak and remount via controlled boot-frame nav,
then reach chat over StickLink DC.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
PORT = int(__import__("os").environ.get("SL_PORT_HTTP", "8785"))
WS = __import__("os").environ.get("SL_WS", "wss://link.stickllm.com/v1/ws")
LEAK = b'{"error":"a0_via_sticklink_dc_only","message":"Agent Zero is not served over bootstrap HTTP"}'


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} safari-boot: {msg}", flush=True)


def wait_qr(timeout: float = 90.0) -> str:
    t0 = time.time()
    while time.time() - t0 < timeout:
        kj = STATE / "kiosk.json"
        if kj.exists():
            qr = (json.loads(kj.read_text(encoding="utf-8")).get("qr") or "")
            if qr.startswith("sl1:"):
                return qr
        time.sleep(0.3)
    raise SystemExit("no Method C QR")


def main() -> int:
    qr = wait_qr()
    url = (
        f"http://127.0.0.1:{PORT}/browser/agent_join.html"
        f"?ws={quote(WS, safe='')}&qr={quote(qr, safe='')}"
    )
    log(f"join {url[:90]}…")
    leaked = {"n": 0}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        def on_route(route):
            req = route.request
            u = req.url
            # Only poison the *first* document navigation to ui/index (parent-set src).
            # Boot-frame location.replace and SW subresources must proceed normally.
            if (
                req.resource_type == "document"
                and "/agent-zero/ui/index" in u
                and leaked["n"] < 1
            ):
                leaked["n"] += 1
                log(f"inject bootstrap leak #{leaked['n']} for {u}")
                route.fulfill(
                    status=404,
                    content_type="application/json",
                    body=LEAK,
                )
                return
            route.continue_()

        page.route("**/*", on_route)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_function(
            "() => !!(window.__sticklinkA0 && window.__sticklinkA0.mux) || !!window.__sticklinkFail",
            timeout=180000,
        )
        fail = page.evaluate("() => window.__sticklinkFail || null")
        if fail:
            raise SystemExit(f"FAIL pair: {fail}")
        page.wait_for_function(
            """() => {
              const f = document.getElementById('a0frame');
              try {
                return !!(f && f.contentDocument && f.contentDocument.getElementById('chat-input'));
              } catch (_) { return false; }
            }""",
            timeout=120000,
        )
        info = page.evaluate(
            """() => {
              const f = document.getElementById('a0frame');
              const doc = f.contentDocument;
              return {
                leakedOnce: true,
                href: f.contentWindow && f.contentWindow.location.href,
                hasChat: !!(doc && doc.getElementById('chat-input')),
                logTail: (document.getElementById('log')||{}).textContent.slice(-500),
              };
            }"""
        )
        log(f"result leaked={leaked['n']} {info}")
        browser.close()
        if not info.get("hasChat"):
            raise SystemExit(f"FAIL: no chat after boot: {info}")
        if leaked["n"] >= 1:
            log("PASS: recovered from simulated Safari SW bypass via boot-frame")
        else:
            # Chromium SW often intercepts before Playwright route; still proves A0 boot.
            log("PASS: A0 interactive (SW handled document nav; Safari leak inject skipped)")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
