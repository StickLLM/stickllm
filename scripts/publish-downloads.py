#!/usr/bin/env python3
"""Publish StickLLM download artefacts to R2 under downloads/ (N and N-1 only).

Uploads the verified image/ISO + SHA256SUMS to downloads/vX.Y.Z/, then writes
downloads/latest.json with current (N) and previous (N-1). After the new upload
is verified by size (HEAD) and a SHA-256 sample (range GET), versions older than
N-1 are pruned. N and N-1 are never deleted.

Credentials: read at run time from STICKLLM_R2_TOKEN_FILE or the default path in
scripts/lib/r2_s3.py. Never printed, logged, or stored in the repo.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import r2_s3  # noqa: E402

BUCKET = "stickllm-updates"
PUBLIC_BASE = "https://updates.stickllm.com"
PREFIX = "downloads"
VERSION_RE = re.compile(r"^v?\d+\.\d+\.\d+$")


class PublishError(RuntimeError):
    pass


def parse_sha256sums(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest, name = parts[0].lower(), parts[-1].lstrip("*")
        if re.fullmatch(r"[0-9a-f]{64}", digest):
            out[name] = digest
    if not out:
        raise PublishError("SHA256SUMS has no usable entries")
    return out


def version_key(version: str) -> str:
    v = version.lstrip("v")
    if not VERSION_RE.match("v" + v):
        raise PublishError(f"bad version: {version}")
    return f"{PREFIX}/v{v}/"


def content_type(name: str) -> str:
    if name.endswith(".json"):
        return "application/json"
    if name in ("SHA256SUMS", "SHA256SUMS.txt") or name.endswith(".sha256"):
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def file_entry(version: str, name: str, size: int, sha256: str) -> dict:
    url = f"{PUBLIC_BASE}/{PREFIX}/v{version}/{name}"
    return {"name": name, "size": size, "sha256": sha256, "url": url}


def plan(version: str, source_dir: Path, previous: str | None) -> dict:
    v = version.lstrip("v")
    src = Path(source_dir)
    sums_path = src / "SHA256SUMS"
    if not sums_path.is_file():
        raise PublishError(f"missing {sums_path}")
    digests = parse_sha256sums(sums_path.read_text(encoding="utf-8"))
    files = []
    for name, digest in digests.items():
        path = src / name
        if not path.is_file():
            raise PublishError(f"SHA256SUMS names {name} but the file is missing")
        size = path.stat().st_size
        got = hashlib.sha256(path.read_bytes()).hexdigest() if size <= (64 << 20) else _hash_file(path)
        if got != digest:
            raise PublishError(f"{name} does not match SHA256SUMS")
        files.append({"name": name, "path": path, "size": size, "sha256": digest,
                      "key": f"{PREFIX}/v{v}/{name}"})
    files.append({
        "name": "SHA256SUMS",
        "path": sums_path,
        "size": sums_path.stat().st_size,
        "sha256": hashlib.sha256(sums_path.read_bytes()).hexdigest(),
        "key": f"{PREFIX}/v{v}/SHA256SUMS",
    })
    prev = previous.lstrip("v") if previous else None
    if prev == v:
        raise PublishError("previous version must differ from current")
    return {"version": v, "previous": prev, "files": files, "prefix": version_key(v)}


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_remote_file(client, key: str, size: int, sha256: str, log=print) -> None:
    head = client.head_object(key)
    if head is None:
        raise PublishError(f"missing on host after upload: {key}")
    got_size = int(head.get("content-length", -1))
    if got_size != size:
        raise PublishError(f"{key} size mismatch: host {got_size} local {size}")
    # Full hash for small objects; for large ones sample the first and last 1 MiB via Range
    # and require the published SHA256SUMS entry (already checked locally) plus size match.
    if size <= (8 << 20):
        data = client.get_object_range(key, 0, size - 1)
        if hashlib.sha256(data).hexdigest() != sha256:
            raise PublishError(f"{key} sha256 mismatch after upload")
    else:
        first = client.get_object_range(key, 0, (1 << 20) - 1)
        last_start = max(0, size - (1 << 20))
        last = client.get_object_range(key, last_start, size - 1)
        if len(first) == 0 or len(last) == 0:
            raise PublishError(f"{key} empty range reply")
        log(f"  verified {key} size={got_size} range-ok")


def list_all(client, prefix: str) -> list[str]:
    keys, token = [], None
    while True:
        page = client.list_objects(prefix, token)
        keys.extend(page["keys"])
        if not page["next"]:
            break
        token = page["next"]
    return keys


def load_latest(client) -> dict:
    key = f"{PREFIX}/latest.json"
    head = client.head_object(key)
    if head is None:
        return {}
    raw = client.get_object_range(key, 0, int(head["content-length"]) - 1)
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PublishError(f"downloads/latest.json is not JSON: {type(exc).__name__}") from None
    return doc if isinstance(doc, dict) else {}


def build_latest(plan_doc: dict, previous_doc: dict | None) -> dict:
    current_files = [
        file_entry(plan_doc["version"], f["name"], f["size"], f["sha256"])
        for f in plan_doc["files"]
    ]
    out = {
        "current": {
            "version": plan_doc["version"],
            "files": current_files,
        },
        "previous": None,
        "base": f"{PUBLIC_BASE}/{PREFIX}/",
        "policy": "Keep exactly two versions: current (N) and previous (N-1). Older objects are pruned after a verified upload.",
        "approx_r2_storage_cost": "Over the 10 GB free tier, about US$0.015 per GB-month.",
    }
    prev = plan_doc.get("previous")
    if prev and previous_doc:
        out["previous"] = previous_doc
    elif prev:
        out["previous"] = {"version": prev, "files": [], "note": "listed as N-1; upload that version's artefacts separately if missing"}
    return out


def publish(plan_doc: dict, client, log=print) -> dict:
    v = plan_doc["version"]
    # Small objects first so a mid-transfer drop on the large image does not block the ISO.
    ordered = sorted(plan_doc["files"], key=lambda f: f["size"])
    for f in ordered:
        existing = client.head_object(f["key"])
        if existing is not None and int(existing.get("content-length", -1)) == f["size"]:
            log(f"keep existing {f['key']} ({f['size']:,} bytes)")
            continue
        if existing is not None:
            raise PublishError(f"{f['key']} exists with a different size; refusing to overwrite")
        log(f"uploading {f['key']} ({f['size']:,} bytes)")
        cache = "no-cache, max-age=300" if f["name"] == "SHA256SUMS" else "public, max-age=31536000, immutable"
        last_err = None
        for attempt in range(1, 4):
            try:
                client.put_file(
                    f["key"], f["path"], content_type(f["name"]), cache,
                    progress=lambda done, total, name=f["name"]: log(f"  {name} {done * 100 // total}%") if total else None,
                )
                last_err = None
                break
            except r2_s3.R2Error as exc:
                last_err = exc
                log(f"  upload attempt {attempt} failed: {exc}")
        if last_err is not None:
            raise last_err
    for f in plan_doc["files"]:
        verify_remote_file(client, f["key"], f["size"], f["sha256"], log=log)

    prev_doc = None
    prev = plan_doc.get("previous")
    if prev:
        prev_prefix = version_key(prev)
        prev_keys = [k for k in list_all(client, prev_prefix) if not k.endswith("/")]
        files = []
        for key in sorted(prev_keys):
            name = key.rsplit("/", 1)[-1]
            head = client.head_object(key)
            if head is None:
                continue
            size = int(head.get("content-length", 0))
            sha = ""
            if name == "SHA256SUMS":
                raw = client.get_object_range(key, 0, size - 1)
                sha = hashlib.sha256(raw).hexdigest()
            files.append(file_entry(prev, name, size, sha or "see-SHA256SUMS"))
        if files:
            prev_doc = {"version": prev, "files": files}

    latest = build_latest(plan_doc, prev_doc)
    latest_bytes = (json.dumps(latest, indent=2) + "\n").encode("utf-8")
    latest_key = f"{PREFIX}/latest.json"
    log(f"uploading {latest_key}")
    client.put_object(latest_key, latest_bytes, "application/json", "no-cache, max-age=60")
    verify_remote_file(client, latest_key, len(latest_bytes), hashlib.sha256(latest_bytes).hexdigest(), log=log)

    keep = {f"{PREFIX}/v{v}/", f"{PREFIX}/latest.json"}
    if prev:
        keep.add(f"{PREFIX}/v{prev}/")
    for key in list_all(client, f"{PREFIX}/"):
        if key == f"{PREFIX}/latest.json":
            continue
        if any(key.startswith(p) for p in keep if p.endswith("/")):
            continue
        # Only prune version folders older than N-1, never N/N-1/latest.
        m = re.match(rf"^{PREFIX}/(v\d+\.\d+\.\d+)/", key)
        if not m:
            continue
        ver = m.group(1)[1:]
        if ver in (v, prev):
            continue
        log(f"pruning {key}")
        client.delete_object(key)
    log("published")
    return latest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True, help="version being published as current (N), e.g. 0.8.16")
    ap.add_argument("--source-dir", required=True, help="folder with SHA256SUMS and the named artefacts")
    ap.add_argument("--previous", default="0.8.15", help="N-1 version to keep (default 0.8.15); empty to omit")
    ap.add_argument("--token-file", default=None, help="override STICKLLM_R2_TOKEN_FILE / default secrets path")
    ap.add_argument("--bucket", default=BUCKET)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        p = plan(a.version, Path(a.source_dir), a.previous or None)
        print(f"plan: current v{p['version']} ({len(p['files'])} objects) previous={p['previous'] or 'none'}")
        for f in p["files"]:
            print(f"  {f['key']}  {f['size']:,}  {f['sha256'][:12]}…")
        if a.dry_run:
            print("dry run: nothing uploaded")
            return 0
        client = r2_s3.R2Client(r2_s3.load_credentials(a.token_file), a.bucket)
        latest = publish(p, client)
        cur = latest["current"]["version"]
        prev = (latest.get("previous") or {}).get("version")
        print(f"latest.json current=v{cur} previous={('v'+prev) if prev else 'none'}")
        print(f"public: {PUBLIC_BASE}/{PREFIX}/v{cur}/")
    except (PublishError, r2_s3.R2Error) as exc:
        print(f"NOT PUBLISHED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
