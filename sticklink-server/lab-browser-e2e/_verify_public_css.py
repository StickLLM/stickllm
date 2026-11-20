#!/usr/bin/env python3
"""Public join URL: ensure critical CSS returns 200 and page is dark+usable."""
from __future__ import annotations

import json
import time
from pathlib import Path

import paramiko
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent / "state" / "phone-ui"
pw = Path.home().joinpath(".grokbot", "s60pw").read_text(encoding="utf-8").strip()


def join_url() -> str:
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


def main():
    url = join_url()
    print("join", url)
    bad = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(**p.devices["iPhone 13"], ignore_https_errors=True).new_page()
        page.set_extra_http_headers({"X-StickLLM-Client": "ui"})

        def on_response(r):
            if r.status >= 400 and (
                ".css" in r.url or "index.css" in r.url or "/css/" in r.url
            ):
                bad.append((r.status, r.url))

        page.on("response", on_response)
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_selector("#chat-input", timeout=60000)
        page.wait_for_timeout(5000)
        page.locator("button:has-text('menu')").first.click()
        page.wait_for_timeout(600)
        page.get_by_text("HelloWorld", exact=True).first.click()
        page.wait_for_timeout(3500)
        style = page.evaluate(
            """() => {
              const b = getComputedStyle(document.body);
              const hist = document.querySelector('#chat-history');
              const input = document.querySelector('#chat-input');
              const send = document.querySelector('#send-button');
              const left = document.querySelector('#left-panel');
              const hr = hist && hist.getBoundingClientRect();
              const ir = input && input.getBoundingClientRect();
              const sr = send && send.getBoundingClientRect();
              const lr = left && left.getBoundingClientRect();
              return {
                bg: b.backgroundColor,
                color: b.color,
                font: b.fontFamily,
                sidebarOpen: Alpine.store('sidebar').isOpen,
                leftX: lr && Math.round(lr.x),
                hist: hr && {w: Math.round(hr.width), h: Math.round(hr.height)},
                input: ir && {w: Math.round(ir.width), h: Math.round(ir.height), y: Math.round(ir.y)},
                send: sr && {w: Math.round(sr.width), x: Math.round(sr.x), y: Math.round(sr.y)},
              };
            }"""
        )
        page.screenshot(path=str(OUT / "verify-public-css.png"), full_page=False)
        (OUT / "verify-public-css.json").write_text(
            json.dumps({"style": style, "badCss": bad[:30]}, indent=2), encoding="utf-8"
        )
        print(json.dumps({"style": style, "badCss": bad[:20]}, indent=2))
        bg = style.get("bg") or ""
        # dark mode should not be near-white
        ok = (
            style.get("sidebarOpen") is False
            and (style.get("leftX") or 0) < -50
            and style.get("hist")
            and style["hist"]["w"] >= 300
            and style.get("input")
            and style["input"]["w"] >= 120
            and style.get("send")
            and not bad
            and "255, 255, 255" not in bg
            and "rgb(255, 255, 255)" not in bg
        )
        print("PASS", ok, "bg", bg, "badCss", len(bad))
        if not ok:
            raise SystemExit("public CSS/layout check failed")
        browser.close()


if __name__ == "__main__":
    main()
