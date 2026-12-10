#!/usr/bin/env python3
"""Sign a stickllm-livepatch archive with the update signing seed (item 22).

  python scripts/sign-livepatch.py --seed-file <path outside the repo> patch.tgz [more.tgz ...]

Writes <archive>.sig next to each archive and prints the sha256 to pass to
`sudo -n stickllm-livepatch --sha256 <hex> <archive>`. The seed is read from the
file you point at and never printed or copied. The stick verifies with
/usr/local/share/stickllm/update-pubkey.json (same key as A/B updates).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay/usr/local/lib"))

import stickllm_ed25519 as ed25519  # noqa: E402
import stickllm_updater as updater  # noqa: E402

SIG_KIND = "stickllm-livepatch-v1"


def sign_archive(data: bytes, name: str, seed: bytes) -> dict:
    payload = {"kind": SIG_KIND, "sha256": hashlib.sha256(data).hexdigest(), "archive": name}
    sig = ed25519.sign(seed, updater.canonical(payload))
    return {"payload": payload, "sig": base64.b64encode(sig).decode("ascii")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed-file", required=True, help="32-byte Ed25519 seed (kept outside the repo)")
    ap.add_argument("archives", nargs="+")
    a = ap.parse_args(argv)
    seed_path = Path(a.seed_file).expanduser()
    if ROOT in seed_path.resolve().parents:
        print("refusing a seed file inside the repo", file=sys.stderr)
        return 1
    seed = seed_path.read_bytes()
    if len(seed) != 32:
        print("seed file must hold exactly 32 bytes", file=sys.stderr)
        return 1
    for arc in a.archives:
        p = Path(arc)
        doc = sign_archive(p.read_bytes(), p.name, seed)
        p.with_name(p.name + ".sig").write_text(json.dumps(doc) + "\n", encoding="utf-8")
        print("%s  %s" % (doc["payload"]["sha256"], p.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
