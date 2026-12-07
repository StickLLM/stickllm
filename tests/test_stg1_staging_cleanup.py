"""STG1: cleanup_staging removes OS tars from DATA staging."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import stickllm_updater as U  # noqa: E402


def test_cleanup_staging_removes_os_tars(tmp_path, monkeypatch):
    monkeypatch.setattr(U, "UPDATES_DIR", tmp_path / "updates")
    staging = tmp_path / "updates" / "staging"
    staging.mkdir(parents=True)
    a = staging / "StickLLM-os-0.8.19.tar"
    b = staging / "os-0.8.17.tar"
    c = staging / "os-0.8.19.tar.part"
    keep = staging / "notes.txt"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    c.write_bytes(b"c")
    keep.write_text("keep", encoding="utf-8")
    U.cleanup_staging({"version": "0.8.19"})
    assert not a.exists() and not b.exists() and not c.exists()
    assert keep.read_text(encoding="utf-8") == "keep"
