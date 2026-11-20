#!/usr/bin/env python3
"""Verify mobile: after selecting a chat, sidebar is closed and composer visible.

Uses local proxy by default (stable). Pass --public to hit stick join URL.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

import paramiko
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent / "state" / "phone-ui"
OUT.mkdir(parents=True, exist_ok=True)
pw = Path.home().joinpath(".grokbot", "s60pw").read_text(encoding="utf-8").strip()


def log(msg: str):
    print(f"{time.strftime('%H:%M:%S')} verify: {msg}", flush=True)


def join_url_public() -> str:
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(
        "192.168.72.50",
        username="stickllm",
        password=pw,
        timeout=20,
        allow_agent=False,
        look_for_keys=False,
    )
    try:
        _i, o, _e = c.exec_command(
            "curl -s -H 'X-StickLLM-Client: ui' http://127.0.0.1/api/pair/sticklink-join",
            timeout=20,
        )
        doc = json.loads(o.read().decode())
    finally:
        c.close()
    return str(doc["url"])


SNAP = """() => {
  const r = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return {
      class: (el.className||'').toString().slice(0,80),
      w: Math.round(b.width), h: Math.round(b.height),
      x: Math.round(b.x), y: Math.round(b.y),
    };
  };
  let sidebarOpen = null;
  try { sidebarOpen = Alpine.store('sidebar').isOpen; } catch(e) {}
  return {
    bodyClass: document.body.className,
    labUx: !!window.__stickllmLabUx,
    sidebarOpen,
    left: r('#left-panel'),
    right: r('#right-panel'),
    hist: r('#chat-history'),
    input: r('#chat-input'),
    send: r('#send-button'),
    inputSection: r('#input-section'),
  };
}"""


def assert_ok(c: dict, label: str):
    ok = (
        c.get("labUx")
        and c.get("sidebarOpen") is False
        and c.get("left")
        and c["left"]["x"] < -50
        and c.get("hist")
        and c["hist"]["w"] >= 300
        and c["hist"]["h"] >= 200
        and c.get("input")
        and c["input"]["w"] >= 120
        and c.get("send")
        and c["send"]["w"] >= 30
        and c["send"]["x"] + c["send"]["w"] <= 420
    )
    log(f"{label} PASS={ok} {json.dumps(c)}")
    if not ok:
        raise SystemExit(f"{label}: phone chat UI still corrupt after select")


def run(url: str, tag: str):
    log(f"{tag} url {url}")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(**p.devices["iPhone 13"], ignore_https_errors=True).new_page()
        page.set_extra_http_headers({"X-StickLLM-Client": "ui"})
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(8000)
        page.wait_for_selector("#chat-input", timeout=60000)
        w = page.evaluate(SNAP)
        log(f"{tag} welcome sidebarOpen={w.get('sidebarOpen')} labUx={w.get('labUx')}")
        page.locator("button:has-text('menu')").first.click()
        page.wait_for_timeout(800)
        page.get_by_text("HelloWorld", exact=True).first.click()
        page.wait_for_timeout(3500)
        c = page.evaluate(SNAP)
        (OUT / f"verify-{tag}.json").write_text(json.dumps(c, indent=2), encoding="utf-8")
        page.screenshot(path=str(OUT / f"verify-{tag}.png"), full_page=False)
        assert_ok(c, tag)
        browser.close()


def main():
    html = urllib.request.urlopen("http://127.0.0.1:8785/agent-zero/", timeout=30).read()
    if b"closeSidebar" not in html and b'store("sidebar")' not in html:
        raise SystemExit("proxy still serving old shim")
    log(f"shim ok bytes={len(html)}")
    run("http://127.0.0.1:8785/agent-zero/", "local")
    if "--public" in sys.argv:
        # wait for public csrf
        url = join_url_public()
        for i in range(20):
            try:
                req = urllib.request.Request(
                    url.rstrip("/") + "/api/csrf_token",
                    headers={"X-StickLLM-Client": "ui"},
                )
                with urllib.request.urlopen(req, timeout=15) as r:
                    if r.status == 200:
                        break
            except Exception as e:
                log(f"public wait {i+1}: {e}")
                time.sleep(1.5)
        else:
            raise SystemExit("public tunnel not ready")
        run(url, "public")


if __name__ == "__main__":
    main()
