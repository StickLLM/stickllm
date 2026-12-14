"""ISS-304 / DL2 (+ UPLOADZ1 / R2-COMPRESS-DECISIONS): publish-downloads.py needs
--previous, uploads ISO / .img.xz (preferred) / legacy .img.zst + checksums
(never a raw .img), and deletes nothing unless --prune is given and confirmed."""
from __future__ import annotations

import hashlib
import importlib.util
import io
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _mod():
    spec = importlib.util.spec_from_file_location("publish_downloads", ROOT / "scripts" / "publish-downloads.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PD = _mod()


class FakeClient:
    def __init__(self, keys=()):
        self.objects = {k: b"x" for k in keys}
        self.puts: list[str] = []
        self.deleted: list[str] = []

    def head_object(self, key):
        return {"content-length": str(len(self.objects[key]))} if key in self.objects else None

    def put_file(self, key, path, *a, progress=None, **kw):
        self.puts.append(key)
        self.objects[key] = Path(path).read_bytes()

    def put_object(self, key, data, *a, **kw):
        self.puts.append(key)
        self.objects[key] = data

    def get_object_range(self, key, start, end):
        return self.objects[key][start:end + 1]

    def list_objects(self, prefix, token=None):
        return {"keys": sorted(k for k in self.objects if k.startswith(prefix)), "next": None}

    def delete_object(self, key):
        self.deleted.append(key)
        self.objects.pop(key, None)


def _folder(tmp_path: Path, names=("StickLLM-v0.8.26-ab-source.iso",)) -> Path:
    lines = []
    for n in names:
        data = f"bits of {n}".encode()
        (tmp_path / n).write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()} *{n}")
    (tmp_path / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


OLD = ["downloads/v0.8.11/StickLLM-v0.8.11.iso", "downloads/v0.8.11/SHA256SUMS"]
KEEP = ["downloads/v0.8.18/StickLLM-v0.8.18-ab-source.iso", "downloads/v0.8.18/SHA256SUMS", "downloads/latest.json"]


# --- 3. --previous is required, no default ---

@pytest.mark.parametrize("prev", [None, "", "  "])
def test_plan_refuses_without_previous(tmp_path, prev):
    with pytest.raises(PD.PublishError, match="--previous is required"):
        PD.plan("0.8.26", _folder(tmp_path), prev)


def test_cli_refuses_without_previous_before_any_network(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(PD.r2_s3, "load_credentials", lambda *a, **k: pytest.fail("no credentials may be read"))
    with pytest.raises(SystemExit) as e:
        PD.main(["--version", "0.8.26", "--source-dir", str(_folder(tmp_path))])
    assert e.value.code != 0
    assert "--previous" in capsys.readouterr().err


def test_previous_has_no_default_in_source():
    text = (ROOT / "scripts" / "publish-downloads.py").read_text(encoding="utf-8")
    assert 'default="0.8.15"' not in text and '"--previous", required=True' in text


def test_bad_or_same_previous_refused(tmp_path):
    with pytest.raises(PD.PublishError):
        PD.plan("0.8.26", _folder(tmp_path), "0.8.26")
    with pytest.raises(PD.PublishError):
        PD.plan("0.8.26", _folder(tmp_path), "latest")


# --- 2. Allowed: ISO / .img.xz (+ legacy .img.zst) + checksums; raw IMG or junk fails ---

@pytest.mark.parametrize("extra", ["StickLLM-v0.8.26.img", "notes.txt", "StickLLM-v0.8.26.img.gz"])
def test_plan_refuses_raw_img_or_other_files(tmp_path, extra):
    folder = _folder(tmp_path, ("StickLLM-v0.8.26-ab-source.iso", extra))
    with pytest.raises(PD.PublishError, match="REFUSED"):
        PD.plan("0.8.26", folder, "0.8.18")


def test_cli_raw_img_fails_nonzero_with_no_upload(tmp_path, monkeypatch, capsys):
    folder = _folder(tmp_path, ("StickLLM-v0.8.26-ab-source.iso", "StickLLM-v0.8.26.img"))
    monkeypatch.setattr(PD.r2_s3, "load_credentials", lambda *a, **k: pytest.fail("must fail before any upload"))
    rc = PD.main(["--version", "0.8.26", "--source-dir", str(folder), "--previous", "0.8.18"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "IMG" in err or "img" in err


def test_publish_itself_refuses_raw_img_plan():
    client = FakeClient()
    bad = {"version": "0.8.26", "previous": "0.8.18", "files": [{"name": "StickLLM-v0.8.26.img"}]}
    with pytest.raises(PD.PublishError):
        PD.publish(bad, client)
    assert client.puts == []


def test_iso_only_folder_uploads(tmp_path):
    client = FakeClient(KEEP)
    PD.publish(PD.plan("0.8.26", _folder(tmp_path), "0.8.18"), client, log=lambda *_: None)
    assert "downloads/v0.8.26/StickLLM-v0.8.26-ab-source.iso" in client.puts
    assert not any(k.endswith(".img") and not k.endswith((".img.xz", ".img.zst")) for k in client.puts)


def test_img_xz_with_dual_digest_uploads(tmp_path):
    """R2-COMPRESS-DECISIONS: .img.xz + digest-only raw .img line (no raw file on disk)."""
    raw = "StickLLM-v0.8.29.img"
    xz = raw + ".xz"
    xz_bytes = b"xz-payload"
    (tmp_path / xz).write_bytes(xz_bytes)
    (tmp_path / "SHA256SUMS").write_text(
        f"{'a' * 64} *{raw}\n"
        f"{hashlib.sha256(xz_bytes).hexdigest()} *{xz}\n",
        encoding="utf-8",
    )
    plan = PD.plan("0.8.29", tmp_path, "0.8.18")
    assert any(f["name"] == xz for f in plan["files"])
    assert not any(f["name"] == raw for f in plan["files"])
    assert plan["digest_only"][0]["name"] == raw
    client = FakeClient()
    PD.publish(plan, client, log=lambda *_: None)
    assert f"downloads/v0.8.29/{xz}" in client.puts
    assert not any(k.endswith("/" + raw) for k in client.puts)


# --- 1. pruning is opt-in, listed, confirmed ---

def test_no_prune_without_flag(tmp_path):
    client = FakeClient(KEEP + OLD)
    logs = []
    PD.publish(PD.plan("0.8.26", _folder(tmp_path), "0.8.18"), client, log=logs.append)
    assert client.deleted == []
    assert any("not pruning (no --prune)" in line for line in logs)


def test_prune_lists_exact_keys_and_needs_confirmation(tmp_path):
    client = FakeClient(KEEP + OLD)
    seen, logs = [], []
    PD.publish(PD.plan("0.8.26", _folder(tmp_path), "0.8.18"), client, log=logs.append,
               do_prune=True, confirm=lambda keys: seen.append(list(keys)) or False)
    assert seen == [sorted(OLD)]
    assert client.deleted == []
    assert all(any(k in line for line in logs) for k in OLD)


def test_prune_confirmed_deletes_only_outside_n_and_n1(tmp_path):
    client = FakeClient(KEEP + OLD)
    PD.publish(PD.plan("0.8.26", _folder(tmp_path), "0.8.18"), client, log=lambda *_: None,
               do_prune=True, confirm=lambda keys: True)
    assert sorted(client.deleted) == sorted(OLD)
    assert all(k in client.objects for k in KEEP)


def test_prune_flag_without_confirm_callback_deletes_nothing(tmp_path):
    client = FakeClient(KEEP + OLD)
    PD.publish(PD.plan("0.8.26", _folder(tmp_path), "0.8.18"), client, log=lambda *_: None, do_prune=True)
    assert client.deleted == []


class _Tty(io.StringIO):
    def isatty(self):
        return True


def test_ask_confirm_non_interactive_is_no():
    assert PD.ask_confirm(["k"], stdin=io.StringIO("DELETE\n"), out=io.StringIO()) is False


@pytest.mark.parametrize("answer,ok", [("DELETE\n", True), ("yes\n", False), ("\n", False), ("delete\n", False)])
def test_ask_confirm_requires_exact_word(answer, ok):
    assert PD.ask_confirm(["k"], stdin=_Tty(answer), out=io.StringIO()) is ok
