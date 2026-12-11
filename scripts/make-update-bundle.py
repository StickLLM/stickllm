#!/usr/bin/env python3
"""Build a signed StickLLM OS update (what the on-stick updater downloads).

  make-update-bundle.py --slot-dir DIR --version 0.8.17 --url https://.../StickLLM-os-0.8.17.tar \
      --seed-file /path/outside/repo/seed.bin --out-dir out/update-0.8.17 [--min-from 0.8.16]

DIR holds live/vmlinuz, live/initrd.img, live/filesystem.squashfs (the OS slot contents).
Writes OUT/StickLLM-os-<version>.tar and OUT/manifest.json ({"payload":..., "sig":...}).
The signing seed never lives in the repo; this script only reads the file you point at.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_updater as updater  # noqa: E402
from ab_image_tool import write_slot_manifest  # noqa: E402

SQUASH_VERSION_REL = "opt/stickllm/ui/stickllm.json"
SQUASH_PUBKEY_REL = "usr/local/share/stickllm/update-pubkey.json"
# Oldest version an update may install over: the first A/B image (data_format 1). Never the
# currently published version: the server offers only the newest manifest, so a stick two
# releases behind could otherwise never update.
MIN_FROM_DEFAULT = "0.8.16"


class VersionMismatch(ValueError):
    """ISS-231 / VER2: signed label does not match squash stickllm.json version."""


class SignerMismatch(ValueError):
    """The seed is not the key the image trusts (sticks would reject the update)."""


class BakeMismatch(ValueError):
    """The update slot is not the baked ISO / flashed IMG of this version."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _seven_zip() -> str | None:
    cand = Path(r"C:\Program Files\7-Zip\7z.exe")
    if cand.is_file():
        return str(cand)
    return shutil.which("7z")


def read_squash_json(squash: Path, rel: str) -> dict:
    return json.loads(read_squash_file(squash, rel).decode("utf-8"))


def read_squash_file(squash: Path, rel: str) -> bytes:
    """Return one file from a filesystem.squashfs (7z or unsquashfs)."""
    squash = Path(squash)
    if not squash.is_file():
        raise FileNotFoundError(f"squashfs not found: {squash}")
    with tempfile.TemporaryDirectory(prefix="stickllm-squash-") as tmp:
        dest = Path(tmp)
        seven = _seven_zip()
        unsquash = shutil.which("unsquashfs")
        if seven:
            subprocess.run(
                [seven, "e", "-y", f"-o{dest}", str(squash), rel],
                capture_output=True,
                text=True,
                check=False,
            )
            hits = list(dest.rglob(Path(rel).name))
            if not hits:
                raise FileNotFoundError(f"{squash}: no {rel} inside squashfs")
            return hits[0].read_bytes()
        if unsquash:
            root = dest / "root"
            subprocess.run(
                [unsquash, "-d", str(root), "-e", "-f", str(squash), rel],
                capture_output=True,
                text=True,
                check=False,
            )
            path = root / rel
            if not path.is_file():
                raise FileNotFoundError(f"{squash}: unsquashfs missed {rel}")
            return path.read_bytes()
        raise RuntimeError(f"need 7z or unsquashfs to read {rel} from the squashfs")


def read_squash_os_version(squash: Path) -> str:
    """Return stickllm.json ``version`` from a filesystem.squashfs (7z or unsquashfs)."""
    return str(read_squash_json(squash, SQUASH_VERSION_REL).get("version") or "").strip()


def read_squash_pubkey(squash: Path) -> dict:
    """The update public key the OS in this squashfs trusts (update-pubkey.json)."""
    doc = read_squash_json(squash, SQUASH_PUBKEY_REL)
    if doc.get("alg") != "ed25519" or len(base64.b64decode(doc.get("public_key") or "")) != 32:
        raise ValueError(f"{squash}: {SQUASH_PUBKEY_REL} is not an Ed25519 public key")
    return doc


