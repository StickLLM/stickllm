#!/usr/bin/env python3
r"""ISS-312 / PROMO1: promote a hardware-tested lab image to the production update key (no rebake).

  promote-to-prod.py promote --lab-dir DIR --version X.Y.Z --lab-sums FILE \
      --prod-pubkey docs/update-pubkey.prod-2026-12.json --target-kind release --out-dir NEW_DIR \
      [--lab-signed-manifest FILE] [--prod-signed-manifest FILE] [--dry-run]
  promote-to-prod.py verify --out-dir DIR      re-hash the promoted ISO/IMG against the proof (read-only)
  promote-to-prod.py tools-image               one-time: build the offline tools image (needs network)

DIR holds the tested lab bake: StickLLM-vX.Y.Z.img and StickLLM-vX.Y.Z-ab-source.iso, and FILE
records their sha256 (the bytes that were flashed and tested). NEW_DIR receives a bake folder of the
same shape that Update Admin signs from, plus SHA256SUMS, PROMOTE-PROOF.json and PROMOTE-DIFF.txt.

Only update-pubkey.json (and for --target-kind release the build-kind label, the
release-no-maintenance-ssh marker, and removal of etc/stickllm/break-glass-enabled) change.
Anything else differing refuses the promotion.
This script never signs, uploads, tags or reads a signing seed; signing stays in Update Admin
(docs/UPDATE-SHIP.md). Runbook: docs/UPDATE-SIGNING-KEY.md section 8.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import promote_image_tool as P  # noqa: E402
import stickllm_updater as updater  # noqa: E402

# Public fingerprints Nink recorded for production keys (docs/UPDATE-SIGNING-KEY.md table).
RECORDED_PROD_FINGERPRINTS = {"prod-2026-12": "FFD9:3FE5:8FCC:C043:F3CA:7D99:A238:5452"}
TOOLS_IMAGE = "stickllm-promote-tools:1"
DOCKERFILE = ROOT / "scripts" / "lib" / "promote-tools.Dockerfile"
WORK_VOLUME = "stickllm-promote-work"
PROOF = "PROMOTE-PROOF.json"


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


release_key = _load("check_release_key", "scripts/check-release-key.py")
build_kind = _load("check_build_kind", "scripts/check-build-kind.py")
bundle = _load("make_update_bundle", "scripts/make-update-bundle.py")


def names(version: str) -> tuple[str, str]:
    return f"StickLLM-v{version}-ab-source.iso", f"StickLLM-v{version}.img"


def refuse_cloud(*paths: Path) -> None:
    for p in paths:
        if p is not None and "onedrive" in str(p).lower():
            raise P.PromoteError(f"{p} is on OneDrive; use a local disk")


def read_sums(path: Path) -> dict[str, str]:
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            out[parts[1].lstrip("*")] = parts[0].lower()
    return out


def check_prod_pubkey(path: Path, staged_dir: Path | None = None) -> tuple[dict, bytes, list[str]]:
    """Public key file -> (record, bytes for the image, PASS lines). Refuses anything not the recorded prod key."""
    text = Path(path).read_text(encoding="utf-8")
    doc = P.parse_pubkey(text, Path(path).name)
    if P.is_lab_key(doc):
        raise P.PromoteError(f"{Path(path).name} is the lab key {doc['key_id']}")
    fp = P.fingerprint(doc["public_key"])
    want = RECORDED_PROD_FINGERPRINTS.get(doc["key_id"])
    if want is None:
        raise P.PromoteError(f"no recorded fingerprint for key id {doc['key_id']}")
    if fp != want:
        raise P.PromoteError(f"{doc['key_id']} fingerprint {fp} is not the recorded {want}")
    sdir = staged_dir if staged_dir is not None else ROOT / "docs"
    staged = [json.loads(s.read_text(encoding="utf-8")) for s in sorted(sdir.glob(release_key.STAGED_GLOB))]
    if not any(s.get("key_id") == doc["key_id"] and s.get("public_key") == doc["public_key"] for s in staged):
        raise P.PromoteError(f"{doc['key_id']} is not the staged docs/update-pubkey.prod-*.json")
    return doc, P.normalized_key_bytes(text), [
        f"PASS  production key {doc['key_id']} fingerprint {fp} = recorded, = staged docs file, public half only"]


def check_input_hashes(lab_dir: Path, version: str, sums: dict[str, str]) -> tuple[dict, list[str]]:
    hashes, lines = {}, []
    for name in names(version):
        f = Path(lab_dir) / name
        if not f.is_file():
            raise P.PromoteError(f"missing lab artifact {f}")
        if name not in sums:
            raise P.PromoteError(f"the lab sha256 file does not list {name}")
        got = P.sha256_file(f)
        if got != sums[name]:
            raise P.PromoteError(f"{name} sha256 {got} is not the tested {sums[name]}")
        hashes[name] = got
        lines.append(f"PASS  lab {name} = tested sha256 {got}")
    return hashes, lines


def squash_from_iso(iso: Path, dest: Path) -> Path:
    sq = build_kind._extract(iso, "live/filesystem.squashfs", dest)
    if sq is None:
        raise P.PromoteError(f"{iso.name}: could not extract live/filesystem.squashfs")
    return sq


def squash_facts(squash: Path, keep_key: Path | None = None) -> dict:
    """Key, build kind, release marker and version stamp, read straight from a squashfs (7-Zip)."""
    key_text = bundle.read_squash_file(squash, P.PUBKEY_REL).decode("utf-8")
    if keep_key is not None:
        keep_key.write_text(key_text, encoding="utf-8")
    try:
        kind = bundle.read_squash_file(squash, P.KIND_REL).decode("utf-8")
    except FileNotFoundError:
        kind = None
    try:
        bundle.read_squash_file(squash, P.MARKER_REL)
        marker = True
    except FileNotFoundError:
        marker = False
    stamp = json.loads(bundle.read_squash_file(squash, P.VERSION_REL).decode("utf-8"))
    return {"key": P.parse_pubkey(key_text, P.PUBKEY_REL), "kind": kind, "marker": marker,
            "version": str(stamp.get("version", "")), "commit": str(stamp.get("commit", "")),
            "build_time": str(stamp.get("build_time", ""))}


def lab_fact_problems(facts: dict, version: str) -> list[str]:
    bad = []
    if not P.is_lab_key(facts["key"]):
        bad.append(f"lab image already trusts {facts['key']['key_id']}; nothing to promote")
    bad += build_kind.verdict(facts["kind"], facts["marker"], "lab")
    if facts["version"] != version:
        bad.append(f"lab image is version {facts['version'] or '?'}, not {version}")
    if not facts["commit"]:
        bad.append("lab image has no stamped commit (opt/stickllm/ui/stickllm.json)")
    return bad


def docker_command(lab_dir: Path, out_dir: Path, version: str, target_kind: str, run_id: str) -> list[str]:
    iso, img = names(version)
    return ["docker", "run", "--rm", "--network", "none", "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-v", f"{lab_dir}:/in:ro", "-v", f"{ROOT}:/stickllm:ro", "-v", f"{out_dir}:/out",
            "-v", f"{WORK_VOLUME}:/work", TOOLS_IMAGE,
            "python3", "/stickllm/scripts/lib/promote_image_tool.py", "container-run",
            "--lab-iso", f"/in/{iso}", "--lab-img", f"/in/{img}",
            "--prod-pubkey", "/out/proof/prod-update-pubkey.json", "--target-kind", target_kind,
            "--version", version, "--out", "/out", "--work", f"/work/{run_id}"]


def _json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def file_sha(man: dict, rel: str) -> str | None:
    """sha256 of rel in a manifest, following relative symlinks (live-build ISOs may link live/vmlinuz)."""
    for _ in range(8):
        ent = man.get(rel) or {}
        if ent.get("type") != "symlink":
            return ent.get("sha256")
        target = ent.get("target", "")
        if target.startswith("/"):
            return None
        rel = os.path.normpath(os.path.join(os.path.dirname(rel), target)).replace("\\", "/")
    return None


def proof_gates(proof: Path, target_kind: str, key_bytes: bytes) -> tuple[list[str], dict, list[str]]:
    """Every file-level gate, from the manifests the container wrote. Returns (problems, diffs, PASS lines)."""
    problems, diffs, lines = [], {}, []
    lab_man = _json(proof / "squash-lab.manifest.json")
    lab_had_bg = P.BG_FLAG_REL in lab_man
    allowed = P.allowed_squash(target_kind, lab_had_bg_flag=lab_had_bg)

    d = P.diff_manifests(lab_man, _json(proof / "squash-promoted.manifest.json"))
    diffs["squashfs"] = d
    bad = P.gate(d, allowed, "squashfs")
    problems += bad
    if not bad:
        lines.append(f"PASS  squashfs files: only {', '.join(sorted(allowed))} differ "
                     "(content, mode, owner, mtime, xattrs of every other entry identical)"
                     + ("; break-glass-enabled removed" if lab_had_bg else
                        "; no break-glass-enabled in lab (pre-0.8.28)"))
    d = P.listing_diffs((proof / "squash-lab.lln.txt").read_text(encoding="utf-8"),
                        (proof / "squash-promoted.lln.txt").read_text(encoding="utf-8"))
    diffs["squashfs_listing"] = d
    bad = P.gate(d, P.listing_rules(allowed), "squashfs listing")
    problems += bad
    if not bad:
        lines.append("PASS  unsquashfs -lln listing: same entries, only the allowed ones differ")

    prom = _json(proof / "squash-promoted.manifest.json")
    if (prom.get(P.PUBKEY_REL) or {}).get("sha256") != hashlib.sha256(key_bytes).hexdigest():
        problems.append("promoted update-pubkey.json is not the production key file")
    if target_kind == "release":
        if (prom.get(P.KIND_REL) or {}).get("sha256") != hashlib.sha256(b"release\n").hexdigest():
            problems.append("promoted build-kind is not 'release'")
        m, k = prom.get(P.MARKER_REL) or {}, prom.get(P.KIND_REL) or {}
        # The bake writes both files the same way (build-kind, then ": >" for the marker).
        if m.get("type") != "file" or m.get("size") != 0 or \
                [m.get(x) for x in ("mode", "uid", "gid")] != [k.get(x) for x in ("mode", "uid", "gid")]:
            problems.append("release-no-maintenance-ssh marker is not an empty file with build-kind's mode/owner")

    s = _json(proof / "container-summary.json")
    added = sum(1 for _p, (k, _f) in allowed.items() if k == "added")
    bad = P.compare_superblocks(s["squashfs_lab"], s["squashfs_promoted"], added)
    problems += bad
    if not bad:
        lines.append(f"PASS  squashfs repacked with the lab options: {' '.join(s['mksquashfs_args'])}")
    if s.get("initrd_key_files"):
        problems.append(f"initrd carries the update key: {s['initrd_key_files']}")
    else:
        lines.append("PASS  initrd does not carry the update key (left byte-identical)")

    lists = s.get("iso_changed_lists") or []
    iso_lab, iso_new = _json(proof / "iso-lab.manifest.json"), _json(proof / "iso-promoted.manifest.json")
    d = P.diff_manifests(iso_lab, iso_new)
    diffs["iso"] = d
    bad, boot_changed = [], []
    for x in (x for x in d if x["path"] in P.ISO_BOOT_FILES):
        boot_changed.append(x["path"])
        if x["kind"] != "changed" or set(x["fields"]) - {"sha256"}:
            bad.append(f"ISO: {x['path']} {x['kind']} {x['fields']}; only its LBA bytes may change")
            continue
        old, new = (proof / "iso-boot" / f"{t}.{Path(x['path']).name}" for t in ("lab", "promoted"))
        if not (old.is_file() and new.is_file()):
            bad.append(f"ISO: {x['path']} changed but proof/iso-boot has no copies to check")
            continue
        bad += P.boot_file_problems(x["path"], old.read_bytes(), new.read_bytes())
    bad += P.gate([x for x in d if x["path"] not in P.ISO_BOOT_FILES], P.allowed_iso(lists), "ISO")
    for name in lists:
        bad += P.checksum_list_problems((proof / "iso-lists" / f"lab.{name}").read_text(encoding="utf-8"),
                                        (proof / "iso-lists" / f"promoted.{name}").read_text(encoding="utf-8"),
                                        P.ISO_SQUASH_REL, name)
    problems += bad
    if not bad:
        lines.append("PASS  ISO files: only live/filesystem.squashfs" + (f" and {', '.join(lists)}" if lists else "")
                     + " differ" + (f"; {', '.join(boot_changed)} differ only in LBA fields" if boot_changed else ""))

    st = [proof / f"iso-{t}.structure.txt" for t in ("lab", "promoted")]
    if all(p.is_file() for p in st):
        s_lab, s_new = (P.parse_iso_structure(p.read_text(encoding="utf-8")) for p in st)
        bad = P.iso_structure_problems(s_lab, s_new)
    else:
        bad = ["ISO structure: proof/iso-lab.structure.txt or iso-promoted.structure.txt missing"]
    diffs["iso_structure"] = bad
    problems += bad
    if not bad:
        lines.append(f"PASS  ISO structure unchanged: {' '.join(s_new['offers'])}, session start "
                     f"{s_new['sessions']}, GPT GUIDs, EFI partition at {s_new['efi_start']}")

    osa_lab, osa_new = _json(proof / "osa-lab.manifest.json"), _json(proof / "osa-promoted.manifest.json")
    d = P.diff_manifests(osa_lab, osa_new)
    diffs["osa"] = d
    bad = P.gate(d, P.allowed_osa(), "IMG OS-A")
    problems += bad
    if not bad:
        lines.append("PASS  IMG OS-A files: only live/filesystem.squashfs and SLOT-MANIFEST differ")

    slot_lab, slot_new = _json(proof / "osa-lab.SLOT-MANIFEST"), _json(proof / "osa-promoted.SLOT-MANIFEST")
    lab_iso_files = {r: file_sha(iso_lab, r) for r in P.SLOT_FILES}
    new_iso_files = {r: file_sha(iso_new, r) for r in P.SLOT_FILES}
    sq_lab, sq_new = lab_iso_files[P.ISO_SQUASH_REL], new_iso_files[P.ISO_SQUASH_REL]
    bad = []
    if slot_lab.get("files") != lab_iso_files:
        bad.append("lab input: ISO live/* is not the IMG's OS-A (the lab ISO and IMG are not one bake)")
    if slot_new.get("files") != new_iso_files:
        bad.append("promoted: ISO live/* is not the IMG's OS-A SLOT-MANIFEST (Update Admin slot guard would fail)")
    if slot_new.get("version") != slot_lab.get("version"):
        bad.append("promoted SLOT-MANIFEST version differs from the lab one")
    if (osa_new.get(P.ISO_SQUASH_REL) or {}).get("sha256") != sq_new:
        bad.append("IMG OS-A squashfs is not the ISO squashfs")
    for r in ("live/vmlinuz", "live/initrd.img"):
        if lab_iso_files.get(r) != new_iso_files.get(r):
            bad.append(f"{r} changed")
    problems += bad
    if not bad:
        lines.append(f"PASS  slot: ISO live/* = IMG OS-A SLOT-MANIFEST {slot_new.get('version')}; "
                     "vmlinuz and initrd.img byte-identical to the lab image")
    o, op = s["osa"], s.get("osa_promoted") or {}
    if (op.get("uuid"), op.get("label")) != (o["uuid"], o["label"]):
        problems.append("promoted OS-A filesystem UUID/label differ from the lab one")
    diffs["_squashfs_sha256"] = {"lab": sq_lab, "promoted": sq_new}
    return problems, diffs, lines


def trust_selftest(image_key: dict, lab_signed: Path | None = None, prod_signed: Path | None = None,
                   docs: Path | None = None) -> tuple[list[str], list[str]]:
    """Offline accept/reject checks with public material only (no seed is read)."""
    docs = docs if docs is not None else ROOT / "docs"
    problems, lines = [], []
    stranger = bytearray(os.urandom(32))
    try:
        payload = {"version": "999.0.0", "os_image_url": "https://example.invalid/x.tar", "os_image_sha256": "0" * 64,
                   "os_image_bytes": 1, "min_version_to_update_from": bundle.MIN_FROM_DEFAULT, "data_format": 1}
        forged = updater.sign_manifest(payload, bytes(stranger))
        stranger_pub = updater.ed25519.public_key(bytes(stranger))
    finally:
        stranger[:] = b"\0" * 32
    if not _verifies(forged, {"public_key": base64.b64encode(stranger_pub).decode()}):
        problems.append("trust self-test is broken: the throwaway manifest does not verify with its own key")
    elif _verifies(forged, image_key):
        problems.append("a manifest signed by a throwaway key verified with the promoted image key")
    else:
        lines.append("PASS  a manifest signed by any other key is rejected by the promoted image key")
    for f in sorted(docs.glob("update-pubkey.lab-*.json")):
        if _json(f).get("public_key") == image_key["public_key"]:
            problems.append(f"promoted image key equals the lab key in {f.name}")
    for path, signer_glob, expect in ((lab_signed, "update-pubkey.lab-*.json", False),
                                      (prod_signed, "update-pubkey.prod-*.json", True)):
        if path is None:
            continue
        doc = _json(path)
        signer = next((_json(k) for k in sorted(docs.glob(signer_glob))
                       if _verifies(doc, _json(k))), None)
        if signer is None:
            problems.append(f"{Path(path).name} does not verify with any {signer_glob} (not the manifest it claims)")
            continue
        ok = _verifies(doc, image_key)
        label = "lab-signed" if not expect else "prod-signed"
        if ok == expect:
            lines.append(f"PASS  {label} manifest {Path(path).name} ({signer['key_id']}) "
                         f"{'accepted' if ok else 'rejected'} by the promoted image key")
        else:
            problems.append(f"{label} manifest {Path(path).name} was {'accepted' if ok else 'rejected'}")
    return problems, lines


def _verifies(doc: dict, key: dict) -> bool:
    try:
        updater.verify_manifest(doc, base64.b64decode(key["public_key"]))
        return True
    except updater.ManifestError:
        return False


def promoted_squash_gates(out_iso: Path, tmp: Path, target_kind: str, lab_facts: dict,
                          summary: dict) -> tuple[list[str], list[str], dict]:
    """Independent host read of the promoted ISO's squashfs: superblock, key, kind label, stamp, release gates."""
    problems, lines = [], []
    sq = squash_from_iso(out_iso, tmp / "promoted-sq")
    sb = P.read_squashfs_superblock(sq)
    for k in ("compressor", "block_size", "flags", "comp_opts", "mkfs_time", "inodes", "xattr_ids"):
        if sb.get(k) != summary["squashfs_promoted"].get(k):
            problems.append(f"host superblock read differs from the container's ({k})")
    keyfile = tmp / "promoted-update-pubkey.json"
    facts = squash_facts(sq, keep_key=keyfile)
    code, msgs = release_key.check(target_kind, False, keyfile, ROOT / "docs")
    if code != 0:
        problems += msgs
    else:
        lines.append(f"PASS  check-release-key.py ({target_kind}) on the promoted image: {msgs[0]}")
    bad = build_kind.verdict(facts["kind"], facts["marker"], target_kind)
    problems += bad
    if not bad:
        lines.append(f"PASS  check-build-kind.py --expect {target_kind} on the promoted image")
    stamp = [f"stickllm.json {k} changed: {lab_facts[k]} -> {facts[k]}"
             for k in ("version", "commit", "build_time") if facts[k] != lab_facts[k]]
    problems += stamp
    if not stamp:
        lines.append(f"PASS  version stamp unchanged: {facts['version']} commit {facts['commit']}")
    return problems, lines, facts


