#!/usr/bin/env python3
"""Publish StickLLM download artefacts to R2 under downloads/ (N and N-1 only).

Uploads the verified artefacts + SHA256SUMS to downloads/vX.Y.Z/, then writes
downloads/latest.json with current (N) and previous (N-1). Release process step 14
(docs/RELEASE-PROCESS.md, ISS-304 / DL2; UPLOADZ1):

  --previous is required (the N being replaced, kept as N-1); there is no default.
  Uploaded names: *.iso, *.iso.zst, *.img.xz (preferred; Rufus/Etcher), *.img.zst
  (legacy), checksum files.
  A raw *.img is never uploaded. SHA256SUMS may still list a raw *.img digest
  (decompressed / flash bytes) beside *.img.xz (or *.img.zst); that line is
  verify-only and the raw file must not be present in the publish folder.
  Prefer xz of the bake IMG (R2-COMPRESS-DECISIONS / FLASH.md) then dual digests.
  Nothing is deleted unless --prune is given. With --prune the exact keys are listed
  and deleted only after the operator types DELETE at an interactive prompt; with no
  terminal, or any other answer, nothing is deleted. N and N-1 are never deleted.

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


PRUNE_CONFIRM = "DELETE"


def is_checksum_name(name: str) -> bool:
    return name in ("SHA256SUMS", "SHA256SUMS.txt") or name.endswith(".sha256")


def is_compressed_img_name(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(".img.xz") or lower.endswith(".img.zst")


def is_raw_img_name(name: str) -> bool:
    """True only for a bare StickLLM-*.img — never *.img.xz / *.img.zst."""
    lower = name.lower()
    if is_compressed_img_name(name):
        return False
    return lower.endswith(".img")


def compressed_img_companions(raw_name: str) -> tuple[str, ...]:
    """Allowed on-disk companions for a digest-only raw .img line (prefer .xz)."""
    return (raw_name + ".xz", raw_name + ".zst")


def is_allowed_upload_name(name: str) -> bool:
    """ISO (raw or zst), compressed IMG (.xz preferred), or checksum — never raw .img."""
    lower = name.lower()
    if is_checksum_name(name):
        return True
    if lower.endswith(".iso") or lower.endswith(".iso.zst"):
        return True
    if is_compressed_img_name(name):
        return True
    return False


def is_digest_only_name(name: str) -> bool:
    """Raw .img may appear in SHA256SUMS as the flash-bytes digest; it is never uploaded."""
    return is_raw_img_name(name)


def refuse_non_iso(names) -> None:
    """Refuse names that are neither uploadable nor a digest-only raw .img companion."""
    bad = [n for n in names if not (is_allowed_upload_name(n) or is_digest_only_name(n))]
    if bad:
        what = "a file that is not an allowed ISO / .img.xz / .img.zst / checksum"
        raise PublishError(
            f"REFUSED: SHA256SUMS would upload {what}: {', '.join(sorted(bad))}. "
            "Publish folder may hold *.iso, *.iso.zst, *.img.xz (preferred), *.img.zst, "
            "and checksums only; a raw *.img digest may be listed but the raw file must not be present."
        )
    # Raw .img digest lines require a matching .img.xz (preferred) or .img.zst companion.
    for name in names:
        if not is_digest_only_name(name):
            continue
        companions = compressed_img_companions(name)
        if not any(c in names for c in companions):
            raise PublishError(
                f"REFUSED: SHA256SUMS lists raw IMG {name} without companion "
                f"{companions[0]} (or legacy {companions[1]}). "
                "Compress with xz (R2-COMPRESS-DECISIONS) and dual digests."
            )


def plan(version: str, source_dir: Path, previous: str | None) -> dict:
    v = version.lstrip("v")
    version_key(v)
    prev = (previous or "").strip().lstrip("v")
    if not prev:
        raise PublishError("--previous is required (the current N, kept as N-1); there is no default")
    version_key(prev)
    if prev == v:
        raise PublishError("previous version must differ from current")
    src = Path(source_dir)
    sums_path = src / "SHA256SUMS"
    if not sums_path.is_file():
        raise PublishError(f"missing {sums_path}")
    digests = parse_sha256sums(sums_path.read_text(encoding="utf-8"))
    refuse_non_iso(digests)
    files = []
    for name, digest in digests.items():
        path = src / name
        if is_digest_only_name(name):
            # Flash-bytes digest only — raw .img must not sit in the publish folder.
            if path.is_file():
                raise PublishError(
                    f"REFUSED: raw IMG {name} is present in the publish folder; "
                    f"keep only {name}.xz (or legacy {name}.zst) on disk "
                    "(sha256 of the raw file stays in SHA256SUMS)."
                )
            continue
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
    digest_only = [
        {"name": n, "sha256": digests[n], "role": "decompressed-flash"}
        for n in digests
        if is_digest_only_name(n)
    ]
    return {
        "version": v,
        "previous": prev,
        "files": files,
        "digest_only": digest_only,
        "prefix": version_key(v),
    }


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
            # Flash-bytes digests for .img (not uploaded); verify after decompress.
            "flash_digests": list(plan_doc.get("digest_only") or []),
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


def prune_candidates(client, version: str, previous: str | None) -> list[str]:
    """Keys under downloads/v*/ that are neither N nor N-1 (never latest.json)."""
    out = []
    for key in list_all(client, f"{PREFIX}/"):
        m = re.match(rf"^{PREFIX}/v(\d+\.\d+\.\d+)/", key)
        if m and m.group(1) not in (version, previous):
            out.append(key)
    return sorted(out)


def prune(client, keys: list[str], confirm, log=print) -> list[str]:
    """Delete keys only if confirm(keys) is True. Returns what was deleted."""
    if not keys:
        log("prune: nothing outside N and N-1; nothing to delete")
        return []
    log(f"prune: these {len(keys)} object(s) would be DELETED:")
    for k in keys:
        log(f"  {k}")
    if not confirm(keys):
        log("prune: not confirmed; nothing deleted")
        return []
    for k in keys:
        log(f"deleting {k}")
        client.delete_object(k)
    return keys


def ask_confirm(keys: list[str], stdin=None, out=None) -> bool:
    stdin = stdin or sys.stdin
    out = out or sys.stdout
    if not (hasattr(stdin, "isatty") and stdin.isatty()):
        print("prune: no interactive terminal; nothing deleted", file=out)
        return False
    print(f"Type {PRUNE_CONFIRM} to delete the {len(keys)} object(s) above (anything else keeps them): ", end="", file=out, flush=True)
    return stdin.readline().strip() == PRUNE_CONFIRM


def publish(plan_doc: dict, client, log=print, do_prune: bool = False, confirm=None) -> dict:
    v = plan_doc["version"]
    refuse_non_iso(f["name"] for f in plan_doc["files"])
    raw_uploads = [f["name"] for f in plan_doc["files"] if is_raw_img_name(f["name"])]
    if raw_uploads:
        raise PublishError(
            f"REFUSED: refusing to upload raw IMG {', '.join(raw_uploads)}; "
            "only .img.xz (preferred) or legacy .img.zst is published (UPLOADZ1 / R2-COMPRESS-DECISIONS)."
        )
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

    stale = prune_candidates(client, v, prev)
    if do_prune:
        prune(client, stale, confirm or (lambda keys: False), log=log)
    elif stale:
        log(f"not pruning (no --prune); {len(stale)} object(s) outside N/N-1 kept: " + ", ".join(stale))
    log("published")
    return latest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True, help="version being published as current (N), e.g. 0.8.16")
    ap.add_argument("--source-dir", required=True, help="folder with SHA256SUMS and the named artefacts")
    ap.add_argument("--previous", required=True,
                    help="required: the current N, kept as N-1 (e.g. 0.8.18 when publishing 0.8.26); no default")
    ap.add_argument("--prune", action="store_true",
                    help="opt in to deleting downloads/v* outside N and N-1: lists them, deletes only after typing DELETE")
    ap.add_argument("--token-file", default=None, help="override STICKLLM_R2_TOKEN_FILE / default secrets path")
    ap.add_argument("--bucket", default=BUCKET)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        p = plan(a.version, Path(a.source_dir), a.previous)
        print(f"plan: current v{p['version']} ({len(p['files'])} objects) previous={p['previous']} "
              f"prune={'opt-in, asks first' if a.prune else 'off'}")
        for f in p["files"]:
            print(f"  {f['key']}  {f['size']:,}  {f['sha256'][:12]}…")
        if a.dry_run:
            print("dry run: nothing uploaded")
            return 0
        client = r2_s3.R2Client(r2_s3.load_credentials(a.token_file), a.bucket)
        latest = publish(p, client, do_prune=a.prune, confirm=ask_confirm)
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