def require_seed_matches_image(
    seed: bytes,
    *,
    existing_tar: Path | None = None,
    slot_dir: Path | None = None,
    handover_pubkey: Path | None = None,
) -> dict:
    """Refuse to sign unless the seed is the key sticks running the PREVIOUS OS trust.

    Normally that is the key baked into this OS (same key across releases). A key hand-over
    update (UPDATE-SIGNING-KEY.md section 5) is signed with the old key while the image carries
    the new one; pass that old public key file as ``handover_pubkey`` to allow exactly that.
    Returns public metadata only.
    """
    if existing_tar is not None:
        with tempfile.TemporaryDirectory(prefix="stickllm-key-tar-", dir=str(Path(existing_tar).parent)) as tmp:
            slot = Path(tmp) / "slot"
            extract_slot_tar(Path(existing_tar), slot)
            image_key = read_squash_pubkey(slot / "live" / "filesystem.squashfs")
    elif slot_dir is not None:
        image_key = read_squash_pubkey(Path(slot_dir) / "live" / "filesystem.squashfs")
    else:
        raise ValueError("need existing_tar or slot_dir for the signing key check")
    signer = image_key
    if handover_pubkey is not None:
        signer = json.loads(Path(handover_pubkey).read_text(encoding="utf-8"))
    have = updater.ed25519.public_key(bytes(seed))
    if have != base64.b64decode(signer["public_key"]):
        raise SignerMismatch(
            f"seed is not the {signer.get('key_id', '?')} key"
            + (" (hand-over signer)" if handover_pubkey else " the image trusts")
            + "; sticks would reject this update"
        )
    return {"image_key_id": image_key.get("key_id", ""), "signer_key_id": signer.get("key_id", ""),
            "handover": handover_pubkey is not None}


def read_os_version_from_tar(src_tar: Path) -> str:
    """Extract live/filesystem.squashfs from an OS update tar and read stickllm.json version."""
    with tempfile.TemporaryDirectory(prefix="stickllm-ver2-tar-") as tmp:
        slot = Path(tmp) / "slot"
        extract_slot_tar(Path(src_tar), slot)
        return read_squash_os_version(slot / "live" / "filesystem.squashfs")


def require_version_matches_os(
    *,
    version: str,
    existing_tar: Path | None = None,
    slot_dir: Path | None = None,
    allow_relabel: bool = False,
) -> str:
    """ISS-231 / VER2: refuse signing when label ≠ squash OS version unless allow_relabel."""
    updater.version_tuple(version)
    if allow_relabel:
        return ""  # lab opt-in: skip squash compare (SM1-style retarget)
    if existing_tar is not None:
        os_ver = read_os_version_from_tar(existing_tar)
    elif slot_dir is not None:
        os_ver = read_squash_os_version(Path(slot_dir) / "live" / "filesystem.squashfs")
    else:
        raise ValueError("need existing_tar or slot_dir for VER2 check")
    if not os_ver:
        raise VersionMismatch("squash stickllm.json has no version field")
    if os_ver != version:
        raise VersionMismatch(
            f"label {version} does not match OS content version {os_ver} "
            f"(refuse unless --allow-relabel / allow_relabel for lab only)"
        )
    return os_ver


def write_slot_tar(slot_dir: Path, version: str, tar_path: Path) -> None:
    """Rewrite SLOT-MANIFEST for ``version`` (re-hash live/*) and pack the OS update tar."""
    write_slot_manifest(slot_dir, version)
    tar_path.parent.mkdir(parents=True, exist_ok=True)
    if tar_path.exists():
        tar_path.unlink()
    with tarfile.open(tar_path, "w") as tar:
        tar.add(slot_dir / "SLOT-MANIFEST", arcname="SLOT-MANIFEST")
        for rel in updater.SLOT_FILES:
            tar.add(slot_dir / rel, arcname=rel)


