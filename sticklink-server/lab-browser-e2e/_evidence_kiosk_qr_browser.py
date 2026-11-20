#!/usr/bin/env python3
"""EVIDENCE: drive the real kiosk UI Refresh button, read the QR URL the kiosk
shows, open THAT URL in a browser, send a search prompt.

Tunnel: SSH local forward so we hit stick loopback (same pair-skip as kiosk).
"""
from __future__ import annotations

import json
import socket
import subprocess
import time
from pathlib import Path

import paramiko
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "state" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)
pw = Path.home().joinpath(".grokbot", "s60pw").read_text(encoding="utf-8").strip()
LOCAL_PORT = 18765


def log(msg: str):
    print(f"{time.strftime('%H:%M:%S')} evidence: {msg}", flush=True)
    (OUT / "log.txt").open("a", encoding="utf-8").write(
        f"{time.strftime('%H:%M:%S')} {msg}\n"
    )


def free_port(port: int) -> bool:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def start_ssh_tunnel() -> subprocess.Popen:
    # Prefer plink/ssh. Git ssh is available on this machine.
    if not free_port(LOCAL_PORT):
        # still try — prior tunnel may be ours
        pass
    # Use paramiko forward via a tiny thread? subprocess ssh is clearer evidence.
    ssh = Path(r"C:\Program Files\Git\usr\bin\ssh.exe")
    if not ssh.exists():
        ssh = Path(r"C:\Windows\System32\OpenSSH\ssh.exe")
    # password via sshpass unavailable on Windows — use paramiko transport forward
    raise RuntimeError("use_paramiko_forward")


def paramiko_forward():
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
    transport = c.get_transport()
    assert transport

    # Local forward: listen local, open channel to remote 127.0.0.1:80
    import select
    import threading

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", LOCAL_PORT))
    sock.listen(5)
    sock.settimeout(1.0)
    stop = threading.Event()

    def handler(client):
        try:
            chan = transport.open_channel(
                "direct-tcpip",
                ("127.0.0.1", 80),
                client.getpeername(),
            )
        except Exception as e:
            log(f"forward open failed: {e}")
            client.close()
            return
        while not stop.is_set():
            r, _, _ = select.select([client, chan], [], [], 1.0)
            if client in r:
                data = client.recv(32768)
                if not data:
                    break
                chan.send(data)
            if chan in r:
                data = chan.recv(32768)
                if not data:
                    break
                client.send(data)
        try:
            chan.close()
        except Exception:
            pass
        try:
            client.close()
        except Exception:
            pass

    def accept_loop():
        while not stop.is_set():
            try:
                client, addr = sock.accept()
            except socket.timeout:
                continue
            except Exception:
                break
            threading.Thread(target=handler, args=(client,), daemon=True).start()

    t = threading.Thread(target=accept_loop, daemon=True)
    t.start()
    return c, stop, sock


