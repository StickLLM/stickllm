#!/usr/bin/env python3
"""Reproduce Method C A0 iframe boot on WebKit (Safari engine)."""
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


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} webkit-boot: {msg}", flush=True)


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
    with sync_playwright() as p:
        browser = p.webkit.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_function(
            "() => !!(window.__sticklinkA0 && window.__sticklinkA0.mux) || !!window.__sticklinkFail",
            timeout=180000,
        )
        fail = page.evaluate("() => window.__sticklinkFail || null")
        log(f"fail={fail}")
        if fail:
            log("log=" + page.evaluate("() => (document.getElementById('log')||{}).textContent || ''"))
            raise SystemExit(f"FAIL pair: {fail}")
        page.wait_for_timeout(12000)
        info = page.evaluate(
            """async () => {
              const f = document.getElementById('a0frame');
              const sw = !!(navigator.serviceWorker && navigator.serviceWorker.controller);
              let frameHref = null, splashFail = null, hasChat = false, bodyText = '', frameSW = null;
              try {
                const doc = f.contentDocument;
                frameHref = f.contentWindow && f.contentWindow.location.href;
                bodyText = (doc && doc.body && doc.body.innerText || '').slice(0, 500);
                splashFail = /Unable to load Agent Zero|a0_via_sticklink|not served/i.test(bodyText);
                hasChat = !!(doc && (
                  doc.querySelector('#chat-input') ||
                  doc.querySelector('textarea') ||
                  doc.querySelector('#right-panel')
                ));
                frameSW = !!(f.contentWindow && f.contentWindow.navigator
                  && f.contentWindow.navigator.serviceWorker
                  && f.contentWindow.navigator.serviceWorker.controller);
              } catch (e) {
                return { sw, err: String(e) };
              }
              let asset = null;
              try {
                const r = await f.contentWindow.fetch('/agent-zero/index.css', { cache: 'no-store' });
                asset = { status: r.status, n: (await r.arrayBuffer()).byteLength };
              } catch (e) {
                asset = { err: String(e) };
              }
              return {
                sw, frameSW, frameHref, splashFail, hasChat, bodyText, asset,
                a0live: document.body.classList.contains('a0-live'),
              };
            }"""
        )
        log(f"result {info}")
        log("logtail=" + page.evaluate(
            "() => ((document.getElementById('log')||{}).textContent || '').slice(-900)"
        ))
        browser.close()
        if not info.get("sw"):
            raise SystemExit("FAIL: join page not SW-controlled")
        if info.get("splashFail"):
            raise SystemExit("FAIL: splash / bootstrap leak in iframe")
        if not info.get("hasChat"):
            raise SystemExit(f"FAIL: no chat UI in iframe: {info}")
        asset = info.get("asset") or {}
        if asset.get("status") != 200 or not asset.get("n"):
            raise SystemExit(f"FAIL: iframe asset via SW {asset}")
        log("PASS: WebKit A0 iframe on StickLink SW→DC")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
