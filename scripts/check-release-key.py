#!/usr/bin/env python3
"""Build gate: which update public key is baked into this image, and is that allowed? (ISS-188)

    STICKLLM_BUILD_KIND=release   customer-bound image: the baked key MUST be the production key
                                  (the staged docs/update-pubkey.prod-*.json). A lab key fails the build.
    STICKLLM_BUILD_KIND=lab       (default) test/lab image: either key is allowed. A lab key prints a loud
                                  "NOT FOR CUSTOMERS" banner, and a deliberate lab-key bake needs
                                  STICKLLM_ALLOW_LAB_KEY=1 so it is never an accident.

Exit 0 = allowed, 1 = refused, 2 = bad input. Prints only public values (key id, fingerprint).
The lab signing seed is never touched here and must be kept until every lab stick has been moved to the
production key through a lab-signed update (docs/UPDATE-SIGNING-KEY.md).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAKED = ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "update-pubkey.json"
STAGED_GLOB = "update-pubkey.prod-*.json"


def fingerprint(pub_b64: str) -> str:
    raw = base64.b64decode(pub_b64)
    h = hashlib.sha256(raw).hexdigest().upper()
    return ":".join(h[i : i + 4] for i in range(0, 32, 4))


def load(path: Path) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("alg") != "ed25519" or not doc.get("key_id") or not doc.get("public_key"):
        raise ValueError(f"{path.name} is not an ed25519 key record")
    if len(base64.b64decode(doc["public_key"])) != 32:
        raise ValueError(f"{path.name} public_key is not 32 bytes")
    return doc


def is_lab(doc: dict) -> bool:
    return str(doc.get("key_id", "")).lower().startswith("lab")


def check(kind: str, allow_lab: bool, baked: Path = BAKED, staged_dir: Path | None = None) -> tuple[int, list[str]]:
    msgs: list[str] = []
    kind = (kind or "lab").strip().lower()
    if kind not in ("lab", "release"):
        return 2, [f"STICKLLM_BUILD_KIND must be 'lab' or 'release', got {kind!r}"]
    try:
        doc = load(baked)
    except (OSError, ValueError) as exc:
        return 2, [f"cannot read the baked update key: {exc}"]
    desc = f"{doc['key_id']} ({fingerprint(doc['public_key'])})"
    sdir = staged_dir if staged_dir is not None else ROOT / "docs"
    staged = sorted(sdir.glob(STAGED_GLOB))
    if kind == "release":
        if is_lab(doc):
            return 1, [
                f"REFUSED: build kind 'release' but the baked update key is the LAB key {desc}.",
                "A customer-bound image must carry the production key: copy the staged",
                "docs/update-pubkey.prod-*.json over overlay/usr/local/share/stickllm/update-pubkey.json,",
                "or build with STICKLLM_BUILD_KIND=lab for a lab image.",
            ]
        if not staged:
            return 1, ["REFUSED: no staged production key file (docs/update-pubkey.prod-*.json) to compare with."]
        match = [p for p in staged if load(p).get("public_key") == doc["public_key"]]
        if not match:
            return 1, [f"REFUSED: baked key {desc} does not match any staged production key."]
        return 0, [f"release image: baked update key is the production key {desc}."]
    if is_lab(doc):
        if not allow_lab:
            return 1, [
                f"REFUSED: the baked update key is the LAB key {desc}.",
                "Set STICKLLM_ALLOW_LAB_KEY=1 to bake a lab image on purpose; it is not for customers.",
            ]
        bar = "!" * 70
        return 0, [
            bar,
            f"!! LAB-KEY IMAGE: update key {desc}",
            "!! NOT FOR CUSTOMERS. Customer images need STICKLLM_BUILD_KIND=release and the",
            "!! production key. Keep the lab signing seed until every lab stick has been moved to",
            "!! the production key through a lab-signed update.",
            bar,
        ]
    return 0, [f"lab image with a non-lab update key {desc}."]


def main() -> int:
    code, msgs = check(
        os.environ.get("STICKLLM_BUILD_KIND", "lab"),
        os.environ.get("STICKLLM_ALLOW_LAB_KEY", "") == "1",
    )
    print("\n".join(msgs), file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
