"""ENFORCED bake gate: A0 Data seed is published and matches the pin (A0PRE1).

Before a bake, ``scripts/build.sh`` runs this against
``overlay/usr/local/share/stickllm/agent-zero.pin``.

Rules (any failure → exit 1):

  * Pin must declare ``data_seed_sha256`` (64 hex), ``data_seed_bytes`` (>0),
    and ``data_seed_url`` (https).
  * Empty sha256 = FAIL (cannot bake without a pinned Data seed).
  * The URL is fetched; downloaded body sha256 and length must match the pin.
  * Pin ``config_digest`` must be present (image id after docker load).
  * If ``A0_DATA_SEED`` / ``--seed-dir`` points at a local tree, its
    ``stickllm-docker.json`` ``config_digest`` must equal the pin (pre-installed
    image id match). Optional ``--require-seed-dir`` forces this check.

Offline / unit tests: ``STICKLLM_A0_SEED_GATE_BASE_URL`` (or ``--base-url``)
rewrites the URL host+scheme so a local fixture HTTP server can serve the blob.

  python scripts/lib/a0_data_seed_gate.py
  python scripts/lib/a0_data_seed_gate.py --write out/v0.8.29/a0-data-seed-gate.json
"""
from __future__ import annotations

import argparse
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
DEFAULT_PIN = ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "agent-zero.pin"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SCHEMA = 1
CHUNK = 1024 * 1024
# Public R2 prefix (stickllm-updates bucket via updates.stickllm.com).
DEFAULT_PUBLIC_PREFIX = "https://updates.stickllm.com/downloads/a0-data-seed/"


class GateError(RuntimeError):
    """Hard gate failure."""