def tool_commit() -> str:
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
        dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--", "scripts"],
                               capture_output=True, text=True).stdout.strip()
        return r.stdout.strip() + ("-dirty" if dirty else "")
    except OSError:
        return "unknown"


def next_steps(version: str, out_dir: Path, commit: str) -> list[str]:
    return [
        f"Commit SHA256SUMS from {out_dir} as the NEW file checksums/v{version}.sha256 on main (never edit an existing one).",
        f"Update Admin (docs/UPDATE-SHIP.md): bake folder {out_dir}, version {version}; it re-checks hashes, slot, "
        "build kind and the key guard, signs with the prod seed, verifies (prod-signed accepted, lab key rejected).",
        "Run the lab update test (lab test stick) and get Nink's go before stable.",
        f"Tag v{version} only per docs/RELEASE.md tag rule, on the stamped commit {commit} (unchanged by promotion).",
        "Downloads: scripts/publish-downloads.py uploads the ISO and checksum files only; the IMG is never uploaded.",
    ]


def promote(a: argparse.Namespace) -> int:
    lab_dir, out_dir = Path(a.lab_dir).resolve(), Path(a.out_dir).resolve()
    refuse_cloud(lab_dir, out_dir, Path(a.lab_sums), Path(a.prod_pubkey))
    if out_dir.exists():
        raise P.PromoteError(f"{out_dir} already exists; promote never writes over an existing folder")
    if (ROOT / "checksums" / f"v{a.version}.sha256").exists():
        raise P.PromoteError(f"checksums/v{a.version}.sha256 already exists; that version is recorded and immutable")
    updater.version_tuple(a.version)
    iso_name = names(a.version)[0]
    prod_doc, key_bytes, lines = check_prod_pubkey(Path(a.prod_pubkey))
    lab_hashes, passed = check_input_hashes(lab_dir, a.version, read_sums(Path(a.lab_sums)))
    lines += passed
    with tempfile.TemporaryDirectory(prefix="promote-lab-", dir=a.host_tmp or None) as tmp:
        lab_facts = squash_facts(squash_from_iso(lab_dir / iso_name, Path(tmp)))
    bad = lab_fact_problems(lab_facts, a.version)
    if bad:
        raise P.PromoteError("; ".join(bad))
    lines.append(f"PASS  lab image: key {lab_facts['key']['key_id']}, build kind lab, version {a.version}, "
                 f"stamped commit {lab_facts['commit']}")
    run_id = f"promote-{a.version}-{dt.datetime.now():%Y%m%d-%H%M%S}"
    cmd = docker_command(lab_dir, out_dir, a.version, a.target_kind, run_id)
    print("\n".join(lines))
    if a.dry_run:
        print("DRY RUN: inputs pass; nothing written. Container step would run:\n  " + " ".join(cmd))
        return 0
    if subprocess.run(["docker", "image", "inspect", TOOLS_IMAGE], capture_output=True).returncode != 0:
        raise P.PromoteError(f"docker image {TOOLS_IMAGE} not found; run 'promote-to-prod.py tools-image' once")
    (out_dir / "proof").mkdir(parents=True)
    (out_dir / "proof" / "prod-update-pubkey.json").write_bytes(key_bytes)
    print("Container step (offline, --network none) …", flush=True)
    if subprocess.run(cmd).returncode != 0:
        raise P.PromoteError(f"container step failed; partial output left in {out_dir} for inspection (not usable)")
    return finish(a, out_dir, lab_dir, lab_hashes, lab_facts, prod_doc, key_bytes, lines)


