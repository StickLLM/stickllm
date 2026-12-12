"""Sign / verify Data-side A0 packages with the OS update Ed25519 key (A0PRE1).

Same key and process as ``scripts/make-update-bundle.py`` / ``stickllm_updater``:

  * Secret: 32-byte seed file via ``--seed-file`` (never in the repo).
  * Public: baked ``update-pubkey.json`` (sticks already trust it).
  * Manifest: ``{"payload": {...}, "sig": "<base64 Ed25519>"}`` over canonical JSON.

Does **not** sign or publish anything by itself in bake; unit tests use ephemeral
seeds. Field channel reuses the OS update public key — no new key, no wrapper.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import stickllm_ed25519 as ed25519  # noqa: E402
import stickllm_updater as updater  # noqa: E402

PACKAGE_KIND = "a0-data-package"
MANIFEST_KEYS = (
    "kind",
    "version",
    "config_digest",
    "amd64_digest",
    "package_sha256",
    "package_bytes",
    "package_url",
)


class SignError(RuntimeError):
    pass


def load_seed_file(path: Path) -> bytes:
    raw = Path(path).read_bytes()
    if len(raw) == 32:
        return raw
    # Allow hex-encoded 64-char seed files (same flexibility as some lab helpers).
    text = raw.decode("ascii", errors="ignore").strip()
    if len(text) == 64 and all(c in "0123456789abcdefABCDEF" for c in text):
        return bytes.fromhex(text)
    raise SignError(f"seed file must be 32 raw bytes (or 64 hex chars), got {len(raw)} bytes")


def build_payload(
    *,
    version: str,
    config_digest: str,
    amd64_digest: str,
    package_sha256: str,
    package_bytes: int,
    package_url: str,
) -> dict:
    sha = package_sha256.lower().removeprefix("sha256:")
    if len(sha) != 64:
        raise SignError("package_sha256 must be 64 hex")
    if not package_url.startswith("https://"):
        raise SignError("package_url must be https://")
    if int(package_bytes) <= 0:
        raise SignError("package_bytes must be positive")
    return {
        "kind": PACKAGE_KIND,
        "version": version,
        "config_digest": config_digest,
        "amd64_digest": amd64_digest,
        "package_sha256": sha,
        "package_bytes": int(package_bytes),
        "package_url": package_url,
    }


def sign_payload(payload: dict, seed: bytes) -> dict:
    for key in MANIFEST_KEYS:
        if key not in payload:
            raise SignError(f"payload missing {key}")
    return updater.sign_manifest(payload, seed)


def verify_package_manifest(doc: dict, pubkey: bytes) -> dict:
    """Return payload if signature is valid and kind is a0-data-package."""
    if not isinstance(doc, dict) or not isinstance(doc.get("payload"), dict) or not doc.get("sig"):
        raise SignError("manifest must have payload + sig")
    payload = doc["payload"]
    try:
        sig = base64.b64decode(doc["sig"])
    except Exception as exc:  # noqa: BLE001
        raise SignError("sig is not valid base64") from exc
    if len(sig) != 64 or not ed25519.verify(pubkey, updater.canonical(payload), sig):
        raise SignError("manifest signature is invalid")
    if payload.get("kind") != PACKAGE_KIND:
        raise SignError(f"unexpected kind {payload.get('kind')!r}")
    for key in MANIFEST_KEYS:
        if key not in payload:
            raise SignError(f"payload missing {key}")
    return payload


def sha256_file(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    n = 0
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            n += len(chunk)
    return h.hexdigest(), n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("sign", help="sign a Data-side A0 package manifest")
    sp.add_argument("--seed-file", type=Path, required=True)
    sp.add_argument("--version", required=True)
    sp.add_argument("--config-digest", required=True)
    sp.add_argument("--amd64-digest", required=True)
    sp.add_argument("--package", type=Path, required=True, help="package file to hash")
    sp.add_argument("--url", required=True, help="https URL where the package will be published")
    sp.add_argument("--out", type=Path, required=True, help="manifest.json output")

    vp = sub.add_parser("verify", help="verify a signed manifest against a public key JSON")
    vp.add_argument("--manifest", type=Path, required=True)
    vp.add_argument(
        "--pubkey-file",
        type=Path,
        default=ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "update-pubkey.json",
    )

    args = ap.parse_args(argv)
    try:
        if args.cmd == "sign":
            seed = load_seed_file(args.seed_file)
            sha, nbytes = sha256_file(args.package)
            payload = build_payload(
                version=args.version,
                config_digest=args.config_digest,
                amd64_digest=args.amd64_digest,
                package_sha256=sha,
                package_bytes=nbytes,
                package_url=args.url,
            )
            doc = sign_payload(payload, seed)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            # Never print seed material — only public digests.
            print(json.dumps({"ok": True, "package_sha256": sha, "package_bytes": nbytes, "out": str(args.out)}))
            return 0
        pub_doc = json.loads(args.pubkey_file.read_text(encoding="utf-8"))
        pub = base64.b64decode(pub_doc["public_key"])
        doc = json.loads(args.manifest.read_text(encoding="utf-8"))
        payload = verify_package_manifest(doc, pub)
        print(json.dumps({"ok": True, "version": payload["version"], "package_sha256": payload["package_sha256"]}))
        return 0
    except (SignError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
