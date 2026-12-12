"""ENFORCED add-on publish gate: pin sha256 must match a downloaded published blob.

Uses a local HTTP fixture server (success + failure cases). Empty sha256 fails.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import addon_publish_gate as G  # noqa: E402


GOOD_BODY = b"stickllm-qwengine-fixture-blob-v1"
GOOD_SHA = hashlib.sha256(GOOD_BODY).hexdigest()
BAD_SHA = "0" * 64
PATH = "/downloads/addons/qwengine/c1a62a3/qwengine-c1a62a3-sm86-cuda13.4.92-linux-x86_64.tar.gz"


class _Handler(http.server.BaseHTTPRequestHandler):
    body = GOOD_BODY

    def do_GET(self):  # noqa: N802
        if self.path.split("?", 1)[0] != PATH:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *_a):  # quiet
        return


@pytest.fixture()
def fixture_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()


def _pin_text(*, sha: str, nbytes: int | None = None, url: str | None = None) -> str:
    u = url or f"https://updates.stickllm.com{PATH}"
    n = len(GOOD_BODY) if nbytes is None else nbytes
    return f"""# fixture pin
[engine]
id = qwengine

[artifact.sm_86]
url = {u}
bytes = {n}
sha256 = {sha}

[artifact.sm_89]
url = {u}
bytes = {n}
sha256 = {sha}

[artifact.sm_120a]
url = {u}
bytes = {n}
sha256 = {sha}
"""


def test_empty_sha256_fails(tmp_path: Path):
    p = tmp_path / "stickllm-qwengine.pin"
    p.write_text(_pin_text(sha=""), encoding="utf-8")
    with pytest.raises(G.GateError, match="empty sha256"):
        G.run_gate([p], base_url="http://127.0.0.1:9")


def test_match_via_fixture_server(tmp_path: Path, fixture_server: str):
    p = tmp_path / "stickllm-qwengine.pin"
    p.write_text(_pin_text(sha=GOOD_SHA), encoding="utf-8")
    rec = G.run_gate([p], base_url=fixture_server, timeout=5.0)
    assert rec["gate"] == "pass"
    assert len(rec["artifacts"]) == 3
    assert all(a["status"] == "match" for a in rec["artifacts"])
    assert all(a["sha256"] == GOOD_SHA for a in rec["artifacts"])


def test_wrong_sha_fails(tmp_path: Path, fixture_server: str):
    p = tmp_path / "stickllm-qwengine.pin"
    p.write_text(_pin_text(sha=BAD_SHA), encoding="utf-8")
    with pytest.raises(G.GateError, match="downloaded sha256"):
        G.run_gate([p], base_url=fixture_server, timeout=5.0)


def test_bytes_mismatch_fails(tmp_path: Path, fixture_server: str):
    p = tmp_path / "stickllm-qwengine.pin"
    p.write_text(_pin_text(sha=GOOD_SHA, nbytes=1), encoding="utf-8")
    with pytest.raises(G.GateError, match="bytes"):
        G.run_gate([p], base_url=fixture_server, timeout=5.0)


def test_http_404_fails(tmp_path: Path, fixture_server: str):
    p = tmp_path / "stickllm-qwengine.pin"
    # Path that the fixture does not serve.
    bad = "https://updates.stickllm.com/downloads/addons/qwengine/missing.tar.gz"
    text = _pin_text(sha=GOOD_SHA).replace(
        f"https://updates.stickllm.com{PATH}", bad
    )
    p.write_text(text, encoding="utf-8")
    with pytest.raises(G.GateError, match="HTTP 404"):
        G.run_gate([p], base_url=fixture_server, timeout=5.0)


def test_main_writes_fail_record(tmp_path: Path, monkeypatch):
    p = tmp_path / "stickllm-qwengine.pin"
    p.write_text(_pin_text(sha=""), encoding="utf-8")
    out = tmp_path / "gate.json"
    rc = G.main(["--pin", str(p), "--write", str(out), "--base-url", "http://127.0.0.1:9"])
    assert rc == 1
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["gate"] == "fail"
    assert "empty sha256" in doc["error"]


def test_repo_qwengine_pin_has_filled_sha():
    """Sanity: the tree pin is not empty (full download check is a separate bake step)."""
    pin = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm-qwengine.pin"
    arts = G.load_artifacts(pin)
    assert len(arts) >= 3
    for a in arts:
        assert HEX64_MATCH(a["sha256"]), a
        assert a["url"].startswith("https://updates.stickllm.com/")


def HEX64_MATCH(s: str) -> bool:
    return bool(G.HEX64.match(s or ""))
