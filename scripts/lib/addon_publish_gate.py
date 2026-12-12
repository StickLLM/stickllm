#!/usr/bin/env python3
"""ENFORCED bake gate: every engine/add-on pin artifact must be published and match.

Before a bake, scripts/build.sh runs this against overlay pin files that declare
optional downloadable engine/add-on tarballs (today: stickllm-qwengine.pin).

Rules (any failure → exit 1):

  * Each [artifact.*] section must have a non-empty sha256 (64 hex) and a url.
  * Empty sha256 = FAIL (cannot bake a pin that blocks Download forever).
  * The URL must be fetched; the downloaded body sha256 must equal the pin.
  * Optional bytes= must match Content-Length / body length when present.

Offline / unit tests: STICKLLM_ADDON_GATE_BASE_URL (or --base-url) rewrites the
URL host+scheme so a local fixture HTTP server can serve the blobs. The gate
record still names the original pin URL.

  python scripts/lib/addon_publish_gate.py
  python scripts/lib/addon_publish_gate.py --write out/v0.8.28/addon-publish-gate.json
"""
from __future__ import annotations

import argparse
import configparser
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PINS = (
    ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm-qwengine.pin",
)
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SCHEMA = 1
CHUNK = 1024 * 1024


class GateError(RuntimeError):
    """Hard gate failure (empty sha, download miss, mismatch)."""


