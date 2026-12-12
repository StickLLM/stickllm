"""ISS-312 / PROMO1: promote a tested lab image to the production key without a rebake.

Offline only: synthetic trees, superblocks and proof folders. No ISO/IMG is built, nothing is signed.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import promote_image_tool as P  # noqa: E402
import stickllm_updater as updater  # noqa: E402

spec = importlib.util.spec_from_file_location("promote_to_prod", ROOT / "scripts" / "promote-to-prod.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

LAB = {"alg": "ed25519", "key_id": "lab-2026-12", "public_key": "mWeMSrKwZt5/m1zZriBEekMEx2osdsHmeBPNPAfQPjo=",
       "note": "LAB KEY."}
PROD = {"alg": "ed25519", "key_id": "prod-2026-12", "public_key": "Gbdqz/xFAtbDzpNo8D1B5/KroyvSRANj2Y8zRSGYucA=",
        "note": "PRODUCTION update key."}
PROD_BYTES = P.normalized_key_bytes(json.dumps(PROD, indent=2))
T0 = 1765000000


# ----------------------------------------------------------------------------- helpers

def lab_tree(root: Path) -> Path:
    files = {
        P.PUBKEY_REL: json.dumps(LAB, indent=2) + "\n",
        P.KIND_REL: "lab\n",
        P.BG_FLAG_REL: "",  # ISS-318 / BG1: lab-only empty enablement flag
        P.VERSION_REL: json.dumps({"version": "0.8.26", "commit": "abc1234"}) + "\n",
        "etc/stickllm/profile.toml": "x=1\n",
        "usr/bin/tool": "#!/bin/sh\n",
    }
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8", newline="\n")
    for p in sorted(root.rglob("*"), reverse=True):
        os.utime(p, (T0, T0))
    os.utime(root, (T0, T0))
    return root


def perm(ent: dict) -> str:
    kind = {"dir": "d", "file": "-", "symlink": "l"}[ent["type"]]
    m = int(ent["mode"], 8)
    bits = "".join(c if m & (1 << (8 - i)) else "-" for i, c in enumerate("rwxrwxrwx"))
    return kind + bits


def lln(man: dict) -> str:
    """Fake `unsquashfs -lln` text from a manifest (directory size = number of children)."""
    lines = ["Parallel unsquashfs: Using 4 processors"]
    for rel, ent in man.items():
        kids = sum(1 for r in man if r != rel and (r.rsplit("/", 1)[0] if "/" in r else ".") == rel)
        size = ent.get("size", kids * 32)
        name = "squashfs-root" if rel == "." else f"squashfs-root/{rel}"
        lines.append(f"{perm(ent)} 0/0 {size:>8} 2026-12-10 12:00 {name}")
    return "\n".join(lines) + "\n"


def superblock(comp_id=4, flags=P.F_COMP_OPT | P.F_DUPLICATES | P.F_EXPORTABLE, block=1 << 20, inodes=1000,
               opts: bytes | None = struct.pack("<II", 1 << 20, 1), xattr=P.NO_TABLE) -> bytes:
    sb = P._SB.pack(P.SQUASHFS_MAGIC, inodes, T0, block, 3, comp_id, block.bit_length() - 1, flags, 1, 4, 0,
                    0, 5000, 0, xattr, 0, 0, 0, 0)
    if opts is not None:
        sb += struct.pack("<H", 0x8000 | len(opts)) + opts
    return sb


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def fake_proof(tmp: Path, kind: str = "release") -> Path:
    """A proof folder as the container writes it, from real synthetic trees."""
    proof = tmp / "out" / "proof"
    lab = lab_tree(tmp / "lab")
    lab_man = P.tree_manifest(lab)
    P.apply_promotion(lab, PROD_BYTES, kind)
    new_man = P.tree_manifest(lab)
    write_json(proof / "squash-lab.manifest.json", lab_man)
    write_json(proof / "squash-promoted.manifest.json", new_man)
    (proof / "squash-lab.lln.txt").write_text(lln(lab_man), encoding="utf-8")
    (proof / "squash-promoted.lln.txt").write_text(lln(new_man), encoding="utf-8")
    sb_lab = P.parse_squashfs_superblock(superblock())
    sb_lab["xattr_ids"] = 0
    sb_new = dict(sb_lab, inodes=sb_lab["inodes"] + (1 if kind == "release" else 0), bytes_used=5100)
    sq_lab, sq_new, vml, ird = sha(b"sq-lab"), sha(b"sq-new"), sha(b"vmlinuz"), sha(b"initrd")
    iso = lambda s: {"live/vmlinuz": {"type": "file", "mode": "0444", "size": 7, "sha256": vml},  # noqa: E731
                     "live/initrd.img": {"type": "file", "mode": "0444", "size": 6, "sha256": ird},
                     "live/filesystem.squashfs": {"type": "file", "mode": "0444", "size": len(s), "sha256": s},
                     "md5sum.txt": {"type": "file", "mode": "0444", "size": 10, "sha256": sha(s.encode())},
                     "boot/grub/grub.cfg": {"type": "file", "mode": "0444", "size": 3, "sha256": sha(b"cfg")},
                     ".": {"type": "dir", "mode": "0755"}}
    write_json(proof / "iso-lab.manifest.json", iso(sq_lab))
    write_json(proof / "iso-promoted.manifest.json", iso(sq_new))
    for tag in ("lab", "promoted"):
        (proof / f"iso-{tag}.structure.txt").write_text(STRUCT_LAB, encoding="utf-8")
    (proof / "iso-lists").mkdir(parents=True)
    (proof / "iso-lists" / "lab.md5sum.txt").write_text("aaa  ./live/filesystem.squashfs\nbbb  ./live/vmlinuz\n")
    (proof / "iso-lists" / "promoted.md5sum.txt").write_text("ccc  ./live/filesystem.squashfs\nbbb  ./live/vmlinuz\n")
    osa = lambda s, m: {"live": {"type": "dir", "mode": "0755", "uid": 0, "gid": 0},  # noqa: E731
                        "lost+found": {"type": "dir", "mode": "0700", "uid": 0, "gid": 0},
                        "SLOT-MANIFEST": {"type": "file", "mode": "0644", "uid": 0, "gid": 0, "size": 9, "sha256": m},
                        "live/vmlinuz": {"type": "file", "mode": "0644", "uid": 0, "gid": 0, "size": 7, "sha256": vml},
                        "live/initrd.img": {"type": "file", "mode": "0644", "uid": 0, "gid": 0, "size": 6, "sha256": ird},
                        "live/filesystem.squashfs": {"type": "file", "mode": "0644", "uid": 0, "gid": 0,
                                                     "size": len(s), "sha256": s}}
    write_json(proof / "osa-lab.manifest.json", osa(sq_lab, sha(b"m1")))
    write_json(proof / "osa-promoted.manifest.json", osa(sq_new, sha(b"m2")))
    slot = lambda s: {"version": "0.8.26", "files": {"live/vmlinuz": vml, "live/initrd.img": ird,  # noqa: E731
                                                     "live/filesystem.squashfs": s}}
    write_json(proof / "osa-lab.SLOT-MANIFEST", slot(sq_lab))
    write_json(proof / "osa-promoted.SLOT-MANIFEST", slot(sq_new))
    osa_info = {"offset": 1 << 30, "size": 6 << 30, "number": 2, "label": "STICKLLM-OSA",
                "uuid": "11111111-2222-3333-4444-555555555555", "block_size": 4096, "blocks": (6 << 30) // 4096}
    write_json(proof / "container-summary.json", {
        "squashfs_lab": sb_lab, "squashfs_promoted": sb_new, "mksquashfs_args": P.mksquashfs_args(sb_lab),
        "initrd_key_files": [], "iso_changed_lists": ["md5sum.txt"], "osa": osa_info,
        "osa_promoted": {"label": "STICKLLM-OSA", "uuid": osa_info["uuid"], "block_size": 4096,
                         "blocks": osa_info["blocks"]}, "tools": {}})
    return proof


def edit_json(path: Path, fn) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    fn(doc)
    write_json(path, doc)


# ----------------------------------------------------------------------------- keys

def test_pubkey_parser_takes_the_public_half_only():
    assert P.parse_pubkey(json.dumps(PROD))["key_id"] == "prod-2026-12"
    for bad in (dict(PROD, seed="AAAA"), dict(PROD, private_key="x"), dict(PROD, alg="rsa"),
                dict(PROD, public_key=base64.b64encode(b"short").decode()), {"key_id": "x"}):
        with pytest.raises(P.PromoteError):
            P.parse_pubkey(json.dumps(bad))
    with pytest.raises(P.PromoteError):
        P.parse_pubkey("not json")


def test_prod_key_must_match_the_recorded_fingerprint_and_the_staged_file(tmp_path):
    staged = tmp_path / "docs"
    staged.mkdir()
    (staged / "update-pubkey.prod-2026-12.json").write_text(json.dumps(PROD), encoding="utf-8")
    keyfile = tmp_path / "k.json"
    keyfile.write_text(json.dumps(PROD, indent=2).replace("\n", "\r\n"), encoding="utf-8")
    doc, data, lines = T.check_prod_pubkey(keyfile, staged)
    assert doc["key_id"] == "prod-2026-12" and b"\r" not in data and data.endswith(b"}\n")
    assert "FFD9:3FE5:8FCC:C043:F3CA:7D99:A238:5452" in lines[0]
    keyfile.write_text(json.dumps(LAB), encoding="utf-8")
    with pytest.raises(P.PromoteError, match="lab key"):
        T.check_prod_pubkey(keyfile, staged)
    other = dict(PROD, public_key=base64.b64encode(b"\1" * 32).decode())
    keyfile.write_text(json.dumps(other), encoding="utf-8")
    with pytest.raises(P.PromoteError, match="fingerprint"):
        T.check_prod_pubkey(keyfile, staged)
    keyfile.write_text(json.dumps(dict(PROD, key_id="prod-2027-01")), encoding="utf-8")
    with pytest.raises(P.PromoteError, match="no recorded fingerprint"):
        T.check_prod_pubkey(keyfile, staged)
    keyfile.write_text(json.dumps(PROD), encoding="utf-8")
    (staged / "update-pubkey.prod-2026-12.json").unlink()
    with pytest.raises(P.PromoteError, match="staged"):
        T.check_prod_pubkey(keyfile, staged)


def test_recorded_fingerprint_is_the_documented_one_and_matches_the_release_gate():
    doc = (ROOT / "docs" / "UPDATE-SIGNING-KEY.md").read_text(encoding="utf-8")
    for key_id, fp in T.RECORDED_PROD_FINGERPRINTS.items():
        assert f"`{key_id}`" in doc and f"`{fp}`" in doc
    staged = json.loads((ROOT / "docs" / "update-pubkey.prod-2026-12.json").read_text(encoding="utf-8"))
    assert P.fingerprint(staged["public_key"]) == T.release_key.fingerprint(staged["public_key"]) \
        == T.RECORDED_PROD_FINGERPRINTS["prod-2026-12"]
    T.check_prod_pubkey(ROOT / "docs" / "update-pubkey.prod-2026-12.json")


# ----------------------------------------------------------------------------- edit + diff gate

def test_release_promotion_changes_only_key_kind_and_marker(tmp_path):
    tree = lab_tree(tmp_path / "sq")
    before = P.tree_manifest(tree)
    info = P.apply_promotion(tree, PROD_BYTES, "release")
    after = P.tree_manifest(tree)
    diffs = P.diff_manifests(before, after)
    assert P.gate(diffs, P.allowed_squash("release"), "squashfs") == []
    assert {d["path"] for d in diffs} == {P.PUBKEY_REL, P.KIND_REL, P.MARKER_REL, P.BG_FLAG_REL}
    assert (tree / P.PUBKEY_REL).read_bytes() == PROD_BYTES
    assert (tree / P.KIND_REL).read_text() == "release\n"
    assert (tree / P.MARKER_REL).read_bytes() == b""
    assert not (tree / P.BG_FLAG_REL).exists()
    assert after["etc/stickllm"] == before["etc/stickllm"], "parent directory mtime kept"
    assert after[P.MARKER_REL]["mtime"] == before[P.KIND_REL]["mtime"]
    assert info["lab_key_id"] == "lab-2026-12" and info["new_key_id"] == "prod-2026-12"
    assert T.build_kind.verdict((tree / P.KIND_REL).read_text(), True, "release") == []


def test_lab_target_changes_only_the_key(tmp_path):
    tree = lab_tree(tmp_path / "sq")
    before = P.tree_manifest(tree)
    P.apply_promotion(tree, PROD_BYTES, "lab")
    diffs = P.diff_manifests(before, P.tree_manifest(tree))
    assert [d["path"] for d in diffs] == [P.PUBKEY_REL]
    assert P.gate(diffs, P.allowed_squash("lab"), "squashfs") == []
    assert P.gate(diffs, P.allowed_squash("release"), "squashfs"), "release target needs the kind + marker change"


@pytest.mark.parametrize("break_it,match", [
    (lambda t: (t / P.PUBKEY_REL).write_text(json.dumps(PROD)), "already trusts"),
    (lambda t: (t / P.KIND_REL).write_text("release\n"), "not a lab build"),
    (lambda t: (t / P.MARKER_REL).write_text(""), "not a lab build"),
    (lambda t: (t / P.PUBKEY_REL).unlink(), "missing"),
])
def test_promotion_refuses_inputs_that_are_not_a_lab_build(tmp_path, break_it, match):
    tree = lab_tree(tmp_path / "sq")
    break_it(tree)
    with pytest.raises(P.PromoteError, match=match):
        P.apply_promotion(tree, PROD_BYTES, "release")


def test_promotion_refuses_a_lab_replacement_key_or_odd_kind(tmp_path):
    tree = lab_tree(tmp_path / "sq")
    with pytest.raises(P.PromoteError, match="lab key"):
        P.apply_promotion(tree, P.normalized_key_bytes(json.dumps(LAB)), "release")
    with pytest.raises(P.PromoteError, match="lab or release"):
        P.apply_promotion(tree, PROD_BYTES, "customer")


@pytest.mark.parametrize("tamper", [
    lambda t: (t / "usr/bin/tool").write_text("#!/bin/sh\necho evil\n"),
    lambda t: (t / "etc/stickllm/profile.toml").unlink(),
    lambda t: (t / "etc/stickllm/new.conf").write_text("x"),
    lambda t: os.utime(t / "etc/stickllm/profile.toml", (T0 + 60, T0 + 60)),
    lambda t: os.utime(t / P.PUBKEY_REL, (T0 + 60, T0 + 60)),
])
def test_diff_gate_refuses_anything_else_that_differs(tmp_path, tamper):
    tree = lab_tree(tmp_path / "sq")
    before = P.tree_manifest(tree)
    P.apply_promotion(tree, PROD_BYTES, "release")
    tamper(tree)
    problems = P.gate(P.diff_manifests(before, P.tree_manifest(tree)), P.allowed_squash("release"), "squashfs")
    assert problems


def test_diff_gate_needs_every_allowed_change_and_reports_kinds():
    same = {"a": {"type": "file", "sha256": "1"}}
    assert P.gate([], P.allowed_squash("lab"), "squashfs") == [
        f"squashfs: expected changed {P.PUBKEY_REL} did not happen"]
    d = P.diff_manifests(same, {})
    assert d == [{"path": "a", "kind": "removed", "fields": []}]
    assert P.gate(d, {"a": ("changed", P.CONTENT)}, "x")[0].startswith("x: a was removed")
    d = P.diff_manifests({"a": {"type": "file", "mode": "0644"}}, {"a": {"type": "file", "mode": "0755"}})
    assert "only ['sha256', 'size'] may change" in P.gate(d, {"a": ("changed", P.CONTENT)}, "x")[0]
    assert P.format_diffs(d) == ["CHANGED  a  (mode)"]


# ----------------------------------------------------------------------------- squashfs options

def test_squashfs_superblock_and_same_options_repack():
    sb = P.parse_squashfs_superblock(superblock())
    assert sb["compressor"] == "xz" and sb["block_size"] == 1 << 20 and sb["comp_opts"] == {
        "dict_size": 1 << 20, "filters": 1}
    args = P.mksquashfs_args(sb)
    assert args[:2] == ["-noappend", "-no-progress"]
    assert args[args.index("-comp") + 1] == "xz" and args[args.index("-b") + 1] == str(1 << 20)
    assert args[args.index("-mkfs-time") + 1] == str(T0)
    assert args[args.index("-Xdict-size") + 1] == str(1 << 20) and args[args.index("-Xbcj") + 1] == "x86"
    assert "-xattrs" in args and "-no-duplicates" not in args and "-no-exports" not in args


def test_build_script_squashfs_options_map_back():
    sb = P.parse_squashfs_superblock(superblock(flags=P.F_COMP_OPT | P.F_DUPLICATES | P.F_EXPORTABLE,
                                                opts=struct.pack("<II", 1 << 20, 0)))
    args = P.mksquashfs_args(sb)
    assert "-Xbcj" not in args and args[args.index("-Xdict-size") + 1] == str(1 << 20)


@pytest.mark.parametrize("comp_id,flags,opts,expect", [
    (4, P.F_NO_XATTRS | P.F_NO_FRAG | P.F_NOI | P.F_NOID, None, ["-no-xattrs", "-no-fragments", "-noI",
                                                                 "-no-duplicates", "-no-exports"]),
    (1, P.F_COMP_OPT | P.F_DUPLICATES | P.F_EXPORTABLE, struct.pack("<IHH", 6, 14, 2),
     ["-Xcompression-level", "6", "-Xwindow-size", "14", "-Xstrategy", "filtered"]),
    (6, P.F_COMP_OPT | P.F_DUPLICATES | P.F_EXPORTABLE, struct.pack("<I", 19), ["-Xcompression-level", "19"]),
    (5, P.F_COMP_OPT | P.F_DUPLICATES | P.F_EXPORTABLE, struct.pack("<II", 1, 1), ["-Xhc"]),
    (3, P.F_COMP_OPT | P.F_DUPLICATES | P.F_EXPORTABLE, struct.pack("<II", 4, 8),
     ["-Xalgorithm", "lzo1x_999", "-Xcompression-level", "8"]),
])
def test_mksquashfs_args_cover_flags_and_compressors(comp_id, flags, opts, expect):
    args = P.mksquashfs_args(P.parse_squashfs_superblock(superblock(comp_id=comp_id, flags=flags, opts=opts)))
    for i, tok in enumerate(expect):
        assert tok in args
    assert "-noId" not in args, "-noI already implies uncompressed ids"


def test_unknown_squashfs_options_are_refused_not_guessed():
    for blob in (superblock(comp_id=2, opts=None, flags=0), superblock(opts=struct.pack("<II", 1 << 20, 64))):
        with pytest.raises(P.PromoteError):
            P.mksquashfs_args(P.parse_squashfs_superblock(blob))
    with pytest.raises(P.PromoteError, match="magic"):
        P.parse_squashfs_superblock(b"\0" * 96)
    with pytest.raises(P.PromoteError, match="truncated"):
        P.parse_squashfs_superblock(b"hsqs")


def test_compare_superblocks_catches_option_drift():
    lab = dict(P.parse_squashfs_superblock(superblock()), xattr_ids=2)
    assert P.compare_superblocks(lab, dict(lab, inodes=lab["inodes"] + 1), added_files=1) == []
    assert P.compare_superblocks(lab, dict(lab, inodes=lab["inodes"] + 1)) != []
    for k, v in (("block_size", 1 << 17), ("compressor", "zstd"), ("flags", 0), ("mkfs_time", 1),
                 ("comp_opts", {"dict_size": 1 << 19, "filters": 1}), ("xattr_ids", 0)):
        assert P.compare_superblocks(lab, dict(lab, **{k: v}), 0), k


def test_read_squashfs_superblock_counts_xattr_sets(tmp_path):
    blob = bytearray(superblock(xattr=200))
    blob += b"\0" * (200 - len(blob)) + struct.pack("<QII", 150, 3, 0)
    f = tmp_path / "x.squashfs"
    f.write_bytes(bytes(blob))
    assert P.read_squashfs_superblock(f)["xattr_ids"] == 3
    f.write_bytes(superblock())
    assert P.read_squashfs_superblock(f)["xattr_ids"] == 0


def test_lln_listing_gate():
    lab = ("Parallel unsquashfs: Using 8 processors\n"
           "drwxr-xr-x 0/0                64 2026-12-10 12:00 squashfs-root\n"
           "drwxr-xr-x 0/0                96 2026-12-10 12:00 squashfs-root/etc/stickllm\n"
           "-rw-r--r-- 0/0                 0 2026-12-10 12:00 squashfs-root/etc/stickllm/break-glass-enabled\n"
           "-rw-r--r-- 0/0                 4 2026-12-10 12:00 squashfs-root/etc/stickllm/build-kind\n"
           "-rw-r--r-- 0/0               190 2026-12-10 12:00 squashfs-root/usr/local/share/stickllm/update-pubkey.json\n"
           "crw-rw-rw- 0/0           1,    3 2026-12-10 12:00 squashfs-root/dev/null\n"
           "lrwxrwxrwx 0/0                 7 2026-12-10 12:00 squashfs-root/bin -> usr/bin\n")
    parsed = P.parse_lln(lab)
    assert parsed["dev/null"].startswith("crw") and parsed["bin"].endswith("-> usr/bin") and "." in parsed
    new = (lab.replace("96 2026", "128 2026").replace(" 4 2026-12-10 12:00 squashfs-root/etc/stickllm/build-kind",
                                                       " 8 2026-12-10 12:00 squashfs-root/etc/stickllm/build-kind")
           .replace("190 2026", "205 2026")
           .replace("-rw-r--r-- 0/0                 0 2026-12-10 12:00 squashfs-root/etc/stickllm/break-glass-enabled\n",
                    "")
           + "-rw-r--r-- 0/0                 0 2026-12-10 12:00 squashfs-root/etc/stickllm/release-no-maintenance-ssh\n")
    rules = P.listing_rules(P.allowed_squash("release"))
    assert P.gate(P.listing_diffs(lab, new), rules, "listing") == []
    evil = new.replace("lrwxrwxrwx 0/0                 7 2026-12-10 12:00 squashfs-root/bin -> usr/bin",
                       "lrwxrwxrwx 0/0                 7 2026-12-10 12:00 squashfs-root/bin -> /tmp/x")
    assert P.gate(P.listing_diffs(lab, evil), rules, "listing")


def test_lln_listing_ignores_directory_sizes_only():
    """v0.8.26 real run: adding the marker inode grew 39 unrelated directory tables by 12 bytes."""
    lab = ("drwxr-xr-x 0/0               172 2026-12-11 07:39 squashfs-root/etc/stickllm\n"
           "drwxr-xr-x 0/0               104 2026-12-11 07:39 squashfs-root/usr/lib/dkms\n"
           "-rw-r--r-- 0/0                 4 2026-12-11 07:39 squashfs-root/usr/lib/dkms/x.conf\n")
    rules = P.listing_rules(P.allowed_squash("lab"))
    grown = lab.replace(" 172 ", " 206 ").replace(" 104 ", " 116 ")
    assert P.listing_diffs(lab, grown) == []
    assert P.parse_lln(lab)["usr/lib/dkms"] == "drwxr-xr-x 0/0 2026-12-11 07:39"
    for evil in (lab.replace("drwxr-xr-x 0/0               104", "drwxrwxrwx 0/0               104"),
                 lab.replace("0/0               104 2026-12-11 07:39", "0/1               104 2026-12-11 07:39"),
                 lab.replace("104 2026-12-11 07:39", "104 2026-12-11 08:14"),
                 lab.replace(" 4 2026-12-11 07:39", " 5 2026-12-11 07:39")):
        diffs = P.listing_diffs(lab, evil)
        assert diffs and any("unexpected changed" in p for p in P.gate(diffs, rules, "listing"))


# ----------------------------------------------------------------------------- IMG layout

def gpt_blob(labels: list[str], tail: int = 4096) -> bytes:
    sector, part = 512, 8192
    first = 40
    size = (first + len(labels) * part // sector) * sector + tail
    img = bytearray(size)
    hdr = bytearray(92)
    hdr[:8] = b"EFI PART"
    struct.pack_into("<QII", hdr, 0x48, 2, 4, 128)
    img[512:604] = hdr
    for i, label in enumerate(labels):
        lba = first + i * part // sector
        e = bytearray(128)
        e[:16] = b"\x11" * 16
        struct.pack_into("<QQ", e, 32, lba, lba + part // sector - 1)
        e[56:56 + 8] = "part".encode("utf-16-le")
        img[1024 + i * 128 : 1024 + (i + 1) * 128] = e
        sb = bytearray(1024)
        struct.pack_into("<I", sb, 0x04, part // 1024)
        struct.pack_into("<H", sb, 0x38, 0xEF53)
        sb[0x68:0x78] = bytes(range(16))
        sb[0x78:0x78 + len(label)] = label.encode()
        off = lba * sector + 1024
        img[off : off + 1024] = sb
    return bytes(img)


def test_find_osa_by_gpt_and_ext4_label(tmp_path):
    img = tmp_path / "a.img"
    img.write_bytes(gpt_blob(["STICKLLM-XX", "STICKLLM-OSA", "STICKLLM-OSB"]))
    osa = P.find_osa(img)
    assert osa["number"] == 2 and osa["offset"] == (40 + 16) * 512 and osa["size"] == 8192
    assert osa["ext4"]["uuid"] == "00010203-0405-0607-0809-0a0b0c0d0e0f" and osa["ext4"]["label"] == "STICKLLM-OSA"
    img.write_bytes(gpt_blob(["STICKLLM-OSB"]))
    with pytest.raises(P.PromoteError, match="found 0"):
        P.find_osa(img)
    img.write_bytes(b"\0" * 4096)
    with pytest.raises(P.PromoteError, match="GPT"):
        P.find_osa(img)


def test_img_must_be_byte_identical_outside_osa(tmp_path):
    a, b = tmp_path / "a.img", tmp_path / "b.img"
    base = bytes(range(256)) * 64
    a.write_bytes(base)
    b.write_bytes(base[:4096] + b"\xff" * 4096 + base[8192:])
    assert P.compare_outside(a, b, 4096, 4096, chunk=1000) == []
    b.write_bytes(base[:100] + b"\xff" + base[101:])
    assert "near offset 0" in P.compare_outside(a, b, 4096, 4096)[0]
    b.write_bytes(base[:-1] + b"\x00")
    assert P.compare_outside(a, b, 4096, 4096)
    b.write_bytes(base + b"\0")
    assert "size" in P.compare_outside(a, b, 4096, 4096)[0]


def test_debugfs_listing_and_osa_layout(tmp_path):
    root = ("/2/040755/0/0/./4096/\n/2/040755/0/0/../4096/\n/11/040700/0/0/lost+found/16384/\n"
            "/12/040755/0/0/live/4096/\n/13/100644/0/0/SLOT-MANIFEST/321/\n")
    live = ("/12/040755/0/0/./4096/\n/2/040755/0/0/../4096/\n/14/100644/0/0/vmlinuz/7/\n"
            "/15/100644/0/0/initrd.img/6/\n/16/100644/0/0/filesystem.squashfs/2/\n")
    (tmp_path / "live").mkdir()
    for rel, body in (("SLOT-MANIFEST", b"m"), ("live/vmlinuz", b"vmlinuz"), ("live/initrd.img", b"initrd"),
                      ("live/filesystem.squashfs", b"sq")):
        (tmp_path / rel).write_bytes(body)
    man = P.osa_manifest(P.parse_debugfs_ls_p(root), P.parse_debugfs_ls_p(live), tmp_path)
    assert man["live/vmlinuz"] == {"type": "file", "mode": "0644", "uid": 0, "gid": 0, "size": 7,
                                   "sha256": sha(b"vmlinuz")}
    assert man["lost+found"]["type"] == "dir" and "." not in man
    with pytest.raises(P.PromoteError, match="root"):
        P.osa_manifest(P.parse_debugfs_ls_p(root + "/17/100644/0/0/extra/1/\n"), P.parse_debugfs_ls_p(live), tmp_path)
    with pytest.raises(P.PromoteError, match="live"):
        P.osa_manifest(P.parse_debugfs_ls_p(root), P.parse_debugfs_ls_p(live)[:2], tmp_path)


# ----------------------------------------------------------------------------- ISO checksum lists, initrd

def test_iso_checksum_list_rewrites_only_the_squashfs_line():
    old = "aaa  ./live/vmlinuz\nbbb  ./live/filesystem.squashfs\nccc  ./isolinux/isolinux.bin\n"
    new, changed = P.rewrite_checksum_list(old, P.ISO_SQUASH_REL, "ddd")
    assert changed and new == old.replace("bbb", "ddd")
    assert P.checksum_list_problems(old, new, P.ISO_SQUASH_REL, "md5sum.txt") == []
    assert P.checksum_list_problems(old, new.replace("aaa", "eee"), P.ISO_SQUASH_REL, "md5sum.txt")
    assert P.checksum_list_problems(old, new + "x  ./y\n", P.ISO_SQUASH_REL, "md5sum.txt")
    assert P.rewrite_checksum_list("aaa  ./live/vmlinuz\n", P.ISO_SQUASH_REL, "d") == ("aaa  ./live/vmlinuz\n", False)
    with pytest.raises(P.PromoteError):
        P.rewrite_checksum_list(old + "x  live/filesystem.squashfs\n", P.ISO_SQUASH_REL, "d")


# Real v0.8.26 lab vs promoted bytes (xorriso replay moved the boot files).
CAT_LAB = [bytes.fromhex("01000000000000000000000000000000000000000000000000000000aa5555aa"),
           bytes.fromhex("88000000000004000d0800000000000000000000000000000000000000000000"),
           bytes.fromhex("91ef010000000000000000000000000000000000000000000000000000000000"),
           bytes.fromhex("880000000000001dcd0000000000000000000000000000000000000000000000")]
CAT_NEW = [CAT_LAB[0], bytes.fromhex("8800000000000400fc0700000000000000000000000000000000000000000000"),
           CAT_LAB[2], bytes.fromhex("880000000000001dbc0000000000000000000000000000000000000000000000")]


def boot_cat(records: list[bytes]) -> bytes:
    return b"".join(records).ljust(2048, b"\0")


def isolinux_bin(info_hex: str) -> bytes:
    body = bytearray(bytes(range(256)) * 152)
    body[8:24] = bytes.fromhex(info_hex)
    return bytes(body)


ISOLINUX_LAB = isolinux_bin("100000000d08000000980000cf2cf1af")
ISOLINUX_NEW = isolinux_bin("40000000fc07000000980000cf2cf1af")


def test_boot_files_may_change_only_in_their_lba_fields():
    assert P.boot_file_problems("isolinux/isolinux.bin", ISOLINUX_LAB, ISOLINUX_NEW) == []
    assert P.boot_file_problems("isolinux/boot.cat", boot_cat(CAT_LAB), boot_cat(CAT_NEW)) == []
    for i in (7, 16, 20, 100):
        evil = bytearray(ISOLINUX_NEW)
        evil[i] ^= 1
        assert P.boot_file_problems("isolinux/isolinux.bin", ISOLINUX_LAB, bytes(evil)), i
    for i in (0, 1, 7, 12, 30, 32 + 2, 64 + 8, 3 * 32 + 12, 4 * 32 + 8, 2047):
        evil = bytearray(boot_cat(CAT_NEW))
        evil[i] ^= 1
        assert P.boot_file_problems("isolinux/boot.cat", boot_cat(CAT_LAB), bytes(evil)), i
    assert "size changed" in P.boot_file_problems("isolinux/boot.cat", boot_cat(CAT_LAB), boot_cat(CAT_LAB) + b"\0")[0]
    assert P.boot_file_problems("boot/grub/efi.img", b"a", b"b")


def _with_boot_change(proof: Path, cat_new: bytes = boot_cat(CAT_NEW), bin_new: bytes = ISOLINUX_NEW,
                      copies: bool = True) -> None:
    for name, old, new in (("boot.cat", boot_cat(CAT_LAB), cat_new), ("isolinux.bin", ISOLINUX_LAB, bin_new)):
        rel = f"isolinux/{name}"
        for man, data in (("iso-lab.manifest.json", old), ("iso-promoted.manifest.json", new)):
            edit_json(proof / man, lambda d, data=data, rel=rel: d.update(
                {rel: {"type": "file", "mode": "0444", "size": len(data), "sha256": sha(data)}}))
        if copies:
            (proof / "iso-boot").mkdir(exist_ok=True)
            (proof / "iso-boot" / f"lab.{name}").write_bytes(old)
            (proof / "iso-boot" / f"promoted.{name}").write_bytes(new)


def test_proof_gates_allow_boot_file_lba_rewrites(tmp_path):
    proof = fake_proof(tmp_path)
    _with_boot_change(proof)
    problems, diffs, lines = T.proof_gates(proof, "release", PROD_BYTES)
    assert problems == [], problems
    assert {"isolinux/boot.cat", "isolinux/isolinux.bin"} <= {d["path"] for d in diffs["iso"]}
    assert any("differ only in LBA fields" in x for x in lines)


def test_proof_gates_refuse_other_boot_file_changes(tmp_path):
    evil = bytearray(ISOLINUX_NEW)
    evil[200] ^= 1
    proof = fake_proof(tmp_path)
    _with_boot_change(proof, bin_new=bytes(evil))
    assert any("isolinux.bin changed outside the LBA fields" in p for p in T.proof_gates(proof, "release", PROD_BYTES)[0])
    proof = fake_proof(tmp_path / "b")
    _with_boot_change(proof, copies=False)
    assert any("no copies to check" in p for p in T.proof_gates(proof, "release", PROD_BYTES)[0])
    proof = fake_proof(tmp_path / "c")
    edit_json(proof / "iso-promoted.manifest.json",
              lambda d: d.update({"isolinux/boot.cat": {"type": "file", "mode": "0444", "size": 1, "sha256": "x"}}))
    assert any("isolinux/boot.cat added" in p for p in T.proof_gates(proof, "release", PROD_BYTES)[0])


# Trimmed real xorriso 1.5.4 reports: v0.8.26 lab twin ISO and the replay-promoted ISO (2026-12-11 run).
STRUCT_LAB = """\
Boot record  : El Torito , MBR isohybrid cyl-align-off GPT APM
System area summary: MBR isohybrid cyl-align-off GPT APM
Partition offset   : 16
MBR partition table:   N Status  Type        Start       Blocks
MBR partition      :   1   0x80  0x00           64     12289472
MBR partition      :   2   0x00  0xef          820         7424
MBR partition path :   2  /boot/grub/efi.img
GPT disk GUID      :      3230323631323141b030303733393036
GPT partition GUID :   1  3230323631323141b031303733393036
GPT start and size :   1  64  12289416
GPT partition GUID :   2  3230323631323141b032303733393036
GPT start and size :   2  820  7424
GPT partition path :   2  /boot/grub/efi.img
APM start and size :   1  205  1856
APM partition path :   1  /boot/grub/efi.img
Boot record  : El Torito , MBR isohybrid cyl-align-off GPT APM
ISO offers   : Rock_Ridge Joliet
ISO loaded   : Rock_Ridge
TOC layout   : Idx ,  sbsector ,       Size , Volume Id
ISO session  :   1 ,         0 ,   3072384s , STICKLLM
"""
STRUCT_PROM = """\
Boot record  : El Torito , MBR isohybrid cyl-align-off GPT APM
System area summary: MBR isohybrid cyl-align-off GPT APM
Partition offset   : 16
MBR partition table:   N Status  Type        Start       Blocks
MBR partition      :   1   0x80  0x00           64     12282768
MBR partition      :   2   0x00  0xef          752         7424
MBR partition path :   2  /boot/grub/efi.img
GPT disk GUID      :      e87ccf81bee9904b8a68249fb8950543
GPT partition GUID :   1  e87ccf81bee9904b8a69249fb8950543
GPT start and size :   1  64  12282712
GPT partition GUID :   2  e87ccf81bee9904b8a6a249fb8950543
GPT start and size :   2  752  7424
GPT partition path :   2  /boot/grub/efi.img
APM start and size :   1  188  1856
APM partition path :   1  /boot/grub/efi.img
Boot record  : El Torito , MBR isohybrid cyl-align-off GPT APM
ISO offers   : Rock_Ridge
ISO loaded   : Rock_Ridge
TOC layout   : Idx ,  sbsector ,       Size , Volume Id
ISO session  :   1 ,        48 ,   3070660s , STICKLLM
"""


def test_iso_structure_parser_reads_the_real_reports():
    s = P.parse_iso_structure(STRUCT_LAB)
    assert s["offers"] == ["Joliet", "Rock_Ridge"] and s["sessions"] == [0] and s["partition_offset"] == 16
    assert s["efi_start"] == {"MBR": 820, "GPT": 820, "APM": 205}
    assert s["gpt_disk_guid"] == "3230323631323141b030303733393036" and len(s["gpt_part_guids"]) == 2
    assert P.iso_structure_problems(s, P.parse_iso_structure(STRUCT_LAB)) == []


def test_iso_structure_gate_refuses_the_real_replay_degradation():
    problems = " | ".join(P.iso_structure_problems(P.parse_iso_structure(STRUCT_LAB),
                                                   P.parse_iso_structure(STRUCT_PROM)))
    for needle in ("Joliet tree missing", "session start moved (lab [0], promoted [48])", "GPT GUIDs changed",
                   "EFI partition (/boot/grub/efi.img) moved"):
        assert needle in problems, needle


@pytest.mark.parametrize("edit,needle", [
    (lambda t: t.replace("Rock_Ridge Joliet", "Rock_Ridge"), "Joliet tree missing"),
    (lambda t: t.replace(",         0 ,", ",        48 ,"), "session start moved"),
    (lambda t: t.replace("3230323631323141b030303733393036", "e87ccf81bee9904b8a68249fb8950543"), "GPT GUIDs"),
    (lambda t: t.replace("b032303733393036", "b0323037339390ff"), "GPT GUIDs"),
    (lambda t: t.replace("2  820  7424", "2  752  7424"), "EFI partition"),
    (lambda t: t.replace("Partition offset   : 16", "Partition offset   : 0"), "partition offset"),
])
def test_iso_structure_gate_refuses_each_degradation(edit, needle):
    lab = P.parse_iso_structure(STRUCT_LAB)
    assert any(needle in p for p in P.iso_structure_problems(lab, P.parse_iso_structure(edit(STRUCT_LAB))))


def test_iso_structure_gate_fails_safe_on_unreadable_reports(tmp_path):
    lab = P.parse_iso_structure(STRUCT_LAB)
    assert "promoted ISO structure report" in P.iso_structure_problems(lab, P.parse_iso_structure("xorriso : FAILURE"))[0]
    assert "lab ISO structure report" in P.iso_structure_problems(P.parse_iso_structure(""), lab)[0]
    proof = fake_proof(tmp_path)
    (proof / "iso-promoted.structure.txt").unlink()
    assert any("structure.txt missing" in p for p in T.proof_gates(proof, "release", PROD_BYTES)[0])
    proof = fake_proof(tmp_path / "b")
    (proof / "iso-promoted.structure.txt").write_text(STRUCT_PROM, encoding="utf-8")
    problems, diffs, _ = T.proof_gates(proof, "release", PROD_BYTES)
    assert any("Joliet tree missing" in p for p in problems) and diffs["iso_structure"]


def test_initrd_key_scan(tmp_path):
    (tmp_path / "main" / "etc").mkdir(parents=True)
    (tmp_path / "main" / "etc" / "conf").write_bytes(b"nothing")
    assert P.initrd_key_hits(tmp_path, [LAB["public_key"].encode()]) == []
    (tmp_path / "main" / "etc" / "blob").write_bytes(b"xx" + base64.b64decode(LAB["public_key"]))
    (tmp_path / "main" / "update-pubkey.json").write_text("{}")
    hits = P.initrd_key_hits(tmp_path, [LAB["public_key"].encode(), base64.b64decode(LAB["public_key"])])
    assert hits == ["main/etc/blob", "main/update-pubkey.json"]


# ----------------------------------------------------------------------------- host gates on a proof folder

def test_proof_gates_pass_on_a_clean_release_promotion(tmp_path):
    proof = fake_proof(tmp_path)
    problems, diffs, lines = T.proof_gates(proof, "release", PROD_BYTES)
    assert problems == [], problems
    assert {d["path"] for d in diffs["squashfs"]} == {P.PUBKEY_REL, P.KIND_REL, P.MARKER_REL, P.BG_FLAG_REL}
    assert any("squashfs repacked with the lab options" in x for x in lines)
    assert any("vmlinuz and initrd.img byte-identical" in x for x in lines)
    assert any("ISO structure unchanged: Joliet Rock_Ridge, session start [0]" in x for x in lines)


def test_proof_gates_pass_for_a_lab_target(tmp_path):
    assert T.proof_gates(fake_proof(tmp_path, "lab"), "lab", PROD_BYTES)[0] == []


@pytest.mark.parametrize("tamper,match", [
    (lambda p: edit_json(p / "squash-promoted.manifest.json",
                         lambda d: d["usr/bin/tool"].update(sha256="0" * 64)), "unexpected changed usr/bin/tool"),
    (lambda p: edit_json(p / "iso-promoted.manifest.json",
                         lambda d: d["live/vmlinuz"].update(sha256="0" * 64)), "live/vmlinuz"),
    (lambda p: edit_json(p / "iso-promoted.manifest.json",
                         lambda d: d["boot/grub/grub.cfg"].update(sha256="0" * 64)), "ISO: unexpected"),
    (lambda p: edit_json(p / "container-summary.json",
                         lambda d: d["squashfs_promoted"].update(block_size=131072)), "block_size"),
    (lambda p: edit_json(p / "container-summary.json",
                         lambda d: d.update(initrd_key_files=["main/x"])), "initrd carries"),
    (lambda p: edit_json(p / "osa-promoted.SLOT-MANIFEST",
                         lambda d: d["files"].update({"live/filesystem.squashfs": "0" * 64})), "slot guard"),
    (lambda p: edit_json(p / "osa-promoted.manifest.json",
                         lambda d: d["live/vmlinuz"].update(mode="0755")), "IMG OS-A"),
    (lambda p: edit_json(p / "container-summary.json",
                         lambda d: d["osa_promoted"].update(uuid="0")), "UUID"),
    (lambda p: (p / "iso-lists" / "promoted.md5sum.txt").write_text("ccc  ./live/filesystem.squashfs\nzzz  ./live/vmlinuz\n"),
     "md5sum.txt"),
])
def test_proof_gates_refuse_any_other_difference(tmp_path, tamper, match):
    proof = fake_proof(tmp_path)
    tamper(proof)
    problems = T.proof_gates(proof, "release", PROD_BYTES)[0]
    assert any(match in p for p in problems), problems


def test_proof_gates_refuse_a_key_that_is_not_the_production_file(tmp_path):
    proof = fake_proof(tmp_path)
    other = P.normalized_key_bytes(json.dumps(dict(PROD, note="different")))
    assert "not the production key file" in " ".join(T.proof_gates(proof, "release", other)[0])
    assert T.proof_gates(proof, "lab", PROD_BYTES)[0], "a release-shaped diff fails the lab target"


# ----------------------------------------------------------------------------- trust self-test

def _keypair(tmp: Path, key_id: str, seed: bytes) -> dict:
    doc = {"alg": "ed25519", "key_id": key_id,
           "public_key": base64.b64encode(updater.ed25519.public_key(seed)).decode()}
    (tmp / f"update-pubkey.{key_id}.json").write_text(json.dumps(doc), encoding="utf-8")
    return doc


def _manifest(tmp: Path, name: str, seed: bytes) -> Path:
    payload = {"version": "0.8.26", "os_image_url": "https://x/y.tar", "os_image_sha256": "0" * 64,
               "os_image_bytes": 1, "min_version_to_update_from": "0.8.16", "data_format": 1}
    p = tmp / name
    p.write_text(json.dumps(updater.sign_manifest(payload, seed)), encoding="utf-8")
    return p


def test_trust_selftest_accepts_prod_signed_and_rejects_lab_signed(tmp_path):
    lab_seed, prod_seed = b"\1" * 32, b"\2" * 32
    _keypair(tmp_path, "lab-test", lab_seed)
    prod = _keypair(tmp_path, "prod-test", prod_seed)
    problems, lines = T.trust_selftest(prod, _manifest(tmp_path, "lab.json", lab_seed),
                                       _manifest(tmp_path, "prod.json", prod_seed), docs=tmp_path)
    assert problems == [], problems
    assert any("lab-signed manifest lab.json (lab-test) rejected" in x for x in lines)
    assert any("prod-signed manifest prod.json (prod-test) accepted" in x for x in lines)
    assert any("any other key is rejected" in x for x in lines)


def test_trust_selftest_flags_wrong_material(tmp_path):
    lab_seed, prod_seed = b"\1" * 32, b"\2" * 32
    lab = _keypair(tmp_path, "lab-test", lab_seed)
    _keypair(tmp_path, "prod-test", prod_seed)
    stranger = _manifest(tmp_path, "s.json", b"\3" * 32)
    problems, _ = T.trust_selftest(lab, stranger, None, docs=tmp_path)
    assert any("equals the lab key" in p for p in problems)
    assert any("does not verify with any update-pubkey.lab-*.json" in p for p in problems)


def test_trust_selftest_with_the_real_production_key_needs_no_seed():
    problems, lines = T.trust_selftest(PROD)
    assert problems == [] and len(lines) == 1


# ----------------------------------------------------------------------------- host CLI

def test_input_hashes_must_be_the_tested_bytes(tmp_path):
    iso, img = T.names("0.8.26")
    (tmp_path / iso).write_bytes(b"iso")
    (tmp_path / img).write_bytes(b"img")
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(f"{sha(b'img')} *{img}\n{sha(b'iso')}  {iso}\n", encoding="utf-8")
    hashes, lines = T.check_input_hashes(tmp_path, "0.8.26", T.read_sums(sums))
    assert hashes == {iso: sha(b"iso"), img: sha(b"img")} and len(lines) == 2
    (tmp_path / img).write_bytes(b"img2")
    with pytest.raises(P.PromoteError, match="not the tested"):
        T.check_input_hashes(tmp_path, "0.8.26", T.read_sums(sums))
    with pytest.raises(P.PromoteError, match="does not list"):
        T.check_input_hashes(tmp_path, "0.8.26", {})


def test_lab_facts_must_describe_a_lab_build():
    facts = {"key": LAB, "kind": "lab\n", "marker": False, "version": "0.8.26", "commit": "abc1234"}
    assert T.lab_fact_problems(facts, "0.8.26") == []
    assert T.lab_fact_problems(dict(facts, key=PROD), "0.8.26")
    assert T.lab_fact_problems(dict(facts, kind="release\n", marker=True), "0.8.26")
    assert T.lab_fact_problems(dict(facts, version="0.8.25"), "0.8.26")
    assert T.lab_fact_problems(dict(facts, commit=""), "0.8.26")


def test_container_runs_offline_with_read_only_inputs(tmp_path):
    cmd = T.docker_command(tmp_path / "lab", tmp_path / "out", "0.8.26", "release", "run1")
    assert cmd[cmd.index("--network") + 1] == "none" and "--privileged" not in cmd
    vols = [cmd[i + 1] for i, x in enumerate(cmd) if x == "-v"]
    assert any(v.endswith(":/in:ro") for v in vols) and any(v.endswith(":/stickllm:ro") for v in vols)
    assert f"{T.WORK_VOLUME}:/work" in vols, "unpacking needs a Linux filesystem (owners, xattrs, devices)"
    assert cmd[cmd.index("--target-kind") + 1] == "release" and cmd[-1] == "/work/run1"


def _promote_args(tmp_path: Path, version: str = "0.8.99", **kw) -> list[str]:
    args = ["promote", "--lab-dir", str(tmp_path / "lab"), "--version", version,
            "--lab-sums", str(tmp_path / "lab" / "SHA256SUMS"),
            "--prod-pubkey", str(ROOT / "docs" / "update-pubkey.prod-2026-12.json"),
            "--target-kind", kw.get("kind", "release"), "--out-dir", str(kw.get("out", tmp_path / "out"))]
    return args + kw.get("extra", [])


def test_promote_refuses_existing_output_recorded_version_and_onedrive(tmp_path, capsys):
    (tmp_path / "out").mkdir()
    assert T.main(_promote_args(tmp_path)) == 1
    assert "already exists" in capsys.readouterr().err
    assert T.main(_promote_args(tmp_path, out=tmp_path / "new", version="0.8.25")) == 1
    assert "checksums/v0.8.25.sha256 already exists" in capsys.readouterr().err
    assert T.main(_promote_args(tmp_path, out=tmp_path / "OneDrive" / "x")) == 1
    assert "OneDrive" in capsys.readouterr().err


def test_dry_run_checks_inputs_and_writes_nothing(tmp_path, monkeypatch, capsys):
    lab = tmp_path / "lab"
    lab.mkdir()
    iso, img = T.names("0.8.99")
    (lab / iso).write_bytes(b"iso")
    (lab / img).write_bytes(b"img")
    (lab / "SHA256SUMS").write_text(f"{sha(b'iso')} *{iso}\n{sha(b'img')} *{img}\n", encoding="utf-8")
    monkeypatch.setattr(T, "squash_from_iso", lambda iso, dest: dest / "fake")
    facts = {"key": LAB, "kind": "lab\n", "marker": False, "version": "0.8.99", "commit": "abc1234", "build_time": ""}
    monkeypatch.setattr(T, "squash_facts", lambda sq, keep_key=None: facts)
    assert T.main(_promote_args(tmp_path, version="0.8.99", extra=["--dry-run"])) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "--network none" in out and "stamped commit abc1234" in out
    assert not (tmp_path / "out").exists()
    monkeypatch.setattr(T, "squash_facts", lambda sq, keep_key=None: dict(facts, key=PROD))
    assert T.main(_promote_args(tmp_path, version="0.8.99", extra=["--dry-run"])) == 1
    assert "nothing to promote" in capsys.readouterr().err


def _finish_env(tmp_path, monkeypatch, problems=()):
    proof = fake_proof(tmp_path)
    out = proof.parent
    lab = tmp_path / "labdir"
    lab.mkdir()
    iso, img = T.names("0.8.26")
    for d, tag in ((lab, b"lab"), (out, b"new")):
        (d / iso).write_bytes(tag + b"iso")
        (d / img).write_bytes(tag + b"img")
    osa = json.loads((proof / "container-summary.json").read_text())["osa"]
    monkeypatch.setattr(P, "find_osa", lambda p: {"offset": osa["offset"], "size": osa["size"],
                                                  "ext4": {"uuid": osa["uuid"]}})
    monkeypatch.setattr(P, "compare_outside", lambda *a, **k: list(problems))
    facts = {"key": PROD, "kind": "release\n", "marker": True, "version": "0.8.26", "commit": "abc1234"}
    monkeypatch.setattr(T, "promoted_squash_gates", lambda *a: ([], ["PASS  host read"], facts))
    a = T.argparse.Namespace(version="0.8.26", target_kind="release", host_tmp="", lab_signed_manifest="",
                             prod_signed_manifest="")
    lab_facts = dict(facts, key=LAB, kind="lab\n", marker=False)
    return a, out, lab, lab_facts


def test_finish_writes_proof_and_sums_only_when_every_gate_passes(tmp_path, monkeypatch):
    a, out, lab, lab_facts = _finish_env(tmp_path, monkeypatch)
    assert T.finish(a, out, lab, {"x": "y"}, lab_facts, PROD, PROD_BYTES, []) == 0
    rec = json.loads((out / T.PROOF).read_text())
    iso, img = T.names("0.8.26")
    assert rec["result"] == "PASS" and rec["promoted"]["sha256"][iso] == sha(b"newiso")
    assert rec["lab"]["commit"] == rec["promoted"]["commit"] == "abc1234"
    assert rec["promoted"]["fingerprint"] == T.RECORDED_PROD_FINGERPRINTS["prod-2026-12"]
    assert (out / "SHA256SUMS").read_text() == f"{sha(b'newimg')} *{img}\n{sha(b'newiso')} *{iso}\n"
    assert "CHANGED  usr/local/share/stickllm/update-pubkey.json" in (out / "PROMOTE-DIFF.txt").read_text()
    steps = " ".join(rec["next_steps"])
    assert "Update Admin" in steps and "IMG is never uploaded" in steps and "abc1234" in steps


def test_finish_refuses_and_writes_no_sums_when_a_gate_fails(tmp_path, monkeypatch):
    a, out, lab, lab_facts = _finish_env(tmp_path, monkeypatch, problems=["image bytes differ outside STICKLLM-OSA"])
    assert T.finish(a, out, lab, {}, lab_facts, PROD, PROD_BYTES, []) == 1
    assert json.loads((out / T.PROOF).read_text())["result"] == "REFUSED"
    assert not (out / "SHA256SUMS").exists()


def test_verify_rehashes_against_the_proof(tmp_path, monkeypatch):
    a, out, lab, lab_facts = _finish_env(tmp_path, monkeypatch)
    T.finish(a, out, lab, {}, lab_facts, PROD, PROD_BYTES, [])
    assert T.main(["verify", "--out-dir", str(out)]) == 0
    (out / T.names("0.8.26")[1]).write_bytes(b"changed")
    assert T.main(["verify", "--out-dir", str(out)]) == 1


def test_slot_hashes_follow_iso_symlinks():
    man = {"live/vmlinuz": {"type": "symlink", "target": "vmlinuz-6.1.0"},
           "live/vmlinuz-6.1.0": {"type": "file", "sha256": "k"},
           "live/abs": {"type": "symlink", "target": "/boot/x"},
           "live/loop": {"type": "symlink", "target": "loop"}}
    assert T.file_sha(man, "live/vmlinuz") == "k"
    assert T.file_sha(man, "live/abs") is None and T.file_sha(man, "live/loop") is None
    assert T.file_sha(man, "live/missing") is None


def test_container_stage_reuses_the_bake_recipes():
    """The repack follows build-ab-image.sh (OS-A mke2fs) and docker-patch-iso-local.sh (xorriso replay)."""
    tool = (ROOT / "scripts" / "lib" / "promote_image_tool.py").read_text(encoding="utf-8")
    ab = (ROOT / "scripts" / "lib" / "build-ab-image.sh").read_text(encoding="utf-8")
    patch = (ROOT / "scripts" / "lib" / "docker-patch-iso-local.sh").read_text(encoding="utf-8")
    assert '"-t", "ext4", "-F", "-m", "1"' in tool and "mke2fs -t ext4 -F -m 1" in ab
    assert "lazy_itable_init=1" in tool and "lazy_itable_init=1" in ab
    assert '"-U", ext["uuid"]' in tool and '"-L", ext["label"]' in tool
    assert '"-boot_image", "any", "replay"' in tool and "-boot_image any replay" in patch
    assert "write_slot_manifest(new_osa, a.version)" in tool, "SLOT-MANIFEST written by the bake's own helper"
    run = tool[tool.index("def container_run"):]
    order = [run.index(s) for s in ("apply_promotion(sq", '"unmkinitramfs"', '"mksquashfs", str(sq)',
                                    '"-outdev", str(out_iso)', "find_osa(lab_img)", '["mke2fs", "-t"', '["e2fsck"')]
    assert order == sorted(order)


# ----------------------------------------------------------------------------- process rules

def test_promote_tooling_never_signs_uploads_or_tags():
    for rel in ("scripts/promote-to-prod.py", "scripts/lib/promote_image_tool.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        for banned in ("seed-file", "read_seed", "_sign_tar", "bundle.build(", "publish_update", "put_file",
                       "boto", '"tag"', "git push", "git tag -a"):
            assert banned not in text, (rel, banned)


def test_tools_image_matches_the_bake_base_and_checks_options():
    text = T.DOCKERFILE.read_text(encoding="utf-8")
    assert "FROM debian:bookworm" in text
    for opt in ("-mkfs-time", "-strict-errors", "-lln", "unmkinitramfs", "debugfs"):
        assert opt in text


def test_runbook_documents_one_process():
    key = (ROOT / "docs" / "UPDATE-SIGNING-KEY.md").read_text(encoding="utf-8")
    rel = (ROOT / "docs" / "RELEASE.md").read_text(encoding="utf-8")
    ship = (ROOT / "docs" / "UPDATE-SHIP.md").read_text(encoding="utf-8")
    assert "## 8. Promote a tested lab image" in key
    for needle in ("promote-to-prod.py promote", "--target-kind release", "PROMOTE-PROOF.json", "Update Admin",
                   "checksums/vX.Y.Z.sha256", "tag rule", "IMG", "--dry-run"):
        assert needle in key, needle
    assert "promote-to-prod.py" in rel and "promote-to-prod.py" in ship


def test_runbook_marks_the_iso_path_unproven_and_records_iss_315():
    key = (ROOT / "docs" / "UPDATE-SIGNING-KEY.md").read_text(encoding="utf-8")
    sec8 = key[key.index("## 8. Promote a tested lab image"):]
    for needle in ("known-degraded and UNPROVEN", "Do not use promote for a stable release", "boot test",
                   ".disk/mkisofs", "SOURCE_DATE_EPOCH", "hard links", "lab-key image", "already trusts `prod-2026-12`",
                   "v0.8.25 lab-key bake no longer exists", "ISO structure gate"):
        assert needle in sec8, needle
    for rel in ("ISSUES.md", "docs/NEXT-0.8.27.md", "CHANGELOG.md"):
        assert "ISS-315" in (ROOT / rel).read_text(encoding="utf-8"), rel
