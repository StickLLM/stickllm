"""ISS-150: Direct Chat web search via SearXNG + fallback, honest failure, Web default Auto."""
from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
UI = ROOT / "ui"
OVERLAY_UI = ROOT / "overlay" / "opt" / "stickllm" / "ui"

SYSTEM = "You are StickLLM, a local assistant on a Privacy AI USB. Be concise and helpful."

SEARX_DOC = {
    "results": [
        {"title": "Toronto, ON Current Weather", "url": "https://www.theweathernetwork.com/ca/toronto", "content": "<b>12C</b> cloudy"},
        {"title": "Environment Canada", "url": "https://weather.gc.ca/toronto", "content": "7 day forecast"},
        {"title": "", "url": "https://skip.example/no-title", "content": "x"},
        {"title": "No scheme", "url": "javascript:alert(1)", "content": "x"},
    ],
    "unresponsive_engines": [["yahoo", "HTTP error"]],
}

DDG_ANOMALY = (
    "<html><body><div class='anomaly-modal__modal'>Unfortunately, bots use DuckDuckGo too."
    "</div><script src='/anomaly.js'></script></body></html>"
)


def _bing_url(target: str) -> str:
    token = "a1" + base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    return "https://www.bing.com/ck/a?!&amp;&amp;p=abc&amp;ptn=3&amp;u=" + token + "&amp;ntb=1"


def _bing_page() -> str:
    blocks = []
    for title, target, snip in (
        ("Toronto Weather - The Weather Network", "https://www.theweathernetwork.com/ca/toronto", "Current <strong>conditions</strong>"),
        ("Toronto 7 Day Forecast", "https://weather.gc.ca/toronto", "Forecast &amp; alerts"),
    ):
        blocks.append(
            '<li class="b_algo" data-id iid=SERP.1><h2><a href="%s" h="ID=SERP,1">%s</a></h2>'
            '<div class="b_caption"><p class="b_lineclamp2">%s</p></div></li>' % (_bing_url(target), title, snip)
        )
    return "<html><body><ol id='b_results'>" + "".join(blocks) + "</ol></body></html>"


def _load_gateway():
    loader = importlib.machinery.SourceFileLoader("stickllm_gateway_iss150", str(BIN / "stickllm-gateway"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture()
def gw(monkeypatch):
    mod = _load_gateway()
    monkeypatch.setattr(mod, "get_web_mode", lambda: "internet")
    # Use real os.path.exists — Path.exists() calls os.path.exists and would recurse
    # into this patch (Python 3.14 INTERNALERROR / RecursionError).
    _real_exists = os.path.exists
    monkeypatch.setattr(
        mod.os.path,
        "exists",
        lambda p: True if str(p).endswith("agent-docker.sock") else _real_exists(p),
    )
    return mod


def _searx_ok(gw, monkeypatch, doc=SEARX_DOC):
    calls: list[list[str]] = []

    def fake_run(cmd, **kw):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, json.dumps(doc).encode(), b"")

    monkeypatch.setattr(gw.subprocess, "run", fake_run)
    return calls


def _searx_down(gw, monkeypatch):
    def fake_run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, b"", b"Error response from daemon: container is not running")

    monkeypatch.setattr(gw.subprocess, "run", fake_run)


# --- backend: SearXNG primary, fallback, bot challenge --------------------


def test_searxng_is_primary_and_fallbacks_not_called(gw, monkeypatch):
    calls = _searx_ok(gw, monkeypatch)
    monkeypatch.setattr(gw, "bing_search", lambda q, n=5: pytest.fail("bing must not run when SearXNG answers"))
    monkeypatch.setattr(gw, "ddg_search", lambda q, n=5: pytest.fail("ddg must not run when SearXNG answers"))
    out = gw.web_search("toronto weather today", n=5)
    assert out["ok"] is True and out["backend"] == "searxng"
    titles = [r["title"] for r in out["results"]]
    assert titles == ["Toronto, ON Current Weather", "Environment Canada"]
    assert out["results"][0]["snippet"] == "12C cloudy"
    cmd = calls[0]
    assert cmd[:2] == ["docker", "-H"] and "exec" in cmd and "stickllm-agent-zero" in cmd
    assert "q=toronto weather today" in cmd and "format=json" in cmd


def test_searxng_down_falls_back_to_bing_and_logs(gw, monkeypatch, capsys):
    _searx_down(gw, monkeypatch)
    monkeypatch.setattr(gw, "_web_get_text", lambda req, timeout=15, limit=600_000: (200, _bing_page()))
    monkeypatch.setattr(gw, "ddg_search", lambda q, n=5: pytest.fail("ddg must not run when Bing answers"))
    out = gw.web_search("toronto weather today")
    assert out["ok"] is True and out["backend"] == "bing"
    assert out["results"][0]["url"] == "https://www.theweathernetwork.com/ca/toronto"
    assert out["results"][1]["snippet"] == "Forecast & alerts"
    assert out["errors"] == [{"backend": "searxng", "code": "agent_not_running"}]
    err = capsys.readouterr().err
    assert "web search: searxng failed (agent_not_running)" in err
    assert "bing answered after failures" in err


