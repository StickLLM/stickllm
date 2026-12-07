#!/usr/bin/env python3
"""Generate the StickLLM production update-signing keypair (Ed25519), once, offline.

    C:\\Python314\\python.exe scripts\\make-update-key.py

What it does
  * asks which folder gets the PRIVATE key (default: a USB drive if exactly one is plugged in;
    otherwise you type a folder). It will NOT use the repo, OneDrive or a cloud-synced folder.
  * writes   <folder>\\stickllm-update-key-<key id>\\update-signing-seed.bin   (private, 32 raw bytes)
             <folder>\\stickllm-update-key-<key id>\\update-pubkey.json         (public, the exact file the stick bakes in)
  * prints ONLY the public key and its fingerprint. The private key is never printed.
  * refuses to overwrite an existing key; it never replaces or deletes anything.

The seed file is exactly what `scripts/make-update-bundle.py --seed-file` and
`scripts/publish-update.py --seed-file` read. Back it up twice. Never email it, never put it in
the repo, OneDrive, chat or an issue.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import stickllm_ed25519 as ed  # noqa: E402

SEED_NAME = "update-signing-seed.bin"
PUB_NAME = "update-pubkey.json"
SYNC_MARKERS = ("onedrive", "dropbox", "google drive", "googledrive", "icloud", "box sync")


class KeyError_(Exception):
    pass


def fingerprint(pub: bytes) -> str:
    h = hashlib.sha256(pub).hexdigest().upper()
    return ":".join(h[i:i + 4] for i in range(0, 32, 4))


def removable_drives() -> list[str]:
    if os.name != "nt":
        return []
    import ctypes

    out = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == 2:
                out.append(root)
    return out


def check_location(folder: Path) -> Path:
    """Refuse the repo and any synced/cloud folder. Returns the resolved folder."""
    resolved = folder.expanduser().resolve()
    low = [p.lower() for p in resolved.parts]
    if any(any(m in part for m in SYNC_MARKERS) for part in low):
        raise KeyError_("That folder is inside OneDrive or another cloud-synced folder. Pick a USB drive or a local offline folder.")
    try:
        resolved.relative_to(ROOT.resolve())
        raise KeyError_("That folder is inside the repository. The private key must never be in the repo.")
    except ValueError:
        pass
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        base = os.environ.get(env)
        if base:
            try:
                resolved.relative_to(Path(base).resolve())
                raise KeyError_("That folder is inside OneDrive. Pick a USB drive or a local offline folder.")
            except ValueError:
                pass
    return resolved


def make_key(folder: Path, key_id: str, seed: bytes | None = None) -> dict:
    folder = check_location(folder)
    if not folder.exists():
        raise KeyError_(f"Folder does not exist: {folder}")
    target = folder / f"stickllm-update-key-{key_id}"
    seed_path, pub_path = target / SEED_NAME, target / PUB_NAME
    for p in (target, seed_path, pub_path):
        if p.exists():
            raise KeyError_(f"A key already exists at {target}. Nothing was written. Pick another folder or key id; never overwrite a signing key.")
    seed = seed if seed is not None else os.urandom(32)
    if len(seed) != 32:
        raise KeyError_("seed must be 32 bytes")
    pub = ed.public_key(seed)
    probe = b"stickllm-update-key-selftest"
    if not ed.verify(pub, probe, ed.sign(seed, probe)):
        raise KeyError_("self-test failed; nothing written")
    target.mkdir()
    try:
        with open(seed_path, "xb") as fh:
            fh.write(seed)
        pub_doc = {
            "alg": "ed25519",
            "key_id": key_id,
            "public_key": base64.b64encode(pub).decode(),
            "note": "PRODUCTION update key. Private seed is held offline by Nink.",
        }
        with open(pub_path, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(pub_doc, indent=2) + "\n")
        if open(seed_path, "rb").read() != seed:
            raise KeyError_("read-back of the private key file did not match; delete the folder and retry")
        os.chmod(seed_path, stat.S_IREAD)
        os.chmod(pub_path, stat.S_IREAD)
    except BaseException:
        for p in (seed_path, pub_path):
            try:
                os.chmod(p, stat.S_IWRITE)
                p.unlink()
            except OSError:
                pass
        try:
            target.rmdir()
        except OSError:
            pass
        raise
    return {"dir": str(target), "seed_path": str(seed_path), "pub_path": str(pub_path),
            "key_id": key_id, "public_key": pub_doc["public_key"], "fingerprint": fingerprint(pub)}


def choose_folder(arg: str | None) -> Path:
    if arg:
        return Path(arg)
    usb = removable_drives()
    default = usb[0] if len(usb) == 1 else ""
    hint = f" [{default}]" if default else ""
    print("Where should the PRIVATE key be saved? Use a USB drive or an offline folder (not OneDrive, not the repo).")
    if len(usb) > 1:
        print("USB drives found: " + ", ".join(usb))
    ans = input(f"Folder{hint}: ").strip().strip('"')
    if not ans and default:
        return Path(default)
    if not ans:
        raise KeyError_("No folder given. Nothing was written.")
    return Path(ans)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate the StickLLM production update-signing key (run once, offline).")
    ap.add_argument("--out-dir", help="folder for the private key (default: ask; USB drive if one is plugged in)")
    ap.add_argument("--key-id", default=f"prod-{dt.date.today():%Y-%m}", help="label baked into update-pubkey.json (default prod-YYYY-MM)")
    a = ap.parse_args(argv)
    if not a.key_id.replace("-", "").replace("_", "").isalnum():
        print("key id may only contain letters, digits, - and _", file=sys.stderr)
        return 2
    try:
        res = make_key(choose_folder(a.out_dir), a.key_id)
    except KeyError_ as exc:
        print(f"\nNOT CREATED: {exc}", file=sys.stderr)
        return 1
    print("\nProduction update key created.")
    print(f"  Key id:       {res['key_id']}")
    print(f"  Public key:   {res['public_key']}")
    print(f"  Fingerprint:  {res['fingerprint']}")
    print(f"\n  Private key saved in:  {res['dir']}")
    print("  (it is NOT shown here). Do these now:")
    print("   1. Copy that whole folder to a SECOND USB stick or offline disk (two copies, kept in different places).")
    print("   2. Never email it, upload it, paste it in chat, or put it in the repo or OneDrive.")
    print("   3. Send the agent ONLY the public key and fingerprint above (or update-pubkey.json from that folder).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