def extract_slot_tar(src_tar: Path, dest_dir: Path) -> None:
    """Extract only SLOT-MANIFEST + live/{vmlinuz,initrd.img,filesystem.squashfs}."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(src_tar, "r") as tar:
        members = updater.safe_members(tar)
        tar.extractall(dest_dir, members=members)


def read_build_kind(squash: Path) -> str:
    """'release' or 'lab' (etc/stickllm/build-kind written by the bake)."""
    return read_squash_file(squash, "etc/stickllm/build-kind").decode("utf-8").strip()


def _bake_hashes(version: str) -> dict:
    path = ROOT / "checksums" / f"v{version}.sha256"
    if not path.is_file():
        raise BakeMismatch(f"{path} not found: sign only a baked version whose checksums are committed")
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2:
            out[parts[1].lstrip("*")] = parts[0].lower()
    return out


def prepare_slot_from_bake(bake_dir: Path, version: str) -> tuple[dict, list[str]]:
    """Release slot = live/* of the baked ISO, and it must equal OS-A of the flashed IMG.

    ``bake_dir`` holds StickLLM-v<ver>.img and StickLLM-v<ver>-ab-source.iso. Both must match
    checksums/v<ver>.sha256. live/{vmlinuz,initrd.img,filesystem.squashfs} are extracted from the
    ISO into <bake_dir>/update-slot; SLOT-MANIFEST is read from the IMG's STICKLLM-OSA partition
    and every slot file hash plus the version must match it. Returns (OS-A manifest, check lines).
    """
    bake_dir = Path(bake_dir)
    iso = bake_dir / f"StickLLM-v{version}-ab-source.iso"
    img = bake_dir / f"StickLLM-v{version}.img"
    want = _bake_hashes(version)
    lines = []
    for f in (iso, img):
        if not f.is_file():
            raise BakeMismatch(f"missing bake artifact {f}")
        if want.get(f.name) != _sha256_file(f):
            raise BakeMismatch(f"{f.name} does not match checksums/v{version}.sha256")
        lines.append(f"PASS  {f.name} matches checksums/v{version}.sha256")
    seven = _seven_zip()
    if not seven:
        raise RuntimeError("7-Zip is required to read the ISO and the IMG's OS-A partition")
    slot = bake_dir / "update-slot"
    subprocess.run([seven, "e", "-y", f"-o{slot / 'live'}", str(iso),
                    "live/vmlinuz", "live/initrd.img", "live/filesystem.squashfs"],
                   capture_output=True, text=True, check=False)
    with tempfile.TemporaryDirectory(prefix="osa-", dir=str(bake_dir)) as tmp:
        subprocess.run([seven, "e", "-y", f"-o{tmp}", str(img), "*STICKLLM-OSA.img"],
                       capture_output=True, text=True, check=False)
        parts = list(Path(tmp).glob("*STICKLLM-OSA.img"))
        if len(parts) != 1:
            raise BakeMismatch("could not read the STICKLLM-OSA partition from the IMG")
        subprocess.run([seven, "e", "-y", f"-o{tmp}", str(parts[0]), "SLOT-MANIFEST"],
                       capture_output=True, text=True, check=False)
        man = Path(tmp) / "SLOT-MANIFEST"
        if not man.is_file():
            raise BakeMismatch("the IMG's OS-A partition has no SLOT-MANIFEST")
        osa = json.loads(man.read_text(encoding="utf-8"))
    if str(osa.get("version")) != version:
        raise BakeMismatch(f"the IMG's OS-A is version {osa.get('version')}, not {version}")
    for rel in updater.SLOT_FILES:
        got = _sha256_file(slot / rel) if (slot / rel).is_file() else "missing"
        if got != (osa.get("files") or {}).get(rel):
            raise BakeMismatch(f"slot {rel} from the ISO is not the file in the IMG's OS-A partition")
    (bake_dir / "IMG-OSA-SLOT-MANIFEST.json").write_text(json.dumps(osa, indent=2) + "\n", encoding="utf-8")
    lines.append(f"PASS  slot from the ISO equals OS-A of the IMG (SLOT-MANIFEST {version})")
    return osa, lines


def verify_bundle(
    bundle_dir: Path,
    version: str,
    url: str,
    signer: dict,
    min_from: str,
    osa: dict | None = None,
    known_pubkeys: list[Path] | None = None,
) -> tuple[bool, list[str]]:
    """Post-signing check, done the way a stick does it, plus negative checks.

    ``signer`` is the public key document sticks trust (the image key, or the old key for a
    hand-over). Returns (all passed, PASS/FAIL lines).
    """
    bundle_dir = Path(bundle_dir)
    lines: list[str] = []

    def check(name: str, ok: bool) -> None:
        lines.append(f"{'PASS' if ok else 'FAIL'}  {name}")

    doc = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    tar_path = bundle_dir / f"StickLLM-os-{version}.tar"
    pub = base64.b64decode(signer["public_key"])
    try:
        payload = updater.verify_manifest(doc, pub)
        check(f"signature verifies with {signer.get('key_id', '?')} (the key sticks trust)", True)
    except updater.ManifestError:
        check(f"signature verifies with {signer.get('key_id', '?')} (the key sticks trust)", False)
        return False, lines
    check(f"version is {version}", payload["version"] == version)
    check("url is " + url, payload["os_image_url"] == url)
    check(f"min version to update from is {min_from}", payload["min_version_to_update_from"] == min_from)
    check("tar size and sha256 match the signed payload",
          tar_path.stat().st_size == payload["os_image_bytes"]
          and _sha256_file(tar_path) == payload["os_image_sha256"])
    check(f"offered to a {min_from} stick", updater.evaluate(payload, min_from)["result"] == "available")
    check(f"not offered again to a {version} stick", updater.evaluate(payload, version)["result"] == "current")
    with tarfile.open(tar_path) as tar, tempfile.TemporaryDirectory(prefix="verify-", dir=str(bundle_dir)) as tmp:
        try:
            tar.extractall(tmp, members=updater.safe_members(tar))
            slot_doc = updater.verify_tree(Path(tmp), version)
            check("tar passes the stick's SLOT-MANIFEST read-back check", True)
            if osa is not None:
                check("tar slot files equal OS-A of the flashed IMG", slot_doc["files"] == osa.get("files"))
        except updater.UpdateError:
            check("tar passes the stick's SLOT-MANIFEST read-back check", False)
    forged = json.loads(json.dumps(doc))
    forged["payload"]["version"] = "999.0.0"
    try:
        updater.verify_manifest(forged, pub)
        check("tampered manifest is rejected", False)
    except updater.ManifestError:
        check("tampered manifest is rejected", True)
    for other in known_pubkeys if known_pubkeys is not None else sorted((ROOT / "docs").glob("update-pubkey.*.json")):
        od = json.loads(Path(other).read_text(encoding="utf-8"))
        if od.get("public_key") == signer.get("public_key"):
            continue
        try:
            updater.verify_manifest(doc, base64.b64decode(od["public_key"]))
            check(f"{od.get('key_id')} key does not accept it", False)
        except updater.ManifestError:
            check(f"{od.get('key_id')} key does not accept it", True)
    return not any(line.startswith("FAIL") for line in lines), lines


def retarget_existing_tar(src_tar: Path, version: str, out_dir: Path) -> Path:
    """Copy OS bits from an existing update tar, rewrite SLOT-MANIFEST to ``version``, re-tar.

    Used when bumping the advertised version without changing squashfs/kernel content.
    Returns the path to ``StickLLM-os-<version>.tar`` under ``out_dir``.
    """
    src_tar = Path(src_tar)
    out_dir = Path(out_dir)
    if not src_tar.is_file():
        raise FileNotFoundError(f"existing tar not found: {src_tar}")
    updater.version_tuple(version)
    out_dir.mkdir(parents=True, exist_ok=True)
    tar_path = out_dir / f"StickLLM-os-{version}.tar"
    with tempfile.TemporaryDirectory(prefix="stickllm-retarget-") as tmp:
        slot = Path(tmp) / "slot"
        extract_slot_tar(src_tar, slot)
        for rel in updater.SLOT_FILES:
            if not (slot / rel).is_file():
                raise FileNotFoundError(f"existing tar missing {rel}")
        # If dest is the same path as src, write to a sibling then replace.
        tmp_tar = Path(tmp) / "out.tar"
        write_slot_tar(slot, version, tmp_tar)
        if tar_path.resolve() == src_tar.resolve():
            shutil.move(str(tmp_tar), str(tar_path))
        else:
            shutil.copy2(tmp_tar, tar_path)
    return tar_path


def build(
    slot_dir: Path,
    version: str,
    url: str,
    seed: bytes,
    out_dir: Path,
    min_from: str,
    notes: str = "",
    *,
    allow_relabel: bool = False,
    handover_pubkey: Path | None = None,
) -> dict:
    require_version_matches_os(version=version, slot_dir=Path(slot_dir), allow_relabel=allow_relabel)
    if not allow_relabel:
        require_seed_matches_image(seed, slot_dir=Path(slot_dir), handover_pubkey=handover_pubkey)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tar_path = out_dir / f"StickLLM-os-{version}.tar"
    write_slot_tar(Path(slot_dir), version, tar_path)
    return _sign_tar(tar_path, version, url, seed, out_dir, min_from, notes)


def build_from_existing_tar(
    src_tar: Path,
    version: str,
    url: str,
    seed: bytes,
    out_dir: Path,
    min_from: str,
    notes: str = "",
    *,
    allow_relabel: bool = False,
    handover_pubkey: Path | None = None,
) -> dict:
    """Resign/retarget an existing OS update tar so SLOT-MANIFEST matches ``version``."""
    require_version_matches_os(version=version, existing_tar=Path(src_tar), allow_relabel=allow_relabel)
    if not allow_relabel:
        require_seed_matches_image(seed, existing_tar=Path(src_tar), handover_pubkey=handover_pubkey)
    out_dir = Path(out_dir)
    tar_path = retarget_existing_tar(src_tar, version, out_dir)
    return _sign_tar(tar_path, version, url, seed, out_dir, min_from, notes)


def _sign_tar(
    tar_path: Path,
    version: str,
    url: str,
    seed: bytes,
    out_dir: Path,
    min_from: str,
    notes: str,
) -> dict:
    digest = _sha256_file(tar_path)
    payload = {
        "version": version,
        "os_image_url": url,
        "os_image_sha256": digest,
        "os_image_bytes": tar_path.stat().st_size,
        "min_version_to_update_from": min_from,
        "data_format": 1,
    }
    if notes:
        payload["notes"] = notes
    doc = updater.sign_manifest(payload, seed)
    (out_dir / "manifest.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--slot-dir", default="", help="slot directory with live/*")
    src.add_argument(
        "--existing-tar",
        default="",
        help="existing StickLLM-os-*.tar to retarget (rewrites SLOT-MANIFEST + re-tars)",
    )
    ap.add_argument("--version", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--seed-file", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--min-from", default=MIN_FROM_DEFAULT)
    ap.add_argument("--notes", default="")
    ap.add_argument(
        "--allow-relabel",
        action="store_true",
        help="lab only: skip the squash version (VER2) and image-key checks",
    )
    ap.add_argument("--handover-pubkey", default="", help="key hand-over only: public key of the old signer")
    a = ap.parse_args()
    handover = Path(a.handover_pubkey) if a.handover_pubkey else None
    seed = Path(a.seed_file).read_bytes()
    if len(seed) != 32:
        print("seed file must hold exactly 32 bytes", file=sys.stderr)
        return 2
    try:
        if a.existing_tar:
            doc = build_from_existing_tar(
                Path(a.existing_tar),
                a.version,
                a.url,
                seed,
                Path(a.out_dir),
                a.min_from,
                a.notes,
                allow_relabel=a.allow_relabel,
                handover_pubkey=handover,
            )
        else:
            doc = build(
                Path(a.slot_dir),
                a.version,
                a.url,
                seed,
                Path(a.out_dir),
                a.min_from,
                a.notes,
                allow_relabel=a.allow_relabel,
                handover_pubkey=handover,
            )
    except VersionMismatch as exc:
        print(f"VER2 refuse: {exc}", file=sys.stderr)
        return 3
    except SignerMismatch as exc:
        print(f"KEY refuse: {exc}", file=sys.stderr)
        return 4
    print(json.dumps(doc["payload"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
