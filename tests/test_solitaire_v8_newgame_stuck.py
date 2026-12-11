"""FIX 4: Solitaire new_game idempotent + stuck/real-loss + manual example."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

from stickllm_appagent.adapters.browser import SolitaireApp  # noqa: E402

ADAPTER = ROOT / "ui" / "apps" / "solitaire" / "stickllm-adapter.js"
MANUAL = ROOT / "overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_solitaire.md"
SKILL = ROOT / "overlay/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md"
APP_ACT = (
    ROOT
    / "overlay/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/prompts/agent.system.tool.app_act.md"
)


def test_state_prints_stuck_and_legal_moves():
    s = SolitaireApp(
        {
            "piles": {
                "waste": "4D",
                "f1": "-",
                "t1": "3C",
                "t2": "-",
                "t3": "-",
                "t4": "-",
                "t5": "-",
                "t6": "-",
                "t7": "-",
            },
            "stock_count": 0,
            "score": "0",
            "legal_moves": [{"draw": True}],
            "stuck": True,
        }
    )
    text = s.state()
    assert " STUCK" in text.splitlines()[0]
    assert "STUCK: real loss" in text
    assert "LEGAL MOVES (best first): none, so draw" in text


def test_state_with_move_not_stuck():
    s = SolitaireApp(
        {
            "piles": {"waste": "-", "f1": "-", "t1": "AS", "t2": "-", "t3": "2H", "t4": "-", "t5": "-", "t6": "-", "t7": "-"},
            "stock_count": 5,
            "score": "0",
            "legal_moves": [{"move": "t1->t3"}],
            "stuck": False,
        }
    )
    text = s.state()
    assert "STUCK" not in text
    assert "LEGAL MOVES (best first): move t1->t3" in text


def test_manual_has_worked_example_stuck_and_undo_line():
    raw = MANUAL.read_bytes()
    assert len(raw) < 5 * 1024, "MANUAL_solitaire.md must stay under 5 KB"
    text = raw.decode("utf-8")
    assert "## Worked example" in text
    assert "real loss" in text.lower()
    assert '1. "undo"' in text or '1. "undo", "take it back"' in text
    assert "Never say the deal cannot be won" in text


def test_a0_skill_and_app_act_report_real_loss():
    for path in (SKILL, APP_ACT):
        text = path.read_text(encoding="utf-8")
        assert "stuck true" in text
        assert "real loss" in text
        assert "Never say the deal cannot be won" in text


def test_adapter_source_has_new_game_noop_and_stuck():
    js = ADAPTER.read_text(encoding="utf-8")
    assert "movesMade === 0" in js
    assert "scoreLooksFresh" in js
    assert "stuckFlag" in js
    assert "sawStockEmpty" in js
    assert "stuck:" in js
    assert "stuckFlag" in js


def test_new_game_noop_on_fresh_deal(tmp_path):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed")
    js = ADAPTER.read_text(encoding="utf-8")
    html = tmp_path / "sol.html"
    # Minimal piles so layout()/legalMoves run; score 0; spy newGameButton clicks.
    html.write_text(
        "<!doctype html><html><body>"
        "<div class='gameScore'>0</div>"
        "<div class='cardTable'>"
        + "".join(f"<div class='pile' id='p{i}'></div>" for i in range(13))
        + "</div>"
        "<button id='newGameButton'>New</button>"
        "<button id='undoButton'>Undo</button>"
        "<button id='redoButton'>Redo</button>"
        "<script>window.__newClicks=0;"
        "document.getElementById('newGameButton').addEventListener('click',"
        "function(){window.__newClicks++;});"
        f"</script><script>{js}</script></body></html>",
        encoding="utf-8",
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(html.as_uri())
        if not page.evaluate("() => !!(window.stickllmApp && window.stickllmApp.act)"):
            browser.close()
            pytest.skip("solitaire adapter did not attach")
        r1 = page.evaluate("async () => await window.stickllmApp.act({new_game: true})")
        c1 = page.evaluate("() => window.__newClicks")
        r2 = page.evaluate("async () => await window.stickllmApp.act({new_game: true})")
        c2 = page.evaluate("() => window.__newClicks")
        st = page.evaluate("() => window.stickllmApp.state()")
        browser.close()
    assert c1 == 0, "fresh deal new_game must be a no-op"
    assert c2 == 0, "second new_game on fresh deal must still be a no-op"
    assert r1.get("ok") is True
    assert r2.get("ok") is True
    assert "stuck" in st
    assert st.get("stuck") is False


def test_stuck_after_full_stock_cycle_no_progress(tmp_path):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed")
    js = ADAPTER.read_text(encoding="utf-8")
    html = tmp_path / "sol2.html"
    html.write_text(
        "<!doctype html><html><body>"
        "<div class='gameScore'>0</div>"
        "<div class='cardTable'>"
        + "".join("<div class='pile'></div>" for _ in range(13))
        + "</div>"
        "<button id='newGameButton'></button>"
        "<button id='undoButton'></button>"
        "<button id='redoButton'></button>"
        f"<script>{js}</script></body></html>",
        encoding="utf-8",
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(html.as_uri())
        if not page.evaluate("() => !!(window.stickllmApp && window.stickllmApp._v8)"):
            browser.close()
            pytest.skip("solitaire adapter _v8 hook missing")
        out = page.evaluate(
            """() => {
              const v8 = window.stickllmApp._v8;
              v8.resetDealTracking();
              // Pass 1: stock goes 3 → 0 (empty), no progress moves.
              v8.noteDrawResult(1, {stock_count: 0, legal_moves: [{draw: true}]});
              // Recycle: waste → stock, still only draw, no progress → stuck.
              const after = v8.noteDrawResult(0, {stock_count: 5, legal_moves: [{draw: true}]});
              return {after, trackers: v8.trackers(), state: window.stickllmApp.state()};
            }"""
        )
        # Progress move clears stuck; a later cycle can stick again.
        cleared = page.evaluate(
            """() => {
              const v8 = window.stickllmApp._v8;
              v8.noteProgressMove();
              return v8.trackers();
            }"""
        )
        browser.close()
    assert out["after"].get("stuck") is True
    assert out["trackers"]["stuckFlag"] is True
    assert out["state"].get("stuck") is True
    assert cleared["stuckFlag"] is False
    assert cleared["movesMade"] == 1