def test_missing_agent_socket_is_explicit_failure(gw, monkeypatch):
    monkeypatch.setattr(gw.os.path, "exists", lambda p: False)
    with pytest.raises(gw.WebSearchError) as e:
        gw.searxng_search("x")
    assert e.value.code == "agent_docker_missing"


def test_searxng_with_no_usable_rows_is_failure_not_empty_success(gw, monkeypatch):
    _searx_ok(gw, monkeypatch, {"results": [], "unresponsive_engines": [["bing", "timeout"]]})
    with pytest.raises(gw.WebSearchError) as e:
        gw.searxng_search("x")
    assert e.value.code == "empty"


def test_ddg_http_202_bot_challenge_is_explicit_failure(gw, monkeypatch):
    monkeypatch.setattr(gw, "_web_get_text", lambda req, timeout=15, limit=600_000: (202, DDG_ANOMALY))
    with pytest.raises(gw.WebSearchError) as e:
        gw.ddg_search("toronto weather")
    assert e.value.code == "bot_challenge"
    assert gw.ddg_is_bot_challenge(202, "") is True
    assert gw.ddg_is_bot_challenge(200, DDG_ANOMALY) is True
    assert gw.ddg_is_bot_challenge(200, "<a class='result__a'>ok</a>") is False


def test_all_backends_failing_returns_unavailable_and_journals_each(gw, monkeypatch, capsys):
    _searx_down(gw, monkeypatch)

    def fake_get(req, timeout=15, limit=600_000):
        if "duckduckgo" in req.full_url:
            return 202, DDG_ANOMALY
        return 200, "<html>captcha</html>"

    monkeypatch.setattr(gw, "_web_get_text", fake_get)
    out = gw.web_search("toronto weather")
    assert out["ok"] is False and out["reason"] == "all_backends_failed"
    assert out["results"] == [] and out["backend"] is None
    assert [e["backend"] for e in out["errors"]] == ["searxng", "bing", "duckduckgo"]
    err = capsys.readouterr().err
    assert "bing failed (bot_challenge)" in err
    assert "duckduckgo failed (bot_challenge)" in err
    assert "all backends failed" in err


def test_parser_crash_does_not_break_chat(gw, monkeypatch):
    _searx_down(gw, monkeypatch)

    def boom(q, n=5):
        raise ValueError("parser bug")

    monkeypatch.setattr(gw, "bing_search", boom)
    monkeypatch.setattr(gw, "ddg_search", lambda q, n=5: [{"title": "t", "url": "https://x.example", "snippet": "s"}])
    out = gw.web_search("q")
    assert out["backend"] == "duckduckgo"
    assert {"backend": "bing", "code": "exception"} in out["errors"]


# --- Web mode: none / tor never bypassed ----------------------------------


def test_web_mode_none_makes_no_request_at_all(gw, monkeypatch):
    monkeypatch.setattr(gw, "get_web_mode", lambda: "none")
    monkeypatch.setattr(gw.subprocess, "run", lambda *a, **k: pytest.fail("docker exec under No internet"))
    monkeypatch.setattr(gw.urllib.request, "urlopen", lambda *a, **k: pytest.fail("network under No internet"))
    monkeypatch.setattr(gw.urllib.request, "build_opener", lambda *a, **k: pytest.fail("network under No internet"))
    out = gw.web_search("latest news")
    assert out["ok"] is False and out["reason"] == "web_mode_none" and out["backend"] is None
    assert gw.fetch_url("https://example.com/") == ""


def test_web_mode_tor_routes_fallback_through_tor_proxy(gw, monkeypatch):
    monkeypatch.setattr(gw, "get_web_mode", lambda: "tor")
    _searx_down(gw, monkeypatch)
    monkeypatch.setattr(gw.urllib.request, "urlopen", lambda *a, **k: pytest.fail("direct urlopen while Tor mode"))
    seen: dict = {}

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            return _bing_page().encode()

    class _Opener:
        def open(self, req, timeout=None):
            seen["url"] = req.full_url
            return _Resp()

    def fake_build_opener(*handlers):
        seen["handlers"] = handlers
        return _Opener()

    monkeypatch.setattr(gw.urllib.request, "build_opener", fake_build_opener)
    out = gw.web_search("tor weather")
    assert out["ok"] is True and out["backend"] == "bing"
    proxy = seen["handlers"][0]
    assert isinstance(proxy, urllib.request.ProxyHandler)
    assert proxy.proxies["https"] == gw.TOR_HTTP_PROXY and proxy.proxies["http"] == gw.TOR_HTTP_PROXY


# --- Direct Chat prompt handling ------------------------------------------


def _msgs(text: str) -> list[dict]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]


