"""ISS-151 / QR2: shorter kiosk join QR (`#sl1:` default, `#p=<token>` sealed short link)."""
from __future__ import annotations

import asyncio
import json
import shutil
import struct
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
PEER = LIB / "sticklink" / "methodc_peer.py"
STICKAPP_PARSE = Path(r"C:\Users\peter\stickapp\app\js\join-parse.js")
sys.path.insert(0, str(LIB))

from sticklink import pair_qr  # noqa: E402
from sticklink.util import b64u, unb64u  # noqa: E402

M = bytes.fromhex("0123456789abcdef")
K = bytes(range(32))
P = bytes(range(100, 132))
E = 4102444800
QR = pair_qr.encode_qr(mailbox_id=M, stick_static_pub=K, invite_secret=P, exp=E)
PROD_WS = "wss://link.stickllm.com/v1/ws"


def _peer_ns(app: str = "https://stickllm.com/app/", ws: str = PROD_WS, fmt: str = "fragment") -> dict:
    src = PEER.read_text(encoding="utf-8")
    start = src.index("def kiosk_join_url_long(")
    end = src.index("def sess_resume_join_url", start)
    ns = {"urllib": urllib, "APP_JOIN_URL": app, "WS_URL": ws, "JOIN_QR_FORMAT": fmt}
    exec(src[start:end], ns)  # noqa: S102
    return ns


def _qr_modules(text: str, ecc: str) -> int:
    qrcode = pytest.importorskip("qrcode")
    level = {"L": qrcode.constants.ERROR_CORRECT_L, "M": qrcode.constants.ERROR_CORRECT_M}[ecc]
    q = qrcode.QRCode(error_correction=level, border=0)
    q.add_data(text)
    q.make(fit=True)
    return q.modules_count


def test_default_is_fragment_without_ws_or_percent_encoding():
    url = _peer_ns()["kiosk_join_url"](QR)
    assert url == "https://stickllm.com/app/#" + QR
    assert "ws=" not in url and "%" not in url and "?" not in url


def test_query_format_keeps_legacy_long_url_for_older_sticks_and_apps():
    ns = _peer_ns(fmt="query")
    url = ns["kiosk_join_url"](QR)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert q["qr"] == [QR] and q["ws"] == [PROD_WS]
    assert url == ns["kiosk_join_url_long"](QR)


def test_non_default_relay_or_fragment_base_falls_back_to_long_form():
    assert "?ws=" in _peer_ns(ws="wss://relay.example.test/v1/ws")["kiosk_join_url"](QR)
    assert "ws=" in _peer_ns(app="https://example.test/app/#x")["kiosk_join_url"](QR)


def test_short_format_without_minted_token_degrades_to_fragment():
    assert _peer_ns(fmt="short")["kiosk_join_url"](QR) == "https://stickllm.com/app/#" + QR


def test_payload_and_qr_size_drop():
    ns = _peer_ns()
    long_url = ns["kiosk_join_url_long"](QR)
    frag = ns["kiosk_join_url"](QR)
    token = pair_qr.short_token_new()
    short = ns["short_join_url"](token)
    assert (len(QR), len(long_url), len(frag), len(short)) == (127, 215, 153, 50)
    shipped = _qr_modules(long_url, "M")  # what the kiosk drew before QR2
    assert (shipped, _qr_modules(frag, "L"), _qr_modules(short, "L")) == (61, 45, 29)


def test_token_shape_and_derivation():
    t = pair_qr.short_token_new()
    assert len(t) == 22 and len(unb64u(t, 16)) == 16
    assert t != pair_qr.short_token_new()
    tid, key = pair_qr.short_derive(t)
    assert len(unb64u(tid, 24)) == 24 and len(key) == 32
    assert tid != t and tid == pair_qr.short_derive(t)[0]


def test_seal_open_round_trip_matches_decode_qr():
    t = pair_qr.short_token_new()
    sealed = pair_qr.short_seal(t, mailbox_id=M, stick_static_pub=K, invite_secret=P, exp=E)
    assert len(sealed) == 140
    got = pair_qr.short_open(t, sealed)
    assert got["mailbox_id"] == M and got["stick_static_pub"] == K and got["invite_secret"] == P and got["exp"] == E
    ref = pair_qr.decode_qr(QR)
    assert all(got[k] == ref[k] for k in got)


def test_open_rejects_wrong_token_tamper_and_truncation():
    t = pair_qr.short_token_new()
    sealed = pair_qr.short_seal(t, mailbox_id=M, stick_static_pub=K, invite_secret=P, exp=E)
    with pytest.raises(Exception):
        pair_qr.short_open(pair_qr.short_token_new(), sealed)
    raw = bytearray(unb64u(sealed))
    raw[20] ^= 1
    with pytest.raises(Exception):
        pair_qr.short_open(t, b64u(bytes(raw)))
    with pytest.raises(ValueError):
        pair_qr.short_open(t, sealed[:-4])


def test_seal_rejects_bad_field_lengths():
    t = pair_qr.short_token_new()
    with pytest.raises(ValueError):
        pair_qr.short_seal(t, mailbox_id=M[:7], stick_static_pub=K, invite_secret=P, exp=E)
    with pytest.raises(ValueError):
        pair_qr.short_seal(t, mailbox_id=M, stick_static_pub=K, invite_secret=P[:31], exp=E)
    with pytest.raises(ValueError):
        pair_qr.short_seal(t, mailbox_id=M, stick_static_pub=K, invite_secret=P, exp=0)


