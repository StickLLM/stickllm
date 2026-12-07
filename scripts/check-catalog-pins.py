#!/usr/bin/env python3
"""Verify catalog.toml GGUF sha256 pins against Hugging Face LFS oids (ISS-219 / CG1).

Exit 0 if every pinned file matches HF `lfs.oid`, 1 if any are stale/missing.
Network required. Used as a release-gate companion to check-release-key.py.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "config" / "models" / "catalog.toml"


def models(text: str):
    blocks = re.split(r"\n\[\[model\]\]\n", text)[1:]
    out = []
    for b in blocks:
        def g(key: str):
            m = re.search(rf"^{key}\s*=\s*(.+)$", b, re.M)
            return m.group(1).strip().strip('"') if m else None

        mid, repo = g("id"), g("hf_repo")
        files = re.findall(r'"([^"]+\.gguf)"', b)
        shas = re.findall(r'"([0-9a-f]{64})"', b)
        main = [f for f in files if not f.lower().startswith("mmproj")]
        if mid and repo and main and shas:
            out.append((mid, repo, list(zip(main, shas[: len(main)]))))
    return out


def tree(repo: str):
    url = f"https://huggingface.co/api/models/{repo}/tree/main"
    with urllib.request.urlopen(url, timeout=40) as r:
        return json.loads(r.read().decode())


def main() -> int:
    text = CATALOG.read_text(encoding="utf-8")
    ok = stale = fail = 0
    for mid, repo, pairs in models(text):
        try:
            items = {i.get("path"): i for i in tree(repo)}
        except Exception as exc:
            fail += 1
            print(f"FAIL {mid}: tree {exc}", file=sys.stderr)
            continue
        for fn, pin in pairs:
            item = items.get(fn)
            if not item:
                fail += 1
                print(f"FAIL {mid}: missing {fn}", file=sys.stderr)
                continue
            lfs = item.get("lfs") or {}
            oid = (lfs.get("sha256") or lfs.get("oid") or "").lower()
            if oid == pin.lower():
                ok += 1
                print(f"OK {mid} {fn} {pin[:12]}…")
            else:
                stale += 1
                print(f"STALE {mid} {fn} pin={pin[:12]}… hf={oid[:12]}…", file=sys.stderr)
    print(f"summary ok={ok} stale={stale} fail={fail}")
    return 0 if stale == 0 and fail == 0 and ok > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
