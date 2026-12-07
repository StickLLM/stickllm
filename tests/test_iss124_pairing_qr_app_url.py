"""ISS-124 / QR1: the kiosk pairing QR opens StickApp (https://stickllm.com/app/) with the payload intact."""
from __future__ import annotations

import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
PEER = LIB / "sticklink" / "methodc_peer.py"
STICKAPP_PARSE = Path(r"C:\Users\peter\stickapp\app\js\join-parse.js")

QR = "sl1:M=" + "0123456789abcdef" + "&K=" + "A" * 43 + "&P=" + "B" * 43 + "&E=4102444800"


def _kiosk_join_url(qr: str, app: str = "https://stickllm.com/app/", ws: str = "wss://link.stickllm.com/v1/ws", fmt: str = "query") -> str:
    """Load kiosk_join_url from source without importing the full peer (heavy deps)."""
    src = PEER.read_text(encoding="utf-8")
    start = src.index("def kiosk_join_url_long(")
    end = src.index("def sess_resume_join_url", start)
    ns = {"urllib": urllib, "APP_JOIN_URL": app, "WS_URL": ws, "JOIN_QR_FORMAT": fmt}
    exec(src[start:end], ns)  # noqa: S102
    return ns["kiosk_join_url"](qr)


def test_legacy_long_qr_is_stickapp_url_with_intact_payload():
    url = _kiosk_join_url(QR)
    assert url.startswith("https://stickllm.com/app/?ws=")
    parsed = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(parsed.query)
    assert q["ws"] == ["wss://link.stickllm.com/v1/ws"]
    assert q["qr"] == [QR]
    assert len(url) < 400


def test_override_base_with_query_uses_ampersand():
    url = _kiosk_join_url(QR, app="https://example.test/app/?x=1")
    assert url.startswith("https://example.test/app/?x=1&ws=")


def test_relay_origin_stays_on_link_host_and_no_agent_join_in_qr():
    src = PEER.read_text(encoding="utf-8")
    assert 'join_url = kiosk_join_url(qr)' in src
    assert '"origin": JOIN_PUBLIC_BASE.rstrip("/")' in src
    assert '"join": legacy_join_url' in src
    for f in ("overlay/etc/stickllm/methodc-peer.env", "overlay/etc/systemd/system/stickllm-methodc-peer.service"):
        txt = (ROOT / f).read_text(encoding="utf-8")
        assert "SL_APP_JOIN_URL=https://stickllm.com/app/" in txt
        assert "\nSL_JOIN_PUBLIC_BASE=" not in txt and "Environment=SL_WS=" not in txt  # service chosen by config


@pytest.mark.skipif(not STICKAPP_PARSE.is_file() or not shutil.which("node"), reason="StickApp checkout or node missing")
def test_stickapp_join_parser_accepts_the_kiosk_url():
    url = _kiosk_join_url(QR)
    code = (
        "import('file:///' + process.argv[1].replace(/\\\\/g,'/')).then(m => {"
        "const r = m.parseJoinInput(process.argv[2]);"
        "console.log(JSON.stringify(r));});"
    )
    p = subprocess.run(["node", "-e", code, str(STICKAPP_PARSE), url], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = p.stdout
    assert '"ok":true' in out.replace(" ", ""), out
    assert "link.stickllm.com/v1/ws" in out
