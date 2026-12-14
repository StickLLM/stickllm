#!/usr/bin/env python3
"""Item 39 / DRVGATE1: post-bake NVIDIA stamp check + bake report.

Reads from live/filesystem.squashfs inside the built ISO (or a squashfs directly):
  usr/share/stickllm/nvidia-driver.pin.env   driver/CUDA the 0120 hook installed
  etc/stickllm/build-manifest.json           the pre-bake driver gate record ("nvidia")
  opt/stickllm/lib/cuda-runtime.env          CUDA runtime llama.cpp was built against
and the names of the shipped libcuda.so.* / libcudart.so.* files. Fails unless all of them
match live-build/nvidia-driver.pin. Writes the result, with the IMG/ISO SHA-256 from
SHA256SUMS, to bake-report.json:

  check-nvidia-stamp.py --iso out/v0.8.27/StickLLM-v0.8.27-ab-source.iso \\
      --sums out/v0.8.27/SHA256SUMS --report out/v0.8.27/bake-report.json
"""
from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "live-build" / "nvidia-driver.pin"
PIN_ENV_REL = "usr/share/stickllm/nvidia-driver.pin.env"
MANIFEST_REL = "etc/stickllm/build-manifest.json"
CUDA_STAMP_REL = "opt/stickllm/lib/cuda-runtime.env"


