"""A0PRE1: stage expanded Agent Zero onto the A/B Data tree (not OS slots).

Fresh-flash path for ``build-ab-image.sh``:

* When ``--seed`` / ``$A0_DATA_SEED`` is present: stage the expanded tree into
  ``stickllm/a0-seed/`` (≤ **15 GiB** unique-inode + pin match) and write only
  ``PREINSTALLED.json`` under ``stickllm/agent-zero/`` — **do not** stage
  compressed ``agent-zero.tar.part-*`` on Data.
* Without a seed: keep the historical compressed registry bundle under
  ``stickllm/agent-zero/`` for first-boot ``docker load``.
* Boot uses ``a0-seed`` directly when ``PREINSTALLED`` + seed are present
  (skips unpack / ``docker load``). Never touches OS squashfs; leave
  ``STICKLLM_A0_SEED=0`` for ab.

Dry-run mode plans and verifies without copying.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

# Same package as sizing helpers.
from a0_data_preinstall import (  # noqa: E402
    A0_FLASH_ALLOC_BYTES,
    AGENT_ZERO_BUNDLE_BYTES,
    a0_fits_data_flash,
    data_payload_bytes,
)

BUNDLE_REL = Path("stickllm/agent-zero")
SEED_REL = Path("stickllm/a0-seed")
PREINSTALLED_NAME = "PREINSTALLED.json"
MARKER_FORMAT = 1


class SeedError(RuntimeError):
    pass


def parse_pin(path: Path) -> dict:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    for key in ("image", "version", "amd64_digest", "config_digest"):
        if not out.get(key):
            raise SeedError(f"pin missing {key}")
    return out


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def read_bundle_json(bundle_dir: Path) -> dict:
    path = bundle_dir / "bundle.json"
    if not path.is_file():
        raise SeedError(f"missing {path}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not doc.get("parts"):
        raise SeedError("bundle.json missing parts")
    return doc


def verify_bundle(bundle_dir: Path, pin: dict) -> dict:
    """Re-hash parts; require digests match pin when present in bundle.json."""
    doc = read_bundle_json(bundle_dir)
    for key in ("config_digest", "amd64_digest"):
        if doc.get(key) and str(doc[key]) != str(pin.get(key)):
            raise SeedError(f"bundle {key} {doc[key]} != pin {pin.get(key)}")
    total = 0
    verified = []
    for part in doc["parts"]:
        name = part["name"]
        path = bundle_dir / name
        if not path.is_file():
            raise SeedError(f"missing part {name}")
        size = path.stat().st_size
        expect_size = int(part.get("size") or size)
        if size != expect_size:
            raise SeedError(f"{name} size {size} != {expect_size}")
        digest = _sha256_file(path)
        want = part.get("sha256") or part.get("digest")
        if want and not str(want).startswith("sha256:"):
            want = "sha256:" + str(want)
        if want and digest != want:
            raise SeedError(f"{name} sha256 mismatch")
        total += size
        verified.append({"name": name, "bytes": size, "sha256": digest})
    # bundle.json itself
    total += (bundle_dir / "bundle.json").stat().st_size
    if total > A0_FLASH_ALLOC_BYTES:
        raise SeedError(
            f"bundle payload {total} bytes exceeds A0 flash budget "
            f"{A0_FLASH_ALLOC_BYTES} (5 GiB)"
        )
    return {
        "ok": True,
        "form": "compressed-bundle",
        "bytes": total,
        "parts": verified,
        "config_digest": pin["config_digest"],
        "amd64_digest": pin["amd64_digest"],
        "version": pin["version"],
    }


def seed_tree_bytes(seed_dir: Path) -> int:
    """Unique-inode byte total (hardlinks counted once)."""
    total = 0
    seen: set[tuple[int, int]] = set()
    for path in seed_dir.rglob("*"):
        if not path.is_file():
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        key = (st.st_dev, st.st_ino)
        if key in seen:
            continue
        seen.add(key)
        total += st.st_size
    return total


def seed_tree_manifest_hash(seed_dir: Path) -> str:
    """Stable sha256 over relative path + size + (dev,ino) for the expanded tree."""
    rows: list[str] = []
    for path in sorted(seed_dir.rglob("*"), key=lambda p: p.as_posix()):
        if not path.is_file():
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        rel = path.relative_to(seed_dir).as_posix()
        rows.append(f"{rel}\0{st.st_size}\0{st.st_dev}:{st.st_ino}")
    h = hashlib.sha256()
    for row in rows:
        h.update(row.encode("utf-8", errors="surrogateescape"))
        h.update(b"\n")
    return h.hexdigest()


def verify_seed_tree(seed_dir: Path, pin: dict) -> dict:
    marker = seed_dir / "stickllm-docker.json"
    if not marker.is_file():
        marker = seed_dir / "stickllm-seed.json"
    if not marker.is_file():
        raise SeedError(f"no stickllm-docker.json in {seed_dir}")
    if not (seed_dir / "image").is_dir() or not (seed_dir / "overlay2").is_dir():
        raise SeedError(f"seed missing image/ or overlay2/ under {seed_dir}")
    meta = json.loads(marker.read_text(encoding="utf-8"))
    for key in ("config_digest", "amd64_digest"):
        if str(meta.get(key) or "") != str(pin.get(key) or ""):
            raise SeedError(f"seed {key} mismatch")
    size = seed_tree_bytes(seed_dir)
    if size > A0_FLASH_ALLOC_BYTES:
        raise SeedError(
            f"data seed {size} bytes exceeds A0 flash budget "
            f"{A0_FLASH_ALLOC_BYTES} (15 GiB) — refuse OS-slot alternative; "
            "produce a ≤15 GiB expanded Data seed before bake"
        )
    manifest = seed_tree_manifest_hash(seed_dir)
    return {
        "ok": True,
        "form": "data-seed",
        "bytes": size,
        "manifest_sha256": manifest,
        "config_digest": pin["config_digest"],
        "amd64_digest": pin["amd64_digest"],
        "version": pin["version"],
        "a0_flash_budget_bytes": A0_FLASH_ALLOC_BYTES,
    }


def write_preinstalled(bundle_dir: Path, doc: dict) -> Path:
    path = bundle_dir / PREINSTALLED_NAME
    payload = {
        "format": MARKER_FORMAT,
        "kind": "a0pre1-data",
        **doc,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def read_preinstalled(data_root: Path) -> dict | None:
    path = Path(data_root) / BUNDLE_REL / PREINSTALLED_NAME
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def skips_docker_load(preinstalled: dict | None) -> bool:
    if not preinstalled:
        return False
    return str(preinstalled.get("form") or "") in {"data-seed", "bindable-seed"}


def plan(
    *,
    data_root: Path,
    pin: dict,
    bundle_dir: Path | None = None,
    seed_dir: Path | None = None,
) -> dict:
    data_root = Path(data_root)
    bundle = Path(bundle_dir) if bundle_dir else data_root / BUNDLE_REL
    report: dict = {
        "data_root": str(data_root),
        "bundle_dir": str(bundle),
        "a0_flash_budget_bytes": A0_FLASH_ALLOC_BYTES,
        "os_seed_reenable": False,
        "delivery": "data-partition-preload-expanded",
        "fits_data_with_model": a0_fits_data_flash(),
        "data_payload_bytes_layout_a0": data_payload_bytes(),
        "reference_bundle_bytes": AGENT_ZERO_BUNDLE_BYTES,
    }
    seed_info = None
    if seed_dir is not None:
        # Expanded seed path: do not require/stage the compressed bundle on Data.
        seed_info = verify_seed_tree(Path(seed_dir), pin)
        report["seed"] = seed_info
        report["form"] = "data-seed"
        report["skips_docker_load"] = True
        report["bundle_staged"] = False
        report["dest_bundle"] = str(data_root / BUNDLE_REL)  # PREINSTALLED.json only
        report["dest_seed"] = str(data_root / SEED_REL)
        return report

    bundle_info = verify_bundle(bundle, pin)
    report["bundle"] = bundle_info
    report["form"] = "compressed-bundle"
    report["skips_docker_load"] = False
    report["bundle_staged"] = True
    report["dest_bundle"] = str(data_root / BUNDLE_REL)
    report["dest_seed"] = None
    return report


def stage(
    *,
    data_root: Path,
    pin_path: Path,
    bundle_dir: Path | None = None,
    seed_dir: Path | None = None,
    dry_run: bool = False,
) -> dict:
    pin = parse_pin(Path(pin_path))
    data_root = Path(data_root)
    bundle_src = Path(bundle_dir) if bundle_dir else data_root / BUNDLE_REL
    report = plan(
        data_root=data_root,
        pin=pin,
        bundle_dir=bundle_src if seed_dir is None else None,
        seed_dir=seed_dir,
    )
    report["dry_run"] = bool(dry_run)
    if dry_run:
        report["ok"] = True
        report["action"] = "dry-run"
        return report

    dest_bundle = data_root / BUNDLE_REL
    form = report["form"]

    if form == "data-seed" and seed_dir is not None:
        # Minimal agent-zero/ for PREINSTALLED.json only — no tar.part staging.
        if dest_bundle.exists():
            shutil.rmtree(dest_bundle)
        dest_bundle.mkdir(parents=True, exist_ok=True)
        dest_seed = data_root / SEED_REL
        if dest_seed.exists():
            shutil.rmtree(dest_seed)
        shutil.copytree(seed_dir, dest_seed)
        report["seed"] = verify_seed_tree(dest_seed, pin)
        report["bundle_staged"] = False
        seed_or_bundle = report["seed"]
    else:
        dest_bundle.mkdir(parents=True, exist_ok=True)
        if bundle_src.resolve() != dest_bundle.resolve():
            if dest_bundle.exists():
                shutil.rmtree(dest_bundle)
            shutil.copytree(bundle_src, dest_bundle)
            report["bundle"] = verify_bundle(dest_bundle, pin)
        else:
            report["bundle"] = verify_bundle(dest_bundle, pin)
        report["bundle_staged"] = True
        seed_or_bundle = report["bundle"]

    marker_doc = {
        "form": form,
        "skips_docker_load": form == "data-seed",
        "bytes": int(seed_or_bundle["bytes"]),
        "manifest_sha256": seed_or_bundle.get("manifest_sha256"),
        "config_digest": pin["config_digest"],
        "amd64_digest": pin["amd64_digest"],
        "version": pin["version"],
        "image": pin["image"],
        "bundle_rel": str(BUNDLE_REL),
        "seed_rel": str(SEED_REL) if form == "data-seed" else None,
        "bundle_staged": bool(report.get("bundle_staged")),
        "a0_flash_budget_bytes": A0_FLASH_ALLOC_BYTES,
    }
    marker = write_preinstalled(dest_bundle, marker_doc)
    report["preinstalled"] = str(marker)
    report["ok"] = True
    report["action"] = "staged"
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=("dry-run", "stage", "verify-bundle"))
    ap.add_argument("--data-root", type=Path, required=True)
    ap.add_argument("--pin", type=Path, required=True)
    ap.add_argument("--bundle", type=Path, default=None)
    ap.add_argument("--seed", type=Path, default=None, help="expanded Data seed tree (≤15 GiB unique)")
    args = ap.parse_args(argv)
    try:
        if args.command == "verify-bundle":
            pin = parse_pin(args.pin)
            bundle = args.bundle or (args.data_root / BUNDLE_REL)
            doc = verify_bundle(bundle, pin)
            print(json.dumps(doc, indent=2))
            return 0
        dry = args.command == "dry-run"
        doc = stage(
            data_root=args.data_root,
            pin_path=args.pin,
            bundle_dir=args.bundle,
            seed_dir=args.seed,
            dry_run=dry,
        )
        print(json.dumps(doc, indent=2))
        return 0 if doc.get("ok") else 1
    except SeedError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
