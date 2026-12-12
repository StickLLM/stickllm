"""A0PRE1 field path: Data-side Agent Zero package stage / verify / switch.

OS A/B OTA never carries A0. When the OS pin disagrees with on-disk A0, stage a
new ≤5 GiB package on Data, verify sha256 + digests against the pin, switch
(wipe A0 image layers only), smoke, keep the previous package for rollback.
Vault and chats are never touched.

This module is pure filesystem logic (no docker, no vault). Runtime callers
invoke wipe/smoke separately after ``switch_prepare``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

from a0_data_preinstall import A0_FLASH_ALLOC_BYTES  # noqa: E402
from a0_data_seed import (  # noqa: E402
    BUNDLE_REL,
    PREINSTALLED_NAME,
    SEED_REL,
    SeedError,
    parse_pin,
    read_preinstalled,
    skips_docker_load,
    verify_bundle,
    verify_seed_tree,
    write_preinstalled,
)

STAGING_REL = Path("stickllm/agent-zero-staging")
LIVE_POINTER = Path("stickllm/agent-zero/LIVE.json")
PACKAGE_FORMAT = 1


class PackageError(RuntimeError):
    pass


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def pin_disagrees(data_root: Path, pin: dict) -> bool:
    pre = read_preinstalled(data_root)
    if not pre:
        # Fall back to LIVE pointer or bundle.json digests.
        live = data_root / LIVE_POINTER
        if live.is_file():
            try:
                doc = json.loads(live.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return True
            return str(doc.get("config_digest") or "") != str(pin.get("config_digest") or "")
        return True
    return str(pre.get("config_digest") or "") != str(pin.get("config_digest") or "")


def staging_dir(data_root: Path, digest: str) -> Path:
    short = str(digest).removeprefix("sha256:")[:16]
    return Path(data_root) / STAGING_REL / short


def stage_package(
    data_root: Path,
    pin: dict,
    source: Path,
    *,
    kind: str = "compressed-bundle",
    dry_run: bool = False,
) -> dict:
    """Copy *source* (bundle dir or seed tree) into create-only staging."""
    source = Path(source)
    data_root = Path(data_root)
    digest = pin["config_digest"]
    dest = staging_dir(data_root, digest)
    if dest.exists():
        raise PackageError(f"staging already exists: {dest} (refuse overwrite)")
    if kind == "compressed-bundle":
        info = verify_bundle(source, pin)
    elif kind == "data-seed":
        info = verify_seed_tree(source, pin)
    else:
        raise PackageError(f"unknown kind {kind}")
    if int(info["bytes"]) > A0_FLASH_ALLOC_BYTES:
        raise PackageError("package exceeds 5 GiB A0 budget")
    report = {
        "ok": True,
        "dry_run": bool(dry_run),
        "kind": kind,
        "staging": str(dest),
        "bytes": info["bytes"],
        "config_digest": pin["config_digest"],
        "amd64_digest": pin["amd64_digest"],
        "vault_touched": False,
        "chats_touched": False,
    }
    if dry_run:
        return report
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, dest)
    # Re-verify after copy.
    if kind == "compressed-bundle":
        verify_bundle(dest, pin)
    else:
        verify_seed_tree(dest, pin)
    meta = {
        "format": PACKAGE_FORMAT,
        "kind": kind,
        "staged_at": time.time(),
        "config_digest": pin["config_digest"],
        "amd64_digest": pin["amd64_digest"],
        "version": pin["version"],
        "bytes": info["bytes"],
        "source": str(source),
    }
    (dest / "STAGED.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    report["staged"] = True
    return report


def verify_staged(data_root: Path, pin: dict) -> dict:
    dest = staging_dir(data_root, pin["config_digest"])
    if not dest.is_dir():
        raise PackageError(f"no staging for {pin['config_digest']}")
    meta_path = dest / "STAGED.json"
    if not meta_path.is_file():
        raise PackageError("missing STAGED.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    kind = meta.get("kind") or "compressed-bundle"
    if kind == "data-seed":
        info = verify_seed_tree(dest, pin)
    else:
        info = verify_bundle(dest, pin)
    return {"ok": True, "staging": str(dest), "kind": kind, "bytes": info["bytes"]}


def switch_prepare(data_root: Path, pin: dict, *, dry_run: bool = False) -> dict:
    """Promote staging → live paths. Caller must stop A0 and wipe layers first.

    Keeps previous live tree under ``agent-zero-staging/previous-<digest>/``.
    Never touches vault or chat directories.
    """
    data_root = Path(data_root)
    verified = verify_staged(data_root, pin)
    staging = Path(verified["staging"])
    kind = verified["kind"]
    live_bundle = data_root / BUNDLE_REL
    live_seed = data_root / SEED_REL
    prev_digest = "unknown"
    pre = read_preinstalled(data_root)
    if pre and pre.get("config_digest"):
        prev_digest = str(pre["config_digest"]).removeprefix("sha256:")[:16]
    previous = data_root / STAGING_REL / f"previous-{prev_digest}"
    report = {
        "ok": True,
        "dry_run": bool(dry_run),
        "kind": kind,
        "staging": str(staging),
        "previous": str(previous),
        "vault_touched": False,
        "chats_touched": False,
        "wipe_scope": "a0_image_layers_only",
        "next_steps": [
            "stop A0 container",
            "wipe_a0_image (layers only; never vault)",
            "caller applies live tree from this prepare",
            "smoke against pin",
            "on failure: rollback_previous",
        ],
    }
    if dry_run:
        return report

    if previous.exists():
        shutil.rmtree(previous)
    previous.mkdir(parents=True, exist_ok=True)
    if live_bundle.is_dir():
        shutil.move(str(live_bundle), str(previous / "agent-zero"))
    if live_seed.is_dir():
        shutil.move(str(live_seed), str(previous / "a0-seed"))

    if kind == "compressed-bundle":
        shutil.copytree(staging, live_bundle)
        form = "compressed-bundle"
    else:
        # Seed packages may include STAGED.json; copy tree then ensure live seed path.
        shutil.copytree(staging, live_seed)
        live_bundle.mkdir(parents=True, exist_ok=True)
        # Keep a minimal bundle marker for diagnostics.
        form = "data-seed"

    marker = {
        "form": form,
        "skips_docker_load": form == "data-seed",
        "bytes": verified["bytes"],
        "config_digest": pin["config_digest"],
        "amd64_digest": pin["amd64_digest"],
        "version": pin["version"],
        "image": pin["image"],
        "bundle_rel": str(BUNDLE_REL),
        "seed_rel": str(SEED_REL) if form == "data-seed" else None,
        "switched_from_staging": True,
    }
    write_preinstalled(live_bundle, marker)
    (data_root / LIVE_POINTER).write_text(
        json.dumps(
            {
                "config_digest": pin["config_digest"],
                "amd64_digest": pin["amd64_digest"],
                "version": pin["version"],
                "form": form,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    report["live_form"] = form
    report["switched"] = True
    return report


def rollback_previous(data_root: Path, *, dry_run: bool = False) -> dict:
    data_root = Path(data_root)
    staging_root = data_root / STAGING_REL
    previous_dirs = sorted(staging_root.glob("previous-*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not previous_dirs:
        raise PackageError("no previous package to roll back to")
    previous = previous_dirs[0]
    report = {
        "ok": True,
        "dry_run": bool(dry_run),
        "previous": str(previous),
        "vault_touched": False,
        "chats_touched": False,
    }
    if dry_run:
        return report
    live_bundle = data_root / BUNDLE_REL
    live_seed = data_root / SEED_REL
    if live_bundle.exists():
        shutil.rmtree(live_bundle)
    if live_seed.exists():
        shutil.rmtree(live_seed)
    if (previous / "agent-zero").is_dir():
        shutil.move(str(previous / "agent-zero"), str(live_bundle))
    if (previous / "a0-seed").is_dir():
        shutil.move(str(previous / "a0-seed"), str(live_seed))
    report["rolled_back"] = True
    return report


def offline_fallback(data_root: Path, pin: dict) -> dict:
    """What to do when pin disagrees and no staging / network."""
    disagrees = pin_disagrees(data_root, pin)
    pre = read_preinstalled(data_root)
    if not disagrees:
        return {
            "action": "keep_live",
            "reason": "pin matches on-disk A0",
            "skips_docker_load": skips_docker_load(pre),
        }
    dest = staging_dir(data_root, pin["config_digest"])
    if dest.is_dir() and (dest / "STAGED.json").is_file():
        return {
            "action": "switch_from_staging",
            "staging": str(dest),
            "reason": "verified staging present for new pin",
        }
    return {
        "action": "needs_install",
        "reason": (
            "OS pin disagrees with Data A0 and no matching staged package; "
            "offline — do not partial-load; wait for Data-side package or network pull"
        ),
        "config_digest": pin["config_digest"],
        "on_disk": (pre or {}).get("config_digest"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "command",
        choices=("stage", "verify", "switch-prepare", "rollback", "fallback", "pin-disagrees"),
    )
    ap.add_argument("--data-root", type=Path, required=True)
    ap.add_argument("--pin", type=Path, required=True)
    ap.add_argument("--source", type=Path, default=None)
    ap.add_argument("--kind", choices=("compressed-bundle", "data-seed"), default="compressed-bundle")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    try:
        pin = parse_pin(args.pin)
        if args.command == "stage":
            if args.source is None:
                raise PackageError("--source required for stage")
            doc = stage_package(
                args.data_root, pin, args.source, kind=args.kind, dry_run=args.dry_run
            )
        elif args.command == "verify":
            doc = verify_staged(args.data_root, pin)
        elif args.command == "switch-prepare":
            doc = switch_prepare(args.data_root, pin, dry_run=args.dry_run)
        elif args.command == "rollback":
            doc = rollback_previous(args.data_root, dry_run=args.dry_run)
        elif args.command == "fallback":
            doc = offline_fallback(args.data_root, pin)
        else:
            doc = {"pin_disagrees": pin_disagrees(args.data_root, pin)}
        print(json.dumps(doc, indent=2))
        return 0
    except (PackageError, SeedError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