def _kind_mod():
    spec = importlib.util.spec_from_file_location("check_build_kind", ROOT / "scripts" / "check-build-kind.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class StampError(RuntimeError):
    pass


def parse_env(text: str | None) -> dict:
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    return out


def parse_sums(text: str) -> dict:
    """SHA256SUMS lines '<hex> *name' or '<hex>  name' -> {name: hex}."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m:
            out[Path(m.group(2)).name] = m.group(1).lower()
    return out


def verdict(pin: dict, pin_env: dict, manifest: dict | None, cuda_stamp: dict, libs: list[str]) -> list[str]:
    """Problems found (empty = pass)."""
    want_drv = pin.get("VERSION", "")
    want_rt = pin.get("CUDA_RUNTIME", "")
    want_api = pin.get("CUDA_DRIVER_API", "")
    bad = []
    if not pin_env:
        bad.append(f"{PIN_ENV_REL} is missing from the squashfs")
    else:
        if pin_env.get("nvidia_driver_version") != want_drv:
            bad.append(f"{PIN_ENV_REL} driver {pin_env.get('nvidia_driver_version') or '?'} != pin {want_drv}")
        if pin_env.get("cuda_runtime_version") != want_rt:
            bad.append(f"{PIN_ENV_REL} CUDA runtime {pin_env.get('cuda_runtime_version') or '?'} != pin {want_rt}")
        if pin_env.get("cuda_driver_api") != want_api:
            bad.append(f"{PIN_ENV_REL} CUDA driver API {pin_env.get('cuda_driver_api') or '?'} != pin {want_api}")
    nv = (manifest or {}).get("nvidia") if isinstance(manifest, dict) else None
    if not nv:
        bad.append(f"{MANIFEST_REL} is missing or has no 'nvidia' record")
    else:
        if nv.get("driver_version") != want_drv:
            bad.append(f"{MANIFEST_REL} driver {nv.get('driver_version') or '?'} != pin {want_drv}")
        if nv.get("cuda_runtime") != want_rt:
            bad.append(f"{MANIFEST_REL} CUDA {nv.get('cuda_runtime') or '?'} != pin {want_rt}")
        if nv.get("gate") not in ("pass", "pass-with-reason"):
            bad.append(f"{MANIFEST_REL} driver gate={nv.get('gate')!r}")
    if cuda_stamp.get("cuda_runtime_version") != want_rt:
        bad.append(f"{CUDA_STAMP_REL} CUDA {cuda_stamp.get('cuda_runtime_version') or 'missing'} != pin {want_rt}")
    if want_drv and f"libcuda.so.{want_drv}" not in libs:
        bad.append(f"libcuda.so.{want_drv} not in the squashfs (found: {', '.join(l for l in libs if l.startswith('libcuda.')) or 'none'})")
    major = want_rt.split(".")[0] if want_rt else ""
    cudart = [l for l in libs if l.startswith("libcudart.so.")]
    if major and not any(l.startswith(f"libcudart.so.{major}") for l in cudart):
        bad.append(f"no libcudart.so.{major}.* in opt/stickllm/lib (found: {', '.join(cudart) or 'none'})")
    stale = [l for l in cudart if major and not l.startswith(f"libcudart.so.{major}")]
    if stale:
        bad.append(f"older CUDA runtime still shipped in opt/stickllm/lib: {', '.join(stale)}")
    return bad


def _list_names(exe: str, archive: Path, patterns: list[str]) -> list[str]:
    names = set()
    for pat in patterns:
        r = subprocess.run([exe, "l", "-ba", "-r", str(archive), pat], capture_output=True, text=True, check=False)
        for line in r.stdout.splitlines():
            tail = line.rstrip().split()[-1] if line.strip() else ""
            if tail:
                names.add(Path(tail.replace("\\", "/")).name)
    return sorted(names)


def read_squashfs(squash: Path) -> tuple[dict, dict | None, dict, list[str]]:
    km = _kind_mod()
    if not squash.is_file():
        raise StampError(f"squashfs not found: {squash}")
    exe = km._seven()
    with tempfile.TemporaryDirectory(prefix="nvstamp-sq-") as tmp:
        d = Path(tmp)
        env_p = km._extract(squash, PIN_ENV_REL, d / "e")
        man_p = km._extract(squash, MANIFEST_REL, d / "m")
        cuda_p = km._extract(squash, CUDA_STAMP_REL, d / "c")
        pin_env = parse_env(env_p.read_text(encoding="utf-8", errors="replace")) if env_p else {}
        try:
            manifest = json.loads(man_p.read_text(encoding="utf-8")) if man_p else None
        except ValueError:
            manifest = None
        cuda = parse_env(cuda_p.read_text(encoding="utf-8", errors="replace")) if cuda_p else {}
    libs = _list_names(exe, squash, ["libcuda.so.*", "libcudart.so.*"])
    return pin_env, manifest, cuda, libs


def read_iso(iso: Path) -> tuple[dict, dict | None, dict, list[str]]:
    km = _kind_mod()
    if not iso.is_file():
        raise StampError(f"ISO not found: {iso}")
    with tempfile.TemporaryDirectory(prefix="nvstamp-iso-") as tmp:
        squash = km._extract(iso, "live/filesystem.squashfs", Path(tmp))
        if squash is None:
            raise StampError(f"{iso.name}: could not extract live/filesystem.squashfs")
        return read_squashfs(squash)


def build_report(pin: dict, pin_env: dict, manifest: dict | None, cuda: dict, problems: list[str],
                 sums: dict, now: _dt.datetime | None = None) -> dict:
    nv = (manifest or {}).get("nvidia") or {}
    now = now or _dt.datetime.now(_dt.timezone.utc)
    return {
        "schema": 1,
        "version": (manifest or {}).get("version", ""),
        "kind": (manifest or {}).get("kind", ""),
        "commit": (manifest or {}).get("commit", ""),
        "build_time": (manifest or {}).get("build_time", ""),
        "artifacts": [{"name": n, "sha256": h} for n, h in sorted(sums.items())],
        "nvidia": {
            "driver_version": pin_env.get("nvidia_driver_version", ""),
            "driver_branch": pin_env.get("nvidia_driver_branch", ""),
            "module_type": pin_env.get("nvidia_driver_module_type", ""),
            "cuda_driver_api": pin_env.get("cuda_driver_api", ""),
            "cuda_runtime": pin_env.get("cuda_runtime_version", ""),
            "llama_cuda_runtime": cuda.get("cuda_runtime_version", ""),
            "libcudart": cuda.get("libcudart", ""),
            "pinned_driver": pin.get("VERSION", ""),
            "latest_production_branch": nv.get("latest_production_branch", ""),
            "latest_source": nv.get("latest_source", ""),
            "freshness": nv.get("status", ""),
            "allow_old_driver_reason": nv.get("allow_old_driver_reason", ""),
            "gate": nv.get("gate", ""),
        },
        "stamp_check": "fail" if problems else "pass",
        "problems": problems,
        "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--iso", type=Path)
    src.add_argument("--squashfs", type=Path)
    ap.add_argument("--pin", type=Path, default=PIN)
    ap.add_argument("--sums", type=Path, default=None, help="SHA256SUMS next to the IMG/ISO")
    ap.add_argument("--report", type=Path, default=None, help="write bake-report.json here")
    a = ap.parse_args(argv)
    pin = parse_env(a.pin.read_text(encoding="utf-8"))
    try:
        pin_env, manifest, cuda, libs = read_iso(a.iso) if a.iso else read_squashfs(a.squashfs)
    except (StampError, RuntimeError) as exc:
        print(f"NVIDIA_STAMP_CHECK FAIL: {exc}", file=sys.stderr)
        return 1
    problems = verdict(pin, pin_env, manifest, cuda, libs)
    sums = parse_sums(a.sums.read_text(encoding="utf-8")) if a.sums and a.sums.is_file() else {}
    report = build_report(pin, pin_env, manifest, cuda, problems, sums)
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    label = (a.iso or a.squashfs).name
    nv = report["nvidia"]
    for art in report["artifacts"]:
        print(f"NVIDIA_STAMP_CHECK {art['name']} sha256={art['sha256']}")
    print(f"NVIDIA_STAMP_CHECK {label}: driver={nv['driver_version'] or '?'} branch={nv['driver_branch'] or '?'} "
          f"cuda_runtime={nv['cuda_runtime'] or '?'} llama_cuda={nv['llama_cuda_runtime'] or '?'} "
          f"freshness={nv['freshness'] or '?'} gate={nv['gate'] or '?'}"
          + (f" reason={nv['allow_old_driver_reason']!r}" if nv["allow_old_driver_reason"] else ""))
    if problems:
        for p in problems:
            print(f"NVIDIA_STAMP_CHECK FAIL {label}: {p}", file=sys.stderr)
        return 1
    print(f"NVIDIA_STAMP_CHECK PASS {label}" + (f" (report {a.report})" if a.report else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