def finish(a, out_dir: Path, lab_dir: Path, lab_hashes: dict, lab_facts: dict, prod_doc: dict,
           key_bytes: bytes, lines: list[str]) -> int:
    iso_name, img_name = names(a.version)
    proof = out_dir / "proof"
    summary = _json(proof / "container-summary.json")
    problems, diffs, passed = proof_gates(proof, a.target_kind, key_bytes)
    lines += passed
    o = summary["osa"]
    out_osa = P.find_osa(out_dir / img_name)
    if (out_osa["offset"], out_osa["size"], out_osa["ext4"]["uuid"]) != (o["offset"], o["size"], o["uuid"]):
        problems.append("promoted IMG OS-A partition offset/size/UUID differ from the lab IMG")
    bad = P.compare_outside(lab_dir / img_name, out_dir / img_name, o["offset"], o["size"])
    problems += bad
    if not bad:
        lines.append(f"PASS  IMG byte-identical outside OS-A (GPT, boot, OS-B, settings, Data); "
                     f"OS-A at {o['offset']} size {o['size']} UUID {o['uuid']} kept")
    with tempfile.TemporaryDirectory(prefix="promote-out-", dir=a.host_tmp or None) as tmp:
        bad, passed, facts = promoted_squash_gates(out_dir / iso_name, Path(tmp), a.target_kind, lab_facts, summary)
    problems += bad
    lines += passed
    bad, passed = trust_selftest(facts["key"], Path(a.lab_signed_manifest) if a.lab_signed_manifest else None,
                                 Path(a.prod_signed_manifest) if a.prod_signed_manifest else None)
    problems += bad
    lines += passed
    out_hashes = {n: P.sha256_file(out_dir / n) for n in (img_name, iso_name)}
    diff_lines = []
    for section in ("squashfs", "iso", "osa"):
        diff_lines.append(f"[{section}]")
        diff_lines += P.format_diffs(diffs.get(section, [])) or ["(none)"]
    diff_lines.append("[iso-structure]")
    diff_lines += diffs.get("iso_structure") or ["(none)"]
    (out_dir / "PROMOTE-DIFF.txt").write_text("\n".join(diff_lines) + "\n", encoding="utf-8")
    record = {
        "version": a.version, "target_kind": a.target_kind, "tool_commit": tool_commit(),
        "created": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "lab": {"dir": str(lab_dir), "sha256": lab_hashes, "key_id": lab_facts["key"]["key_id"],
                "fingerprint": P.fingerprint(lab_facts["key"]["public_key"]), "commit": lab_facts["commit"]},
        "promoted": {"dir": str(out_dir), "sha256": out_hashes, "key_id": prod_doc["key_id"],
                     "fingerprint": P.fingerprint(prod_doc["public_key"]), "build_kind": a.target_kind,
                     "commit": facts["commit"]},
        "squashfs_sha256": diffs.get("_squashfs_sha256"), "mksquashfs_args": summary["mksquashfs_args"],
        "osa": o, "tools": summary.get("tools"),
        "diff": {k: v for k, v in diffs.items() if not k.startswith("_")},
        "checks": lines, "problems": problems, "result": "REFUSED" if problems else "PASS",
        "next_steps": next_steps(a.version, out_dir, facts["commit"]),
    }
    (out_dir / PROOF).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print("\n".join(lines))
    if problems:
        print("PROMOTION REFUSED; do not sign or ship these files:", file=sys.stderr)
        for p in problems:
            print(f"FAIL  {p}", file=sys.stderr)
        return 1
    (out_dir / "SHA256SUMS").write_text("".join(f"{h} *{n}\n" for n, h in out_hashes.items()), encoding="utf-8")
    print(f"PROMOTED {a.version} to {prod_doc['key_id']} ({a.target_kind}). Proof: {out_dir / PROOF}")
    for n, h in out_hashes.items():
        print(f"  {h} *{n}")
    print("Next (not done by this script):")
    for i, step in enumerate(record["next_steps"], 1):
        print(f"  {i}. {step}")
    return 0


