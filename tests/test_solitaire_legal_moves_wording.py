"""FIX 3: Solitaire STATE prints 'none, so draw' when only draw is legal (v7 harness)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

from stickllm_appagent.adapters.browser import SolitaireApp  # noqa: E402


def test_legal_moves_none_so_draw():
    s = SolitaireApp({
        "piles": {"waste": "-", "f1": "-", "t1": "AS", "t2": "-", "t3": "-", "t4": "-", "t5": "-", "t6": "-", "t7": "-"},
        "stock_count": 5,
        "score": "0",
        "legal_moves": [{"draw": True}],
    })
    text = s.state()
    assert text.rstrip().endswith("LEGAL MOVES (best first): none, so draw") or (
        "LEGAL MOVES (best first): none, so draw" in text
    )
    assert "LEGAL MOVES (best first): draw\n" not in text + "\n"


def test_legal_moves_prints_move():
    s = SolitaireApp({
        "piles": {"waste": "-", "f1": "-", "t1": "AS", "t2": "-", "t3": "2H", "t4": "-", "t5": "-", "t6": "-", "t7": "-"},
        "stock_count": 5,
        "score": "0",
        "legal_moves": [{"move": "t1->t3", "card": "AS"}],
    })
    text = s.state()
    assert "LEGAL MOVES (best first): move t1->t3" in text
