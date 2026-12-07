#!/usr/bin/env python3
"""Create, sign, publish, and verify a StickLLM OS update (lab or stable).

Lab example
  C:\\Python314\\python.exe scripts\\make-update-bundle.py ^
    --slot-dir <slot> --version 0.8.17 ^
    --url https://updates.stickllm.com/v1/lab/StickLLM-os-0.8.17.tar ^
    --seed-file C:\\Users\\peter\\sticklink-secrets\\update-signing-lab\\seed.bin ^
    --out-dir out\\update-0.8.17-lab --min-from 0.8.16 --notes "LAB TEST"

  C:\\Python314\\python.exe scripts\\ship-update.py publish ^
    --bundle-dir out\\update-0.8.17-lab --channel lab ^
    --pubkey-file docs\\update-pubkey.lab-2026-12.json

  C:\\Python314\\python.exe scripts\\ship-update.py verify --channel lab --expect-version 0.8.17

Stable (Nink only — prod seed never leaves his offline machine)
  1. On the offline PC with the prod seed USB:
       make-update-bundle.py ... --url https://updates.stickllm.com/v1/stable/StickLLM-os-<ver>.tar ^
         --seed-file <prod-seed> --out-dir out\\update-<ver>-prod
  2. Copy only the bundle folder (tar + manifest.json) to the maintainer PC.
  3. On the maintainer PC:
       ship-update.py publish --bundle-dir out\\update-<ver>-prod --channel stable ^
         --pubkey-file docs\\update-pubkey.prod-2026-12.json ^
         --confirm-stable PUBLISH-STABLE

Never prints seed or token values. Does not build an ISO.
See docs/UPDATE-SHIP.md.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_updater as updater  # noqa: E402

PUBLIC_BASE = "https://updates.stickllm.com"
DEFAULT_TOKEN = Path(r"C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt")
STABLE_CONFIRM = "PUBLISH-STABLE"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _die(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(code)


def cmd_create(a: argparse.Namespace) -> int:
    bundle_mod = _load("make_update_bundle", ROOT / "scripts" / "make-update-bundle.py")
    seed_path = Path(a.seed_file)
    if not seed_path.is_file():
        _die(f"seed file not found: {seed_path}")
    seed = seed_path.read_bytes()
    if len(seed) != 32:
        _die("seed file must be exactly 32 raw bytes")
    url = a.url or f"{PUBLIC_BASE}/v1/{a.channel}/StickLLM-os-{a.version}.tar"
    out = Path(a.out_dir or (ROOT / "out" / f"update-{a.version}-{a.channel}"))
    existing = Path(a.existing_tar) if a.existing_tar else None
    if existing is not None:
        if not existing.is_file():
            _die(f"existing tar not found: {existing}")
        doc = bundle_mod.build_from_existing_tar(
            existing,
            a.version,
            url,
            seed,
            out,
            a.min_from,
            a.notes or "",
            allow_relabel=bool(getattr(a, "allow_relabel", False)),
        )
    else:
        slot = Path(a.slot_dir)
        if not slot.is_dir():
            _die("--slot-dir or --existing-tar is required")
        for rel in updater.SLOT_FILES:
            if not (slot / rel).is_file():
                _die(f"missing {slot / rel}")
        doc = bundle_mod.build(
            slot,
            a.version,
            url,
            seed,
            out,
            a.min_from,
            a.notes or "",
            allow_relabel=bool(getattr(a, "allow_relabel", False)),
        )
    if a.pubkey_file:
        pub_src = Path(a.pubkey_file)
        if not pub_src.is_file():
            _die(f"pubkey file not found: {pub_src}")
        updater.verify_manifest(doc, updater.load_pubkey(pub_src))
        print(f"verified with {pub_src.name}")
    print(f"bundle: {out}")
    print(f"  version={doc['payload']['version']} bytes={doc['payload']['os_image_bytes']}")
    print(f"  os_image_url={doc['payload']['os_image_url']}")
    return 0


def cmd_publish(a: argparse.Namespace) -> int:
    pub_mod = _load("publish_update", ROOT / "scripts" / "publish-update.py")
    bundle = Path(a.bundle_dir)
    pubkey = Path(a.pubkey_file) if a.pubkey_file else pub_mod.PUBKEY_PATH
    token = a.token_file or (str(DEFAULT_TOKEN) if DEFAULT_TOKEN.is_file() else None)
    if a.channel == "stable" and a.confirm_stable != STABLE_CONFIRM:
        _die(f"stable requires --confirm-stable {STABLE_CONFIRM} (Nink's go)")
    try:
        p = pub_mod.plan(bundle, a.channel, pubkey_path=pubkey, confirm_stable=a.confirm_stable)
    except pub_mod.PublishError as exc:
        _die(str(exc))
    print(
        f"plan: version {p['version']} -> {PUBLIC_BASE}/v1/{p['channel']}/ "
        f"(key {p['key_id']}, tar {p['tar_bytes']:,} bytes)"
    )
    if a.dry_run:
        print("dry run: nothing uploaded")
        return 0
    if not token:
        _die("need --token-file (default C:\\Users\\peter\\.stickllm-secrets\\cloudflare-r2-token.txt missing)")
    try:
        client = pub_mod.r2_s3.R2Client(pub_mod.r2_s3.load_credentials(token), a.bucket or pub_mod.BUCKET)
        pub_mod.publish(p, client)
    except (pub_mod.PublishError, pub_mod.r2_s3.R2Error) as exc:
        _die(f"NOT PUBLISHED: {exc}")
    print("published")
    return cmd_verify(argparse.Namespace(channel=a.channel, expect_version=p["version"], timeout=30))


def cmd_verify(a: argparse.Namespace) -> int:
    man_url = f"{PUBLIC_BASE}/v1/{a.channel}/manifest.json"
    headers = {"User-Agent": "StickLLM-ship-update/1", "Accept": "application/json"}
    try:
        req = urllib.request.Request(man_url, headers=headers)
        with urllib.request.urlopen(req, timeout=a.timeout) as resp:
            raw = resp.read(64 * 1024)
            code = getattr(resp, "status", 200)
    except Exception as exc:
        _die(f"manifest fetch failed: {exc}")
    if code != 200:
        _die(f"manifest HTTP {code}")
    try:
        doc = json.loads(raw.decode("utf-8"))
        payload = doc["payload"]
    except Exception as exc:
        _die(f"manifest is not JSON payload/sig: {exc}")
    ver = str(payload.get("version") or "")
    print(f"OK {man_url}")
    print(f"  version={ver} bytes={payload.get('os_image_bytes')} sha256={str(payload.get('os_image_sha256'))[:16]}…")
    print(f"  tar_url={payload.get('os_image_url')}")
    if a.expect_version and ver != a.expect_version:
        _die(f"expected version {a.expect_version}, got {ver}")
    tar_url = str(payload.get("os_image_url") or "")
    try:
        req = urllib.request.Request(tar_url, method="HEAD", headers={"User-Agent": "StickLLM-ship-update/1"})
        with urllib.request.urlopen(req, timeout=a.timeout) as resp:
            cl = resp.headers.get("Content-Length")
            print(f"  tar HEAD ok content-length={cl}")
            if cl and int(cl) != int(payload["os_image_bytes"]):
                _die("tar Content-Length does not match manifest")
    except Exception as exc:
        _die(f"tar HEAD failed: {exc}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create", help="build + sign StickLLM-os-<ver>.tar and manifest.json")
    c.add_argument("--slot-dir", default="", help="slot directory with live/* (or use --existing-tar)")
    c.add_argument(
        "--existing-tar",
        default="",
        help="retarget an existing StickLLM-os-*.tar (rewrites SLOT-MANIFEST to --version)",
    )
    c.add_argument("--version", required=True)
    c.add_argument("--channel", default="lab", choices=("lab", "stable"))
    c.add_argument("--seed-file", required=True, help="32-byte Ed25519 seed (never print)")
    c.add_argument("--out-dir", default="")
    c.add_argument("--url", default="", help="override os_image_url (default matches channel)")
    c.add_argument("--min-from", default="0.8.16")
    c.add_argument("--notes", default="")
    c.add_argument(
        "--allow-relabel",
        action="store_true",
        help="lab only: allow signing when version ≠ squash stickllm.json (VER2)",
    )
    c.add_argument("--pubkey-file", default="", help="optional: verify signature after signing")

    p = sub.add_parser("publish", help="upload tar then manifest to R2")
    p.add_argument("--bundle-dir", required=True)
    p.add_argument("--channel", default="lab", choices=("lab", "stable"))
    p.add_argument("--pubkey-file", default="", help="public key JSON that must verify the manifest")
    p.add_argument("--token-file", default="")
    p.add_argument("--bucket", default="")
    p.add_argument("--confirm-stable", default="")
    p.add_argument("--dry-run", action="store_true")

    v = sub.add_parser("verify", help="GET public manifest + HEAD tar")
    v.add_argument("--channel", default="lab", choices=("lab", "stable"))
    v.add_argument("--expect-version", default="")
    v.add_argument("--timeout", type=int, default=30)

    a = ap.parse_args(argv)
    if a.cmd == "create":
        return cmd_create(a)
    if a.cmd == "publish":
        return cmd_publish(a)
    if a.cmd == "verify":
        return cmd_verify(a)
    _die(f"unknown command {a.cmd}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