def verify(a: argparse.Namespace) -> int:
    out_dir = Path(a.out_dir)
    rec = _json(out_dir / PROOF)
    if rec.get("result") != "PASS":
        print(f"FAIL  {PROOF} result is {rec.get('result')}", file=sys.stderr)
        return 1
    bad = 0
    recorded = read_sums(ROOT / "checksums" / f"v{rec['version']}.sha256") if (
        ROOT / "checksums" / f"v{rec['version']}.sha256").is_file() else None
    for name, want in rec["promoted"]["sha256"].items():
        got = P.sha256_file(out_dir / name) if (out_dir / name).is_file() else "missing"
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'}  {name} = promoted sha256 in the proof")
        bad += not ok
        if recorded is not None:
            ok = recorded.get(name) == want
            print(f"{'PASS' if ok else 'FAIL'}  {name} = checksums/v{rec['version']}.sha256")
            bad += not ok
    if recorded is None:
        print(f"NOTE  checksums/v{rec['version']}.sha256 not committed yet")
    return 1 if bad else 0


def tools_image(_a: argparse.Namespace) -> int:
    return subprocess.run(["docker", "build", "-t", TOOLS_IMAGE, "-f", str(DOCKERFILE), str(DOCKERFILE.parent)]).returncode


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("promote")
    p.add_argument("--lab-dir", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--lab-sums", required=True, help="sha256 file listing the tested lab ISO and IMG")
    p.add_argument("--prod-pubkey", required=True, help="the production update-pubkey.json (public half only)")
    p.add_argument("--target-kind", required=True, choices=P.KINDS)
    p.add_argument("--out-dir", required=True, help="new folder (must not exist)")
    p.add_argument("--host-tmp", default="", help="scratch for 7-Zip squashfs reads (local disk, ~10 GB)")
    p.add_argument("--lab-signed-manifest", default="", help="optional lab-signed manifest.json: must be rejected")
    p.add_argument("--prod-signed-manifest", default="", help="optional prod-signed manifest.json: must be accepted")
    p.add_argument("--dry-run", action="store_true", help="check inputs only; write nothing")
    v = sub.add_parser("verify")
    v.add_argument("--out-dir", required=True)
    sub.add_parser("tools-image")
    a = ap.parse_args(argv)
    try:
        return {"promote": promote, "verify": verify, "tools-image": tools_image}[a.cmd](a)
    except (P.PromoteError, updater.UpdateError, ValueError, FileNotFoundError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