def test_search_failure_leaves_prompt_and_user_message_untouched(gw, monkeypatch):
    monkeypatch.setattr(
        gw, "web_search",
        lambda q, n=5: {"ok": False, "backend": None, "results": [], "errors": [], "web_mode": "internet",
                        "reason": "all_backends_failed", "message": "Live web lookup is unavailable right now."},
    )
    msgs = _msgs("What is the weather in Toronto today?")
    before = json.dumps(msgs)
    out, meta = gw.augment_with_web(msgs, force=False)
    assert json.dumps(out) == before
    assert out[0]["content"] == SYSTEM
    assert out[-1]["content"] == "What is the weather in Toronto today?"
    assert "no results" not in json.dumps(out).lower()
    assert meta["used"] is False and meta["unavailable"] is True
    assert meta["reason"] == "all_backends_failed" and meta["results"] == []
    assert meta["message"]


def test_forced_search_failure_also_keeps_prompt(gw, monkeypatch):
    monkeypatch.setattr(
        gw, "web_search",
        lambda q, n=5: {"ok": False, "backend": None, "results": [], "errors": [], "web_mode": "none",
                        "reason": "web_mode_none", "message": "No internet."},
    )
    out, meta = gw.augment_with_web(_msgs("Reply with exactly: PONG"), force=True)
    assert out == _msgs("Reply with exactly: PONG")
    assert meta["unavailable"] is True and meta["reason"] == "web_mode_none"


def test_auto_plain_chat_never_searches(gw, monkeypatch):
    monkeypatch.setattr(gw, "web_search", lambda q, n=5: pytest.fail("searched for plain chit-chat"))
    for text in ("hello, how are you?", "Reply with exactly the single word: PONG", "write a haiku about cats"):
        out, meta = gw.augment_with_web(_msgs(text), force=False)
        assert out == _msgs(text)
        assert meta == {"used": False, "results": []}


def test_auto_time_sensitive_question_searches_and_grounds(gw, monkeypatch):
    hits = [{"title": "Toronto Weather", "url": "https://wx.example/toronto", "snippet": "12C cloudy"}]
    monkeypatch.setattr(
        gw, "web_search",
        lambda q, n=5: {"ok": True, "backend": "searxng", "results": hits, "errors": [], "web_mode": "internet",
                        "reason": "", "message": ""},
    )
    monkeypatch.setattr(gw, "fetch_url", lambda url: "page excerpt 12C")
    out, meta = gw.augment_with_web(_msgs("What is the weather in Toronto today?"), force=False)
    assert meta["used"] is True and meta["backend"] == "searxng" and meta["results"] == hits
    assert out[0]["role"] == "system"
    assert out[0]["content"].startswith(SYSTEM)
    assert "Live web results were fetched" in out[0]["content"]
    assert "https://wx.example/toronto" in out[-1]["content"] and "page excerpt 12C" in out[-1]["content"]
    assert out[-1]["content"].endswith("User question:\nWhat is the weather in Toronto today?")


def test_image_turn_stays_intact_when_web_results_added(gw, monkeypatch):
    hits = [{"title": "T", "url": "https://x.example", "snippet": "s"}]
    monkeypatch.setattr(
        gw, "web_search",
        lambda q, n=5: {"ok": True, "backend": "bing", "results": hits, "errors": [], "web_mode": "internet",
                        "reason": "", "message": ""},
    )
    monkeypatch.setattr(gw, "fetch_url", lambda url: "")
    image_turn = {"role": "user", "content": [
        {"type": "text", "text": "what is in this picture today?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]}
    out, meta = gw.augment_with_web([{"role": "system", "content": SYSTEM}, image_turn], force=True)
    assert out[-1] == image_turn
    assert meta["used"] is True


def test_fetch_url_failure_is_empty_not_an_error_string(gw, monkeypatch):
    def boom(req, timeout=15):
        raise OSError("down")

    monkeypatch.setattr(gw, "_urlopen_web", boom)
    assert gw.fetch_url("https://example.com/") == ""


# --- UI: Web defaults to Auto ---------------------------------------------


def test_ui_web_defaults_to_auto_and_chip_shows_state():
    js = (UI / "app.js").read_text(encoding="utf-8")
    html = (UI / "index.html").read_text(encoding="utf-8")
    assert 'vaultOpen: false, web: "auto"' in js
    assert 'web: webModeValue(),' in js
    assert 'web: state.web ? "on" : "off"' not in js
    assert '"Web: Auto"' in js and '"Web: On"' in js and '"Web: Off"' in js
    assert 'const order = ["auto", "on", "off"]' in js
    assert 'id="webLabel">Web: Auto</span>' in html
    assert 'data-web="auto"' in html
    assert '<select id="webDefault"' in html
    assert '<option value="auto" selected>Auto</option>' in html
    assert 'type="checkbox" checked id="webDefault"' not in html
    assert "Web lookup is unavailable right now" in js


def test_ui_and_overlay_ui_are_byte_identical():
    for name in ("app.js", "index.html", "style.css", "desktop.js"):
        assert (UI / name).read_bytes() == (OVERLAY_UI / name).read_bytes(), name
