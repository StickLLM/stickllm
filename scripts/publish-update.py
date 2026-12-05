#!/usr/bin/env python3
"""Publish a signed StickLLM OS update to the R2 bucket behind https://updates.stickllm.com/.

  1. Build the bundle (signs it):  scripts/make-update-bundle.py ... --out-dir out/update-X
     with --url https://updates.stickllm.com/v1/<channel>/StickLLM-os-<version>.tar
  2. Publish it:                   scripts/publish-update.py --bundle-dir out/update-X --channel lab

Channels
  lab     (default) v1/lab/    for lab-signed test updates. Point a test stick at it with
                               STICKLLM_UPDATE_CHANNEL=lab (or the update-url file).
  stable  v1/stable/           what every shipped stick checks. Refused unless the manifest verifies
                               under a NON-lab public key (the production key) AND you pass
                               --confirm-stable PUBLISH-STABLE. A lab-signed manifest can never go here.

Order: the tar is uploaded first and checked on the host; manifest.json is uploaded last. An existing
tar of the same name is never overwritten. Credentials are read from the token file at run time
(default: Nink's local file) and are never printed, logged or stored. --dry-run reads no credentials.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_updater as updater  # noqa: E402
import r2_s3  # noqa: E402

BUCKET = "stickllm-updates"
PUBLIC_BASE = "https://updates.stickllm.com"
CHANNELS = ("lab", "stable")
PUBKEY_PATH = ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "update-pubkey.json"
STABLE_CONFIRM = "PUBLISH-STABLE"


class PublishError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def plan(bundle_dir: Path, channel: str, pubkey_path: Path = PUBKEY_PATH, confirm_stable: str = "") -> dict:
    """Validate everything offline; returns what would be uploaded. Raises PublishError on any problem."""
    if channel not in CHANNELS:
        raise PublishError(f"channel must be one of {CHANNELS}")
    manifest_file = bundle_dir / "manifest.json"
    try:
        doc = json.loads(manifest_file.read_text(encoding="utf-8"))
        pub_doc = json.loads(pubkey_path.read_text(encoding="utf-8"))
        pub = updater.load_pubkey(pubkey_path)
        payload = updater.verify_manifest(doc, pub)
    except (OSError, ValueError, KeyError, updater.ManifestError) as exc:
        raise PublishError(f"manifest does not verify against {pubkey_path.name}: {exc}") from None
    key_id = str(pub_doc.get("key_id") or "")
    is_lab = key_id.startswith("lab")
    if channel == "stable":
        if is_lab:
            raise PublishError("REFUSED: this manifest is signed by the LAB key; the lab key may never publish to stable.")
        if confirm_stable != STABLE_CONFIRM:
            raise PublishError(f"stable needs --confirm-stable {STABLE_CONFIRM} (Nink's go).")
    tar_name = f"StickLLM-os-{payload['version']}.tar"
    tar_path = bundle_dir / tar_name
    if not tar_path.is_file():
        raise PublishError(f"missing {tar_name} next to manifest.json")
    expect_url = f"{PUBLIC_BASE}/v1/{channel}/{tar_name}"
    if payload["os_image_url"] != expect_url:
        raise PublishError(f"manifest os_image_url is {payload['os_image_url']!r}; for channel {channel} it must be {expect_url!r}")
    if tar_path.stat().st_size != int(payload["os_image_bytes"]) or sha256_file(tar_path) != payload["os_image_sha256"]:
        raise PublishError("tar size/SHA-256 does not match the signed manifest")
    return {
        "channel": channel,
        "key_id": key_id,
        "version": payload["version"],
        "tar_key": f"v1/{channel}/{tar_name}",
        "tar_path": tar_path,
        "tar_bytes": tar_path.stat().st_size,
        "manifest_key": f"v1/{channel}/manifest.json",
        "manifest_bytes": manifest_file.read_bytes(),
    }


def publish(p: dict, client, log=print) -> None:
    existing = client.head_object(p["tar_key"])
    if existing is not None:
        raise PublishError(f"{p['tar_key']} already exists on the host; published update files are never overwritten. Use a new version.")
    log(f"uploading {p['tar_key']} ({p['tar_bytes']:,} bytes)")
    client.put_file(p["tar_key"], p["tar_path"], "application/x-tar", "public, max-age=31536000, immutable",
                    progress=lambda done, total: log(f"  {done * 100 // total}%"))
    head = client.head_object(p["tar_key"])
    if head is None or int(head.get("content-length", -1)) != p["tar_bytes"]:
        raise PublishError("tar on the host has the wrong size; manifest NOT published")
    log(f"uploading {p['manifest_key']} (last)")
    client.put_object(p["manifest_key"], p["manifest_bytes"], "application/json", "no-cache, max-age=60")
    mh = client.head_object(p["manifest_key"])
    if mh is None or int(mh.get("content-length", -1)) != len(p["manifest_bytes"]):
        raise PublishError("manifest on the host has the wrong size")
    log("published")


def unpublish_lab(version: str, client, log=print) -> None:
    """Lab cleanup only: removes the lab manifest (and that version's lab tar)."""
    client.delete_object("v1/lab/manifest.json")
    client.delete_object(f"v1/lab/StickLLM-os-{version}.tar")
    log("lab manifest and tar removed")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle-dir", help="folder with manifest.json + StickLLM-os-<version>.tar from make-update-bundle.py")
    ap.add_argument("--channel", default="lab", choices=CHANNELS)
    ap.add_argument("--confirm-stable", default="")
    ap.add_argument("--token-file", default=None, help="local R2 credentials file (default: the maintainer's file)")
    ap.add_argument(
        "--pubkey-file",
        default=None,
        help="public key JSON used to verify the manifest before upload (default: overlay update-pubkey.json)",
    )
    ap.add_argument("--bucket", default=BUCKET)
    ap.add_argument("--dry-run", action="store_true", help="validate and show the plan; no credentials read, nothing uploaded")
    ap.add_argument("--unpublish-lab", metavar="VERSION", help="delete the lab manifest and that version's lab tar")
    a = ap.parse_args(argv)
    try:
        if a.unpublish_lab:
            if a.channel != "lab":
                raise PublishError("--unpublish-lab only touches the lab channel")
            client = r2_s3.R2Client(r2_s3.load_credentials(a.token_file), a.bucket)
            unpublish_lab(a.unpublish_lab, client)
            return 0
        if not a.bundle_dir:
            raise PublishError("--bundle-dir is required")
        pubkey_path = Path(a.pubkey_file) if a.pubkey_file else PUBKEY_PATH
        p = plan(Path(a.bundle_dir), a.channel, pubkey_path=pubkey_path, confirm_stable=a.confirm_stable)
        print(f"plan: version {p['version']} -> {PUBLIC_BASE}/v1/{p['channel']}/  (signed by key {p['key_id']}, tar {p['tar_bytes']:,} bytes)")
        if a.dry_run:
            print("dry run: nothing uploaded")
            return 0
        publish(p, r2_s3.R2Client(r2_s3.load_credentials(a.token_file), a.bucket))
    except (PublishError, r2_s3.R2Error) as exc:
        print(f"NOT PUBLISHED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