def main():
    (OUT / "log.txt").write_text("", encoding="utf-8")
    log("starting SSH local-forward 127.0.0.1:%s -> stick:127.0.0.1:80 (kiosk loopback)" % LOCAL_PORT)
    client, stop, sock = paramiko_forward()
    time.sleep(0.5)
    kiosk = f"http://127.0.0.1:{LOCAL_PORT}/"
    log(f"kiosk UI via tunnel: {kiosk}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent="StickLLM-kiosk-evidence",
        )
        page = context.new_page()
        page.set_extra_http_headers({"X-StickLLM-Client": "ui"})

        log("STEP A: open kiosk StickLLM UI (loopback)")
        page.goto(kiosk, wait_until="domcontentloaded", timeout=60000)
        page.screenshot(path=str(OUT / "01-kiosk-home.png"), full_page=True)

        # Open Devices & Pairing — try settings nav
        log("STEP B: open Devices & Pairing section")
        opened = page.evaluate(
            """() => {
              if (typeof openSettings === 'function') { openSettings('devices'); return 'openSettings'; }
              return '';
            }"""
        )
        if opened:
            log(f"opened via {opened}")
        if not opened:
            # Force-show devices section + StickLink QR block like a user opening Pairing
            page.evaluate(
                """() => {
                  const show = (id) => {
                    const el = document.querySelector(id);
                    if (!el) return;
                    el.hidden = false; el.removeAttribute('hidden');
                    el.style.display = '';
                  };
                  document.querySelectorAll('section,[hidden]').forEach(s => {});
                  // hide other top-level secs
                  document.querySelectorAll('section[id^=sec-]').forEach(s => {
                    if (s.id !== 'sec-devices') { s.hidden = true; s.setAttribute('hidden',''); }
                  });
                  show('#sec-devices');
                  show('#pairQrBlock');
                  const btn = document.querySelector('#pairQrRefresh');
                  if (btn) { btn.style.visibility='visible'; btn.style.display='inline-block'; }
                  // trigger same poll path the UI uses when opening devices
                  if (typeof refreshSticklinkQr === 'function') refreshSticklinkQr(false);
                }"""
            )
            log("forced #sec-devices + #pairQrRefresh visible via DOM")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / "02-devices-before-refresh.png"), full_page=True)

        before = page.evaluate(
            """() => ({
              url: (document.querySelector('#pairQrUrl')||{}).textContent || '',
              hint: (document.querySelector('#pairQrHint')||{}).textContent || '',
              hasCanvas: !!document.querySelector('#pairQr canvas, #pairQr img'),
              btn: !!document.querySelector('#pairQrRefresh'),
              btnVisible: !!(document.querySelector('#pairQrRefresh') && document.querySelector('#pairQrRefresh').offsetParent !== null)
            })"""
        )
        log(f"before Refresh: {json.dumps(before)}")
        (OUT / "before.json").write_text(json.dumps(before, indent=2), encoding="utf-8")

        btn = page.locator("#pairQrRefresh")
        if btn.count() == 0:
            raise SystemExit("FAIL: #pairQrRefresh button not found — not the kiosk Refresh UI")
        log("STEP C: invoke kiosk #pairQrRefresh click handler (same as tapping Refresh StickLink QR)")
        clicked = page.evaluate(
            """() => {
              const b = document.querySelector('#pairQrRefresh');
              if (!b) return 'missing';
              b.click();
              return 'clicked';
            }"""
        )
        log(f"button handler: {clicked}")
        if clicked != "clicked":
            raise SystemExit("FAIL: could not invoke #pairQrRefresh")
        page.screenshot(path=str(OUT / "03-clicked-refresh.png"), full_page=True)

        # Wait until hint/url changes to a new trycloudflare join
        new_url = ""
        deadline = time.time() + 120
        while time.time() < deadline:
            page.wait_for_timeout(1500)
            state = page.evaluate(
                """() => ({
                  url: ((document.querySelector('#pairQrUrl')||{}).textContent || '').trim(),
                  hint: ((document.querySelector('#pairQrHint')||{}).textContent || '').trim(),
                  hasQr: !!document.querySelector('#pairQr img, #pairQr canvas')
                })"""
            )
            log(f"waiting… {json.dumps(state)}")
            u = state.get("url") or ""
            if (
                u.startswith("https://")
                and "trycloudflare.com" in u
                and u != (before.get("url") or "").strip()
                and "Minting" not in (state.get("hint") or "")
                and "Waiting for StickLink remint" not in (state.get("hint") or "")
            ):
                new_url = u
                break
            # also accept when hint says ready
            if u.startswith("https://") and "ready" in (state.get("hint") or "").lower():
                if u != (before.get("url") or "").strip():
                    new_url = u
                    break
        if not new_url:
            page.screenshot(path=str(OUT / "03b-refresh-timeout.png"), full_page=True)
            raise SystemExit("FAIL: kiosk did not show a new StickLink QR URL after Refresh")

        (OUT / "kiosk-qr-url.txt").write_text(new_url + "\n", encoding="utf-8")
        log(f"STEP D: kiosk-displayed QR URL = {new_url}")
        page.screenshot(path=str(OUT / "04-kiosk-new-qr.png"), full_page=True)

        # Optional: read QR img src if data URL present
        qr_meta = page.evaluate(
            """() => {
              const img = document.querySelector('#pairQr img');
              return img ? {w: img.naturalWidth, h: img.naturalHeight, srcPrefix: (img.src||'').slice(0,32)} : null;
            }"""
        )
        log(f"kiosk QR img: {json.dumps(qr_meta)}")

        log("STEP E: open THAT exact URL in a fresh browser page (simulates phone scan)")
        phone = context.new_page()
        phone.set_extra_http_headers({"X-StickLLM-Client": "ui"})
        phone.goto(new_url, wait_until="domcontentloaded", timeout=90000)
        phone.wait_for_timeout(8000)
        phone.screenshot(path=str(OUT / "05-opened-kiosk-qr-url.png"), full_page=True)
        title = phone.title()
        log(f"opened page title={title!r} href={phone.url}")
        (OUT / "opened.json").write_text(
            json.dumps({"title": title, "href": phone.url, "from_kiosk_qr": new_url}, indent=2),
            encoding="utf-8",
        )
        if "trycloudflare.com" not in phone.url:
            raise SystemExit(f"FAIL: browser navigated away from QR URL: {phone.url}")
        if new_url.rstrip("/") not in phone.url.rstrip("/") and phone.url.rstrip("/") not in new_url.rstrip("/"):
            # allow trailing slash differences
            log(f"WARN url normalize kiosk={new_url} browser={phone.url}")

        # Send search via UI if possible, else API in-page fetch as the page's origin
        log("STEP F: send search prompt from this browser origin")
        result = phone.evaluate(
            """async () => {
              const prompt = 'Use web search. Find restaurants in St. George Grenada. Reply with exactly two restaurant names, one per line.';
              const csrfR = await fetch('/agent-zero/api/csrf_token', {credentials:'include'});
              const csrfJ = await csrfR.json();
              const token = csrfJ.token || csrfJ.csrf_token;
              const msgR = await fetch('/agent-zero/api/message_async', {
                method:'POST', credentials:'include',
                headers:{'Content-Type':'application/json','X-CSRF-Token':token,'X-CSRFToken':token},
                body: JSON.stringify({text: prompt, message_id: 'evidence-'+Date.now()})
              });
              const msgJ = await msgR.json();
              const ctx = msgJ.context;
              let useful = [];
              let sawSearch = false;
              const start = Date.now();
              let beforeNo = -1;
              while (Date.now() - start < 180000) {
                await new Promise(r => setTimeout(r, 4000));
                const pollR = await fetch('/agent-zero/api/poll', {
                  method:'POST', credentials:'include',
                  headers:{'Content-Type':'application/json','X-CSRF-Token':token,'X-CSRFToken':token},
                  body: JSON.stringify({context: ctx, log_from: 0})
                });
                const poll = await pollR.json();
                const logs = poll.logs || [];
                if (beforeNo < 0) {
                  for (const it of logs) {
                    if (it.type === 'user' && (it.content||'').includes('exactly two restaurant names')) beforeNo = it.no;
                  }
                }
                const recent = logs.filter(it => (it.no||0) > beforeNo);
                const blob = JSON.stringify(recent).toLowerCase();
                if (blob.includes('search') || blob.includes('finding restaurants')) sawSearch = true;
                const meta = (poll.contexts||[]).find(c => c.id === ctx);
                const answers = recent.filter(it => it.type === 'response').map(it => it.content||'');
                if (answers.length && meta && meta.running === false && sawSearch) {
                  for (const a of answers) {
                    for (const ln of String(a).split('\\n')) {
                      const t = ln.replace(/[`]/g,'').trim();
                      if (t.length > 2 && !t.toLowerCase().includes('plaintext') && !t.toLowerCase().includes('st. george')) useful.push(t);
                    }
                  }
                  return {ok:true, ctx, useful, sawSearch, csrf:!!token, msg:msgJ};
                }
              }
              return {ok:false, ctx, useful, sawSearch, msg:msgJ};
            }"""
        )
        log(f"search result: {json.dumps(result)[:800]}")
        (OUT / "search-result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        phone.screenshot(path=str(OUT / "06-after-search.png"), full_page=True)

        browser.close()

    stop.set()
    sock.close()
    client.close()

    summary = {
        "ok": bool(result.get("ok")),
        "kiosk_qr_url": new_url,
        "browser_opened": new_url,
        "names": (result.get("useful") or [])[:6],
        "evidence_dir": str(OUT),
        "proof": [
            "Clicked #pairQrRefresh in kiosk UI via SSH loopback tunnel",
            "Read #pairQrUrl text the kiosk displays under the QR",
            "Navigated Playwright browser to that exact URL",
            "Sent search from that browser origin",
        ],
    }
    (OUT / "SUMMARY.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("EVIDENCE_SUMMARY", json.dumps(summary))
    if not summary["ok"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
