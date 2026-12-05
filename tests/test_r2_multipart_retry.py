"""Mock tests for R2 multipart part retries (no real network / R2)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import r2_s3  # noqa: E402


@pytest.fixture
def client():
    creds = r2_s3.Credentials(
        access_key_id="0" * 32,
        secret_access_key="a" * 64,
        endpoint_host="example.r2.cloudflarestorage.com",
    )
    return r2_s3.R2Client(creds, "stickllm-updates", timeout=30)


def test_is_network_r2_error():
    assert r2_s3.is_network_r2_error(r2_s3.R2Error("network error talking to R2 (ConnectionResetError)"))
    assert r2_s3.is_network_r2_error(r2_s3.R2Error("network error talking to R2 (TimeoutError)"))
    assert not r2_s3.is_network_r2_error(r2_s3.R2Error("R2 answered HTTP 403 AccessDenied"))
    assert r2_s3.is_network_r2_error(ConnectionResetError())


def test_put_part_retries_connection_reset_then_ok(client, monkeypatch):
    calls = {"n": 0}

    def fake_request(method, key, query=None, body=None, headers=None, stream=None, length=None, timeout=None):
        assert method == "PUT"
        assert query["partNumber"] == "1"
        calls["n"] += 1
        if calls["n"] <= 2:
            raise r2_s3.R2Error("network error talking to R2 (ConnectionResetError)")
        return 200, {"etag": '"abc123"'}, b""

    monkeypatch.setattr(client, "_request", fake_request)
    monkeypatch.setattr(r2_s3.time, "sleep", lambda *_: None)
    etag = client._put_part("v1/lab/StickLLM-os-0.8.18.tar", "upload-id", 1, b"part-bytes")
    assert etag == '"abc123"'
    assert calls["n"] == 3


def test_put_part_gives_up_after_five_network_errors(client, monkeypatch):
    calls = {"n": 0}

    def fake_request(*a, **k):
        calls["n"] += 1
        raise r2_s3.R2Error("network error talking to R2 (ConnectionResetError)")

    monkeypatch.setattr(client, "_request", fake_request)
    monkeypatch.setattr(r2_s3.time, "sleep", lambda *_: None)
    with pytest.raises(r2_s3.R2Error, match="ConnectionResetError"):
        client._put_part("k", "u", 1, b"x")
    assert calls["n"] == r2_s3.PART_ATTEMPTS


def test_put_part_does_not_retry_http_403(client, monkeypatch):
    calls = {"n": 0}

    def fake_request(*a, **k):
        calls["n"] += 1
        return 403, {}, b"<Error><Code>AccessDenied</Code></Error>"

    monkeypatch.setattr(client, "_request", fake_request)
    monkeypatch.setattr(r2_s3.time, "sleep", lambda *_: None)
    with pytest.raises(r2_s3.R2Error, match="HTTP 403"):
        client._put_part("k", "u", 1, b"x")
    assert calls["n"] == 1


def test_put_file_multipart_aborts_after_final_part_failure(client, monkeypatch, tmp_path):
    # Force multipart with a tiny file.
    monkeypatch.setattr(r2_s3, "MULTIPART_THRESHOLD", 10)
    monkeypatch.setattr(r2_s3, "PART_SIZE", 20)
    monkeypatch.setattr(r2_s3.time, "sleep", lambda *_: None)

    path = tmp_path / "blob.bin"
    path.write_bytes(b"abcdefghijklmnopqrstuvwxyz")  # 26 bytes → 2 parts

    seen = []

    def fake_request(method, key, query=None, body=None, headers=None, stream=None, length=None, timeout=None):
        query = query or {}
        seen.append((method, query.copy()))
        if method == "POST" and "uploads" in query:
            return 200, {}, b"<InitiateMultipartUploadResult><UploadId>uid-1</UploadId></InitiateMultipartUploadResult>"
        if method == "PUT":
            raise r2_s3.R2Error("network error talking to R2 (ConnectionResetError)")
        if method == "DELETE" and "uploadId" in query:
            return 204, {}, b""
        raise AssertionError(f"unexpected {method} {query}")

    monkeypatch.setattr(client, "_request", fake_request)
    with pytest.raises(r2_s3.R2Error, match="ConnectionResetError"):
        client.put_file("v1/lab/x.tar", path)
    assert any(m == "POST" and "uploads" in q for m, q in seen)
    assert any(m == "DELETE" and q.get("uploadId") == "uid-1" for m, q in seen)
    # Never completed.
    assert not any(m == "POST" and "uploadId" in q and "uploads" not in q for m, q in seen)


def test_put_file_multipart_succeeds_after_transient_part_errors(client, monkeypatch, tmp_path):
    monkeypatch.setattr(r2_s3, "MULTIPART_THRESHOLD", 10)
    monkeypatch.setattr(r2_s3, "PART_SIZE", 20)
    monkeypatch.setattr(r2_s3.time, "sleep", lambda *_: None)

    path = tmp_path / "blob.bin"
    path.write_bytes(b"abcdefghijklmnopqrstuvwxyz")

    put_tries = {"n": 0}

    def fake_request(method, key, query=None, body=None, headers=None, stream=None, length=None, timeout=None):
        query = query or {}
        if method == "POST" and "uploads" in query:
            return 200, {}, b"<InitiateMultipartUploadResult><UploadId>uid-2</UploadId></InitiateMultipartUploadResult>"
        if method == "PUT":
            put_tries["n"] += 1
            # Fail first PUT once, then succeed.
            if put_tries["n"] == 1:
                raise r2_s3.R2Error("network error talking to R2 (ConnectionResetError)")
            return 200, {"etag": f'"p{query["partNumber"]}"'}, b""
        if method == "POST" and query.get("uploadId") == "uid-2":
            return 200, {}, b"<CompleteMultipartUploadResult></CompleteMultipartUploadResult>"
        raise AssertionError(f"unexpected {method} {query}")

    monkeypatch.setattr(client, "_request", fake_request)
    client.put_file("v1/lab/x.tar", path)
    assert put_tries["n"] >= 3  # 1 fail + 2 successful parts (or 1 retry + 2 parts)


def test_publish_still_refuses_overwrite(tmp_path):
    """Never-overwrite guard lives in publish-update; smoke that it still trips."""
    sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
    import importlib.util

    spec = importlib.util.spec_from_file_location("publish_update", ROOT / "scripts" / "publish-update.py")
    P = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(P)

    class Existing:
        def head_object(self, key):
            return {"content-length": "1"}

        def put_file(self, *a, **k):
            raise AssertionError("must not upload")

        def put_object(self, *a, **k):
            raise AssertionError("must not upload")

    with pytest.raises(P.PublishError, match="already exists"):
        P.publish(
            {
                "tar_key": "v1/lab/StickLLM-os-0.8.18.tar",
                "tar_path": tmp_path / "missing.tar",
                "tar_bytes": 1,
                "manifest_key": "v1/lab/manifest.json",
                "manifest_bytes": b"{}",
            },
            Existing(),
            log=lambda *_: None,
        )
