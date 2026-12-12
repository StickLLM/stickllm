#!/usr/bin/env python3
r"""ISS-312 / PROMO1: promote a hardware-tested lab image to the production update key.

Shared by scripts/promote-to-prod.py (host) and the offline tools container it starts:

  python3 promote_image_tool.py container-run --lab-iso F --lab-img F --prod-pubkey F \
      --target-kind release|lab --version X.Y.Z --out DIR --work DIR

The container replaces ONLY usr/local/share/stickllm/update-pubkey.json (and, for a release
target, the build-kind label + release-no-maintenance-ssh marker, and removes the lab-only
etc/stickllm/break-glass-enabled flag) in the lab squashfs, repacks
it with the lab squashfs's own compression options, maps it into a copy of the lab ISO and
rewrites OS-A of a copy of the lab IMG (same offset, size, label and UUID). It writes file
manifests of lab and promoted trees into OUT/proof; the host re-runs every gate from them.

Nothing here signs, uploads, tags or reads a signing seed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "overlay" / "usr" / "local" / "lib"))

from ab_image_tool import SLOT_FILES, sha256_file, write_slot_manifest  # noqa: E402

PUBKEY_REL = "usr/local/share/stickllm/update-pubkey.json"
KIND_REL = "etc/stickllm/build-kind"
MARKER_REL = "etc/stickllm/release-no-maintenance-ssh"
# ISS-318 / BG1: lab-only empty enablement flag; release images must not keep it.
BG_FLAG_REL = "etc/stickllm/break-glass-enabled"
VERSION_REL = "opt/stickllm/ui/stickllm.json"
ISO_SQUASH_REL = "live/filesystem.squashfs"
OSA_LABEL = "STICKLLM-OSA"
KINDS = ("lab", "release")
# live-build checksum lists in the ISO root; only the squashfs line may change.
ISO_CHECKSUM_LISTS = {"md5sum.txt": "md5", "sha1sum.txt": "sha1", "sha256sum.txt": "sha256"}
PUBKEY_FIELDS = {"alg", "key_id", "public_key", "note"}
CONTENT = frozenset({"sha256", "size"})


class PromoteError(RuntimeError):
    pass


# --------------------------------------------------------------------------- keys

def fingerprint(pub_b64: str) -> str:
    h = hashlib.sha256(base64.b64decode(pub_b64)).hexdigest().upper()
    return ":".join(h[i : i + 4] for i in range(0, 32, 4))


def parse_pubkey(text: str, name: str = "public key file") -> dict:
    """An Ed25519 public key record, public half only (anything that looks private is refused)."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise PromoteError(f"{name} is not JSON: {exc}") from None
    if not isinstance(doc, dict):
        raise PromoteError(f"{name} is not a key record")
    extra = sorted(set(doc) - PUBKEY_FIELDS)
    if extra:
        raise PromoteError(f"{name} has unexpected field(s) {extra}; promote takes the public update-pubkey.json only")
    if doc.get("alg") != "ed25519" or not doc.get("key_id") or not doc.get("public_key"):
        raise PromoteError(f"{name} is not an ed25519 key record")
    try:
        raw = base64.b64decode(doc["public_key"], validate=True)
    except ValueError:
        raise PromoteError(f"{name} public_key is not base64") from None
    if len(raw) != 32:
        raise PromoteError(f"{name} public_key is not 32 bytes")
    return doc


def is_lab_key(doc: dict) -> bool:
    return str(doc.get("key_id", "")).lower().startswith("lab")


def normalized_key_bytes(text: str) -> bytes:
    """The bytes written into the image: LF line ends, one trailing newline."""
    body = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    return (body + "\n").encode("utf-8")


# --------------------------------------------------------------------------- manifests

def _ftype(mode: int) -> str:
    for test, name in ((stat.S_ISDIR, "dir"), (stat.S_ISREG, "file"), (stat.S_ISLNK, "symlink"),
                       (stat.S_ISCHR, "char"), (stat.S_ISBLK, "block"), (stat.S_ISFIFO, "fifo"),
                       (stat.S_ISSOCK, "socket")):
        if test(mode):
            return name
    return "unknown"


