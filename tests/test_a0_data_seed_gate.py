"""A0PRE1 bake gate: published Data seed sha + local image id must match pin."""
from __future__ import annotations

import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import a0_data_seed_gate as G  # noqa: E402

PIN_BODY = """\
image=agent0ai/agent-zero
version=v2.15
amd64_digest=sha256:{amd64}
config_digest=sha256:{cfg}
data_seed_sha256={sha}
data_seed_bytes={nbytes}
data_seed_url=https://updates.stickllm.com/downloads/a0-data-seed/v2.15/seed.bin
"""


def _write_pin(path: Path, *, sha: str, nbytes: int, cfg: str = "a" * 64, amd64: str = "b" * 64) -> Path:
    path.write_text(
        PIN_BODY.format(sha=sha, nbytes=nbytes, cfg=cfg, amd64=amd64),
        encoding="utf-8",
    )
    return path


def _seed_tree(path: Path, cfg: str) -> Path:
    (path / "image").mkdir(parents=True)
    (path / "overlay2" / "L1" / "diff").mkdir(parents=True)
    (path / "stickllm-docker.json").write_text(
        json.dumps({"format": 1, "config_digest": "sha256:" + cfg, "amd64_digest": "sha256:" + ("b" * 64)}),
        encoding="utf-8",
    )
    return path


def test_gate_fail_empty_sha256(tmp_path):
    pin = _write_pin(tmp_path / "p.pin", sha="", nbytes=1)
    with pytest.raises(G.GateError, match="data_seed_sha256 is empty"):
        G.check_pin(pin, skip_download=True)


def test_gate_fail_image_id_mismatch(tmp_path):
    blob = b"seed-bytes"
    sha = hashlib.sha256(blob).hexdigest()
    pin = _write_pin(tmp_path / "p.pin", sha=sha, nbytes=len(blob), cfg="a" * 64)
    seed = _seed_tree(tmp_path / "seed", cfg="c" * 64)
    with pytest.raises(G.GateError, match="image id mismatch"):
        G.check_pin(pin, seed_dir=seed, require_seed_dir=True, skip_download=True)


def test_gate_pass_download_and_matching_seed(tmp_path):
    blob = b"a0-data-seed-fixture-payload"
    sha = hashlib.sha256(blob).hexdigest()
    cfg = "a" * 64
    pin = _write_pin(tmp_path / "p.pin", sha=sha, nbytes=len(blob), cfg=cfg)
    seed = _seed_tree(tmp_path / "seed", cfg=cfg)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Length", str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)

        def log_message(self, *args):  # noqa: D401
            return

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        doc = G.check_pin(
            pin,
            base_url=f"http://127.0.0.1:{port}",
            seed_dir=seed,
            require_seed_dir=True,
        )
    finally:
        httpd.shutdown()
    assert doc["ok"] is True
    assert doc["image_id_match"] is True
    assert doc["downloaded_sha256"] == sha
    assert doc["downloaded_bytes"] == len(blob)


def test_gate_fail_sha_mismatch_on_download(tmp_path):
    blob = b"actual-bytes"
    wrong = hashlib.sha256(b"other").hexdigest()
    pin = _write_pin(tmp_path / "p.pin", sha=wrong, nbytes=len(blob))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(blob)

        def log_message(self, *args):
            return

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(G.GateError, match="downloaded sha256"):
            G.check_pin(pin, base_url=f"http://127.0.0.1:{port}")
    finally:
        httpd.shutdown()


def test_repo_pin_data_seed_fields_filled():
    # After A0PRE1 publish: pin carries sha/bytes/url; skip_download still checks shape.
    pin = ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "agent-zero.pin"
    meta = G.parse_pin(pin)
    sha = (meta.get("data_seed_sha256") or "").lower().removeprefix("sha256:")
    assert G.HEX64.match(sha), "data_seed_sha256 must be 64 hex after publish"
    assert int(meta.get("data_seed_bytes") or 0) > 0
    assert (meta.get("data_seed_url") or "").startswith("https://")
    assert (meta.get("config_digest") or "").startswith("sha256:")
    G.check_pin(pin, skip_download=True)


def test_build_sh_wires_a0_seed_gate():
    text = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
    assert "a0_data_seed_gate.py" in text
    assert "A0_DATA_SEED" in text
