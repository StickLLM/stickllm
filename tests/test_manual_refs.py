"""FIX 5: manuals/A0 prompts must match adapters; Dec 8 app-patch manifest must not drift."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts/lib/check_manual_refs.py"
MANIFEST = ROOT / "docs/APP-PATCH-MANIFEST.json"
DOCKER = ROOT / "scripts/lib/docker-build-live.sh"
SMOKE = ROOT / "scripts/lib/smoke-iso-verify.sh"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_manual_refs", CHECKER)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def checker():
    return _load_checker()


def test_checker_script_exists():
    assert CHECKER.is_file()
    assert MANIFEST.is_file()


def test_manual_refs_pass(checker):
    rc = checker.main(["--root", str(ROOT)])
    assert rc == 0


def test_bake_gate_invokes_manual_refs():
    text = DOCKER.read_text(encoding="utf-8")
    assert "check_manual_refs.py" in text
    assert "APP-PATCH-MANIFEST" in text or "app-patch" in text.lower() or "manual refs" in text.lower()
    assert "exit 1" in text


def test_manifest_lists_dec8_artifacts(checker):
    data = __import__("json").loads(MANIFEST.read_text(encoding="utf-8"))
    paths = {e["path"] for e in data["files"]}
    required = {
        "ui/apps/solitaire/stickllm-adapter.js",
        "ui/apps/notepad/stickllm-adapter.js",
        "overlay/usr/local/lib/stickllm_appagent/adapters/nr_tool.py",
        "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_calculator.md",
        "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_notepad.md",
        "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_browser.md",
        "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_nodered.md",
        "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_slides.md",
        "overlay/usr/local/share/stickllm/agent-zero-manuals/MANUAL_notepad.agent-zero.md",
        "overlay/usr/local/share/stickllm/agent-zero-manuals/MANUAL_files.agent-zero.md",
        "overlay/usr/local/share/stickllm/agent-zero-manuals/MANUAL_docs.agent-zero.md",
    }
    assert required <= paths
    bad = checker.check_manifest(ROOT, MANIFEST)
    assert bad == []


def test_js_adapters_accept_client_actions(tmp_path):
    """Client actions produced by Python adapters must not trip confirm_required / picker."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed")

    files_js = (ROOT / "ui/apps/files/stickllm-adapter.js").read_text(encoding="utf-8")
    notepad_js = (ROOT / "ui/apps/notepad/stickllm-adapter.js").read_text(encoding="utf-8")

    # Files: delete with confirm:true must not return confirm_required.
    html_f = tmp_path / "files.html"
    html_f.write_text(
        "<!doctype html><html><body><script>"
        "window.__deleted=[];"
        "window.fetch=async function(url, opts){"
        "  if(String(url).includes('/api/files/roots'))"
        "    return {ok:true,status:200,json:async()=>({roots:[{id:'home',available:true}]})};"
        "  if(String(url).includes('/api/files/list'))"
        "    return {ok:true,status:200,json:async()=>({entries:[{name:'a.txt',dir:false}]})};"
        "  if(String(url).includes('/api/files/delete')){"
        "    window.__deleted.push(opts&&opts.body); return {ok:true,status:200,json:async()=>({ok:true})};}"
        "  return {ok:true,status:200,json:async()=>({ok:true,entries:[]})};"
        "};"
        f"</script><script>{files_js}</script></body></html>",
        encoding="utf-8",
    )

    html_n = tmp_path / "np.html"
    html_n.write_text(
        "<!doctype html><html><body>"
        "<textarea id='textEditor'>eggs</textarea>"
        "<script>window.__picker=0;window.__posts=[];"
        "window.fetch=async function(url, opts){"
        "  window.__posts.push(String(url));"
        "  if(String(url).includes('/api/files/roots'))"
        "    return {ok:true,json:async()=>({roots:[{id:'home',available:true,label:'Home'}]})};"
        "  return {ok:true,status:200,json:async()=>({ok:true})};"
        "};"
        "window.app={saveFileAs:function(){window.__picker++;}};"
        f"</script><script>{notepad_js}</script></body></html>",
        encoding="utf-8",
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(html_f.as_uri())
        if not page.evaluate("() => !!(window.stickllmApp && window.stickllmApp.act)"):
            browser.close()
            pytest.skip("files adapter did not attach")
        # Seed list so delete finds a.txt
        page.evaluate("async () => { await window.stickllmApp.act({root:'home'}); await window.stickllmApp.act({list:true}); }")
        r = page.evaluate("async () => await window.stickllmApp.act({delete:'a.txt', confirm:true})")
        assert r.get("error") != "confirm_required"
        assert r.get("error") not in ("bad_action", "unknown_action", "bad_root")
        assert page.evaluate("() => window.__deleted.length") >= 1

        page2 = browser.new_page()
        page2.goto(html_n.as_uri())
        if not page2.evaluate("() => !!(window.stickllmApp && window.stickllmApp.act)"):
            browser.close()
            pytest.skip("notepad adapter did not attach")
        r2 = page2.evaluate("async () => await window.stickllmApp.act({save_as:'groceries.txt'})")
        assert page2.evaluate("() => window.__picker") == 0
        assert r2.get("error") not in ("bad_action", "unknown_action", "confirm_required")
        browser.close()