def _utc_now() -> str:
    return _dt.datetime.now(tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_artifacts(path: Path) -> list[dict[str, str]]:
    """Return list of {pin, section, arch, url, sha256, bytes} from a pin file."""
    text = path.read_text(encoding="utf-8")
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    cp = configparser.ConfigParser(
        interpolation=None, comment_prefixes=("#",), inline_comment_prefixes=None
    )
    try:
        cp.read_string(text)
    except configparser.Error as exc:
        raise GateError(f"{path}: parse error: {exc}") from exc
    out: list[dict[str, str]] = []
    for section in cp.sections():
        if not section.startswith("artifact."):
            continue
        arch = section.split(".", 1)[1]
        body = {k: v.strip() for k, v in cp.items(section)}
        out.append(
            {
                "pin": str(path.as_posix()),
                "section": section,
                "arch": arch,
                "url": body.get("url") or "",
                "sha256": (body.get("sha256") or "").lower(),
                "bytes": body.get("bytes") or "",
            }
        )
    if not out:
        raise GateError(f"{path}: no [artifact.*] sections (engine/add-on pin required)")
    return out


def rewrite_url(url: str, base_url: str | None) -> str:
    """Replace scheme+netloc with base_url; keep path/query. Empty base → unchanged."""
    if not base_url:
        return url
    base = urlparse(base_url)
    if not base.scheme or not base.netloc:
        raise GateError(f"bad --base-url / STICKLLM_ADDON_GATE_BASE_URL: {base_url!r}")
    u = urlparse(url)
    return urlunparse((base.scheme, base.netloc, u.path, u.params, u.query, u.fragment))


def download_sha256(url: str, *, timeout: float = 120.0) -> tuple[str, int]:
    """GET url; return (sha256 hex, byte length). Raises GateError on HTTP/network errors."""
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "stickllm-addon-publish-gate/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            h = hashlib.sha256()
            n = 0
            while True:
                chunk = resp.read(CHUNK)
                if not chunk:
                    break
                h.update(chunk)
                n += len(chunk)
            return h.hexdigest(), n
    except urllib.error.HTTPError as exc:
        raise GateError(f"HTTP {exc.code} fetching {url}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GateError(f"download failed for {url}: {exc}") from exc


def check_artifact(
    art: dict[str, str],
    *,
    base_url: str | None = None,
    timeout: float = 120.0,
    downloader=None,
) -> dict[str, Any]:
    """Validate one artifact; return a result dict. Raises GateError on fail."""
    pin = art["pin"]
    sec = art["section"]
    sha = art["sha256"]
    url = art["url"]
    if not sha:
        raise GateError(f"{pin} [{sec}]: empty sha256 (bake refuses unpublished add-on pins)")
    if not HEX64.match(sha):
        raise GateError(f"{pin} [{sec}]: sha256 must be 64 hex chars, got {sha!r}")
    if not url:
        raise GateError(f"{pin} [{sec}]: empty url")
    if not url.startswith("https://") and not (base_url and url.startswith("http://")):
        # Production pins must be https; fixture base may rewrite to http://127.0.0.1.
        if not base_url:
            raise GateError(f"{pin} [{sec}]: url must be https://… (got {url!r})")

    fetch_url = rewrite_url(url, base_url)
    get = downloader or download_sha256
    got_sha, got_n = get(fetch_url, timeout=timeout)
    if got_sha != sha:
        raise GateError(
            f"{pin} [{sec}]: downloaded sha256 {got_sha} != pin {sha} (url={fetch_url})"
        )
    nbytes = art["bytes"]
    if nbytes:
        if not nbytes.isdigit():
            raise GateError(f"{pin} [{sec}]: bad bytes={nbytes!r}")
        if int(nbytes) != got_n:
            raise GateError(
                f"{pin} [{sec}]: downloaded {got_n} bytes != pin bytes={nbytes}"
            )
    return {
        "pin": pin,
        "section": sec,
        "arch": art["arch"],
        "url": url,
        "fetch_url": fetch_url,
        "sha256": sha,
        "bytes": got_n,
        "status": "match",
    }


def run_gate(
    pins: list[Path],
    *,
    base_url: str | None = None,
    timeout: float = 120.0,
    downloader=None,
) -> dict[str, Any]:
    """Check every pin; return a record. Raises GateError on the first failure."""
    results: list[dict[str, Any]] = []
    for path in pins:
        if not path.is_file():
            raise GateError(f"missing pin file: {path}")
        for art in load_artifacts(path):
            results.append(
                check_artifact(art, base_url=base_url, timeout=timeout, downloader=downloader)
            )
    return {
        "schema": SCHEMA,
        "checked_at": _utc_now(),
        "gate": "pass",
        "base_url": base_url or "",
        "artifacts": results,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--pin",
        action="append",
        dest="pins",
        help="Pin file to check (repeatable). Default: stickllm-qwengine.pin",
    )
    ap.add_argument(
        "--base-url",
        default=os.environ.get("STICKLLM_ADDON_GATE_BASE_URL") or "",
        help="Rewrite pin URL host to this base (fixture server). Env STICKLLM_ADDON_GATE_BASE_URL.",
    )
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--write", default="", help="Write JSON gate record here")
    a = ap.parse_args(argv)
    pins = [Path(p) for p in (a.pins or [str(p) for p in DEFAULT_PINS])]
    base = a.base_url.strip() or None
    try:
        rec = run_gate(pins, base_url=base, timeout=a.timeout)
    except GateError as exc:
        print(f"ADDON_PUBLISH_GATE FAIL: {exc}", file=sys.stderr)
        if a.write:
            Path(a.write).parent.mkdir(parents=True, exist_ok=True)
            Path(a.write).write_text(
                json.dumps(
                    {
                        "schema": SCHEMA,
                        "checked_at": _utc_now(),
                        "gate": "fail",
                        "error": str(exc),
                        "base_url": base or "",
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        return 1
    print(f"ADDON_PUBLISH_GATE PASS: {len(rec['artifacts'])} artifact(s) match published sha256")
    for art in rec["artifacts"]:
        print(f"  {art['arch']}: {art['sha256'][:12]}… ({art['bytes']} B)")
    if a.write:
        Path(a.write).parent.mkdir(parents=True, exist_ok=True)
        Path(a.write).write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
        print(f"ADDON_PUBLISH_GATE wrote {a.write}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
