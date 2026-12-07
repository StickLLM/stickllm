#!/usr/bin/env python3
"""Build StickLLM-USB-Upgrade-Review-v3.pdf from the v2 design PDF.

No checked-in HTML/LaTeX source existed for the review deck. This script
copies v2 and redacts page 1 Suggested Vault / Remaining capacity numbers
(and the “estimates subtract Vault” line), keeps Expanded Data, and inserts
plain vault wording. Pages 2–3 are unchanged.

Usage:
  python scripts/gen-usb-upgrade-review-pdf.py [v2.pdf] [out-v3.pdf]
"""
from __future__ import annotations

import sys
from pathlib import Path

import fitz  # PyMuPDF

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_V2 = ROOT / "out" / "StickLLM-USB-Upgrade-Review-v2.pdf"
DEFAULT_OUT = ROOT / "docs" / "StickLLM-USB-Upgrade-Review-v3.pdf"

INK = (32 / 255, 58 / 255, 82 / 255)
HDR_FILL = (0.905882, 0.929412, 0.941176)
ROW_A = (0.972549, 0.980392, 0.984314)
ROW_B = HDR_FILL


def _redact_rects(page: fitz.Page, rects: list[fitz.Rect], fill=(1, 1, 1)) -> None:
    for r in rects:
        if r is None or r.is_empty:
            continue
        page.add_redact_annot(r, fill=fill)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)


def patch_page1(page: fitz.Page) -> None:
    # Redact Suggested Vault + Remaining capacity columns (headers + all row values).
    col = fitz.Rect(340, 265, 682, 374)
    # Redact the two body lines that cite “Estimates above subtract only the Vault…”.
    estimate = fitz.Rect(38, 400, 682, 436)
    _redact_rects(page, [col, estimate], fill=(1, 1, 1))

    # Repaint table stripes for the cleared columns so the row band stays.
    page.draw_rect(fitz.Rect(340, 265, 682, 286), color=None, fill=HDR_FILL)
    page.draw_rect(fitz.Rect(340, 287, 682, 308), color=None, fill=ROW_A)
    page.draw_rect(fitz.Rect(340, 309, 682, 330), color=None, fill=ROW_B)
    page.draw_rect(fitz.Rect(340, 331, 682, 352), color=None, fill=ROW_A)
    page.draw_rect(fitz.Rect(340, 353, 682, 374), color=None, fill=ROW_B)

    page.insert_textbox(
        fitz.Rect(348, 268, 674, 370),
        "Recommended Vault size to leave space for Models and Data.\n"
        "User chooses size at setup; remaining capacity = Expanded Data\n"
        "minus the chosen Vault (then models, Agent Zero, FS overhead).",
        fontsize=10,
        fontname="helv",
        color=INK,
        align=fitz.TEXT_ALIGN_LEFT,
    )

    # Restore section title if redaction ate nearby text operators.
    page.insert_text(
        (38, 396),
        "Let the user choose the Vault size",
        fontsize=14,
        fontname="helv",
        color=INK,
    )
    page.insert_textbox(
        fitz.Rect(38, 402, 682, 436),
        "Recommended Vault size to leave space for Models and Data. Measure actual boot-device "
        "capacity. Show space remaining after the chosen Vault, shipped model, Agent Zero, and "
        "filesystem overhead.",
        fontsize=11,
        fontname="helv",
        color=INK,
        align=fitz.TEXT_ALIGN_LEFT,
    )


def main(argv: list[str]) -> int:
    src = Path(argv[1]) if len(argv) > 1 else DEFAULT_V2
    out = Path(argv[2]) if len(argv) > 2 else DEFAULT_OUT
    if not src.is_file():
        print(f"missing source PDF: {src}", file=sys.stderr)
        return 1
    doc = fitz.open(src)
    if len(doc) < 1:
        print("empty PDF", file=sys.stderr)
        return 1
    patch_page1(doc[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, garbage=4, deflate=True)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
