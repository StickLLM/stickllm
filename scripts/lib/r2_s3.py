"""Tiny stdlib S3 (SigV4) client for Cloudflare R2. No third-party packages.

Credentials are read at run time from a local text file (never from the repo) and are never
printed or logged. Errors carry the HTTP status and the S3 error code only.

Expected file shape (labels may vary): a 32-hex-char access key id, a 64-hex-char secret access
key, and an https://<account>.r2.cloudflarestorage.com endpoint line. Any other line (for
example a separate bearer API token) is ignored.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import http.client
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_TOKEN_FILE = Path(r"C:\Users\peter\OneDrive\Documents\NINK Corporation\Accounts\cloudflare tokens Token.txt")
PART_SIZE = 64 * 1024 * 1024
MULTIPART_THRESHOLD = 96 * 1024 * 1024
# Large OS tars (~2.3 GB) use multipart. 120s was too short for a 64 MiB part on a
# flaky uplink (Update Admin saw ConnectionResetError with no retry).
DEFAULT_TIMEOUT = 120
MULTIPART_TIMEOUT = 600
PART_ATTEMPTS = 5
PART_BACKOFF_SEC = (1.0, 2.0, 4.0, 8.0)  # after attempts 1..4; 5th is final
UNSIGNED = "UNSIGNED-PAYLOAD"


class R2Error(RuntimeError):
    pass


def is_network_r2_error(exc: BaseException) -> bool:
    """True for retriable transport failures (not HTTP 4xx/5xx from R2)."""
    if not isinstance(exc, R2Error):
        return isinstance(exc, (OSError, http.client.HTTPException, TimeoutError))
    msg = str(exc)
    return msg.startswith("network error talking to R2")


@dataclass
class Credentials:
    access_key_id: str = field(repr=False)
    secret_access_key: str = field(repr=False)
    endpoint_host: str

    def __repr__(self) -> str:
        return f"Credentials(endpoint_host={self.endpoint_host!r}, key=<hidden>)"


def parse_credentials(text: str, endpoint_override: str | None = None) -> Credentials:
    """Find the S3 key id / secret / endpoint by shape, not by label. Raises R2Error without echoing values."""
    key_id = secret = host = None
    problems = []
    for line in text.replace("\ufeff", "").splitlines():
        s = line.strip()
        for cand in (s, s.split(":", 1)[-1].strip(), s.split("=", 1)[-1].strip()):
            if re.fullmatch(r"[0-9a-f]{32}", cand):
                key_id = key_id or cand
            elif re.fullmatch(r"[0-9a-f]{64}", cand):
                secret = secret or cand
            else:
                m = re.fullmatch(r"https?://([A-Za-z0-9.\-]+)/?[A-Za-z0-9_\-]*/?", cand)
                if m and "r2.cloudflarestorage.com" in m.group(1):
                    host = host or m.group(1)
    if endpoint_override:
        host = urllib.parse.urlparse(endpoint_override).netloc or endpoint_override
    if not key_id:
        problems.append("no 32-hex access key id found")
    if not secret:
        problems.append("no 64-hex secret access key found")
    if not host:
        problems.append("no r2.cloudflarestorage.com endpoint found")
    if problems:
        raise R2Error("token file problem: " + "; ".join(problems))
    return Credentials(key_id, secret, host)


def load_credentials(path: Path | str | None = None, endpoint_override: str | None = None) -> Credentials:
    p = Path(path) if path else DEFAULT_TOKEN_FILE
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise R2Error(f"cannot read token file ({type(exc).__name__})") from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return parse_credentials(text, endpoint_override)


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def sign_headers(creds: Credentials, method: str, path: str, query: dict[str, str], headers: dict[str, str],
                 payload_hash: str, now: dt.datetime | None = None, region: str = "auto") -> dict[str, str]:
    now = now or dt.datetime.now(dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    day = now.strftime("%Y%m%d")
    hdrs = {k.lower(): str(v).strip() for k, v in headers.items()}
    hdrs["host"] = creds.endpoint_host
    hdrs["x-amz-date"] = amz_date
    hdrs["x-amz-content-sha256"] = payload_hash
    names = sorted(hdrs)
    canon_headers = "".join(f"{n}:{hdrs[n]}\n" for n in names)
    signed = ";".join(names)
    canon_q = "&".join(
        f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}" for k, v in sorted(query.items())
    )
    canon_path = urllib.parse.quote(path, safe="/-_.~")
    canonical = "\n".join([method, canon_path, canon_q, canon_headers, signed, payload_hash])
    scope = f"{day}/{region}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = _hmac(("AWS4" + creds.secret_access_key).encode(), day)
    for part in (region, "s3", "aws4_request"):
        k = _hmac(k, part)
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    hdrs["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={creds.access_key_id}/{scope}, SignedHeaders={signed}, Signature={sig}"
    )
    return hdrs


class R2Client:
    def __init__(self, creds: Credentials, bucket: str, timeout: int = DEFAULT_TIMEOUT):
        self.creds, self.bucket, self.timeout = creds, bucket, timeout

    def _request(self, method: str, key: str, query: dict[str, str] | None = None, body: bytes | None = None,
                 headers: dict[str, str] | None = None, stream=None, length: int | None = None,
                 timeout: int | None = None) -> tuple[int, dict, bytes]:
        path = f"/{self.bucket}/{key}" if key else f"/{self.bucket}"
        query = query or {}
        h = dict(headers or {})
        if body is not None:
            length = len(body)
        if length is not None:
            h["content-length"] = str(length)
        signed = sign_headers(self.creds, method, path, query, h, UNSIGNED if (stream or body) else hashlib.sha256(b"").hexdigest())
        url = path + (("?" + urllib.parse.urlencode(sorted(query.items()), quote_via=urllib.parse.quote)) if query else "")
        conn = http.client.HTTPSConnection(self.creds.endpoint_host, timeout=self.timeout if timeout is None else timeout)
        try:
            conn.putrequest(method, url, skip_host=True, skip_accept_encoding=True)
            for k, v in signed.items():
                conn.putheader(k, v)
            conn.endheaders()
            if body is not None:
                conn.send(body)
            elif stream is not None:
                remaining = length or 0
                while remaining:
                    chunk = stream.read(min(1 << 20, remaining))
                    if not chunk:
                        raise R2Error("source ended early")
                    conn.send(chunk)
                    remaining -= len(chunk)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data
        except (OSError, http.client.HTTPException, TimeoutError) as exc:
            raise R2Error(f"network error talking to R2 ({type(exc).__name__})") from None
        finally:
            conn.close()

    def _put_part(self, key: str, upload_id: str, part_number: int, chunk: bytes,
                  timeout: int = MULTIPART_TIMEOUT) -> str:
        """PUT one multipart part; retry network resets/timeouts and 5xx/429 with backoff."""
        last_exc: BaseException | None = None
        for attempt in range(PART_ATTEMPTS):
            try:
                status, hdrs, body = self._request(
                    "PUT",
                    key,
                    query={"partNumber": str(part_number), "uploadId": upload_id},
                    body=chunk,
                    timeout=timeout,
                )
                if status == 200:
                    etag = hdrs.get("etag", "")
                    if etag:
                        return etag
                    last_exc = R2Error("multipart part response missing ETag")
                else:
                    err = self._err(status, body)
                    # 4xx except 429 are permanent for this part.
                    if 400 <= status < 500 and status != 429:
                        raise err
                    last_exc = err
            except R2Error as exc:
                if not is_network_r2_error(exc):
                    # Permanent HTTP error already raised above; re-raise others that aren't network.
                    msg = str(exc)
                    if msg.startswith("R2 answered HTTP 4") and "HTTP 429" not in msg:
                        raise
                    if not (msg.startswith("R2 answered HTTP 5") or "HTTP 429" in msg or "missing ETag" in msg):
                        raise
                last_exc = exc
            if attempt + 1 < PART_ATTEMPTS:
                delay = PART_BACKOFF_SEC[min(attempt, len(PART_BACKOFF_SEC) - 1)]
                time.sleep(delay)
        assert last_exc is not None
        raise last_exc

    @staticmethod
    def _err(status: int, data: bytes) -> R2Error:
        code = ""
        try:
            code = (ET.fromstring(data).findtext("Code") or "")[:60]
        except ET.ParseError:
            pass
        return R2Error(f"R2 answered HTTP {status} {code}".strip())

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream",
                   cache_control: str | None = None) -> None:
        h = {"content-type": content_type}
        if cache_control:
            h["cache-control"] = cache_control
        status, _, body = self._request("PUT", key, body=data, headers=h)
        if status not in (200, 201):
            raise self._err(status, body)

    def head_object(self, key: str) -> dict | None:
        status, hdrs, body = self._request("HEAD", key)
        if status == 404:
            return None
        if status != 200:
            raise self._err(status, body)
        return hdrs

    def get_object_range(self, key: str, start: int, end: int) -> bytes:
        """GET bytes start..end inclusive (HTTP Range)."""
        if start < 0 or end < start:
            raise R2Error("bad byte range")
        status, _, body = self._request(
            "GET",
            key,
            headers={"range": f"bytes={start}-{end}"},
        )
        if status not in (200, 206):
            raise self._err(status, body)
        return body

    def list_objects(self, prefix: str, continuation_token: str | None = None) -> dict:
        """List object keys under prefix. Returns {keys: [...], next: token|None}."""
        query: dict[str, str] = {"list-type": "2", "prefix": prefix}
        if continuation_token:
            query["continuation-token"] = continuation_token
        status, _, body = self._request("GET", "", query=query)
        if status != 200:
            raise self._err(status, body)
        root = ET.fromstring(body)
        keys = [el.text for el in root.findall(".//{*}Contents/{*}Key") if el.text]
        next_token = root.findtext(".//{*}NextContinuationToken")
        truncated = (root.findtext(".//{*}IsTruncated") or "").lower() == "true"
        return {"keys": keys, "next": next_token if truncated else None}

    def delete_object(self, key: str) -> None:
        status, _, body = self._request("DELETE", key)
        if status not in (200, 204):
            raise self._err(status, body)

    def put_file(self, key: str, path: Path, content_type: str = "application/octet-stream",
                 cache_control: str | None = None, progress=None) -> None:
        size = path.stat().st_size
        if size <= MULTIPART_THRESHOLD:
            self.put_object(key, path.read_bytes(), content_type, cache_control)
            return
        h = {"content-type": content_type}
        if cache_control:
            h["cache-control"] = cache_control
        # Multipart create / complete / abort use the longer timeout too.
        mp_timeout = max(self.timeout, MULTIPART_TIMEOUT)
        status, _, body = self._request("POST", key, query={"uploads": ""}, headers=h, timeout=mp_timeout)
        if status != 200:
            raise self._err(status, body)
        upload_id = ET.fromstring(body).findtext("{*}UploadId") or ""
        if not upload_id:
            raise R2Error("multipart start returned no upload id")
        parts: list[tuple[int, str]] = []
        try:
            with open(path, "rb") as fh:
                n = 0
                while True:
                    chunk = fh.read(PART_SIZE)
                    if not chunk:
                        break
                    n += 1
                    etag = self._put_part(key, upload_id, n, chunk, timeout=mp_timeout)
                    parts.append((n, etag))
                    if progress:
                        progress(min(n * PART_SIZE, size), size)
            xml = "<CompleteMultipartUpload>" + "".join(
                f"<Part><PartNumber>{i}</PartNumber><ETag>{e}</ETag></Part>" for i, e in parts
            ) + "</CompleteMultipartUpload>"
            status, _, body = self._request(
                "POST",
                key,
                query={"uploadId": upload_id},
                body=xml.encode(),
                headers={"content-type": "application/xml"},
                timeout=mp_timeout,
            )
            if status != 200 or b"<Error>" in body:
                raise self._err(status, body)
        except BaseException:
            # Never leave a hanging multipart upload after final failure.
            try:
                self._request("DELETE", key, query={"uploadId": upload_id}, timeout=mp_timeout)
            except R2Error:
                pass
            raise
