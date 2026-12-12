#!/usr/bin/env python3
"""Item 39 / DRVGATE1: every release ships NVIDIA's current production-branch Linux driver.

Before a bake, scripts/build.sh runs this against live-build/nvidia-driver.pin:

  * looks up NVIDIA's latest Linux x86_64 Production Branch driver;
  * FAILS (exit 1) when the pinned driver is behind it, or when the lookup cannot be done,
    unless --allow-old-driver "<reason>" is given;
  * always fails when the pin itself is inconsistent (CUDA runtime not 13.x, or its driver branch
    is not the pinned driver's branch);
  * writes the result (with any reason) to a JSON record that the bake copies into the image's
    build manifest (etc/stickllm/build-manifest.json, key "nvidia").

Source of "latest production branch": NVIDIA's driver lookup service, the same JSON the official
Unix driver archive page (https://www.nvidia.com/en-us/drivers/unix/) renders its
"Latest Production Branch Version" from (osID 12 = Linux 64-bit). Entries flagged IsRecommended=1
that are not beta and not New Feature Branch are production-branch releases; the highest version
wins. download.nvidia.com/XFree86/Linux-x86_64/latest.txt is NOT used: it can lag the archive page
and does not say which branch a release belongs to.

Offline / tests: STICKLLM_NVIDIA_PB_FIXTURE=<saved lookup JSON> (or --fixture) reads a file instead
of the network; STICKLLM_NVIDIA_PB_URL (or --url) points the lookup elsewhere. The record names the
source, and Update Admin does not take a fixture-sourced result as proof of freshness for stable.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = ROOT / "live-build" / "nvidia-driver.pin"

NVIDIA_PB_URL = (
    "https://gfwsl.geforce.com/services_toolkit/services/com/nvidia/services/AjaxDriverService.php"
    "?func=DriverManualLookup&psid=120&pfid=985&osID=12&languageCode=1033&isWHQL=0"
    "&numberOfResults=20&sort1=1&lid=1"
)
ARCHIVE_PAGE = "https://www.nvidia.com/en-us/drivers/unix/"
SCHEMA = 1
MIN_REASON_CHARS = 10
STATUSES = ("current", "ahead", "behind", "unknown")


class LookupError_(RuntimeError):
    """The latest production branch could not be determined."""


def parse_version(text: str | None) -> tuple[int, ...] | None:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)*)\s*", str(text or ""))
    return tuple(int(p) for p in m.group(1).split(".")) if m else None


def _cmp(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    n = max(len(a), len(b))
    a2, b2 = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    return (a2 > b2) - (a2 < b2)


def read_pin(path: Path | str = PIN) -> dict:
    doc: dict[str, str] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            doc[k.strip()] = v.strip()
    return doc


def legacy_pin_problems(pin: dict) -> list[str]:
    """LEGACY_* shape checks (ISS-316). Never compared to the production-branch lookup."""
    bad: list[str] = []
    # Absent LEGACY_* is OK for older pins; when any LEGACY key is present, require the set.
    legacy_keys = [k for k in pin if k.startswith("LEGACY_")]
    if not legacy_keys:
        return bad
    for key in ("LEGACY_VERSION", "LEGACY_URL", "LEGACY_SHA256", "LEGACY_DRIVER_BRANCH", "LEGACY_CUDA_DRIVER_API"):
        if not pin.get(key):
            bad.append(f"nvidia-driver.pin: {key} missing")
    leg = parse_version(pin.get("LEGACY_VERSION"))
    if pin.get("LEGACY_VERSION") and not leg:
        bad.append("nvidia-driver.pin: LEGACY_VERSION missing or not a version")
    if pin.get("LEGACY_SHA256") and not re.fullmatch(r"[0-9a-f]{64}", pin["LEGACY_SHA256"]):
        bad.append("nvidia-driver.pin: LEGACY_SHA256 is not 64 lowercase hex")
    if leg and pin.get("LEGACY_URL") and pin["LEGACY_VERSION"] not in pin["LEGACY_URL"]:
        bad.append("nvidia-driver.pin: LEGACY_URL does not name LEGACY_VERSION")
    branch = re.fullmatch(r"R(\d+)", pin.get("LEGACY_DRIVER_BRANCH", ""))
    if pin.get("LEGACY_DRIVER_BRANCH") and not branch:
        bad.append("nvidia-driver.pin: LEGACY_DRIVER_BRANCH must look like R580")
    elif branch and leg and int(branch.group(1)) != leg[0]:
        bad.append(
            f"nvidia-driver.pin: LEGACY_DRIVER_BRANCH {pin['LEGACY_DRIVER_BRANCH']} "
            f"is not the branch of driver {pin['LEGACY_VERSION']}"
        )
    if pin.get("LEGACY_SIZE_BYTES") and not re.fullmatch(r"\d+", pin["LEGACY_SIZE_BYTES"]):
        bad.append("nvidia-driver.pin: LEGACY_SIZE_BYTES must be an integer byte count")
    # Do NOT require LEGACY_VERSION == latest production branch (recorded exception).
    return bad


def pin_problems(pin: dict) -> list[str]:
    """Pin consistency: always enforced, --allow-old-driver does not skip these.

    Freshness (latest production branch) applies to VERSION only. LEGACY_* is a
    recorded exception for Maxwell/Pascal/Volta (ISS-316 / LEG580) and must not
    fail the bake because 580 != latest PB.
    """
    bad = []
    drv = parse_version(pin.get("VERSION"))
    if not drv:
        bad.append("nvidia-driver.pin: VERSION missing or not a version")
    for key in ("URL", "SHA256", "DRIVER_BRANCH", "CUDA_DRIVER_API", "CUDA_RUNTIME", "CUDA_DEVEL_IMAGE"):
        if not pin.get(key):
            bad.append(f"nvidia-driver.pin: {key} missing")
    if pin.get("SHA256") and not re.fullmatch(r"[0-9a-f]{64}", pin["SHA256"]):
        bad.append("nvidia-driver.pin: SHA256 is not 64 lowercase hex")
    if drv and pin.get("URL") and pin["VERSION"] not in pin["URL"]:
        bad.append("nvidia-driver.pin: URL does not name VERSION")
    branch = re.fullmatch(r"R(\d+)", pin.get("DRIVER_BRANCH", ""))
    if pin.get("DRIVER_BRANCH") and not branch:
        bad.append("nvidia-driver.pin: DRIVER_BRANCH must look like R620")
    elif branch and drv and int(branch.group(1)) != drv[0]:
        bad.append(f"nvidia-driver.pin: DRIVER_BRANCH {pin['DRIVER_BRANCH']} is not the branch of driver {pin['VERSION']}")
    rt = parse_version(pin.get("CUDA_RUNTIME"))
    api = parse_version(pin.get("CUDA_DRIVER_API"))
    if pin.get("CUDA_RUNTIME") and (not rt or rt[0] != 13):
        bad.append(f"nvidia-driver.pin: CUDA_RUNTIME {pin.get('CUDA_RUNTIME')} is not CUDA 13.x")
    if rt and api and rt[:2] != api[:2]:
        bad.append(f"nvidia-driver.pin: CUDA_RUNTIME {pin['CUDA_RUNTIME']} does not match the driver's CUDA {pin['CUDA_DRIVER_API']}")
    img = pin.get("CUDA_DEVEL_IMAGE", "")
    if img and pin.get("CUDA_RUNTIME") and f":{pin['CUDA_RUNTIME']}-" not in img:
        bad.append("nvidia-driver.pin: CUDA_DEVEL_IMAGE tag is not CUDA_RUNTIME")
    dig = pin.get("CUDA_DEVEL_IMAGE_DIGEST", "")
    if dig and not re.fullmatch(r"sha256:[0-9a-f]{64}", dig):
        bad.append("nvidia-driver.pin: CUDA_DEVEL_IMAGE_DIGEST is not sha256:<64 hex>")
    bad.extend(legacy_pin_problems(pin))
    return bad


def _entry_version(info: dict) -> str:
    for key in ("DisplayVersion", "Version"):
        v = str(info.get(key) or "").strip()
        if parse_version(v) and v.count(".") >= 2:
            return v
    m = re.search(r"/Linux-x86_64/(\d+\.\d+(?:\.\d+)?)/", str(info.get("DownloadURL") or ""))
    return m.group(1) if m else ""


def latest_from_lookup(doc: dict) -> dict:
    """Highest production-branch Linux x86_64 release in one lookup response."""
    # Top-level Success is the number of results ("0" when the lookup found nothing).
    if not isinstance(doc, dict) or not str(doc.get("Success", "")).isdigit() or int(doc["Success"]) < 1:
        raise LookupError_(f"NVIDIA lookup returned no results (Success={doc.get('Success') if isinstance(doc, dict) else '?'})")
    best: dict | None = None
    for item in doc.get("IDS") or []:
        info = (item or {}).get("downloadInfo") or {}
        if str(info.get("IsRecommended")) != "1":
            continue
        if str(info.get("IsBeta")) == "1" or str(info.get("IsFeaturePreview")) == "1":
            continue
        url = str(info.get("DownloadURL") or "")
        if "Linux-x86_64" not in url:
            continue
        ver = _entry_version(info)
        tup = parse_version(ver)
        if not tup:
            continue
        if best is None or _cmp(tup, best["_tuple"]) > 0:
            best = {"version": ver, "released": str(info.get("ReleaseDateTime") or ""),
                    "download_url": url, "_tuple": tup}
    if best is None:
        raise LookupError_("NVIDIA lookup listed no production-branch Linux x86_64 driver")
    best.pop("_tuple")
    return best


def lookup_latest(*, fixture: str | None = None, url: str | None = None, timeout: float = 20) -> dict:
    """{'version','released','download_url','source'}; raises LookupError_ (never guesses)."""
    fixture = fixture if fixture is not None else os.environ.get("STICKLLM_NVIDIA_PB_FIXTURE", "")
    url = url or os.environ.get("STICKLLM_NVIDIA_PB_URL", "") or NVIDIA_PB_URL
    if fixture:
        try:
            doc = json.loads(Path(fixture).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise LookupError_(f"fixture {fixture} unreadable: {exc}") from exc
        source = f"fixture:{fixture}"
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "StickLLM-driver-gate", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                doc = json.loads(r.read().decode("utf-8-sig"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise LookupError_(f"{url.split('?')[0]} unreachable or not JSON: {exc}") from exc
        source = "nvidia-api" if url == NVIDIA_PB_URL else f"url:{url}"
    out = latest_from_lookup(doc)
    out["source"] = source
    return out


def evaluate(pin: dict, *, reason: str = "", fixture: str | None = None, url: str | None = None,
             now: _dt.datetime | None = None, lookup=None) -> dict:
    """The gate record. record['gate'] is 'pass', 'pass-with-reason' or 'fail'; record['errors'] says why."""
    reason = " ".join(str(reason or "").split())
    errors = pin_problems(pin)
    if reason and len(reason) < MIN_REASON_CHARS:
        errors.append(f"--allow-old-driver reason is too short ({len(reason)} chars); say why in words")
        reason = ""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    rec = {
        "schema": SCHEMA,
        "driver_version": pin.get("VERSION", ""),
        "driver_branch": pin.get("DRIVER_BRANCH", ""),
        "module_type": pin.get("MODULE_TYPE", ""),
        "driver_sha256": pin.get("SHA256", ""),
        "cuda_runtime": pin.get("CUDA_RUNTIME", ""),
        "cuda_driver_api": pin.get("CUDA_DRIVER_API", ""),
        "cuda_devel_image": pin.get("CUDA_DEVEL_IMAGE", ""),
        # ISS-316 / LEG580: recorded exception — not judged against latest PB.
        "legacy_driver_version": pin.get("LEGACY_VERSION", ""),
        "legacy_driver_branch": pin.get("LEGACY_DRIVER_BRANCH", ""),
        "legacy_cuda_driver_api": pin.get("LEGACY_CUDA_DRIVER_API", ""),
        "legacy_exception": (
            "ISS-316/LEG580: Maxwell/Pascal/Volta use LEGACY_* (580); "
            "freshness applies to VERSION (production branch) only"
            if pin.get("LEGACY_VERSION")
            else ""
        ),
        "latest_production_branch": "",
        "latest_released": "",
        "latest_source": "",
        "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "unknown",
        "allow_old_driver_reason": reason,
        "lookup_error": "",
        "gate": "fail",
        "errors": [],
    }
    try:
        latest = (lookup or lookup_latest)(fixture=fixture, url=url)
    except LookupError_ as exc:
        rec["lookup_error"] = str(exc)
        latest = None
    if latest:
        rec.update(latest_production_branch=latest["version"], latest_released=latest.get("released", ""),
                   latest_source=latest.get("source", ""))
        have, want = parse_version(rec["driver_version"]), parse_version(latest["version"])
        if have and want:
            c = _cmp(have, want)
            rec["status"] = "current" if c == 0 else ("ahead" if c > 0 else "behind")
    if rec["status"] in ("current", "ahead"):
        freshness_ok = True
    elif reason:
        freshness_ok = True
    else:
        freshness_ok = False
        if rec["status"] == "behind":
            errors.append(
                f"pinned NVIDIA driver {rec['driver_version']} is behind NVIDIA's latest production branch "
                f"{rec['latest_production_branch']} (released {rec['latest_released'] or '?'}). Bump "
                f"live-build/nvidia-driver.pin (and its CUDA runtime), or pass --allow-old-driver \"<reason>\"."
            )
        else:
            errors.append(
                "could not determine NVIDIA's latest production-branch Linux driver "
                f"({rec['lookup_error'] or 'no version'}). Refusing to bake an unchecked driver. Fix the "
                "network, or set STICKLLM_NVIDIA_PB_FIXTURE=<saved lookup JSON>, or pass "
                "--allow-old-driver \"<reason>\"."
            )
    rec["errors"] = errors
    if not errors and freshness_ok:
        rec["gate"] = "pass" if rec["status"] in ("current", "ahead") else "pass-with-reason"
    return rec


def stable_problem(rec: dict | None) -> str:
    """'' when an image with this NVIDIA record may go to stable; otherwise why not."""
    if not rec:
        return ("this image has no NVIDIA driver record (etc/stickllm/build-manifest.json); "
                "it was baked before the driver gate. Bake it again with scripts/build.sh")
    if rec.get("gate") not in ("pass", "pass-with-reason"):
        return f"the NVIDIA driver gate did not pass for this image (gate={rec.get('gate') or '?'})"
    reason = str(rec.get("allow_old_driver_reason") or "").strip()
    status = rec.get("status")
    live = str(rec.get("latest_source") or "") == "nvidia-api"
    if status in ("current", "ahead") and live:
        return ""
    if reason:
        return ""
    if status in ("current", "ahead"):
        return (f"driver {rec.get('driver_version')} was checked against {rec.get('latest_source') or '?'}, "
                "not NVIDIA's live lookup; stable needs a live check or a recorded --allow-old-driver reason")
    return (f"NVIDIA driver {rec.get('driver_version') or '?'} is {status or 'unknown'} versus the latest production "
            f"branch {rec.get('latest_production_branch') or '?'} and no --allow-old-driver reason is recorded")


def message(rec: dict | None) -> str:
    """One line for logs and Update Admin."""
    if not rec:
        return "NVIDIA driver: no record in this image"
    drv = rec.get("driver_version") or "?"
    cuda = rec.get("cuda_runtime") or "?"
    latest = rec.get("latest_production_branch") or "unknown"
    st = rec.get("status") or "unknown"
    words = {"current": "current production branch", "ahead": f"newer than production branch {latest}",
             "behind": f"BEHIND production branch {latest}", "unknown": "latest production branch unknown"}[st if st in STATUSES else "unknown"]
    line = f"NVIDIA driver {drv} (CUDA {cuda}): {words}"
    src = rec.get("latest_source") or ""
    if src and src != "nvidia-api":
        line += f" [checked against {src}]"
    if rec.get("allow_old_driver_reason"):
        line += f"; allowed: {rec['allow_old_driver_reason']}"
    return line


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pin", default=str(PIN))
    ap.add_argument("--allow-old-driver", default="", metavar="REASON")
    ap.add_argument("--fixture", default=None, help="saved NVIDIA lookup JSON (default: $STICKLLM_NVIDIA_PB_FIXTURE)")
    ap.add_argument("--url", default=None, help="lookup URL (default: NVIDIA; $STICKLLM_NVIDIA_PB_URL)")
    ap.add_argument("--write", default="", help="write the gate record JSON here")
    a = ap.parse_args(argv)
    try:
        pin = read_pin(a.pin)
    except OSError as exc:
        print(f"NVIDIA_DRIVER_GATE FAIL: cannot read {a.pin}: {exc}", file=sys.stderr)
        return 1
    rec = evaluate(pin, reason=a.allow_old_driver, fixture=a.fixture, url=a.url)
    if a.write:
        out = Path(a.write)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"NVIDIA_DRIVER_GATE {rec['gate'].upper()}: {message(rec)}")
    print(f"NVIDIA_DRIVER_GATE latest production branch: {rec['latest_production_branch'] or '(unknown)'}"
          f" from {rec['latest_source'] or '(no source)'}; checked {rec['checked_at']}")
    for e in rec["errors"]:
        print(f"NVIDIA_DRIVER_GATE ERROR: {e}", file=sys.stderr)
    return 0 if rec["gate"] != "fail" else 1


if __name__ == "__main__":
    raise SystemExit(main())