def test_published_vector_is_reproducible_for_app_and_worker_owners():
    v = json.loads((ROOT / "vectors" / "short-join-v1.json").read_text(encoding="utf-8"))
    tid, key = pair_qr.short_derive(v["token"])
    assert tid == v["id"] and key.hex() == v["key_hex"]
    got = pair_qr.short_open(v["token"], v["sealed"])
    assert got["mailbox_id"].hex() == v["M_hex"] and b64u(got["stick_static_pub"]) == v["K_b64u"]
    assert b64u(got["invite_secret"]) == v["P_b64u"] and got["exp"] == v["E"]
    assert pair_qr.encode_qr(
        mailbox_id=got["mailbox_id"], stick_static_pub=got["stick_static_pub"],
        invite_secret=got["invite_secret"], exp=got["exp"],
    ) == v["sl1"]
    assert v["resume_join"] == "https://stickllm.com/app/#sq1." + v["sealed"]
    assert len(v["resume_join"]) < 2048  # worker resume.put limit


class _FakeWS:
    def __init__(self, fail: Exception | None = None):
        self.sent: list[dict] = []
        self.fail = fail

    async def req(self, obj, want=None):
        self.sent.append(obj)
        if self.fail:
            raise self.fail
        return {"t": "ok", "id": obj["id"]}


def _offer_fn():
    src = PEER.read_text(encoding="utf-8")
    start = src.index("async def offer_short_join(")
    end = src.index("async def run_one_session", start)
    ns = _peer_ns()
    msgs: list[str] = []

    class RateLimited(Exception):
        pass

    ns.update({"pair_qr": pair_qr, "log": msgs.append, "RateLimited": RateLimited})
    exec(src[start:end], ns)  # noqa: S102
    return ns, msgs


def test_offer_short_join_parks_sealed_blob_under_derived_id_only():
    ns, _ = _offer_fn()
    sw = _FakeWS()
    url = asyncio.run(ns["offer_short_join"](sw, mbx=M, stick_pub=K, invite=P, exp_abs=E))
    assert url and url.startswith("https://stickllm.com/app/#p=")
    token = url.split("#p=", 1)[1]
    (put,) = sw.sent
    tid, _key = pair_qr.short_derive(token)
    assert put["t"] == "resume.put" and put["token"] == tid and put["token"] != token
    assert put["join"].startswith("https://stickllm.com/app/#sq1.")
    blob = put["join"].split("#sq1.", 1)[1]
    assert pair_qr.short_open(token, blob)["invite_secret"] == P
    flat = json.dumps(put)
    assert token not in flat and b64u(P) not in flat and b64u(K) not in flat and M.hex() not in flat


def test_offer_short_join_failure_returns_none_so_fragment_qr_stays():
    ns, msgs = _offer_fn()
    assert asyncio.run(ns["offer_short_join"](_FakeWS(RuntimeError("err")), mbx=M, stick_pub=K, invite=P, exp_abs=E)) is None
    assert any("keeping #sl1 QR" in m for m in msgs)


def test_offer_short_join_propagates_rate_limit():
    ns, _ = _offer_fn()
    with pytest.raises(ns["RateLimited"]):
        asyncio.run(ns["offer_short_join"](_FakeWS(ns["RateLimited"]("slow")), mbx=M, stick_pub=K, invite=P, exp_abs=E))


def test_peer_wiring_and_config():
    src = PEER.read_text(encoding="utf-8")
    assert 'JOIN_QR_FORMAT == "short" and not resume_mint' in src
    assert "url_long" in src and '"qr_format"' in src
    env = (ROOT / "overlay/etc/stickllm/methodc-peer.env").read_text(encoding="utf-8")
    assert "SL_JOIN_QR_FORMAT=fragment" in env


def test_ui_copies_identical_and_ecc_l():
    a = (ROOT / "ui" / "app.js").read_bytes()
    b = (ROOT / "overlay" / "opt" / "stickllm" / "ui" / "app.js").read_bytes()
    assert a == b
    assert b"function pairQrLayout(" in a and b"QRCode.CorrectLevel.L" in a


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_node_layout_and_module_counts():
    p = subprocess.run(["node", str(ROOT / "tests" / "short_qr_layout.test.js")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr


@pytest.mark.skipif(not STICKAPP_PARSE.is_file() or not shutil.which("node"), reason="StickApp checkout or node missing")
def test_deployed_stickapp_parser_accepts_fragment_url():
    url = _peer_ns()["kiosk_join_url"](QR)
    code = (
        "import('file:///' + process.argv[1].replace(/\\\\/g,'/')).then(m => {"
        "const r = m.parseJoinInput(process.argv[2]);"
        "console.log(JSON.stringify(r));});"
    )
    p = subprocess.run(["node", "-e", code, str(STICKAPP_PARSE), url], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = p.stdout.replace(" ", "")
    assert '"ok":true' in out, p.stdout
    assert "link.stickllm.com/v1/ws" in out and QR in p.stdout