def _sha256_path(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_manifest(root: Path, *, mtime: bool = True, owner: bool = True, xattrs: bool = True) -> dict:
    """Every entry under root (root itself is "."): type, mode, owner, size, sha256/target, mtime, xattrs."""
    root = Path(root)
    out: dict[str, dict] = {}
    stack = [root]
    while stack:
        cur = stack.pop()
        rel = "." if cur == root else cur.relative_to(root).as_posix()
        st = os.lstat(cur)
        ent: dict = {"type": _ftype(st.st_mode), "mode": f"{stat.S_IMODE(st.st_mode):04o}"}
        if owner:
            ent["uid"], ent["gid"] = st.st_uid, st.st_gid
        if mtime:
            ent["mtime"] = int(st.st_mtime)
        if ent["type"] == "file":
            ent["size"] = st.st_size
            ent["sha256"] = _sha256_path(cur)
        elif ent["type"] == "symlink":
            ent["target"] = os.readlink(cur)
        elif ent["type"] in ("char", "block"):
            ent["rdev"] = st.st_rdev
        if xattrs and hasattr(os, "listxattr"):
            names = sorted(os.listxattr(cur, follow_symlinks=False))
            if names:
                ent["xattrs"] = {n: hashlib.sha256(os.getxattr(cur, n, follow_symlinks=False)).hexdigest()
                                 for n in names}
        out[rel] = ent
        if ent["type"] == "dir":
            stack.extend(sorted(cur.iterdir()))
    return dict(sorted(out.items()))


def diff_manifests(lab: dict, promoted: dict) -> list[dict]:
    diffs = []
    for path in sorted(set(lab) | set(promoted)):
        a, b = lab.get(path), promoted.get(path)
        if a is None:
            diffs.append({"path": path, "kind": "added", "fields": []})
        elif b is None:
            diffs.append({"path": path, "kind": "removed", "fields": []})
        else:
            fields = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            if fields:
                diffs.append({"path": path, "kind": "changed", "fields": fields})
    return diffs


def gate(diffs: list[dict], allowed: dict[str, tuple[str, frozenset]], what: str) -> list[str]:
    """Problems (empty = pass): every diff must be allowed, and every allowed change must happen."""
    problems = []
    seen = set()
    for d in diffs:
        rule = allowed.get(d["path"])
        if rule is None:
            problems.append(f"{what}: unexpected {d['kind']} {d['path']} {d['fields'] or ''}".rstrip())
            continue
        kind, fields = rule
        if d["kind"] != kind:
            problems.append(f"{what}: {d['path']} was {d['kind']}, only {kind} is allowed")
        elif kind == "changed" and not set(d["fields"]) <= fields:
            problems.append(f"{what}: {d['path']} changed {sorted(set(d['fields']) - fields)}; "
                            f"only {sorted(fields)} may change")
        seen.add(d["path"])
    for path in sorted(set(allowed) - seen):
        problems.append(f"{what}: expected {allowed[path][0]} {path} did not happen")
    return problems


def allowed_squash(target_kind: str, *, lab_had_bg_flag: bool | None = None) -> dict:
    """Allowed squashfs diffs for a promotion.

    ``lab_had_bg_flag``: when True (v0.8.28+ lab twin), release must remove
    ``etc/stickllm/break-glass-enabled``. When False (older lab), that path is
    not required. When None, require the removal (strict / unit-test default).
    """
    allowed = {PUBKEY_REL: ("changed", CONTENT)}
    if target_kind == "release":
        allowed[KIND_REL] = ("changed", CONTENT)
        allowed[MARKER_REL] = ("added", frozenset())
        if lab_had_bg_flag is not False:
            allowed[BG_FLAG_REL] = ("removed", frozenset())
    return allowed


def allowed_iso(changed_lists: list[str]) -> dict:
    allowed = {ISO_SQUASH_REL: ("changed", CONTENT)}
    for name in changed_lists:
        allowed[name] = ("changed", CONTENT)
    return allowed


def allowed_osa() -> dict:
    return {ISO_SQUASH_REL: ("changed", CONTENT), "SLOT-MANIFEST": ("changed", CONTENT)}


def format_diffs(diffs: list[dict]) -> list[str]:
    return [f"{d['kind'].upper():8} {d['path']}" + (f"  ({', '.join(d['fields'])})" if d["fields"] else "")
            for d in diffs]


# --------------------------------------------------------------------------- squashfs

SQUASHFS_MAGIC = 0x73717368
NO_TABLE = 0xFFFFFFFFFFFFFFFF
COMPRESSORS = {1: "gzip", 2: "lzma", 3: "lzo", 4: "xz", 5: "lz4", 6: "zstd"}
F_NOI, F_NOD, F_NOF, F_NO_FRAG, F_ALWAYS_FRAG = 0x0001, 0x0002, 0x0008, 0x0010, 0x0020
F_DUPLICATES, F_EXPORTABLE, F_NOX, F_NO_XATTRS, F_COMP_OPT, F_NOID = 0x0040, 0x0080, 0x0100, 0x0200, 0x0400, 0x0800
XZ_FILTERS = {1: "x86", 2: "powerpc", 4: "ia64", 8: "arm", 16: "armthumb", 32: "sparc"}
GZIP_STRATEGIES = {1: "default", 2: "filtered", 4: "huffman_only", 8: "run_length_encoded", 16: "fixed"}
LZO_ALGORITHMS = {0: "lzo1x_1", 1: "lzo1x_1_11", 2: "lzo1x_1_12", 3: "lzo1x_1_15", 4: "lzo1x_999"}
_SB = struct.Struct("<IIIIIHHHHHHQQQQQQQQ")


def parse_squashfs_superblock(data: bytes) -> dict:
    if len(data) < _SB.size:
        raise PromoteError("squashfs superblock is truncated")
    (magic, inodes, mkfs_time, block_size, frags, comp_id, block_log, flags, id_count, major, minor,
     _root, bytes_used, _ids, xattr_table, *_rest) = _SB.unpack_from(data, 0)
    if magic != SQUASHFS_MAGIC:
        raise PromoteError("not a squashfs (bad magic)")
    if major != 4:
        raise PromoteError(f"squashfs {major}.{minor} is not supported")
    if comp_id not in COMPRESSORS:
        raise PromoteError(f"unknown squashfs compressor id {comp_id}")
    sb = {"inodes": inodes, "mkfs_time": mkfs_time, "block_size": block_size, "compressor": COMPRESSORS[comp_id],
          "flags": flags, "version": f"{major}.{minor}", "bytes_used": bytes_used,
          "xattr_table": None if xattr_table == NO_TABLE else xattr_table, "comp_opts": {}}
    if flags & F_COMP_OPT:
        if len(data) < _SB.size + 2:
            raise PromoteError("squashfs compressor options are truncated")
        (hdr,) = struct.unpack_from("<H", data, _SB.size)
        if not hdr & 0x8000:
            raise PromoteError("compressed squashfs compressor options are not supported")
        raw = data[_SB.size + 2 : _SB.size + 2 + (hdr & 0x7FFF)]
        name = sb["compressor"]
        try:
            if name == "xz":
                d, f = struct.unpack_from("<II", raw)
                sb["comp_opts"] = {"dict_size": d, "filters": f}
            elif name == "gzip":
                lvl, win, strat = struct.unpack_from("<IHH", raw)
                sb["comp_opts"] = {"level": lvl, "window": win, "strategy": strat}
            elif name == "zstd":
                (lvl,) = struct.unpack_from("<I", raw)
                sb["comp_opts"] = {"level": lvl}
            elif name == "lz4":
                ver, fl = struct.unpack_from("<II", raw)
                sb["comp_opts"] = {"version": ver, "flags": fl}
            elif name == "lzo":
                alg, lvl = struct.unpack_from("<II", raw)
                sb["comp_opts"] = {"algorithm": alg, "level": lvl}
            else:
                raise PromoteError(f"{name} compressor options are not supported")
        except struct.error:
            raise PromoteError("squashfs compressor options are truncated") from None
    return sb


def read_squashfs_superblock(path: Path) -> dict:
    with open(path, "rb") as fh:
        sb = parse_squashfs_superblock(fh.read(4096))
        sb["xattr_ids"] = 0
        if sb["xattr_table"] is not None:
            fh.seek(sb["xattr_table"])
            _start, ids, _unused = struct.unpack("<QII", fh.read(16))
            sb["xattr_ids"] = ids
    return sb


def mksquashfs_args(sb: dict) -> list[str]:
    """mksquashfs options that reproduce the lab squashfs's compression and layout flags."""
    name = sb["compressor"]
    if name == "lzma":
        raise PromoteError("legacy lzma squashfs cannot be repacked by current mksquashfs")
    f = sb["flags"]
    args = ["-noappend", "-no-progress", "-comp", name, "-b", str(sb["block_size"]),
            "-mkfs-time", str(sb["mkfs_time"])]
    for bit, opt in ((F_NOI, "-noI"), (F_NOD, "-noD"), (F_NOF, "-noF"), (F_NO_FRAG, "-no-fragments"),
                     (F_ALWAYS_FRAG, "-always-use-fragments"), (F_NOX, "-noX")):
        if f & bit:
            args.append(opt)
    if f & F_NOID and not f & F_NOI:
        args.append("-noId")
    if not f & F_DUPLICATES:
        args.append("-no-duplicates")
    if not f & F_EXPORTABLE:
        args.append("-no-exports")
    args.append("-no-xattrs" if f & F_NO_XATTRS else "-xattrs")
    o = sb.get("comp_opts") or {}
    if not o:
        return args
    if name == "xz":
        args += ["-Xdict-size", str(o["dict_size"])]
        unknown = o["filters"] & ~sum(XZ_FILTERS)
        if unknown:
            raise PromoteError(f"unknown xz filter bits {unknown:#x}")
        names = [n for bit, n in XZ_FILTERS.items() if o["filters"] & bit]
        if names:
            args += ["-Xbcj", ",".join(names)]
    elif name == "gzip":
        args += ["-Xcompression-level", str(o["level"]), "-Xwindow-size", str(o["window"])]
        unknown = o["strategy"] & ~sum(GZIP_STRATEGIES)
        if unknown:
            raise PromoteError(f"unknown gzip strategy bits {unknown:#x}")
        names = [n for bit, n in GZIP_STRATEGIES.items() if o["strategy"] & bit]
        if names:
            args += ["-Xstrategy", ",".join(names)]
    elif name == "zstd":
        args += ["-Xcompression-level", str(o["level"])]
    elif name == "lz4":
        if o["flags"] & ~1:
            raise PromoteError(f"unknown lz4 flags {o['flags']:#x}")
        if o["flags"] & 1:
            args.append("-Xhc")
    elif name == "lzo":
        if o["algorithm"] not in LZO_ALGORITHMS:
            raise PromoteError(f"unknown lzo algorithm {o['algorithm']}")
        args += ["-Xalgorithm", LZO_ALGORITHMS[o["algorithm"]]]
        if LZO_ALGORITHMS[o["algorithm"]] == "lzo1x_999":
            args += ["-Xcompression-level", str(o["level"])]
    return args


def compare_superblocks(lab: dict, new: dict, added_files: int = 0) -> list[str]:
    """The repacked squashfs must use the lab squashfs's options; only the added files may add inodes."""
    problems = []
    for key in ("compressor", "block_size", "flags", "comp_opts", "version", "mkfs_time"):
        if lab.get(key) != new.get(key):
            problems.append(f"squashfs {key}: lab {lab.get(key)!r}, promoted {new.get(key)!r}")
    if lab.get("xattr_ids", 0) != new.get("xattr_ids", 0):
        problems.append(f"squashfs xattr sets: lab {lab.get('xattr_ids')}, promoted {new.get('xattr_ids')}")
    if new.get("inodes") != lab.get("inodes", 0) + added_files:
        problems.append(f"squashfs inode count: lab {lab.get('inodes')}, promoted {new.get('inodes')}, "
                        f"expected +{added_files}")
    return problems


_LLN = re.compile(r"^[-dlcbps][rwxsStT-]{9}\s")


def parse_lln(text: str) -> dict[str, str]:
    """`unsquashfs -lln` listing -> {path: metadata line without the path} (archive-level evidence).

    A directory's listed size is the size of its squashfs directory table, which shifts whenever
    an added inode moves directory headers, so it is left out; the strict content manifest still
    holds every directory's entries, mode, owner and mtime.
    """
    out = {}
    for line in text.splitlines():
        if not _LLN.match(line):
            continue
        n = 6 if line[0] in "cb" else 5
        parts = line.split(None, n)
        if len(parts) <= n:
            continue
        name = parts[n]
        meta = " ".join(parts[:2] + parts[3:n] if line[0] == "d" else parts[:n])
        if line[0] == "l" and " -> " in name:
            name, target = name.split(" -> ", 1)
            meta += " -> " + target
        rel = name.removeprefix("squashfs-root").lstrip("/") or "."
        out[rel] = meta
    return out


def listing_diffs(lab_text: str, new_text: str) -> list[dict]:
    lab, new = parse_lln(lab_text), parse_lln(new_text)
    return diff_manifests({k: {"listing": v} for k, v in lab.items()},
                          {k: {"listing": v} for k, v in new.items()})


def listing_rules(allowed: dict) -> dict:
    """Listing gate rules: exactly the allowed squashfs paths (directory sizes are not compared)."""
    return {p: (kind, frozenset({"listing"})) for p, (kind, _f) in allowed.items()}


# --------------------------------------------------------------------------- disk images

def parse_ext4_superblock(data: bytes) -> dict:
    """ext4 superblock (the 1024 bytes at fs offset 1024)."""
    if len(data) < 0x88:
        raise PromoteError("ext4 superblock is truncated")
    (magic,) = struct.unpack_from("<H", data, 0x38)
    if magic != 0xEF53:
        raise PromoteError("not an ext4 filesystem (bad magic)")
    (blocks_lo,) = struct.unpack_from("<I", data, 0x04)
    (log_bs,) = struct.unpack_from("<I", data, 0x18)
    u = data[0x68:0x78].hex()
    return {"label": data[0x78:0x88].split(b"\0", 1)[0].decode("utf-8", "replace"),
            "uuid": f"{u[:8]}-{u[8:12]}-{u[12:16]}-{u[16:20]}-{u[20:]}",
            "block_size": 1024 << log_bs, "blocks": blocks_lo}


def parse_gpt(fh, sector: int = 512) -> list[dict]:
    fh.seek(sector)
    hdr = fh.read(92)
    if hdr[:8] != b"EFI PART":
        raise PromoteError("image has no GPT")
    entries_lba, count, size = struct.unpack_from("<QII", hdr, 0x48)
    fh.seek(entries_lba * sector)
    table = fh.read(count * size)
    parts = []
    for i in range(count):
        e = table[i * size : (i + 1) * size]
        if len(e) < 128 or e[:16] == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        parts.append({"number": i + 1, "offset": first * sector, "size": (last - first + 1) * sector,
                      "name": e[56:128].decode("utf-16-le", "replace").rstrip("\0")})
    return parts


def find_osa(img: Path) -> dict:
    """The OS-A partition: the GPT entry whose ext4 label is STICKLLM-OSA."""
    with open(img, "rb") as fh:
        hits = []
        for p in parse_gpt(fh):
            fh.seek(p["offset"] + 1024)
            try:
                sb = parse_ext4_superblock(fh.read(1024))
            except PromoteError:
                continue
            if sb["label"] == OSA_LABEL:
                hits.append(dict(p, ext4=sb))
    if len(hits) != 1:
        raise PromoteError(f"{img.name}: expected one {OSA_LABEL} partition, found {len(hits)}")
    if hits[0]["ext4"]["block_size"] * hits[0]["ext4"]["blocks"] != hits[0]["size"]:
        raise PromoteError(f"{img.name}: {OSA_LABEL} filesystem does not fill its partition")
    return hits[0]


def compare_outside(a: Path, b: Path, offset: int, size: int, chunk: int = 8 << 20) -> list[str]:
    """Problems unless the two files are the same length and byte-identical outside [offset, offset+size)."""
    la, lb = Path(a).stat().st_size, Path(b).stat().st_size
    if la != lb:
        return [f"image size differs: lab {la}, promoted {lb}"]
    with open(a, "rb") as fa, open(b, "rb") as fb:
        for start, end in ((0, offset), (offset + size, la)):
            fa.seek(start)
            fb.seek(start)
            pos = start
            while pos < end:
                n = min(chunk, end - pos)
                if fa.read(n) != fb.read(n):
                    return [f"image bytes differ outside {OSA_LABEL} near offset {pos}"]
                pos += n
    return []


# --------------------------------------------------------------------------- ISO checksum lists

def _list_path(field: str) -> str:
    return field.lstrip("*").removeprefix("./")


def rewrite_checksum_list(text: str, rel: str, digest: str) -> tuple[str, bool]:
    """Replace the digest on the one line that names rel; (text, changed)."""
    lines = text.splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines) if len(line.split(None, 1)) == 2
            and _list_path(line.split(None, 1)[1].strip()) == rel]
    if not hits:
        return text, False
    if len(hits) > 1:
        raise PromoteError(f"checksum list names {rel} {len(hits)} times")
    old = lines[hits[0]]
    lines[hits[0]] = digest + old[len(old.split(None, 1)[0]):]
    return "".join(lines), True


