"""Unit tests for ISS-154: Direct Chat web search quality, observability, and <tool_call> guard."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
GATEWAY = REPO / "overlay" / "usr" / "local" / "bin" / "stickllm-gateway"
ENTRYPOINT = REPO / "overlay" / "usr" / "local" / "bin" / "stickllm-agent-entrypoint"
UI_APP = REPO / "ui" / "app.js"
OVERLAY_UI_APP = REPO / "overlay" / "opt" / "stickllm" / "ui" / "app.js"


@pytest.fixture(scope="module")
def gw():
    loader = importlib.machinery.SourceFileLoader("stickllm_gateway_iss154", str(GATEWAY))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class _FakeProc:
    def __init__(self, rc: int = 0, out: bytes = b"", err: bytes = b""):
        self.returncode = rc
        self.stdout = out
        self.stderr = err


def test_searxng_uses_safesearch_and_clean_engines_and_filters_junk(gw, monkeypatch):
    seen_cmd: list[str] = []

    def fake_run(cmd, **_kw):
        seen_cmd[:] = list(cmd)
        payload = {
            "results": [
                {
                    "title": "Free Porn Videos - XNXX.COM",
                    "url": "https://www.xnxx.com/search/test",
                    "content": "adult spam",
                    "engine": "seznam",
                },
                {
                    "title": "Počasí Markham - předpověď",
                    "url": "https://www.slunecno.cz/mista/markham-147269",
                    "content": "Aktuální počasí v Markham",
                    "engine": "seznam",
                },
                {
                    "title": "Markham, ON Current Weather",
                    "url": "https://www.theweathernetwork.com/en/city/ca/ontario/markham/current",
                    "content": "Current conditions 13C partly cloudy in Markham.",
                    "engine": "bing",
                },
            ]
        }
        return _FakeProc(0, json.dumps(payload).encode())

    monkeypatch.setattr(gw.os.path, "exists", lambda _p: True)
    monkeypatch.setattr(gw.subprocess, "run", fake_run)

    hits = gw.searxng_search("weather in markham", n=5)
    assert "safesearch=1" in seen_cmd
    assert "language=en" in seen_cmd
    assert any(arg.startswith("engines=bing,wikipedia") for arg in seen_cmd)
    assert len(hits) == 1
    assert hits[0]["url"].startswith("https://www.theweathernetwork.com/")


def test_searxng_all_junk_triggers_low_quality_and_bing_fallback(gw, monkeypatch, capsys):
    junk_payload = {
        "results": [
            {
                "title": "XNXX Free Porn",
                "url": "https://www.xnxx.com/video/1",
                "content": "junk",
                "engine": "bing",
            },
            {
                "title": "Počasí Ottawa",
                "url": "https://www.meteobox.cz/kanada/ottawa/",
                "content": "Předpověď počasí",
                "engine": "seznam",
            },
        ]
    }
    monkeypatch.setattr(gw, "get_web_mode", lambda: "normal")
    monkeypatch.setattr(gw.os.path, "exists", lambda _p: True)
    monkeypatch.setattr(gw.subprocess, "run", lambda *_a, **_kw: _FakeProc(0, json.dumps(junk_payload).encode()))
    monkeypatch.setattr(
        gw,
        "bing_search",
        lambda q, n=5: [{"title": "Ottawa Weather", "url": "https://weather.gc.ca/en/location/ottawa", "snippet": "High 11C Low 2C"}],
    )

    res = gw.web_search("Ottawa weather today", n=5)
    assert res["ok"] is True
    assert res["backend"] == "bing"
    assert res["results"][0]["url"] == "https://weather.gc.ca/en/location/ottawa"
    err = capsys.readouterr().err
    assert "searxng failed (low_quality)" in err
    assert "engine=bing" in err
    assert "weather.gc.ca" in err


def test_fetch_url_blocks_adult_and_off_language_domains_before_network(gw, monkeypatch):
    monkeypatch.setattr(gw, "get_web_mode", lambda: "normal")

    def boom(*_a, **_kw):
        raise AssertionError("network must not be called for blocked domains")

    monkeypatch.setattr(gw, "_urlopen_web", boom)
    assert gw.fetch_url("https://www.xnxx.com/search/test") == ""
    assert gw.fetch_url("https://www.slunecno.cz/mista/markham-147269") == ""


def test_needs_web_and_followup_query_resolution(gw):
    assert gw.needs_web("what is high and low in ottawa") is True
    assert gw.needs_web("what is cost of bitcoin") is True
    assert gw.needs_web("today's top headlines") is True
    assert gw.needs_web("Hello") is False
    assert gw.needs_web("Write a Python for loop") is False

    convo = [
        {"role": "user", "content": "what is weather in markham'"},
        {"role": "assistant", "content": "Here is the forecast."},
        {"role": "user", "content": "check weather again"},
    ]
    assert gw.needs_web("check weather again", convo) is True
    assert "markham" in gw._build_search_query(convo, "check weather again").lower()

    btc_convo = [
        {"role": "user", "content": "what is cost of bitcoin"},
        {"role": "assistant", "content": "Around $54,000."},
        {"role": "user", "content": "check price do a search"},
    ]
    q_btc = gw._build_search_query(btc_convo, "check price do a search").lower()
    assert "bitcoin" in q_btc

    q_ottawa = gw._build_search_query(
        [{"role": "user", "content": "what is high and low in ottawa"}],
        "what is high and low in ottawa",
    ).lower()
    assert "ottawa" in q_ottawa and "weather" in q_ottawa


def test_augment_with_web_tries_multiple_urls_and_logs_summary_line(gw, monkeypatch, capsys):
    monkeypatch.setattr(gw, "get_web_mode", lambda: "normal")
    monkeypatch.setattr(
        gw,
        "web_search",
        lambda q, n=5: {
            "ok": True,
            "backend": "searxng",
            "results": [
                {"title": "Blocked First", "url": "https://first.example/a", "snippet": "Bitcoin price live"},
                {"title": "Working Second", "url": "https://second.example/b", "snippet": "BTC USD $54,495"},
            ],
            "errors": [],
            "web_mode": "normal",
            "reason": "",
            "message": "",
            "ms": 42,
        },
    )
    fetched: list[str] = []

    def fake_fetch(url: str) -> str:
        fetched.append(url)
        return "Live BTC price $54,495.20 USD" if "second.example" in url else ""

    monkeypatch.setattr(gw, "fetch_url", fake_fetch)

    out, meta = gw.augment_with_web([{"role": "user", "content": "What is the price of Bitcoin today?"}], force=False)
    assert meta["used"] is True
    assert meta["fetch"] == "ok"
    assert fetched == ["https://first.example/a", "https://second.example/b"]
    assert "Live BTC price $54,495.20 USD" in out[-1]["content"]
    err = capsys.readouterr().err
    assert "summary query=" in err
    assert "engine=searxng" in err
    assert "results=2" in err
    assert "fetch=ok" in err
    assert "ms=" in err


def test_prepare_chat_messages_adds_no_tools_and_web_failed_notes(gw):
    # Phone StickApp often sends no system message.
    msgs = [{"role": "user", "content": "what is high and low in ottawa"}]
    out_ok = gw._prepare_chat_messages(msgs, {"used": False})
    assert out_ok[0]["role"] == "system"
    assert "NO callable tools" in out_ok[0]["content"]
    assert "web search failed" not in out_ok[0]["content"]

    out_fail = gw._prepare_chat_messages(msgs, {"used": False, "unavailable": True})
    assert out_fail[0]["role"] == "system"
    assert "NO callable tools" in out_fail[0]["content"]
    assert "web search failed" in out_fail[0]["content"].lower()


def test_tool_call_detection_strip_stream_filter_and_retry(gw, monkeypatch):
    raw = (
        "Let me search specifically for today's temperature forecast in Ottawa.\n\n"
        '<tool_call>\n{"name": "search", "arguments": {"q": "Ottawa weather today high low"}}\n</tool_call>'
    )
    tc = gw._should_retry_tool_call(raw)
    assert tc is not None
    assert tc["name"] == "search"
    assert tc["query"] == "Ottawa weather today high low"
    assert "<tool_call" not in gw._strip_tool_calls(raw)

    # Stream filter suppresses split <tool_call>...</tool_call> across token boundaries.
    flt = gw._ToolCallStreamFilter()
    chunks = ["Hello ", "<to", "ol_call>", '{"name":"search"}', "</tool_", "call>", " world!"]
    emitted = "".join(flt.feed(c) for c in chunks) + flt.flush()
    assert emitted == "Hello  world!"

    # One-shot retry runs augment_with_web with extracted query and injects results.
    monkeypatch.setattr(
        gw,
        "augment_with_web",
        lambda msgs, force=False: (
            [{"role": "user", "content": "Live web results:\n1. Ottawa Weather — High 11C / Low 2C"}],
            {"used": True, "results": [{"title": "Ottawa Weather", "url": "https://weather.gc.ca/ottawa"}], "backend": "searxng"},
        ),
    )
    retry_up, retry_web = gw._build_tool_call_retry(
        {"model": "stickllm", "messages": [{"role": "user", "content": "what is high and low in ottawa"}]},
        tc,
        allow_web=True,
    )
    assert retry_web["used"] is True
    assert "High 11C / Low 2C" in retry_up["messages"][-1]["content"]
    assert "Do NOT output <tool_call>" in retry_up["messages"][-1]["content"]


def test_agent_entrypoint_disables_seznam_yahoo_and_enables_safesearch():
    src = ENTRYPOINT.read_text(encoding="utf-8")
    assert "safe_search:" in src
    assert "- name: seznam" in src
    idx_sez = src.index("- name: seznam")
    assert "disabled: true" in src[idx_sez:idx_sez + 60]
    idx_yah = src.index("- name: yahoo")
    assert "disabled: true" in src[idx_yah:idx_yah + 60]


def test_ui_shows_titles_urls_and_web_failure_notice_and_overlay_matches():
    ui_txt = UI_APP.read_text(encoding="utf-8")
    ov_txt = OVERLAY_UI_APP.read_text(encoding="utf-8")
    assert ui_txt == ov_txt
    assert "Web search failed / no results" in ui_txt
    assert "m.webNotice" in ui_txt
    assert "item?.title" in ui_txt


def test_hard_timeouts_and_total_budget_skip_fetch_quickly(gw, monkeypatch, capsys):
    seen_cmd: list[str] = []
    seen_timeout: list[float] = []

    def fake_run(cmd, **kw):
        seen_cmd[:] = list(cmd)
        seen_timeout.append(float(kw.get("timeout", 0)))
        return _FakeProc(0, json.dumps({"results": [{"title": "Test query result", "url": "https://example.com/a", "content": "hi", "engine": "bing"}]}).encode())

    monkeypatch.setattr(gw.os.path, "exists", lambda _p: True)
    monkeypatch.setattr(gw.subprocess, "run", fake_run)
    gw.searxng_search("test query", n=3)
    m_idx = seen_cmd.index("-m")
    assert int(seen_cmd[m_idx + 1]) <= 4
    assert seen_timeout[0] <= 6.0

    # Simulate search consuming the entire 8s budget -> fetch_url must be skipped immediately.
    clock = [100.0]

    def fake_mono():
        return clock[0]

    def slow_search(q, n=5):
        clock[0] += gw.WEB_SEARCH_BUDGET_S  # exhaust total budget
        return {
            "ok": True,
            "backend": "searxng",
            "results": [{"title": "Example", "url": "https://example.com/slow", "snippet": "Good snippet"}],
            "errors": [],
            "web_mode": "normal",
            "reason": "",
            "message": "",
            "ms": 8000,
        }

    fetch_called = []
    monkeypatch.setattr(gw.time, "monotonic", fake_mono)
    monkeypatch.setattr(gw, "web_search", slow_search)
    monkeypatch.setattr(gw, "fetch_url", lambda url, timeout=4.0: fetch_called.append(url) or "")

    out, meta = gw.augment_with_web([{"role": "user", "content": "latest news today"}], force=False)
    assert meta["used"] is True
    assert meta["fetch"] == "skip_budget"
    assert fetch_called == []
    assert "Good snippet" in out[-1]["content"]
    err = capsys.readouterr().err
    assert "fetch=skip_budget" in err
    assert "search_ms=" in err
    assert "fetch_ms=" in err


def test_query_simplification_and_subject_swap_followup(gw):
    assert gw._build_search_query([], "What is the current price of Bitcoin in USD today?") == "Bitcoin price USD today"
    assert gw._build_search_query([], "What is the weather in Toronto today?") == "Toronto weather today"
    msgs = [
        {"role": "user", "content": "What is the weather in Toronto today?"},
        {"role": "assistant", "content": "It is cool in Toronto today."},
        {"role": "user", "content": "what about ottawa"},
    ]
    assert gw.needs_web("what about ottawa", msgs) is True
    assert gw._build_search_query(msgs, "what about ottawa") == "ottawa weather today"


def test_off_topic_bing_truncation_cascades_to_bing_news_and_ddg_lite(gw, monkeypatch):
    # Simulate Bing single-word truncation returning current.com for a Bitcoin query.
    bad_payload = {
        "results": [
            {
                "title": "Current | Future of Banking",
                "url": "https://current.com/",
                "content": "Mobile banking done better.",
                "engine": "bing",
            }
        ]
    }
    monkeypatch.setattr(gw, "get_web_mode", lambda: "normal")
    monkeypatch.setattr(gw.os.path, "exists", lambda _p: True)
    monkeypatch.setattr(gw.subprocess, "run", lambda *_a, **_kw: _FakeProc(0, json.dumps(bad_payload).encode()))

    rss_xml = (
        "<rss><channel><item>"
        "<title>Bitcoin Price (BTC) in USD Today</title>"
        "<link>https://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fcryptoticker.io%2fen%2fprice%2fbitcoin%2f</link>"
        "<description>Bitcoin trades near $53,000 USD today.</description>"
        "</item></channel></rss>"
    )

    def fake_get(req, timeout=4.0, limit=600_000):
        if "/news/search" in req.full_url:
            return 200, rss_xml
        return 200, "<html><body><li class='b_algo'><h2><a href='https://current.com/'>Current Banking</a></h2><p>Banking</p></li></body></html>"

    monkeypatch.setattr(gw, "_web_get_text", fake_get)
    res = gw.web_search("Bitcoin price USD today", n=5)
    assert res["ok"] is True
    assert res["backend"] == "bing"
    assert res["results"][0]["url"] == "https://cryptoticker.io/en/price/bitcoin/"
    assert any(e["backend"] == "searxng" and e["code"] == "off_topic" for e in res["errors"])

    # Also verify DuckDuckGo Lite parser directly.
    lite_html = (
        '<a rel="nofollow" href="https://coinmarketcap.com/currencies/bitcoin/" class="result-link">Bitcoin price today</a>'
        '<td class="result-snippet">Live Bitcoin price in USD</td>'
    )
    ddg_hits = gw.parse_ddg_lite_results(lite_html, n=5, query="Bitcoin price USD")
    assert len(ddg_hits) == 1
    assert ddg_hits[0]["url"] == "https://coinmarketcap.com/currencies/bitcoin/"


def test_stream_events_translation_emits_chat_meta_for_ok_and_failed_web():
    src = GATEWAY.read_text(encoding="utf-8")
    assert 'want_stream = (req.get("stream") is True) or (req.get("stream_events") is True)' in src

    import sys
    sys.path.insert(0, str(REPO / "overlay" / "usr" / "local" / "lib" / "sticklink"))
    from app_mux_bridge import AppMuxBridge

    meta_ok = AppMuxBridge._sse_to_stick_event(
        "s1",
        0,
        {
            "stickllm_web": {
                "used": True,
                "backend": "searxng",
                "results": [{"title": "Toronto Weather", "url": "https://weather.gc.ca/toronto", "snippet": "13C"}],
            },
            "stickllm_session": {"mode": "vault", "model": "qwen"},
        },
    )
    assert meta_ok == {
        "t": "stick_event",
        "event": "chat_meta",
        "stream_id": "s1",
        "seq": 0,
        "web": {
            "used": True,
            "backend": "searxng",
            "results": [{"title": "Toronto Weather", "url": "https://weather.gc.ca/toronto", "snippet": "13C"}],
        },
        "session": {"mode": "vault", "model": "qwen"},
    }

    meta_fail = AppMuxBridge._sse_to_stick_event(
        "s2",
        0,
        {
            "stickllm_web": {
                "used": False,
                "results": [],
                "unavailable": True,
                "reason": "all_backends_failed",
                "message": "Live web lookup is unavailable right now.",
            },
            "stickllm_session": {"mode": "vault", "model": "qwen"},
        },
    )
    assert meta_fail["event"] == "chat_meta"
    assert meta_fail["web"]["unavailable"] is True
    assert meta_fail["web"]["reason"] == "all_backends_failed"


def test_phone_apostrophe_and_curly_quote_queries_simplify_cleanly(gw):
    # iPhone keyboard smart apostrophe (\u2019) and ASCII apostrophe (')
    assert gw._build_search_query(
        [{"role": "user", "content": "What\u2019s the weather in markham today"}],
        "What\u2019s the weather in markham today",
    ) == "markham weather today"
    assert gw._build_search_query(
        [{"role": "user", "content": "What's the weather in Markham"}],
        "What's the weather in Markham",
    ) == "Markham weather"
    assert gw._build_search_query(
        [{"role": "user", "content": "What's the price of bitcoin today"}],
        "What's the price of bitcoin today",
    ) == "bitcoin price today"
    assert gw.needs_web("What\u2019s the price of gold?")
    # Defense in depth: strip [[stickapp-...]] wrapper blocks if any client prepends them
    wrapped = "[[stickapp-chat-style]] keep it concise\nWhat\u2019s the weather in markham today?"
    assert gw._build_search_query([{"role": "user", "content": wrapped}], wrapped) == "markham weather today"
    # _hits_match_query should accept valid hits in top 5 and ignore 's
    assert gw._hits_match_query(
        "Markham's weather today",
        [
            {"title": "Unrelated 1", "url": "https://a.example", "snippet": ""},
            {"title": "Unrelated 2", "url": "https://b.example", "snippet": ""},
            {"title": "Unrelated 3", "url": "https://c.example", "snippet": ""},
            {"title": "Markham Forecast", "url": "https://weather.gc.ca/markham", "snippet": "14 C"},
        ],
    )


def test_weather_query_falls_back_to_open_meteo_when_search_backends_fail(gw, monkeypatch):
    monkeypatch.setattr(
        gw,
        "web_search",
        lambda q, n=5: {
            "ok": False,
            "reason": "all_backends_failed",
            "message": "Live web lookup failed",
            "results": [],
            "backend": "none",
            "web_mode": "direct",
        },
    )
    monkeypatch.setattr(
        gw,
        "_fetch_weather_live",
        lambda q, timeout=3.0: {
            "title": "Markham, Ontario live weather (Open-Meteo)",
            "url": "https://api.open-meteo.com/v1/forecast?latitude=43.85&longitude=-79.33",
            "snippet": "Markham, Ontario: 14 C, Partly cloudy. Today: high 16 C, low 6 C.",
        },
    )
    monkeypatch.setattr(gw, "fetch_url", lambda u, timeout=4.0: "")
    msgs = [{"role": "user", "content": "What\u2019s the weather in markham today"}]
    out_on, meta_on = gw.augment_with_web(msgs, force=True)
    out_auto, meta_auto = gw.augment_with_web(msgs, force=False)
    for out, meta in ((out_on, meta_on), (out_auto, meta_auto)):
        assert meta["used"] is True
        assert meta.get("unavailable") is not True
        assert meta["backend"] == "open-meteo"
        assert meta["query"] == "markham weather today"
        assert "14 C" in out[-1]["content"]




