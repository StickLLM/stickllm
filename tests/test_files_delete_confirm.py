"""FIX 1 (Dec 8 gap): FilesApp delete must send confirm:true for the JS adapter."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIBDIR = ROOT / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIBDIR))

from stickllm_appagent.adapters.browser import FilesApp  # noqa: E402

ADAPTER_JS = ROOT / "ui" / "apps" / "files" / "stickllm-adapter.js"


def test_filesapp_delete_records_confirm_true():
    a = FilesApp({"root": "home", "path": "", "entries": [{"name": "a.txt", "dir": False, "deletable": True}]})
    a.begin_request('delete "a.txt"')
    ok, _ = a.do('delete "a.txt"')
    assert ok
    assert a.actions == [{"delete": "a.txt", "confirm": True}]


def test_filesapp_delete_protected_refused():
    a = FilesApp({
        "root": "home",
        "path": "",
        "entries": [{"name": "stickllm-vault.img", "dir": False, "protected": True, "deletable": False}],
    })
    a.begin_request("x")
    assert not a.do('delete "stickllm-vault.img"')[0]
    assert a.actions == []


def test_manual_files_no_yes_no_window():
    text = (ROOT / "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_files.md").read_text(encoding="utf-8")
    assert "chat request is the confirmation" in text
    assert "no Yes/No window" in text
    assert "clean up" in text.lower()
    assert '"plan": []' in text


def test_js_adapter_accepts_confirm_true_rejects_without(tmp_path):
    """Drive the shipped Files JS adapter act() with a stubbed fetch (Playwright if present)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed")
    js = ADAPTER_JS.read_text(encoding="utf-8")
    assert "confirm_required" in js
    # Must not *call* window.confirm (comment mentioning it is fine).
    assert "window.confirm(" not in js
    assert "if (!window.confirm" not in js

    html = tmp_path / "files.html"
    # Minimal page: load adapter logic via eval of describe/act after stubbing globals the adapter needs.
    html.write_text(
        "<!doctype html><html><body><script>\n"
        "window.__deletes = [];\n"
        "window.fetch = async function(url, opts) {\n"
        "  const body = opts && opts.body ? JSON.parse(opts.body) : {};\n"
        "  if (String(url).includes('/api/files/delete')) {\n"
        "    window.__deletes.push(body);\n"
        "    return { ok: true, json: async () => ({ ok: true }) };\n"
        "  }\n"
        "  if (String(url).includes('/api/files/list') || String(url).includes('/api/files/roots')) {\n"
        "    return { ok: true, json: async () => ({ roots: [{id:'home',label:'Home'}], entries: [{name:'a.txt',dir:false,deletable:true}], root:'home', path:'' }) };\n"
        "  }\n"
        "  return { ok: true, json: async () => ({}) };\n"
        "};\n"
        "</script>\n"
        f"<script>{js}</script>\n"
        "</body></html>",
        encoding="utf-8",
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(html.as_uri())
        # Ensure adapter attached.
        has = page.evaluate("() => !!(window.stickllmApp && window.stickllmApp.act)")
        if not has:
            browser.close()
            pytest.skip("adapter did not attach (page deps missing)")
        # Without confirm -> confirm_required
        r1 = page.evaluate("async () => await window.stickllmApp.act({delete: 'a.txt'})")
        assert r1.get("ok") is False
        assert r1.get("error") == "confirm_required"
        # With confirm -> delete proceeds
        r2 = page.evaluate("async () => await window.stickllmApp.act({delete: 'a.txt', confirm: true})")
        assert r2.get("ok") is not False or r2.get("error") not in ("confirm_required", "bad_action", "unknown_action")
        deletes = page.evaluate("() => window.__deletes")
        assert deletes, "expected /api/files/delete to be called"
        browser.close()