def _utc_now() -> str:
    return _dt.datetime.now(tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_pin(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    text = path.read_text(encoding="utf-8")
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    return out


def rewrite_url(url: str, base_url: str | None) -> str:
    if not base_url:
        return url
    base = urlparse(base_url)
    if not base.scheme or not base.netloc:
        raise GateError(f"bad --base-url / STICKLLM_A0_SEED_GATE_BASE_URL: {base_url!r}")
    u = urlparse(url)
    return urlunparse((base.scheme, base.netloc, u.path, u.params, u.query, u.fragment))


def download_sha256(url: str, *, timeout: float = 120.0) -> tuple[str, int]:
    req = urllib.request.Request(
        url, method="GET", headers={"User-Agent": "stickllm-a0-data-seed-gate/1"}
    )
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
    except Exception as exc:  # noqa: BLE001 — surface as gate failure
        raise GateError(f"download failed for {url}: {exc.__class__.__name__}") from exc


def read_seed_config_digest(seed_dir: Path) -> str:
    for name in ("stickllm-docker.json", "stickllm-seed.json"):
        path = seed_dir / name
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise GateError(f"{path}: {exc}") from exc
        dig = str(doc.get("config_digest") or "").strip()
        if dig:
            return dig
    raise GateError(f"{seed_dir}: no stickllm-docker.json with config_digest")


def check_pin(
    pin_path: Path,
    *,
    base_url: str | None = None,
    seed_dir: Path | None = None,
    require_seed_dir: bool = False,
    skip_download: bool = False,
) -> dict[str, Any]:
    pin = parse_pin(pin_path)
    version = pin.get("version") or ""
    config_digest = pin.get("config_digest") or ""
    sha = (pin.get("data_seed_sha256") or "").lower().removeprefix("sha256:")
    url = pin.get("data_seed_url") or ""
    bytes_s = pin.get("data_seed_bytes") or ""

    failures: list[str] = []
    if not config_digest.startswith("sha256:") or len(config_digest) < 70:
        failures.append("pin missing valid config_digest (image id)")
    if not sha:
        failures.append("data_seed_sha256 is empty (publish the ≤5 GiB Data seed before bake)")
    elif not HEX64.match(sha):
        failures.append(f"data_seed_sha256 is not 64 hex: {sha[:20]}…")
    if not url.startswith("https://"):
        failures.append("data_seed_url must be https://…")
    try:
        want_bytes = int(bytes_s)
        if want_bytes <= 0:
            raise ValueError
    except ValueError:
        failures.append("data_seed_bytes must be a positive integer")
        want_bytes = 0

    record: dict[str, Any] = {
        "schema": SCHEMA,
        "checked_at": _utc_now(),
        "pin": str(pin_path.as_posix()),
        "version": version,
        "config_digest": config_digest,
        "data_seed_url": url,
        "data_seed_sha256": sha,
        "data_seed_bytes": want_bytes,
        "ok": False,
        "failures": failures,
    }

    if failures:
        raise GateError("; ".join(failures))

    # Local seed tree: pre-installed image id must match pin.
    env_seed = os.environ.get("A0_DATA_SEED") or os.environ.get("STICKLLM_A0_DATA_SEED")
    local = Path(seed_dir) if seed_dir else (Path(env_seed) if env_seed else None)
    if require_seed_dir and local is None:
        raise GateError("--require-seed-dir set but A0_DATA_SEED / --seed-dir missing")
    if local is not None:
        if not local.is_dir():
            raise GateError(f"A0_DATA_SEED is not a directory: {local}")
        if not (local / "image").is_dir() or not (local / "overlay2").is_dir():
            raise GateError(f"{local}: not a bindable docker seed (need image/ and overlay2/)")
        got = read_seed_config_digest(local)
        record["seed_dir"] = str(local)
        record["seed_dir_config_digest"] = got
        if got != config_digest:
            raise GateError(
                f"pre-installed A0 image id mismatch: seed {got} != pin {config_digest}"
            )
        record["image_id_match"] = True

    if skip_download:
        record["ok"] = True
        record["download_skipped"] = True
        return record

    fetch_url = rewrite_url(url, base_url)
    record["fetch_url"] = fetch_url
    got_sha, got_n = download_sha256(fetch_url)
    record["downloaded_sha256"] = got_sha
    record["downloaded_bytes"] = got_n
    if got_sha != sha:
        raise GateError(
            f"downloaded sha256 {got_sha} != pin data_seed_sha256 {sha}"
        )
    if got_n != want_bytes:
        raise GateError(
            f"downloaded bytes {got_n} != pin data_seed_bytes {want_bytes}"
        )
    record["ok"] = True
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pin", type=Path, default=DEFAULT_PIN)
    ap.add_argument("--write", type=Path, default=None, help="write gate JSON record")
    ap.add_argument("--base-url", default=os.environ.get("STICKLLM_A0_SEED_GATE_BASE_URL"))
    ap.add_argument("--seed-dir", type=Path, default=None)
    ap.add_argument(
        "--require-seed-dir",
        action="store_true",
        help="fail unless A0_DATA_SEED / --seed-dir is present and matches pin",
    )
    ap.add_argument(
        "--skip-download",
        action="store_true",
        help="only check pin fields + optional local seed (unit tests)",
    )
    args = ap.parse_args(argv)
    try:
        doc = check_pin(
            args.pin,
            base_url=args.base_url,
            seed_dir=args.seed_dir,
            require_seed_dir=args.require_seed_dir,
            skip_download=args.skip_download,
        )
    except GateError as exc:
        fail = {
            "schema": SCHEMA,
            "checked_at": _utc_now(),
            "ok": False,
            "error": str(exc),
            "pin": str(args.pin),
        }
        print(f"A0_DATA_SEED_GATE FAIL: {exc}", file=sys.stderr)
        if args.write:
            args.write.parent.mkdir(parents=True, exist_ok=True)
            args.write.write_text(json.dumps(fail, indent=2) + "\n", encoding="utf-8")
        return 1
    print(f"A0_DATA_SEED_GATE OK: {doc.get('data_seed_sha256', '')[:12]}… ({doc.get('data_seed_bytes')} bytes)")
    if args.write:
        args.write.parent.mkdir(parents=True, exist_ok=True)
        args.write.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "sha256": doc["data_seed_sha256"], "bytes": doc["data_seed_bytes"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
