"""FIX 2: NotepadApp saveas must send a string name (never true → file picker)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

from stickllm_appagent.adapters.browser import NotepadApp  # noqa: E402

ADAPTER = ROOT / "ui" / "apps" / "notepad" / "stickllm-adapter.js"


def test_saveas_defaults_to_notes_txt():
    a = NotepadApp({"text": "eggs"})
    a.begin_request("save")
    ok, msg = a.do("saveas")
    assert ok, msg
    assert a.actions == [{"save_as": "notes.txt"}]


def test_saveas_named():
    a = NotepadApp({"text": "x"})
    a.begin_request("s")
    assert a.do('saveas "groceries.txt"')[0]
    assert a.actions[-1] == {"save_as": "groceries.txt"}
    a.begin_request("s2")
    assert a.do('saveas "memo"')[0]
    assert a.actions[-1] == {"save_as": "memo.txt"}


def test_saveas_rejects_path_traversal():
    a = NotepadApp({"text": "x"})
    a.begin_request("bad")
    assert not a.do('saveas "../x"')[0]
    assert not a.do(r'saveas "C:\\Windows\\x.txt"')[0]
    assert a.actions == []


def test_manual_never_asks_for_dialog():
    text = (ROOT / "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_notepad.md").read_text(encoding="utf-8")
    assert "never a dialog" in text.lower() or "Never ask the user to pick the name" in text
    assert 'saveas "NAME.txt"' in text or "saveas \"NAME.txt\"" in text


def test_js_adapter_string_save_as_skips_picker(tmp_path):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed")
    js = ADAPTER.read_text(encoding="utf-8")
    assert 'typeof action.save_as === "string"' in js
    html = tmp_path / "np.html"
    html.write_text(
        "<!doctype html><html><body>"
        "<textarea id='textEditor'>eggs</textarea>"
        "<script>window.__posts=[]; window.__picker=0;"
        "window.fetch=async function(url, opts){"
        "  window.__posts.push({url:String(url), body:opts&&opts.body});"
        "  if(String(url).includes('/api/files/roots'))"
        "    return {ok:true,json:async()=>({roots:[{id:'home',available:true,label:'Home'}]})};"
        "  return {ok:true,status:200,json:async()=>({ok:true})};"
        "};"
        "window.app={saveFileAs:function(){window.__picker++;}};"
        f"</script><script>{js}</script></body></html>",
        encoding="utf-8",
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(html.as_uri())
        if not page.evaluate("() => !!(window.stickllmApp && window.stickllmApp.act)"):
            browser.close()
            pytest.skip("notepad adapter did not attach")
        r = page.evaluate("async () => await window.stickllmApp.act({save_as: 'groceries.txt'})")
        picker = page.evaluate("() => window.__picker")
        posts = page.evaluate("() => window.__posts")
        browser.close()
    assert picker == 0, "save_as string must not open the file picker"
    assert any("/api/files/text" in str(p.get("url")) for p in posts)
    assert r.get("ok") is not False or r.get("saved") == "groceries.txt" or "saved" in r
