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
import os
import shutil
import stat as statmod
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
# Post-copy: dest unique must stay within this fraction of source unique
# (catches shutil.copytree-style hardlink expansion before hours of write).
_HARDLINK_EXPAND_RATIO = 1.05
_HARDLINK_EXPAND_SLACK_BYTES = 1 << 20  # 1 MiB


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
        if not path.is_file() or path.is_symlink():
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


def seed_tree_path_sum_bytes(seed_dir: Path) -> int:
    """Sum of ``st_size`` over every regular-file path (hardlinks counted per name).

    Used with :func:`seed_tree_bytes` to detect expansion: a healthy overlay2
    seed has path-sum ≫ unique; a ``copytree``-expanded tree has path-sum ≈ unique
    and both huge.
    """
    total = 0
    for path in seed_dir.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def copy_tree_preserving_hardlinks(src: Path, dst: Path) -> dict:
    """Recursively copy ``src`` → ``dst``, recreating hardlinks via inode map.

    Unlike ``shutil.copytree`` (default ``copy2``), a second name for the same
    ``(st_dev, st_ino)`` becomes ``os.link`` to the first copied path. Symlinks
    are recreated as symlinks (not followed).

    Overlay2 whiteouts and Docker ``volumes/backingFsBlockDev`` are character /
    block devices — ``shutil.copy2`` EPERMs on them (ISS-336 / A0DEV1). Recreate
    with ``os.mknod`` (assemble container needs ``CAP_MKNOD``). FIFOs use
    ``os.mkfifo``; sockets are skipped.
    """
    src = Path(src)
    dst = Path(dst)
    if not src.is_dir():
        raise SeedError(f"seed source is not a directory: {src}")
    if dst.exists():
        raise SeedError(f"seed dest already exists: {dst}")
    dst.mkdir(parents=True, exist_ok=False)
    inode_first: dict[tuple[int, int], Path] = {}
    copied = 0
    linked = 0
    symlinked = 0
    devices = 0
    fifos = 0
    skipped = 0
    # os.walk classifies symlink-to-dir entries as dirs (DirEntry.is_dir() follows
    # by default). Docker overlay2/l shortlinks are exactly that — recreate them
    # as symlinks and strip them from dirs so we never walk into the target.
    for root, dirs, files in os.walk(src, followlinks=False):
        rel_root = Path(root).relative_to(src)
        dest_root = dst / rel_root
        dest_root.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copystat(root, dest_root, follow_symlinks=False)
        except OSError:
            pass
        keep_dirs: list[str] = []
        for name in dirs:
            s_path = Path(root) / name
            if s_path.is_symlink():
                d_path = dest_root / name
                os.symlink(os.readlink(s_path), d_path)
                symlinked += 1
            else:
                keep_dirs.append(name)
        dirs[:] = keep_dirs
        for name in files:
            s_path = Path(root) / name
            d_path = dest_root / name
            if s_path.is_symlink():
                os.symlink(os.readlink(s_path), d_path)
                symlinked += 1
                continue
            try:
                st = s_path.lstat()
            except OSError as exc:
                raise SeedError(f"stat failed for {s_path}: {exc}") from exc
            mode = st.st_mode
            if statmod.S_ISREG(mode):
                key = (st.st_dev, st.st_ino)
                first = inode_first.get(key)
                if first is not None:
                    try:
                        os.link(first, d_path)
                    except OSError as exc:
                        raise SeedError(
                            f"hardlink failed {first} → {d_path}: {exc}"
                        ) from exc
                    linked += 1
                    continue
                shutil.copy2(s_path, d_path, follow_symlinks=False)
                inode_first[key] = d_path
                copied += 1
                continue
            if statmod.S_ISCHR(mode) or statmod.S_ISBLK(mode):
                try:
                    os.mknod(d_path, mode, st.st_rdev)
                except OSError as exc:
                    raise SeedError(
                        f"mknod failed for {s_path} → {d_path} "
                        f"(need CAP_MKNOD in assemble container): {exc}"
                    ) from exc
                try:
                    os.chmod(d_path, statmod.S_IMODE(mode))
                except OSError:
                    pass
                devices += 1
                continue
            if statmod.S_ISFIFO(mode):
                try:
                    os.mkfifo(d_path, statmod.S_IMODE(mode))
                except OSError as exc:
                    raise SeedError(f"mkfifo failed for {s_path}: {exc}") from exc
                fifos += 1
                continue
            # Sockets / unknown: skip (not required for A0 data-root bind).
            skipped += 1
    return {
        "src": str(src),
        "dst": str(dst),
        "copied_files": copied,
        "hardlinks_recreated": linked,
        "symlinks": symlinked,
        "devices_mknod": devices,
        "fifos": fifos,
        "skipped_special": skipped,
    }


