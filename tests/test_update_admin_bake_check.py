"""UA4: Update Admin step 2 shows a live, read-only check of the bake folder (file existence only)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def admin():
    spec = importlib.util.spec_from_file_location("update_admin_server_ua4", ROOT / "tools" / "update-admin" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_both_files_found(admin, tmp_path):
    (tmp_path / "StickLLM-v0.8.25.img").write_bytes(b"")
    (tmp_path / "StickLLM-v0.8.25-ab-source.iso").write_bytes(b"")
    r = admin.check_bake_folder(str(tmp_path), "0.8.25")
    assert r["ok"] and r["missing"] == []
    assert r["message"] == "Found: StickLLM-v0.8.25.img, StickLLM-v0.8.25-ab-source.iso"


def test_names_exactly_what_is_missing(admin, tmp_path):
    (tmp_path / "StickLLM-v0.8.25.img").write_bytes(b"")
    r = admin.check_bake_folder(str(tmp_path), "0.8.25")
    assert not r["ok"] and r["missing"] == ["StickLLM-v0.8.25-ab-source.iso"]
    assert r["message"] == f"Missing in {tmp_path}: StickLLM-v0.8.25-ab-source.iso"
    r = admin.check_bake_folder(str(tmp_path), "0.8.26")
    assert r["missing"] == ["StickLLM-v0.8.26.img", "StickLLM-v0.8.26-ab-source.iso"]


def test_missing_folder_empty_field_and_bad_version(admin, tmp_path):
    assert admin.check_bake_folder(str(tmp_path / "nope"), "0.8.25")["message"].startswith("Folder not found:")
    assert admin.check_bake_folder("", "0.8.25")["message"] == "Enter the bake folder."
    assert "Enter the version" in admin.check_bake_folder(str(tmp_path), "")["message"]


def test_check_is_existence_only_and_page_drops_the_old_tar_message(admin, tmp_path, monkeypatch):
    (tmp_path / "StickLLM-v0.8.25.img").write_bytes(b"x")
    (tmp_path / "StickLLM-v0.8.25-ab-source.iso").write_bytes(b"x")
    js = (ROOT / "tools" / "update-admin" / "static" / "app.js").read_text(encoding="utf-8")
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", lambda self: pytest.fail("check must not read files"))
        m.setattr(Path, "open", lambda self, *a, **k: pytest.fail("check must not open files"))
        assert admin.check_bake_folder(str(tmp_path), "0.8.25")["ok"]
    assert "/api/check-bake" in js and "checkBakeFolder" in js
    assert 'el("bake-dir").addEventListener("input", scheduleBakeCheck)' in js
    assert "paintFileBanner(file);" not in js