def checksum_list_problems(old: str, new: str, rel: str, name: str) -> list[str]:
    a, b = old.splitlines(), new.splitlines()
    if len(a) != len(b):
        return [f"{name}: line count changed"]
    bad = [x for x, y in zip(a, b) if x != y and not (
        len(x.split(None, 1)) == 2 and _list_path(x.split(None, 1)[1].strip()) == rel
        and x.split(None, 1)[1] == y.split(None, 1)[1])]
    return [f"{name}: line changed that is not {rel}: {bad[0][:120]}"] if bad else []


# --------------------------------------------------------------------------- El Torito boot files

# xorriso rewrites these when the ISO layout moves: isolinux.bin's boot-info table (bytes 8-15:
# PVD LBA and file LBA) and the boot catalog's load RBA of each boot entry. Nothing else may change.
ISO_BOOT_FILES = ("isolinux/isolinux.bin", "isolinux/boot.cat")


def _changed_offsets(old: bytes, new: bytes) -> list[int]:
    return [i for i in range(len(old)) if old[i] != new[i]]


def boot_file_problems(rel: str, old: bytes, new: bytes) -> list[str]:
    if len(old) != len(new):
        return [f"ISO: {rel} size changed ({len(old)} -> {len(new)})"]
    changed = _changed_offsets(old, new)
    if rel == "isolinux/isolinux.bin":
        allowed = set(range(8, 16))
    elif rel == "isolinux/boot.cat":
        allowed = set()
        for i in range(1, len(old) // 32):
            rec = old[i * 32 : (i + 1) * 32]
            if rec[0] in (0x88, 0x00) and any(rec):
                allowed.update(range(i * 32 + 8, i * 32 + 12))
    else:
        return [f"ISO: {rel} is not a known boot file"]
    bad = [i for i in changed if i not in allowed]
    return [f"ISO: {rel} changed outside the LBA fields at byte {bad[0]}"] if bad else []


# --------------------------------------------------------------------------- ISO structure (fail safe)

EFI_IMG = "/boot/grub/efi.img"


def parse_iso_structure(text: str) -> dict:
    """`xorriso -report_el_torito as_mkisofs -report_system_area plain -toc` -> the structure facts
    the file-level gates cannot see (Joliet, session start, partition offset, GPT GUIDs, EFI LBA)."""
    s: dict = {"offers": None, "sessions": [], "partition_offset": None, "system_area": None,
               "boot_record": None, "gpt_disk_guid": None, "gpt_part_guids": {}, "efi_start": {}}
    starts: dict = {"MBR": {}, "GPT": {}, "APM": {}}
    paths: dict = {"MBR": {}, "GPT": {}, "APM": {}}
    for line in text.splitlines():
        key, sep, val = line.partition(":")
        if not sep:
            continue
        key, f = key.strip(), val.split()
        if key == "ISO offers":
            s["offers"] = sorted(f)
        elif key == "ISO session" and len(f) >= 3:
            s["sessions"].append(int(f[2]))
        elif key == "Partition offset" and f:
            s["partition_offset"] = int(f[0])
        elif key == "System area summary":
            s["system_area"] = val.strip()
        elif key == "Boot record" and s["boot_record"] is None:
            s["boot_record"] = val.strip()
        elif key == "GPT disk GUID" and f:
            s["gpt_disk_guid"] = f[0]
        elif key == "GPT partition GUID" and len(f) >= 2:
            s["gpt_part_guids"][f[0]] = f[1]
        elif key == "MBR partition" and len(f) >= 5 and f[0].isdigit():
            starts["MBR"][f[0]] = int(f[3])
        elif key in ("GPT start and size", "APM start and size") and len(f) >= 3:
            starts[key[:3]][f[0]] = int(f[1])
        elif key in ("MBR partition path", "GPT partition path", "APM partition path") and len(f) >= 2:
            paths[key[:3]][f[0]] = f[1]
    for table, by_num in paths.items():
        for num, path in by_num.items():
            if path == EFI_IMG and num in starts[table]:
                s["efi_start"][table] = starts[table][num]
    return s


def iso_structure_problems(lab: dict, new: dict) -> list[str]:
    """Refuse a promoted ISO whose structure degraded against the lab ISO (and refuse if unreadable)."""
    if not lab.get("offers") or not lab.get("sessions"):
        return ["ISO structure: could not read the lab ISO structure report"]
    if not new.get("offers") or not new.get("sessions"):
        return ["ISO structure: could not read the promoted ISO structure report"]
    bad = []
    missing = sorted(set(lab["offers"]) - set(new["offers"]))
    if missing:
        bad.append(f"ISO structure: {', '.join(missing)} tree missing (lab offers {' '.join(lab['offers'])}, "
                   f"promoted {' '.join(new['offers'])})")
    if new["sessions"] != lab["sessions"]:
        bad.append(f"ISO structure: session start moved (lab {lab['sessions']}, promoted {new['sessions']})")
    for k, what in (("partition_offset", "partition offset"), ("system_area", "system area"),
                    ("boot_record", "boot record")):
        if new.get(k) != lab.get(k):
            bad.append(f"ISO structure: {what} changed ({lab.get(k)} -> {new.get(k)})")
    if new.get("gpt_disk_guid") != lab.get("gpt_disk_guid") or new.get("gpt_part_guids") != lab.get("gpt_part_guids"):
        bad.append("ISO structure: GPT GUIDs changed (the bake derives them from its build date)")
    if new.get("efi_start") != lab.get("efi_start"):
        bad.append(f"ISO structure: EFI partition ({EFI_IMG}) moved (lab {lab.get('efi_start')}, "
                   f"promoted {new.get('efi_start')})")
    return bad


# --------------------------------------------------------------------------- debugfs (OS-A)

def parse_debugfs_ls_p(text: str) -> list[dict]:
    """`debugfs -R "ls -p DIR"` lines: /inode/mode/uid/gid/name/size/."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("/") or not line.endswith("/"):
            continue
        parts = line[1:-1].split("/")
        if len(parts) < 6:
            continue
        inode, mode, uid, gid = parts[:4]
        size = parts[-1]
        name = "/".join(parts[4:-1])
        if name in (".", ".."):
            continue
        m = int(mode, 8)
        out.append({"name": name, "type": _ftype(m), "mode": f"{stat.S_IMODE(m):04o}", "uid": int(uid),
                    "gid": int(gid), "size": int(size) if size else 0, "inode": int(inode)})
    return out


OSA_ROOT = {"live", "SLOT-MANIFEST", "lost+found"}


def osa_manifest(root_ls: list[dict], live_ls: list[dict], dumped: Path) -> dict:
    """OS-A file manifest from debugfs listings + files dumped into ``dumped``; refuses an odd layout."""
    names = {e["name"] for e in root_ls}
    if names != OSA_ROOT:
        raise PromoteError(f"unexpected OS-A root entries {sorted(names ^ OSA_ROOT)}")
    live = {e["name"] for e in live_ls}
    want = {Path(r).name for r in SLOT_FILES}
    if live != want:
        raise PromoteError(f"unexpected OS-A live/ entries {sorted(live ^ want)}")
    man = {}
    for prefix, entries in (("", root_ls), ("live/", live_ls)):
        for e in entries:
            rel = prefix + e["name"]
            ent = {"type": e["type"], "mode": e["mode"], "uid": e["uid"], "gid": e["gid"]}
            if e["type"] == "file":
                ent["size"] = e["size"]
                ent["sha256"] = _sha256_path(Path(dumped) / rel)
            man[rel] = ent
    return dict(sorted(man.items()))


# --------------------------------------------------------------------------- promotion edit

def apply_promotion(tree: Path, key_bytes: bytes, target_kind: str) -> dict:
    """Edit an unpacked lab squashfs in place: key (and for release: kind label + marker − BG flag).

    Files are rewritten in place and every touched file and parent directory keeps its mode,
    owner and mtime, so the only manifest differences are the allowed ones.
    """
    if target_kind not in KINDS:
        raise PromoteError(f"target kind must be lab or release, got {target_kind!r}")
    tree = Path(tree)
    pub = tree / PUBKEY_REL
    kind = tree / KIND_REL
    marker = tree / MARKER_REL
    bg_flag = tree / BG_FLAG_REL
    if not pub.is_file() or pub.is_symlink():
        raise PromoteError(f"{PUBKEY_REL} is missing or not a regular file in the lab squashfs")
    lab_key = parse_pubkey(pub.read_text(encoding="utf-8"), f"lab {PUBKEY_REL}")
    if not is_lab_key(lab_key):
        raise PromoteError(f"the lab image already trusts {lab_key['key_id']}; nothing to promote")
    if not kind.is_file() or kind.read_text(encoding="utf-8").strip() != "lab" or marker.exists():
        raise PromoteError("input is not a lab build (build-kind must be 'lab' and the release marker absent)")
    new_key = parse_pubkey(key_bytes.decode("utf-8"), "production key")
    if is_lab_key(new_key):
        raise PromoteError("the replacement key is a lab key")

    def rewrite(path: Path, data: bytes) -> None:
        st = os.stat(path)
        with open(path, "r+b") as fh:
            fh.write(data)
            fh.truncate()
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))

    rewrite(pub, key_bytes)
    if target_kind == "release":
        kst = os.stat(kind)
        parent = os.stat(kind.parent)
        rewrite(kind, b"release\n")
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        os.close(fd)
        os.chmod(marker, stat.S_IMODE(kst.st_mode))
        if hasattr(os, "chown"):
            os.chown(marker, kst.st_uid, kst.st_gid)
        os.utime(marker, ns=(kst.st_atime_ns, kst.st_mtime_ns))
        # v0.8.28+ lab twins bake an empty break-glass enablement flag; release must
        # not keep it. Pre-0.8.28 lab images lack the file — that is fine (nothing to remove).
        if bg_flag.is_file() and not bg_flag.is_symlink():
            bg_flag.unlink()
        elif bg_flag.exists():
            raise PromoteError(f"{BG_FLAG_REL} exists but is not a regular file")
        os.utime(kind.parent, ns=(parent.st_atime_ns, parent.st_mtime_ns))
    return {"lab_key_id": lab_key["key_id"], "lab_public_key": lab_key["public_key"],
            "new_key_id": new_key["key_id"], "target_kind": target_kind}


def initrd_key_hits(tree: Path, needles: list[bytes]) -> list[str]:
    """Files in an unpacked initrd that carry the update key (by name or content)."""
    hits = []
    for p in sorted(Path(tree).rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        rel = p.relative_to(tree).as_posix()
        if "update-pubkey" in p.name:
            hits.append(rel)
            continue
        data = p.read_bytes()
        if any(n and n in data for n in needles):
            hits.append(rel)
    return hits


# --------------------------------------------------------------------------- container pipeline

def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("[promote] $ " + " ".join(cmd), flush=True)
    r = subprocess.run(cmd, text=True, capture_output=True, **kw)
    if r.returncode != 0:
        raise PromoteError(f"{cmd[0]} failed rc={r.returncode}: {(r.stderr or r.stdout).strip()[-800:]}")
    return r


def _first_line(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, text=True, capture_output=True)
        return ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[0]
    except (OSError, IndexError):
        return "unknown"


def _save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _save_boot_files(tree: Path, proof: Path, tag: str) -> None:
    for rel in ISO_BOOT_FILES:
        src = tree / rel
        if src.is_file():
            dst = proof / "iso-boot" / f"{tag}.{Path(rel).name}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)


def _save_iso_structure(iso: Path, dest: Path) -> None:
    r = _run(["xorriso", "-indev", str(iso), "-report_el_torito", "as_mkisofs", "-report_system_area", "plain",
              "-toc"])
    dest.write_text((r.stdout or "") + (r.stderr or ""), encoding="utf-8")


def _osa_dump(img: Path, offset: int, dest: Path) -> dict:
    dev = f"{img}?offset={offset}"
    root_ls = parse_debugfs_ls_p(_run(["debugfs", "-R", "ls -p /", dev]).stdout)
    live_ls = parse_debugfs_ls_p(_run(["debugfs", "-R", "ls -p /live", dev]).stdout)
    (dest / "live").mkdir(parents=True, exist_ok=True)
    _run(["debugfs", "-R", f"dump -p /SLOT-MANIFEST {dest / 'SLOT-MANIFEST'}", dev])
    for rel in SLOT_FILES:
        _run(["debugfs", "-R", f"dump -p /{rel} {dest / rel}", dev])
    return osa_manifest(root_ls, live_ls, dest)


def _unsquash(squash: Path, dest: Path, listing: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    _run(["unsquashfs", "-no-progress", "-strict-errors", "-xattrs", "-d", str(dest), str(squash)])
    listing.write_text(_run(["unsquashfs", "-lln", str(squash)]).stdout, encoding="utf-8")


def container_run(a: argparse.Namespace) -> int:
    out, work = Path(a.out), Path(a.work)
    work.mkdir(parents=True, exist_ok=False)
    proof = out / "proof"
    proof.mkdir(parents=True, exist_ok=True)
    lab_iso, lab_img = Path(a.lab_iso), Path(a.lab_img)
    out_iso = out / f"StickLLM-v{a.version}-ab-source.iso"
    out_img = out / f"StickLLM-v{a.version}.img"
    key_bytes = normalized_key_bytes(Path(a.prod_pubkey).read_text(encoding="utf-8"))
    summary: dict = {"tools": {"mksquashfs": _first_line(["mksquashfs", "-version"]),
                               "xorriso": _first_line(["xorriso", "-version"]),
                               "mke2fs": _first_line(["mke2fs", "-V"])}}

    iso_lab = work / "iso-lab"
    _run(["xorriso", "-osirrox", "on", "-indev", str(lab_iso), "-extract", "/", str(iso_lab)])
    _save(proof / "iso-lab.manifest.json", tree_manifest(iso_lab, mtime=False, owner=False, xattrs=False))
    _save_boot_files(iso_lab, proof, "lab")
    _save_iso_structure(lab_iso, proof / "iso-lab.structure.txt")
    lab_sq = iso_lab / ISO_SQUASH_REL
    sb_lab = read_squashfs_superblock(lab_sq)
    args = mksquashfs_args(sb_lab)
    summary.update(squashfs_lab=sb_lab, mksquashfs_args=args)

    initrd = (iso_lab / "live" / "initrd.img").resolve()
    sq = work / "sq"
    _unsquash(lab_sq, sq, proof / "squash-lab.lln.txt")
    _save(proof / "squash-lab.manifest.json", tree_manifest(sq))
    edit = apply_promotion(sq, key_bytes, a.target_kind)
    summary["edit"] = edit

    ird = work / "initrd"
    _run(["unmkinitramfs", str(initrd), str(ird)])
    lab_pub = edit["lab_public_key"]
    hits = initrd_key_hits(ird, [lab_pub.encode(), base64.b64decode(lab_pub), b"update-pubkey"])
    summary["initrd_key_files"] = hits
    shutil.rmtree(ird)
    if hits:
        _save(proof / "container-summary.json", summary)
        raise PromoteError(f"the initrd carries the update key ({hits[:5]}); promote does not rewrite "
                           "the initrd. Rebake with the production key instead.")

    new_sq = work / "new" / "filesystem.squashfs"
    new_sq.parent.mkdir(parents=True, exist_ok=True)
    _run(["mksquashfs", str(sq), str(new_sq), *args])
    shutil.rmtree(sq)
    sb_new = read_squashfs_superblock(new_sq)
    summary["squashfs_promoted"] = sb_new
    _unsquash(new_sq, sq, proof / "squash-promoted.lln.txt")
    _save(proof / "squash-promoted.manifest.json", tree_manifest(sq))
    shutil.rmtree(sq)

    lab_mode = stat.S_IMODE(os.stat(lab_sq).st_mode)
    os.chmod(new_sq, lab_mode)
    new_digests = {algo: hashlib.new(algo) for algo in set(ISO_CHECKSUM_LISTS.values())}
    with open(new_sq, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            for h in new_digests.values():
                h.update(chunk)
    maps = ["-map", str(new_sq), "/" + ISO_SQUASH_REL]
    changed_lists = []
    lists_dir = proof / "iso-lists"
    for name, algo in ISO_CHECKSUM_LISTS.items():
        src = iso_lab / name
        if not src.is_file():
            continue
        old = src.read_text(encoding="utf-8")
        new, changed = rewrite_checksum_list(old, ISO_SQUASH_REL, new_digests[algo].hexdigest())
        if not changed:
            continue
        lists_dir.mkdir(parents=True, exist_ok=True)
        (lists_dir / f"lab.{name}").write_text(old, encoding="utf-8")
        dst = work / "isomap" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(new, encoding="utf-8", newline="")
        (lists_dir / f"promoted.{name}").write_text(new, encoding="utf-8", newline="")
        os.chmod(dst, stat.S_IMODE(os.stat(src).st_mode))
        maps += ["-map", str(dst), "/" + name]
        changed_lists.append(name)
    summary["iso_changed_lists"] = changed_lists
    _run(["xorriso", "-indev", str(lab_iso), "-outdev", str(out_iso), "-boot_image", "any", "replay",
          *maps, "-commit"])
    shutil.rmtree(iso_lab)
    iso_new = work / "iso-new"
    _run(["xorriso", "-osirrox", "on", "-indev", str(out_iso), "-extract", "/", str(iso_new)])
    _save(proof / "iso-promoted.manifest.json", tree_manifest(iso_new, mtime=False, owner=False, xattrs=False))
    _save_boot_files(iso_new, proof, "promoted")
    _save_iso_structure(out_iso, proof / "iso-promoted.structure.txt")
    shutil.rmtree(iso_new)

    osa = find_osa(lab_img)
    summary["osa"] = {"offset": osa["offset"], "size": osa["size"], "number": osa["number"], **osa["ext4"]}
    lab_osa = work / "osa-lab"
    _save(proof / "osa-lab.manifest.json", _osa_dump(lab_img, osa["offset"], lab_osa))
    lab_slot = json.loads((lab_osa / "SLOT-MANIFEST").read_text(encoding="utf-8"))
    (proof / "osa-lab.SLOT-MANIFEST").write_text(json.dumps(lab_slot, indent=2, sort_keys=True) + "\n",
                                                 encoding="utf-8")
    if str(lab_slot.get("version")) != a.version:
        raise PromoteError(f"lab OS-A SLOT-MANIFEST is version {lab_slot.get('version')}, not {a.version}")

    new_osa = work / "osa"
    (new_osa / "live").mkdir(parents=True, exist_ok=True)
    for rel in ("live/vmlinuz", "live/initrd.img"):
        shutil.copy2(lab_osa / rel, new_osa / rel)
    shutil.move(str(new_sq), str(new_osa / ISO_SQUASH_REL))
    write_slot_manifest(new_osa, a.version)
    _run(["chmod", "-R", "u=rwX,go=rX", str(new_osa)])
    shutil.rmtree(lab_osa)

    # The IMG is edited on the Linux work volume (sparse files, hole punching), then copied out.
    img = work / out_img.name
    _run(["cp", "--sparse=always", str(lab_img), str(img)])
    _run(["fallocate", "--punch-hole", "--offset", str(osa["offset"]), "--length", str(osa["size"]), str(img)])
    ext = osa["ext4"]
    _run(["mke2fs", "-t", "ext4", "-F", "-m", "1", "-L", ext["label"], "-U", ext["uuid"],
          "-E", f"offset={osa['offset']},lazy_itable_init=1,nodiscard", "-d", str(new_osa),
          str(img), f"{osa['size'] // 1024}k"])
    _run(["e2fsck", "-fn", f"{img}?offset={osa['offset']}"])
    shutil.rmtree(new_osa)
    prom_osa = work / "osa-promoted"
    _save(proof / "osa-promoted.manifest.json", _osa_dump(img, osa["offset"], prom_osa))
    shutil.copy2(prom_osa / "SLOT-MANIFEST", proof / "osa-promoted.SLOT-MANIFEST")
    shutil.rmtree(prom_osa)
    summary["osa_promoted"] = find_osa(img)["ext4"]
    _run(["cp", "--sparse=always", str(img), str(out_img)])
    img.unlink()
    _save(proof / "container-summary.json", summary)
    shutil.rmtree(work)
    print("[promote] container stage done; host gates decide", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("container-run")
    for name in ("--lab-iso", "--lab-img", "--prod-pubkey", "--version", "--out", "--work"):
        c.add_argument(name, required=True)
    c.add_argument("--target-kind", required=True, choices=KINDS)
    a = ap.parse_args(argv)
    try:
        return container_run(a)
    except PromoteError as exc:
        print(f"[promote] REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