def assert_seed_copy_not_expanded(
    src: Path,
    dst: Path,
    *,
    budget: int = A0_FLASH_ALLOC_BYTES,
) -> dict:
    """Fail fast if staged dest unique bytes blew past source / A0 budget.

    Catches a bad non-hardlink-preserving copy after the copy returns (minutes
    for a correct link-preserving copy; hours if someone reverts to copytree).
    """
    src_u = seed_tree_bytes(src)
    dst_u = seed_tree_bytes(dst)
    dst_paths = seed_tree_path_sum_bytes(dst)
    src_paths = seed_tree_path_sum_bytes(src)
    report = {
        "src_unique_bytes": src_u,
        "dst_unique_bytes": dst_u,
        "src_path_sum_bytes": src_paths,
        "dst_path_sum_bytes": dst_paths,
        "budget_bytes": int(budget),
    }
    if dst_u > int(budget):
        raise SeedError(
            f"staged seed unique bytes {dst_u} exceed A0 flash budget "
            f"{budget} — refuse (likely hardlink expansion)"
        )
    # Slack scales down for tiny proof trees (1 MiB would hide a 64 KiB expansion).
    slack = min(
        _HARDLINK_EXPAND_SLACK_BYTES,
        max(8192, src_u // 100 if src_u else 8192),
    )
    limit = int(src_u * _HARDLINK_EXPAND_RATIO) + slack
    if src_u > 0 and dst_u > limit:
        raise SeedError(
            f"staged seed unique bytes {dst_u} exceed source unique {src_u} "
            f"(limit {limit}) — hardlinks were expanded; use "
            f"copy_tree_preserving_hardlinks"
        )
    # Path-sum should track source when links are preserved (both count names).
    path_slack = min(
        _HARDLINK_EXPAND_SLACK_BYTES,
        max(8192, src_paths // 100 if src_paths else 8192),
    )
    path_limit = int(src_paths * _HARDLINK_EXPAND_RATIO) + path_slack
    if src_paths > 0 and dst_paths > path_limit:
        raise SeedError(
            f"staged seed path-sum bytes {dst_paths} exceed source path-sum "
            f"{src_paths} (limit {path_limit}) — copy inflated the tree"
        )
    # A0SYM1: Docker overlay2/l shortlinks are symlink-to-dir; a walk that only
    # copies "files" leaves an empty l/ and dockerd fails readlink on first start.
    src_l = _overlay2_l_symlink_count(src)
    dst_l = _overlay2_l_symlink_count(dst)
    report["src_overlay2_l_symlinks"] = src_l
    report["dst_overlay2_l_symlinks"] = dst_l
    if src_l > 0 and dst_l < src_l:
        raise SeedError(
            f"staged seed overlay2/l symlinks {dst_l} < source {src_l} — "
            f"symlink-to-dir shortlinks were dropped (A0SYM1); fix "
            f"copy_tree_preserving_hardlinks"
        )
    # A0BIN1: layer diffs must keep usr-merge bin -> usr/bin (smoke entrypoint).
    dst_bin = _overlay2_diff_bin_symlink_count(dst)
    report["dst_overlay2_diff_bin_symlinks"] = dst_bin
    missing_usrmerge = plan_usrmerge_symlinks(dst)
    report["dst_usrmerge_missing"] = len(missing_usrmerge)
    if missing_usrmerge:
        raise SeedError(
            f"staged seed missing usr-merge top-level symlinks "
            f"({len(missing_usrmerge)} pending, diff/bin symlinks={dst_bin}) — "
            f"A0BIN1; smoke --entrypoint /bin/sh will fail"
        )
    report["ok"] = True
    return report


def _overlay2_l_symlink_count(seed_dir: Path) -> int:
    """Count symlink entries under ``overlay2/l`` (0 if the farm is absent)."""
    link_dir = Path(seed_dir) / "overlay2" / "l"
    if not link_dir.is_dir():
        return 0
    n = 0
    try:
        for ent in link_dir.iterdir():
            if ent.is_symlink():
                n += 1
    except OSError:
        return 0
    return n


# Debian usr-merge top-level names that should be symlink-to-dir → usr/<name>.
_USRMERGE_TOP = ("bin", "sbin", "lib", "lib64")


def plan_usrmerge_symlinks(seed_dir: Path) -> list[tuple[Path, str]]:
    """Return ``(link_path, target)`` pairs missing under overlay2 layer diffs.

    Lab A0BIN1 / ISS-340: seed had ``usr/bin/sh`` → ``dash`` and ``usr/bin/bash``
    but ``diff_bin_symlink_to_dir=0`` / ``paths_bin_sh=0``, so Docker
    ``--entrypoint /bin/sh`` fails after a otherwise-successful reseed.
    """
    overlay = Path(seed_dir) / "overlay2"
    if not overlay.is_dir():
        return []
    out: list[tuple[Path, str]] = []
    try:
        entries = list(overlay.iterdir())
    except OSError:
        return []
    for ent in entries:
        if ent.name == "l" or not ent.is_dir() or ent.is_symlink():
            continue
        diff = ent / "diff"
        if not diff.is_dir():
            continue
        usr_bin = diff / "usr" / "bin"
        has_shell = False
        for name in ("sh", "bash", "dash"):
            p = usr_bin / name
            try:
                if p.exists() or p.is_symlink():
                    has_shell = True
                    break
            except OSError:
                continue
        if not has_shell:
            continue
        for name in _USRMERGE_TOP:
            link = diff / name
            target_dir = diff / "usr" / name
            try:
                if link.exists() or link.is_symlink():
                    continue
            except OSError:
                continue
            try:
                if not (target_dir.exists() or target_dir.is_symlink()):
                    continue
            except OSError:
                continue
            out.append((link, f"usr/{name}"))
    return out


def repair_usrmerge_symlinks(seed_dir: Path) -> dict:
    """Create missing usr-merge top-level symlink-to-dir entries (A0BIN1 lab)."""
    planned = plan_usrmerge_symlinks(seed_dir)
    created = 0
    for link, target in planned:
        try:
            os.symlink(target, link)
        except OSError as exc:
            raise SeedError(
                f"A0BIN1: failed to create {link} -> {target}: {exc}"
            ) from exc
        created += 1
    return {
        "ok": True,
        "planned": len(planned),
        "created": created,
        "links": [f"{p.as_posix()}->{t}" for p, t in planned],
    }


def _overlay2_diff_bin_symlink_count(seed_dir: Path) -> int:
    """Count ``overlay2/*/diff/bin`` entries that are symlinks (usr-merge)."""
    overlay = Path(seed_dir) / "overlay2"
    if not overlay.is_dir():
        return 0
    n = 0
    try:
        for ent in overlay.iterdir():
            if ent.name == "l" or not ent.is_dir() or ent.is_symlink():
                continue
            bin_path = ent / "diff" / "bin"
            try:
                if bin_path.is_symlink():
                    n += 1
            except OSError:
                continue
    except OSError:
        return 0
    return n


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
        # Must preserve overlay2 hardlinks — shutil.copytree expands them
        # (~8.6 GiB unique → ~55–59 GiB) and blows the 14 GiB Data partition.
        report["copy"] = copy_tree_preserving_hardlinks(Path(seed_dir), dest_seed)
        report["copy_gate"] = assert_seed_copy_not_expanded(
            Path(seed_dir), dest_seed, budget=A0_FLASH_ALLOC_BYTES
        )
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
