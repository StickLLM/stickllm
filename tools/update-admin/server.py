#!/usr/bin/env python3
"""StickLLM Update Admin — localhost-only helper for USB sign + publish.

Bind: 127.0.0.1 only. Never logs, prints, or returns seed/token bytes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HOST = "127.0.0.1"
PORT = 8765
# Bump when routes/UI contract changes so a stale process is obvious.
UI_BUILD = "2026-12-13-break-glass"
ROOT = Path(__file__).resolve().parents[2]  # repo root (…/stickllm-v0812-int-wt)
STATIC = Path(__file__).resolve().parent / "static"
CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "StickLLM"
CONFIG_PATH = CONFIG_DIR / "update-admin.json"
BREAK_GLASS_LOG = CONFIG_DIR / "break-glass-grants.log"
DEFAULT_TOKEN = Path(r"C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt")
DEFAULT_BREAK_GLASS_PUBKEY = ROOT / "overlay" / "usr" / "local" / "share" / "stickllm" / "update-pubkey.json"
PUBLIC_BASE = "https://updates.stickllm.com"
SEED_NAMES = ("update-signing-seed.bin", "seed.bin")
LAB_REPAIR_PS1 = ROOT / "scripts" / "lab" / "a0-break-glass-repair.ps1"

sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_break_glass as bg  # noqa: E402
import stickllm_ed25519 as ed  # noqa: E402
import stickllm_updater as updater  # noqa: E402


def _bundle_module():
    """scripts/make-update-bundle.py: build, signing guards, post-sign verify."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("make_update_bundle", ROOT / "scripts" / "make-update-bundle.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def fingerprint(pub: bytes) -> str:
    h = hashlib.sha256(pub).hexdigest().upper()
    return ":".join(h[i : i + 4] for i in range(0, 32, 4))


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(doc: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CONFIG_PATH)


def removable_drives() -> list[str]:
    if os.name != "nt":
        return []
    import ctypes

    out = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == 2:
                out.append(root)
    return out


def find_seeds_on_drive(root: Path) -> list[Path]:
    hits: list[Path] = []
    try:
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.name in SEED_NAMES and p.stat().st_size == 32:
                hits.append(p)
            if len(hits) >= 20:
                break
    except OSError:
        pass
    return hits


class SeedNotConfirmed(PermissionError):
    """The operator has not confirmed this exact seed path on the page yet."""


def _same_path(a: Path | str, b: Path | str) -> bool:
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def seed_path_confirmed(seed_path: Path) -> bool:
    confirmed = load_config().get("confirmed_seed_path") or ""
    return bool(confirmed) and _same_path(seed_path, confirmed)


def confirm_seed_path(seed_path: Path) -> None:
    """Record the operator's OK for this exact path (path only; the file is not read here)."""
    cfg = load_config()
    cfg["seed_path"] = cfg["confirmed_seed_path"] = str(Path(seed_path).resolve())
    save_config(cfg)


def read_seed(seed_path: Path) -> bytearray:
    """The only place the seed file is read. Refuses until the page confirmed this exact path."""
    if not seed_path_confirmed(seed_path):
        raise SeedNotConfirmed(f"Confirm the key file path on the page first: {seed_path}")
    return bytearray(Path(seed_path).read_bytes())


def seed_info(seed_path: Path) -> dict:
    """Read seed from disk, return public metadata only. Seed never leaves this function as output."""
    raw = read_seed(seed_path)
    if len(raw) != 32:
        raise ValueError("seed file must be exactly 32 bytes")
    pub = ed.public_key(bytes(raw))
    for i in range(len(raw)):
        raw[i] = 0
    # wipe local reference promptly (best-effort)
    key_id_guess = "unknown"
    # sibling pubkey json if present
    for cand in (seed_path.parent / "update-pubkey.json", seed_path.parent.parent / "update-pubkey.json"):
        if cand.is_file():
            try:
                doc = json.loads(cand.read_text(encoding="utf-8"))
                if doc.get("public_key") == base64.b64encode(pub).decode():
                    key_id_guess = str(doc.get("key_id") or key_id_guess)
            except (OSError, ValueError):
                pass
    if key_id_guess == "unknown":
        # folder name stickllm-update-key-<id>
        parent = seed_path.parent.name
        if parent.startswith("stickllm-update-key-"):
            key_id_guess = parent[len("stickllm-update-key-") :]
        elif "lab" in str(seed_path).lower():
            key_id_guess = "lab-local"
        else:
            key_id_guess = "usb-key"
    info = {
        "path": str(seed_path),
        "key_id": key_id_guess,
        "fingerprint": fingerprint(pub),
        "public_key_b64": base64.b64encode(pub).decode(),
        "exists": True,
    }
    del raw
    return info


def log_break_glass_grant(*, stick_id: str, action: str, ttl_seconds: int, key_id: str) -> None:
    """Append one grant metadata line (no seed, no signature, no token)."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "stick_id": stick_id,
        "action": action,
        "ttl_seconds": int(ttl_seconds),
        "key_id": key_id,
    }
    with BREAK_GLASS_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, separators=(",", ":")) + "\n")


def break_glass_redeem_steps(*, grant_path: str, stick_host: str = "stickllm-test@10.0.0.165") -> str:
    """Exact scp/ssh/redeem lines (NOPASSWD is the helper path only)."""
    remote = "/tmp/grant.json"
    lines = [
        f"scp {grant_path} {stick_host}:{remote}",
        f"ssh {stick_host}",
        f"sudo -n /usr/local/sbin/stickllm-break-glass redeem {remote}",
        "",
        "Lab A0SYM1 one-shot (signs + copies + redeems + verifies):",
        f"powershell -NoProfile -ExecutionPolicy Bypass -File {LAB_REPAIR_PS1}",
    ]
    return "\n".join(lines)


def sign_break_glass_grant(
    *,
    seed_path: Path,
    stick_id: str,
    version: str,
    build_kind: str,
    action: str,
    token_ttl: int,
    action_args: dict | None,
    out_path: Path,
    pubkey_path: Path | None = None,
) -> dict:
    """Sign a break-glass grant with the same USB seed gate as update signing.

    Never stores or returns the seed. Wipes seed bytes before return.
    """
    if not seed_path_confirmed(seed_path):
        raise SeedNotConfirmed("Confirm the key file path first.")
    resolved = seed_path.resolve()
    if ROOT in resolved.parents or resolved == ROOT:
        raise ValueError("refusing a seed file inside the repo")
    pub_path = Path(pubkey_path or DEFAULT_BREAK_GLASS_PUBKEY)
    pub_doc = bg.load_pubkey_doc(pub_path)

    raw = read_seed(seed_path)
    seed = bytes(raw)
    for i in range(len(raw)):
        raw[i] = 0
    try:
        if len(seed) != 32:
            raise ValueError("seed must be 32 bytes")
        got = ed.public_key(seed)
        want = updater.b64d(pub_doc["public_key"])
        if got != want:
            raise ValueError(
                f"seed does not match update-pubkey.json key_id={pub_doc.get('key_id')} "
                "(wrong USB for this tree)"
            )
        args = dict(action_args or {})
        if action == "root_shell_boxed":
            args = bg.normalize_root_shell_args(args, token_ttl)
        elif action == "install_allowlisted_file":
            if not str(args.get("path") or "").strip():
                args["path"] = "/usr/local/lib/stickllm-qwengine.pin"
        elif action == "run_named_maintenance":
            args["name"] = "stickllm-hotfix"
        payload = bg.build_payload(
            key_id=str(pub_doc["key_id"]),
            stick_id=stick_id.strip(),
            version=str(version).strip().lstrip("v"),
            build_kind=build_kind,
            action=action,
            args=args,
            ttl_seconds=int(token_ttl),
        )
        doc = bg.sign_payload(payload, seed)
    finally:
        seed_ba = bytearray(seed)
        for i in range(len(seed_ba)):
            seed_ba[i] = 0
        del seed_ba
        del seed

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=2) + "\n"
    out_path.write_text(text, encoding="utf-8")
    log_break_glass_grant(
        stick_id=payload["stick_id"],
        action=payload["action"],
        ttl_seconds=token_ttl,
        key_id=payload["key_id"],
    )
    return {
        "ok": True,
        "grant_path": str(out_path.resolve()),
        "grant": doc,
        "payload": payload,
        "steps": break_glass_redeem_steps(grant_path=str(out_path.resolve())),
        "one_command": str(LAB_REPAIR_PS1) if LAB_REPAIR_PS1.is_file() else "",
        "log_path": str(BREAK_GLASS_LOG),
    }


def json_response(handler: BaseHTTPRequestHandler, code: int, obj: dict) -> None:
    body = json.dumps(obj, indent=2).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler: BaseHTTPRequestHandler) -> dict:
    n = int(handler.headers.get("Content-Length") or 0)
    if n <= 0 or n > 2_000_000:
        return {}
    raw = handler.rfile.read(n)
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return {}


def fetch_manifest(channel: str) -> dict:
    url = f"{PUBLIC_BASE}/v1/{channel}/manifest.json"
    req = urllib.request.Request(url, headers={"User-Agent": "StickLLM-UpdateAdmin/1", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read(64 * 1024)
            doc = json.loads(raw.decode("utf-8"))
            payload = doc.get("payload") or {}
            return {
                "ok": True,
                "channel": channel,
                "http": getattr(resp, "status", 200),
                "version": payload.get("version"),
                "bytes": payload.get("os_image_bytes"),
                "sha256_prefix": str(payload.get("os_image_sha256") or "")[:16],
                "notes": payload.get("notes") or "",
                "url": url,
            }
    except urllib.error.HTTPError as exc:
        return {"ok": False, "channel": channel, "http": exc.code, "error": f"HTTP {exc.code}", "url": url}
    except Exception as exc:
        return {"ok": False, "channel": channel, "error": str(exc)[:160], "url": url}


def _version_higher(candidate: str, current: str) -> bool:
    """True if candidate is strictly greater than current (X.Y.Z)."""
    try:
        a = updater.version_tuple(candidate)
        b = updater.version_tuple(current)
    except Exception:
        return False
    return a > b


def _bump_patch(version: str) -> str:
    try:
        major, minor, patch = updater.version_tuple(version)
        return f"{major}.{minor}.{patch + 1}"
    except Exception:
        return ""


def inspect_os_tar(path: Path | str) -> dict:
    """Read name/size/SLOT-MANIFEST version from one StickLLM-os-*.tar (or error)."""
    import tarfile

    p = Path(str(path or "").strip().strip('"'))
    if not str(path or "").strip():
        return {"ok": False, "message": "No update file path set."}
    if not p.is_file():
        return {"ok": False, "message": f"Update file not found: {p}"}
    try:
        with tarfile.open(p, "r") as tar:
            members = updater.safe_members(tar)
            names = {m.name.lstrip("./") for m in members}
            if "SLOT-MANIFEST" not in names:
                return {
                    "ok": False,
                    "message": f"{p.name} is not a StickLLM OS update (missing SLOT-MANIFEST).",
                    "path": str(p.resolve()),
                    "name": p.name,
                    "bytes": p.stat().st_size,
                }
            raw = tar.extractfile("SLOT-MANIFEST")
            slot_ver = ""
            if raw is not None:
                doc = json.loads(raw.read().decode("utf-8"))
                slot_ver = str(doc.get("version") or "")
        return {
            "ok": True,
            "path": str(p.resolve()),
            "name": p.name,
            "bytes": p.stat().st_size,
            "slot_version": slot_ver,
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": f"Could not read {p.name}: {type(exc).__name__}: {exc}"[:240],
            "path": str(p),
            "name": p.name,
        }


def check_bake_folder(bake_dir: str, version: str) -> dict:
    """Step 2 banner: do this version's IMG and ISO exist in the folder? File existence only."""
    raw = str(bake_dir or "").strip().strip('"')
    if not raw:
        return {"ok": False, "found": [], "missing": [], "message": "Enter the bake folder."}
    v = str(version or "").strip()
    try:
        updater.version_tuple(v)
    except Exception:
        return {"ok": False, "found": [], "missing": [], "message": "Enter the version (for example 0.8.25) to check the bake folder."}
    folder = Path(raw)
    if not folder.is_dir():
        return {"ok": False, "found": [], "missing": [raw], "message": f"Folder not found: {raw}"}
    names = [f"StickLLM-v{v}.img", f"StickLLM-v{v}-ab-source.iso"]
    found = [n for n in names if (folder / n).is_file()]
    missing = [n for n in names if n not in found]
    message = f"Missing in {raw}: {', '.join(missing)}" if missing else "Found: " + ", ".join(found)
    return {"ok": not missing, "found": found, "missing": missing, "message": message}


def _kind_checker():
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_build_kind", ROOT / "scripts" / "check-build-kind.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


KIND_SIDECAR = "build-kind.json"
_KIND_LOCK = threading.Lock()
_KIND_CACHE: dict[tuple, dict] = {}


def kind_message(kind: str) -> str:
    if kind == "release":
        return "Build kind: release (can go to stable)"
    if kind == "lab":
        return "Build kind: lab (lab channel only; stable refuses lab builds)"
    return f"Build kind: unknown ({kind or 'not stamped'}); stable refuses it"


def _read_kind_bg(key: tuple, iso: Path) -> None:
    try:
        kind, marker = _kind_checker().read_iso(iso, tmp_dir=iso.parent)
        kind = (kind or "").strip()
        res = {"state": "done", "kind": kind, "release_marker": bool(marker), "message": kind_message(kind)}
    except Exception as exc:
        res = {"state": "error", "kind": "", "message": f"Could not read the build kind from the ISO: {exc}"[:240]}
    with _KIND_LOCK:
        _KIND_CACHE[key] = res


def bake_build_kind(bake_dir: str, version: str) -> dict:
    """ISS-302 / KIND1: the bake ISO's etc/stickllm/build-kind, read in the background (display only).

    The stable guard in prepare reads the squashfs that is actually signed; this is for the page."""
    raw = str(bake_dir or "").strip().strip('"')
    v = str(version or "").strip()
    try:
        updater.version_tuple(v)
    except Exception:
        return {"state": "missing", "kind": "", "message": ""}
    iso = Path(raw) / f"StickLLM-v{v}-ab-source.iso" if raw else None
    if iso is None or not iso.is_file():
        return {"state": "missing", "kind": "", "message": ""}
    st = iso.stat()
    key = (str(iso.resolve()).lower(), st.st_mtime_ns, st.st_size)
    with _KIND_LOCK:
        hit = _KIND_CACHE.get(key)
        if hit is None:
            hit = {"state": "reading", "kind": "", "message": "Reading the build kind from the ISO…"}
            _KIND_CACHE[key] = hit
            threading.Thread(target=_read_kind_bg, args=(key, iso), daemon=True).start()
        return dict(hit)


def write_kind_sidecar(out_dir: Path, kind: str, version: str, sha256: str) -> None:
    doc = {"kind": kind, "version": version, "os_image_sha256": sha256,
           "note": "Written by Update Admin from the signed squashfs; stable publish requires kind=release."}
    (Path(out_dir) / KIND_SIDECAR).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def stable_kind_problem(bundle_dir: Path, pubkey_file: Path) -> str:
    """'' when this bundle may go to stable; otherwise why not (ISS-302: release builds only)."""
    side = Path(bundle_dir) / KIND_SIDECAR
    try:
        doc = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ("this bundle has no build-kind record; stable only takes bundles signed here "
                "from a release bake folder")
    kind = str(doc.get("kind") or "")
    if kind != "release":
        return f"this is a '{kind or 'unknown'}' build; only release builds go to stable"
    try:
        manifest = json.loads((Path(bundle_dir) / "manifest.json").read_text(encoding="utf-8"))
        payload = updater.verify_manifest(manifest, updater.load_pubkey(pubkey_file))
    except Exception as exc:
        return f"manifest does not verify: {exc}"[:200]
    if str(doc.get("os_image_sha256") or "") != payload.get("os_image_sha256"):
        return "the build-kind record belongs to a different update file; sign again from the bake folder"
    return ""


def _driver_gate():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "nvidia_driver_freshness", ROOT / "scripts" / "lib" / "nvidia_driver_freshness.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


# Item 39 / DRVGATE1: the bake's NVIDIA driver gate record (etc/stickllm/build-manifest.json
# "nvidia") rides with the signed bundle; stable refuses a driver behind NVIDIA's production
# branch unless the bake recorded an --allow-old-driver reason.
BUILD_MANIFEST_REL = "etc/stickllm/build-manifest.json"
DRIVER_SIDECAR = "nvidia-driver.json"
_DRIVER_LOCK = threading.Lock()
_DRIVER_CACHE: dict[tuple, dict] = {}


def read_image_nvidia(squash: Path, bundle_mod=None) -> dict | None:
    """The image's NVIDIA gate record, or None when the image has no build manifest."""
    mod = bundle_mod or _bundle_module()
    reader = getattr(mod, "read_squash_json", None)
    if reader is None:
        return None
    try:
        doc = reader(Path(squash), BUILD_MANIFEST_REL)
    except (FileNotFoundError, ValueError):
        return None
    nv = doc.get("nvidia") if isinstance(doc, dict) else None
    return nv if isinstance(nv, dict) and nv else None


def driver_payload(rec: dict | None) -> dict:
    gate = _driver_gate()
    problem = gate.stable_problem(rec)
    rec = rec or {}
    return {
        "driver_version": rec.get("driver_version", ""),
        "cuda_runtime": rec.get("cuda_runtime", ""),
        "status": rec.get("status", "") if rec else "missing",
        "latest_production_branch": rec.get("latest_production_branch", ""),
        "allow_old_driver_reason": rec.get("allow_old_driver_reason", ""),
        "stable_ok": not problem,
        "stable_problem": problem,
        "message": gate.message(rec or None),
    }


def _read_driver_bg(key: tuple, iso: Path) -> None:
    import tempfile

    try:
        km = _kind_checker()
        with tempfile.TemporaryDirectory(prefix="drv-iso-", dir=str(iso.parent)) as tmp:
            squash = km._extract(iso, "live/filesystem.squashfs", Path(tmp))
            if squash is None:
                raise RuntimeError(f"{iso.name}: could not extract live/filesystem.squashfs")
            man = km._extract(squash, BUILD_MANIFEST_REL, Path(tmp) / "m")
            doc = json.loads(man.read_text(encoding="utf-8")) if man else {}
        res = {"state": "done"} | driver_payload((doc or {}).get("nvidia") or None)
    except Exception as exc:
        res = {"state": "error", "message": f"Could not read the NVIDIA driver record from the ISO: {exc}"[:240]}
    with _DRIVER_LOCK:
        _DRIVER_CACHE[key] = res


def bake_driver_info(bake_dir: str, version: str) -> dict:
    """The bake ISO's NVIDIA driver record, read in the background (display only)."""
    raw = str(bake_dir or "").strip().strip('"')
    v = str(version or "").strip()
    try:
        updater.version_tuple(v)
    except Exception:
        return {"state": "missing", "message": ""}
    iso = Path(raw) / f"StickLLM-v{v}-ab-source.iso" if raw else None
    if iso is None or not iso.is_file():
        return {"state": "missing", "message": ""}
    st = iso.stat()
    key = (str(iso.resolve()).lower(), st.st_mtime_ns, st.st_size)
    with _DRIVER_LOCK:
        hit = _DRIVER_CACHE.get(key)
        if hit is None:
            hit = {"state": "reading", "message": "Reading the NVIDIA driver version from the ISO…"}
            _DRIVER_CACHE[key] = hit
            threading.Thread(target=_read_driver_bg, args=(key, iso), daemon=True).start()
        return dict(hit)


def write_driver_sidecar(out_dir: Path, rec: dict | None, version: str, sha256: str) -> None:
    doc = {"nvidia": rec or {}, "version": version, "os_image_sha256": sha256,
           "note": "Written by Update Admin from the signed squashfs (etc/stickllm/build-manifest.json)."}
    (Path(out_dir) / DRIVER_SIDECAR).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def stable_driver_problem(bundle_dir: Path, pubkey_file: Path) -> str:
    """'' when this bundle's NVIDIA driver may go to stable; otherwise why not."""
    side = Path(bundle_dir) / DRIVER_SIDECAR
    try:
        doc = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ("this bundle has no NVIDIA driver record; stable only takes bundles signed here "
                "from a bake that ran the driver gate")
    try:
        manifest = json.loads((Path(bundle_dir) / "manifest.json").read_text(encoding="utf-8"))
        payload = updater.verify_manifest(manifest, updater.load_pubkey(pubkey_file))
    except Exception as exc:
        return f"manifest does not verify: {exc}"[:200]
    if str(doc.get("os_image_sha256") or "") != payload.get("os_image_sha256"):
        return "the NVIDIA driver record belongs to a different update file; sign again from the bake folder"
    return _driver_gate().stable_problem(doc.get("nvidia") or None)


_PROG_LOCK = threading.Lock()
PROGRESS: dict = {"active": False, "phase": "", "steps": [], "bytes_done": 0, "bytes_total": 0}
PREPARE_STEPS = [("bake", "Check the bake folder (ISO + IMG hashes)"), ("kind", "Read the build kind + NVIDIA driver"),
                 ("sign", "Sign the update"), ("verify", "Verify the signed bundle")]
COMMIT_STEPS = [("upload_tar", "Upload the update file"), ("upload_manifest", "Upload the manifest"),
                ("verify_host", "Check the published manifest")]


def progress_start(phase: str, steps: list[tuple[str, str]]) -> None:
    with _PROG_LOCK:
        PROGRESS.update(active=True, phase=phase, bytes_done=0, bytes_total=0,
                        steps=[{"id": i, "label": label, "state": "pending"} for i, label in steps])


def progress_step(step_id: str, state: str) -> None:
    with _PROG_LOCK:
        for s in PROGRESS["steps"]:
            if s["id"] == step_id:
                s["state"] = state


def progress_bytes(done: int, total: int) -> None:
    with _PROG_LOCK:
        PROGRESS["bytes_done"], PROGRESS["bytes_total"] = int(done), int(total)


def progress_end(ok: bool) -> None:
    with _PROG_LOCK:
        for s in PROGRESS["steps"]:
            if s["state"] == "running":
                s["state"] = "done" if ok else "failed"
        PROGRESS["active"] = False


def progress_snapshot() -> dict:
    with _PROG_LOCK:
        snap = dict(PROGRESS)
        snap["steps"] = [dict(s) for s in PROGRESS["steps"]]
    total = len(snap["steps"]) or 1
    done = sum(s["state"] == "done" for s in snap["steps"])
    frac = 0.0
    running = [s for s in snap["steps"] if s["state"] == "running"]
    if running and running[0]["id"] == "upload_tar" and snap["bytes_total"]:
        frac = snap["bytes_done"] / snap["bytes_total"]
    snap["percent"] = round(100 * (done + frac) / total, 1)
    return snap


class ProgressClient:
    """Wraps the R2 client so upload bytes and steps land in PROGRESS; uploads are unchanged."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def put_file(self, key, path, *args, progress=None, **kwargs):
        def cb(done, total):
            progress_bytes(done, total)
            if progress:
                progress(done, total)

        progress_step("upload_tar", "running")
        out = self._inner.put_file(key, path, *args, progress=cb, **kwargs)
        progress_step("upload_tar", "done")
        return out

    def put_object(self, key, *args, **kwargs):
        progress_step("upload_manifest", "running")
        out = self._inner.put_object(key, *args, **kwargs)
        progress_step("upload_manifest", "done")
        return out


def find_newest_os_tar() -> dict:
    """Pick newest StickLLM-os-*.tar under out/ that has a SLOT-MANIFEST (no path typing)."""
    out_root = ROOT / "out"
    if not out_root.is_dir():
        return {"ok": False, "message": "No out/ folder yet. Put a StickLLM-os-*.tar under the repo out/ folder."}
    cands: list[Path] = []
    try:
        for p in out_root.rglob("StickLLM-os-*.tar"):
            if not p.is_file():
                continue
            name = p.name.lower()
            if "fixture" in str(p).lower() or "0.0.0" in name or "test.tar" in name:
                continue
            cands.append(p)
    except OSError as exc:
        return {"ok": False, "message": f"Could not scan out/: {type(exc).__name__}"}
    if not cands:
        return {"ok": False, "message": "No StickLLM-os-*.tar found under out/. Copy one there first."}
    cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for p in cands[:12]:
        info = inspect_os_tar(p)
        if info.get("ok"):
            return info
    return {
        "ok": False,
        "message": "Found .tar files but none looked like a valid StickLLM OS update (missing SLOT-MANIFEST).",
    }


def _key_status(p: Path, source: str) -> dict:
    """Key banner data. Reads the seed only when this exact path is already confirmed."""
    if not seed_path_confirmed(p):
        return {
            "ok": False,
            "needs_confirm": True,
            "path": str(p.resolve()),
            "source": source,
            "message": "Key file found. Check the path, then click Use this key file.",
        }
    info = seed_info(p)
    return {
        "ok": True,
        "key_id": info["key_id"],
        "fingerprint": info["fingerprint"],
        "path": info["path"],
        "source": source,
    }


def auto_detect_key() -> dict:
    """Find a 32-byte seed file (remembered path, else removable-drive scan) without reading it.

    The file is read only after the operator confirmed this exact path on the page
    (/api/confirm-seed-path); a new or changed path asks again.
    """
    cfg = load_config()
    remembered = Path(cfg.get("seed_path") or "")
    if str(remembered) not in ("", ".") and remembered.is_file() and remembered.stat().st_size == 32:
        try:
            return _key_status(remembered, "remembered")
        except Exception:
            pass
    hits: list[Path] = []
    for d in removable_drives():
        hits.extend(find_seeds_on_drive(Path(d)))
    # Prefer prod-looking paths
    hits.sort(key=lambda p: (0 if "prod" in str(p).lower() else 1, str(p)))
    for p in hits:
        try:
            cfg["seed_path"] = str(p.resolve())
            save_config(cfg)
            return _key_status(p, "scanned")
        except Exception:
            continue
    return {
        "ok": False,
        "message": "Insert your USB key (the one with update-signing-seed.bin), then click Retry.",
    }


def ready_payload() -> dict:
    key = auto_detect_key()
    file = find_newest_os_tar()
    lab = fetch_manifest("lab")
    stable = fetch_manifest("stable")
    suggested = ""
    if stable.get("ok") and stable.get("version"):
        suggested = _bump_patch(str(stable["version"]))
    elif lab.get("ok") and lab.get("version"):
        suggested = _bump_patch(str(lab["version"]))
    return {
        "ok": True,
        "ui_build": UI_BUILD,
        "key": key,
        "file": file,
        "published": {"lab": lab, "stable": stable},
        "suggested_version": suggested,
        "bake_dir": str(load_config().get("bake_dir") or ""),
        "repo": str(ROOT),
        "default_channel": "stable",
        "token_ok": DEFAULT_TOKEN.is_file(),
    }


def stick_status() -> dict:
    """Best-effort LAN probe of the lab stick (no secrets returned)."""
    host = load_config().get("stick_host") or "10.0.0.165"
    out: dict = {"host": host, "reachable": False}
    try:
        req = urllib.request.Request(
            f"http://{host}/api/health",
            headers={"User-Agent": "StickLLM-UpdateAdmin/1", "X-StickLLM-Client": "ui"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            # Do not forward ssh_password or similar fields
            raw = json.loads(resp.read(256_000).decode("utf-8", "replace"))
            out["reachable"] = True
            out["version"] = raw.get("version")
            out["vault"] = (raw.get("vault") or {}).get("status")
    except Exception as exc:
        out["error"] = type(exc).__name__
        return out
    # Best-effort: read public update-pubkey.json via Files API (pair may be required).
    try:
        req2 = urllib.request.Request(
            f"http://{host}/api/files/read?path=/usr/local/share/stickllm/update-pubkey.json",
            headers={"User-Agent": "StickLLM-UpdateAdmin/1", "X-StickLLM-Client": "ui"},
        )
        with urllib.request.urlopen(req2, timeout=4) as resp2:
            body = resp2.read(8192).decode("utf-8", "replace")
            doc = json.loads(body)
            pub_b64 = str(doc.get("public_key") or "")
            pub = base64.b64decode(pub_b64) if pub_b64 else b""
            out["pubkey"] = {
                "key_id": doc.get("key_id"),
                "fingerprint": fingerprint(pub) if len(pub) == 32 else "",
            }
    except urllib.error.HTTPError as exc:
        out["pubkey_error"] = f"HTTP {exc.code} (pair may be required)"
    except Exception as exc:
        out["pubkey_error"] = type(exc).__name__
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "StickLLMUpdateAdmin/1"

    def log_message(self, fmt: str, *args) -> None:
        # Never log request bodies (may contain paths; still avoid noise/secrets).
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _only_loopback(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1")

    def do_GET(self) -> None:
        if not self._only_loopback():
            self.send_error(403, "localhost only")
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._static("index.html", "text/html; charset=utf-8")
            return
        if path == "/app.js":
            self._static("app.js", "text/javascript; charset=utf-8")
            return
        if path == "/style.css":
            self._static("style.css", "text/css; charset=utf-8")
            return
        if path == "/api/config":
            cfg = load_config()
            # Preferred local lab test bundle (Path L e2e) — tar file for "Existing tar".
            lab_tar = ROOT / "out" / "update-0.8.17-lab" / "StickLLM-os-0.8.17.tar"
            lab_bundle = ROOT / "out" / "update-0.8.17-lab"
            fixture_tar = ROOT / "out" / "update-admin-fixture" / "StickLLM-os-0.0.0-test.tar"
            defaults = {
                "existing_tar": str(lab_tar) if lab_tar.is_file() else "",
                "bundle_dir": str(lab_bundle) if lab_bundle.is_dir() else "",
                "fixture_tar": str(fixture_tar) if fixture_tar.is_file() else "",
                "out_dir": str(ROOT / "out" / "update-0.8.17-lab-resign"),
                "version": "0.8.17",
                "min_from": "0.8.16",
                "notes": "LAB TEST — resign via Update Admin",
                "note": (
                    "Use Existing tar (the .tar file), not a slot/squashfs path. "
                    "No separate next-version slot tree is present on this PC; "
                    "the Path L lab bundle tar is the file to sign."
                ),
            }
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "repo": str(ROOT),
                    "seed_path": cfg.get("seed_path") or "",
                    "stick_host": cfg.get("stick_host") or "10.0.0.165",
                    "default_token_exists": DEFAULT_TOKEN.is_file(),
                    "lab_pubkey": str(ROOT / "docs" / "update-pubkey.lab-2026-12.json"),
                    "prod_pubkey": str(ROOT / "docs" / "update-pubkey.prod-2026-12.json"),
                    "defaults": defaults,
                },
            )
            return
        if path == "/api/drives":
            drives = []
            for d in removable_drives():
                seeds = find_seeds_on_drive(Path(d))
                meta: dict = {}
                for p in seeds:
                    try:
                        info = seed_info(p)
                        meta[str(p)] = {
                            "key_id": info["key_id"],
                            "fingerprint": info["fingerprint"],
                        }
                    except Exception as exc:
                        meta[str(p)] = {"error": str(exc)[:120]}
                drives.append({"root": d, "seed_files": [str(p) for p in seeds], "seed_meta": meta})
            json_response(self, 200, {"ok": True, "drives": drives})
            return
        if path == "/api/seed-status":
            cfg = load_config()
            sp = Path(cfg.get("seed_path") or "")
            if not sp.is_file():
                json_response(self, 200, {"ok": True, "present": False, "message": "No seed path remembered, or the USB is not inserted."})
                return
            if not seed_path_confirmed(sp):
                json_response(self, 200, _key_status(sp, "remembered") | {"present": True})
                return
            try:
                info = seed_info(sp)
                json_response(
                    self,
                    200,
                    {
                        "ok": True,
                        "present": True,
                        "path": info["path"],
                        "key_id": info["key_id"],
                        "fingerprint": info["fingerprint"],
                        # public_key_b64 is public; still useful for matching
                        "public_key_b64": info["public_key_b64"],
                    },
                )
            except Exception as exc:
                json_response(self, 200, {"ok": False, "present": False, "error": str(exc)[:200]})
            return
        if path == "/api/status":
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "lab": fetch_manifest("lab"),
                    "stable": fetch_manifest("stable"),
                    "stick": stick_status(),
                },
            )
            return
        if path == "/api/ready":
            json_response(self, 200, ready_payload())
            return
        if path == "/api/inspect-tar":
            qs = parse_qs(urlparse(self.path).query)
            raw_path = (qs.get("path") or [""])[0]
            json_response(self, 200, inspect_os_tar(raw_path))
            return
        if path == "/api/check-bake":
            qs = parse_qs(urlparse(self.path).query)
            json_response(self, 200, check_bake_folder((qs.get("dir") or [""])[0], (qs.get("version") or [""])[0]))
            return
        if path == "/api/build-kind":
            qs = parse_qs(urlparse(self.path).query)
            json_response(self, 200, bake_build_kind((qs.get("dir") or [""])[0], (qs.get("version") or [""])[0]))
            return
        if path == "/api/driver":
            qs = parse_qs(urlparse(self.path).query)
            json_response(self, 200, bake_driver_info((qs.get("dir") or [""])[0], (qs.get("version") or [""])[0]))
            return
        if path == "/api/progress":
            json_response(self, 200, progress_snapshot())
            return
        if path == "/api/break-glass/meta":
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "actions": sorted(bg.ACTIONS),
                    "default_token_ttl": bg.DEFAULT_TTL_SECONDS,
                    "max_ttl": bg.MAX_ROOT_SHELL_TTL,
                    "default_shell_ttl": 300,
                    "default_out": str(Path(r"D:\stickllm-build\grant.json")),
                    "one_command": str(LAB_REPAIR_PS1) if LAB_REPAIR_PS1.is_file() else "",
                    "log_path": str(BREAK_GLASS_LOG),
                },
            )
            return
        self.send_error(404)

    def do_POST(self) -> None:
        if not self._only_loopback():
            self.send_error(403, "localhost only")
            return
        path = urlparse(self.path).path
        body = read_json(self)
        if path in ("/api/remember-seed-path", "/api/confirm-seed-path"):
            p = Path(str(body.get("path") or "")).expanduser()
            if not p.is_file():
                json_response(self, 400, {"ok": False, "error": "That file does not exist. Insert the USB and pick the seed file."})
                return
            if p.stat().st_size != 32:
                json_response(self, 400, {"ok": False, "error": "Seed file must be exactly 32 bytes."})
                return
            if path == "/api/remember-seed-path":
                cfg = load_config()
                cfg["seed_path"] = str(p.resolve())
                save_config(cfg)
                json_response(self, 200, _key_status(p, "remembered"))
                return
            # The operator clicked "Use this key file" for exactly this path.
            confirm_seed_path(p)
            try:
                info = seed_info(p)
            except Exception as exc:
                json_response(self, 400, {"ok": False, "error": str(exc)[:200]})
                return
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "path": info["path"],
                    "key_id": info["key_id"],
                    "fingerprint": info["fingerprint"],
                    "public_key_b64": info["public_key_b64"],
                    "message": "Key file confirmed (path only is remembered; the seed stays on the USB).",
                },
            )
            return
        if path == "/api/sign":
            self._sign(body)
            return
        if path == "/api/break-glass/sign":
            self._break_glass_sign(body)
            return
        if path == "/api/publish":
            self._publish(body)
            return
        if path == "/api/ship":
            self._ship(body)
            return
        self.send_error(404)

    def _static(self, name: str, ctype: str) -> None:
        p = STATIC / name
        if not p.is_file():
            self.send_error(404)
            return
        data = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _break_glass_sign(self, body: dict) -> None:
        cfg = load_config()
        seed_path = Path(str(body.get("seed_path") or cfg.get("seed_path") or ""))
        if not seed_path.is_file():
            json_response(self, 400, {"ok": False, "error": "Insert the USB and confirm the key file first."})
            return
        if not seed_path_confirmed(seed_path):
            json_response(self, 400, _key_status(seed_path, "break-glass") | {"error": "Confirm the key file path first."})
            return
        stick_id = str(body.get("stick_id") or "").strip()
        version = str(body.get("version") or "").strip().lstrip("v")
        build_kind = str(body.get("build_kind") or "lab").strip()
        action = str(body.get("action") or "root_shell_boxed").strip()
        out_raw = str(body.get("out_path") or r"D:\stickllm-build\grant.json").strip()
        if not stick_id or len(stick_id) < 8:
            json_response(self, 400, {"ok": False, "error": "stick-id is required (from Settings → About or stickllm-break-glass --stick-id)."})
            return
        if build_kind not in ("lab", "release"):
            json_response(self, 400, {"ok": False, "error": "build-kind must be lab or release"})
            return
        if action not in bg.ACTIONS:
            json_response(self, 400, {"ok": False, "error": f"action must be one of: {', '.join(sorted(bg.ACTIONS))}"})
            return
        try:
            updater.version_tuple(version)
        except Exception:
            json_response(self, 400, {"ok": False, "error": "version must look like X.Y.Z"})
            return
        try:
            token_ttl = int(body.get("ttl_seconds") if body.get("ttl_seconds") not in (None, "") else bg.DEFAULT_TTL_SECONDS)
        except (TypeError, ValueError):
            json_response(self, 400, {"ok": False, "error": "ttl_seconds must be an integer"})
            return
        if token_ttl < 1 or token_ttl > bg.MAX_ROOT_SHELL_TTL:
            json_response(self, 400, {"ok": False, "error": f"ttl_seconds must be 1..{bg.MAX_ROOT_SHELL_TTL}"})
            return
        action_args: dict = {}
        if action == "root_shell_boxed":
            raw_shell = body.get("shell_ttl_seconds")
            if raw_shell not in (None, ""):
                action_args["ttl_seconds"] = raw_shell
        elif action == "install_allowlisted_file":
            action_args["path"] = str(body.get("install_path") or "/usr/local/lib/stickllm-qwengine.pin").strip()
        elif action == "run_named_maintenance":
            action_args["name"] = "stickllm-hotfix"
        out_path = Path(out_raw)
        try:
            result = sign_break_glass_grant(
                seed_path=seed_path,
                stick_id=stick_id,
                version=version,
                build_kind=build_kind,
                action=action,
                token_ttl=token_ttl,
                action_args=action_args,
                out_path=out_path,
            )
        except SeedNotConfirmed:
            json_response(self, 400, _key_status(seed_path, "break-glass") | {"error": "Confirm the key file path first."})
            return
        except bg.BreakGlassError as exc:
            json_response(self, 400, {"ok": False, "error": str(exc)[:300]})
            return
        except Exception as exc:
            json_response(self, 400, {"ok": False, "error": str(exc)[:300]})
            return
        # Never include seed. grant JSON is the signed public token only.
        json_response(self, 200, result)

    def _sign(self, body: dict) -> None:
        cfg = load_config()
        seed_path = Path(str(body.get("seed_path") or cfg.get("seed_path") or ""))
        if not seed_path.is_file():
            json_response(self, 400, {"ok": False, "error": "Insert the USB and remember the seed path first."})
            return
        version = str(body.get("version") or "").strip()
        channel = str(body.get("channel") or "lab").strip()
        if channel not in ("lab", "stable"):
            json_response(self, 400, {"ok": False, "error": "channel must be lab or stable"})
            return
        try:
            updater.version_tuple(version)
        except Exception:
            json_response(self, 400, {"ok": False, "error": "version must look like X.Y.Z"})
            return
        min_from = str(body.get("min_from") or _bundle_module().MIN_FROM_DEFAULT).strip()
        notes = str(body.get("notes") or "")
        slot_dir = Path(str(body.get("slot_dir") or ""))
        existing_tar = Path(str(body.get("existing_tar") or ""))
        out_dir = Path(str(body.get("out_dir") or (ROOT / "out" / f"update-{version}-{channel}")))
        url = f"{PUBLIC_BASE}/v1/{channel}/StickLLM-os-{version}.tar"

        if not seed_path_confirmed(seed_path):
            json_response(self, 400, _key_status(seed_path, "sign") | {"error": "Confirm the key file path first."})
            return
        kind = ""
        if slot_dir.is_dir() and not existing_tar.is_file():
            try:
                kind = _bundle_module().read_build_kind(slot_dir / "live" / "filesystem.squashfs")
            except Exception as exc:
                if channel == "stable":
                    json_response(self, 400, {"ok": False, "error": f"Could not read the build kind: {exc}"[:300]})
                    return
        if channel == "stable" and kind != "release":
            json_response(self, 400, {"ok": False, "error": (
                f"this is a '{kind}' build; only release builds go to stable" if kind else
                "Stable updates are signed from a release bake (slot directory), not from an old .tar.")})
            return
        nvidia = None
        if kind:
            nvidia = read_image_nvidia(slot_dir / "live" / "filesystem.squashfs")
            problem = _driver_gate().stable_problem(nvidia) if channel == "stable" else ""
            if problem:
                json_response(self, 400, {"ok": False, "error": f"Stable refused: {problem}"[:300]})
                return
        try:
            raw = read_seed(seed_path)
            seed = bytes(raw)
            for i in range(len(raw)):
                raw[i] = 0
            if len(seed) != 32:
                raise ValueError("seed must be 32 bytes")
            pub = ed.public_key(seed)
            info = seed_info(seed_path)

            if existing_tar.is_file():
                # ISS-221: version bumps must rewrite SLOT-MANIFEST inside the tar
                # (not just rename/copy). Otherwise the stick fails install with
                # "slot manifest is for a different version".
                import importlib.util

                spec = importlib.util.spec_from_file_location(
                    "make_update_bundle", ROOT / "scripts" / "make-update-bundle.py"
                )
                mod = importlib.util.module_from_spec(spec)
                assert spec.loader
                spec.loader.exec_module(mod)
                out_dir.mkdir(parents=True, exist_ok=True)
                allow_relabel = channel == "lab" and bool(body.get("allow_relabel"))
                doc = mod.build_from_existing_tar(
                    existing_tar,
                    version,
                    url,
                    seed,
                    out_dir,
                    min_from,
                    notes,
                    allow_relabel=allow_relabel,
                )
            elif slot_dir.is_dir():
                import importlib.util

                spec = importlib.util.spec_from_file_location(
                    "make_update_bundle", ROOT / "scripts" / "make-update-bundle.py"
                )
                mod = importlib.util.module_from_spec(spec)
                assert spec.loader
                spec.loader.exec_module(mod)
                allow_relabel = channel == "lab" and bool(body.get("allow_relabel"))
                doc = mod.build(
                    slot_dir,
                    version,
                    url,
                    seed,
                    out_dir,
                    min_from,
                    notes,
                    allow_relabel=allow_relabel,
                )
            else:
                json_response(
                    self,
                    400,
                    {
                        "ok": False,
                        "error": "Provide an existing StickLLM-os-*.tar path, or a slot directory with live/vmlinuz, initrd.img, filesystem.squashfs.",
                    },
                )
                return

            # verify with derived public key (never return seed)
            got = updater.verify_manifest(doc, pub)
            if kind:
                write_kind_sidecar(out_dir, kind, version, got["os_image_sha256"])
                write_driver_sidecar(out_dir, nvidia, version, got["os_image_sha256"])
            # also write a pubkey sidecar for publish step
            pub_doc = {
                "alg": "ed25519",
                "key_id": info["key_id"],
                "public_key": base64.b64encode(pub).decode(),
                "note": "Written by Update Admin after sign (public half only).",
            }
            pub_path = out_dir / "signing-pubkey.json"
            pub_path.write_text(json.dumps(pub_doc, indent=2) + "\n", encoding="utf-8")
            del seed
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "verify": "PASS",
                    "bundle_dir": str(out_dir),
                    "manifest": str(out_dir / "manifest.json"),
                    "tar": str(out_dir / f"StickLLM-os-{version}.tar"),
                    "pubkey_file": str(pub_path),
                    "key_id": info["key_id"],
                    "fingerprint": info["fingerprint"],
                    "payload": {
                        "version": got["version"],
                        "os_image_url": got["os_image_url"],
                        "os_image_sha256": got["os_image_sha256"],
                        "os_image_bytes": got["os_image_bytes"],
                        "min_version_to_update_from": got["min_version_to_update_from"],
                        "notes": got.get("notes") or "",
                    },
                },
            )
        except Exception as exc:
            json_response(self, 400, {"ok": False, "verify": "FAIL", "error": str(exc)[:300]})

    def _publish(self, body: dict) -> None:
        import importlib.util

        channel = str(body.get("channel") or "lab")
        confirm = str(body.get("confirm_stable") or "")
        bundle_dir = Path(str(body.get("bundle_dir") or ""))
        pubkey_file = Path(str(body.get("pubkey_file") or ""))
        token_file = Path(str(body.get("token_file") or DEFAULT_TOKEN))
        dry_run = bool(body.get("dry_run"))
        if channel == "stable":
            # Hard stop for this admin session unless explicitly confirmed —
            # still requires the magic phrase. Caller policy: no accidental stable.
            if confirm != "PUBLISH-STABLE":
                json_response(
                    self,
                    400,
                    {
                        "ok": False,
                        "error": "Stable publish requires typing PUBLISH-STABLE. Lab channel does not.",
                    },
                )
                return
        if not bundle_dir.is_dir():
            json_response(self, 400, {"ok": False, "error": "bundle_dir missing"})
            return
        if not pubkey_file.is_file():
            # fall back to sidecar from sign
            cand = bundle_dir / "signing-pubkey.json"
            if cand.is_file():
                pubkey_file = cand
            else:
                json_response(self, 400, {"ok": False, "error": "pubkey_file missing"})
                return
        if channel == "stable":
            problem = stable_kind_problem(bundle_dir, pubkey_file) or stable_driver_problem(bundle_dir, pubkey_file)
            if problem:
                json_response(self, 400, {"ok": False, "error": f"NOT PUBLISHED: {problem}"[:300]})
                return
        if not token_file.is_file() and not dry_run:
            json_response(
                self,
                400,
                {"ok": False, "error": f"R2 token file not found at {token_file}"},
            )
            return
        spec = importlib.util.spec_from_file_location("publish_update", ROOT / "scripts" / "publish-update.py")
        pub_mod = importlib.util.module_from_spec(spec)
        assert spec.loader
        spec.loader.exec_module(pub_mod)
        try:
            plan = pub_mod.plan(bundle_dir, channel, pubkey_path=pubkey_file, confirm_stable=confirm)
        except Exception as exc:
            json_response(self, 400, {"ok": False, "error": str(exc)[:300]})
            return
        summary = {
            "channel": plan["channel"],
            "key_id": plan["key_id"],
            "version": plan["version"],
            "tar_key": plan["tar_key"],
            "manifest_key": plan["manifest_key"],
            "tar_bytes": plan["tar_bytes"],
        }
        if dry_run:
            json_response(self, 200, {"ok": True, "dry_run": True, "plan": summary})
            return
        progress_start("commit", COMMIT_STEPS)
        try:
            client = ProgressClient(pub_mod.r2_s3.R2Client(pub_mod.r2_s3.load_credentials(token_file), pub_mod.BUCKET))
            pub_mod.publish(plan, client)
        except Exception as exc:
            progress_end(False)
            json_response(self, 400, {"ok": False, "error": f"NOT PUBLISHED: {exc}"[:300]})
            return
        progress_step("verify_host", "running")
        verify = fetch_manifest(channel)
        progress_step("verify_host", "done" if verify.get("version") == plan["version"] else "failed")
        progress_end(True)
        json_response(self, 200, {"ok": True, "published": True, "plan": summary, "verify": verify})

    def _ship(self, body: dict) -> None:
        """Idiot-proof flow: prepare (sign + dry-run) or commit (upload after Yes)."""
        import importlib.util

        phase = str(body.get("phase") or "prepare").strip()
        if phase == "commit":
            # Reuse publish path; Yes button supplies PUBLISH-STABLE for stable.
            body = dict(body)
            body["dry_run"] = False
            if str(body.get("channel") or "stable") == "stable":
                body["confirm_stable"] = "PUBLISH-STABLE"
            self._publish(body)
            return

        # --- prepare ---
        channel = str(body.get("channel") or "stable").strip()
        if channel not in ("lab", "stable"):
            json_response(
                self,
                400,
                {"ok": False, "error": "Channel must be stable or lab.", "hint": "Use Advanced to switch."},
            )
            return
        version = str(body.get("version") or "").strip()
        try:
            updater.version_tuple(version)
        except Exception:
            json_response(
                self,
                400,
                {
                    "ok": False,
                    "error": "Version must look like 0.8.19 (three numbers).",
                    "hint": "Fix the version box and try again.",
                },
            )
            return
        published = fetch_manifest(channel)
        if published.get("ok") and published.get("version"):
            cur = str(published["version"])
            if not _version_higher(version, cur):
                json_response(
                    self,
                    400,
                    {
                        "ok": False,
                        "error": f"Version {version} is not higher than what is already on {channel} ({cur}).",
                        "hint": f"Use a bigger number than {cur}, for example {_bump_patch(cur) or 'the next patch'}.",
                    },
                )
                return
        if not DEFAULT_TOKEN.is_file():
            json_response(
                self,
                400,
                {
                    "ok": False,
                    "error": "The R2 token file is missing on this PC.",
                    "hint": f"Put the Cloudflare R2 token file at {DEFAULT_TOKEN} (signing still needs the USB).",
                },
            )
            return

        cfg = load_config()
        seed_path = Path(cfg.get("seed_path") or "")
        if not seed_path.is_file():
            key = auto_detect_key()
            if not key.get("ok"):
                json_response(
                    self,
                    400,
                    {
                        "ok": False,
                        "error": key.get("message") or "USB key not found.",
                        "hint": "Insert the prod USB key and click Retry.",
                    },
                )
                return
            seed_path = Path(key["path"])
        if not seed_path_confirmed(seed_path):
            json_response(
                self,
                400,
                _key_status(seed_path, "ship")
                | {"error": f"Confirm the key file first: {seed_path}", "hint": "Click Use this key file in step 1."},
            )
            return

        bake_dir = str(body.get("bake_dir") or "").strip().strip('"')
        existing = Path(str(body.get("existing_tar") or ""))
        if bake_dir:
            cfg["bake_dir"] = bake_dir
            save_config(cfg)
        elif channel == "stable":
            json_response(
                self,
                400,
                {
                    "ok": False,
                    "error": "Stable updates are signed from the bake folder, not from an old .tar.",
                    "hint": "Set Bake folder to the folder with StickLLM-v<ver>.img and StickLLM-v<ver>-ab-source.iso.",
                },
            )
            return
        elif not existing.is_file():
            found = find_newest_os_tar()
            if not found.get("ok"):
                json_response(
                    self,
                    400,
                    {
                        "ok": False,
                        "error": found.get("message") or "No update file found.",
                        "hint": "Put a StickLLM-os-*.tar under the repo out/ folder.",
                    },
                )
                return
            existing = Path(found["path"])

        bundle_mod = _bundle_module()
        # Never default to the published version: the host offers only the newest manifest,
        # so sticks older than it would be stranded.
        min_from = str(body.get("min_from") or "").strip() or bundle_mod.MIN_FROM_DEFAULT
        notes = str(body.get("notes") or "").strip()
        if not notes:
            notes = f"StickLLM {version} ({channel})"
        out_dir = Path(str(body.get("out_dir") or (ROOT / "out" / f"update-{version}-{channel}")))
        url = f"{PUBLIC_BASE}/v1/{channel}/StickLLM-os-{version}.tar"

        handover = Path(str(body["handover_pubkey"])) if body.get("handover_pubkey") else None
        checks: list[str] = []
        source_info: dict = {}
        osa = None
        seed = bytearray()
        kind = ""
        nvidia = None
        progress_start("prepare", PREPARE_STEPS)
        try:
            progress_step("bake", "running")
            if bake_dir:
                # Guard: slot = live/* of the baked ISO, equal to OS-A of the flashed IMG.
                osa, lines = bundle_mod.prepare_slot_from_bake(Path(bake_dir), version)
                checks += lines
                progress_step("bake", "done")
                progress_step("kind", "running")
                slot = Path(bake_dir) / "update-slot"
                squash = slot / "live" / "filesystem.squashfs"
                kind = bundle_mod.read_build_kind(squash)
                if channel == "stable" and kind != "release":
                    raise ValueError(f"this is a '{kind}' build; only release builds go to stable")
                image_key = bundle_mod.read_squash_pubkey(squash)
                checks.append(f"PASS  image trusts update key {image_key.get('key_id')} ({kind} build)")
                checks.append(f"PASS  build kind {kind}" + (" (stable allowed)" if kind == "release" else " (lab channel only)"))
                nvidia = read_image_nvidia(squash, bundle_mod)
                driver_gate = _driver_gate()
                driver_problem = driver_gate.stable_problem(nvidia)
                if channel == "stable" and driver_problem:
                    raise ValueError(f"stable refused: {driver_problem}")
                checks.append(("PASS  " if not driver_problem else "WARN  ") + driver_gate.message(nvidia)
                              + ("" if not driver_problem else f" (stable would refuse: {driver_problem})"))
                progress_step("kind", "done")
            else:
                source_info = inspect_os_tar(existing)
                progress_step("bake", "done")
                progress_step("kind", "skipped")
            progress_step("sign", "running")
            seed = read_seed(seed_path)
            if len(seed) != 32:
                raise ValueError("seed must be 32 bytes")
            info = seed_info(seed_path)
            pub = ed.public_key(bytes(seed))
            out_dir.mkdir(parents=True, exist_ok=True)
            # Guard (inside build): the seed must be the key the image trusts.
            if bake_dir:
                doc = bundle_mod.build(
                    slot, version, url, bytes(seed), out_dir, min_from, notes, handover_pubkey=handover
                )
            else:
                # ISS-231 / VER2: refuse label≠squash unless lab channel + allow_relabel.
                allow_relabel = channel == "lab" and bool(body.get("allow_relabel"))
                doc = bundle_mod.build_from_existing_tar(
                    existing, version, url, bytes(seed), out_dir, min_from, notes,
                    allow_relabel=allow_relabel, handover_pubkey=handover,
                )
            got = updater.verify_manifest(doc, pub)
            pub_doc = {
                "alg": "ed25519",
                "key_id": info["key_id"],
                "public_key": base64.b64encode(pub).decode(),
                "note": "Written by Update Admin after sign (public half only).",
            }
            pub_path = out_dir / "signing-pubkey.json"
            pub_path.write_text(json.dumps(pub_doc, indent=2) + "\n", encoding="utf-8")
            (out_dir / KIND_SIDECAR).unlink(missing_ok=True)
            (out_dir / DRIVER_SIDECAR).unlink(missing_ok=True)
            progress_step("sign", "done")
            progress_step("verify", "running")
            if bake_dir:
                signer = json.loads(handover.read_text(encoding="utf-8")) if handover else image_key
                ok, lines = bundle_mod.verify_bundle(out_dir, version, url, signer, min_from, osa)
                checks += lines
                if not ok:
                    raise ValueError("signed bundle FAILED verification; do not publish it")
                write_kind_sidecar(out_dir, kind, version, got["os_image_sha256"])
                write_driver_sidecar(out_dir, nvidia, version, got["os_image_sha256"])
            progress_step("verify", "done")
            progress_end(True)
        except Exception as exc:
            progress_end(False)
            json_response(
                self,
                400,
                {
                    "ok": False,
                    "error": f"Could not sign: {exc}"[:300],
                    "checks": checks,
                    "hint": "Check the USB key is inserted and the bake folder holds this version's IMG and ISO.",
                },
            )
            return
        finally:
            for i in range(len(seed)):
                seed[i] = 0

        # Dry-run publish plan (never uploads).
        pub_spec = importlib.util.spec_from_file_location("publish_update", ROOT / "scripts" / "publish-update.py")
        pub_mod = importlib.util.module_from_spec(pub_spec)
        assert pub_spec.loader
        pub_spec.loader.exec_module(pub_mod)
        try:
            plan = pub_mod.plan(
                out_dir,
                channel,
                pubkey_path=pub_path,
                confirm_stable="PUBLISH-STABLE" if channel == "stable" else "",
            )
        except Exception as exc:
            msg = str(exc)
            hint = "Fix the problem above and try again."
            if "already exists" in msg.lower():
                hint = (
                    "That version’s file is already on the host and cannot be overwritten. "
                    "Bump the version number (for example to the next patch) and try again."
                )
            json_response(self, 400, {"ok": False, "error": msg[:300], "hint": hint})
            return

        json_response(
            self,
            200,
            {
                "ok": True,
                "phase": "prepare",
                "key_id": info["key_id"],
                "fingerprint": info["fingerprint"],
                "bundle_dir": str(out_dir),
                "pubkey_file": str(pub_path),
                "tar_name": f"StickLLM-os-{version}.tar",
                "checks": checks,
                "min_from": min_from,
                "source_path": str(Path(bake_dir).resolve()) if bake_dir else str(existing.resolve()),
                "source_name": f"bake folder (StickLLM-v{version}.img + ISO)" if bake_dir else existing.name,
                "source_slot_version": str((source_info or {}).get("slot_version") or ""),
                "source_ok": bool((source_info or {}).get("ok")),
                "payload": {
                    "version": got["version"],
                    "os_image_bytes": got["os_image_bytes"],
                    "os_image_sha256": got["os_image_sha256"],
                    "notes": got.get("notes") or "",
                },
                "plan": {
                    "channel": plan["channel"],
                    "key_id": plan["key_id"],
                    "version": plan["version"],
                    "tar_key": plan["tar_key"],
                    "manifest_key": plan["manifest_key"],
                    "tar_bytes": plan["tar_bytes"],
                },
            },
        )


def main() -> int:
    if not STATIC.is_dir():
        print(f"missing static dir: {STATIC}", file=sys.stderr)
        return 2
    for name in ("index.html", "app.js", "style.css"):
        if not (STATIC / name).is_file():
            print(f"missing static file: {STATIC / name}", file=sys.stderr)
            return 2
    # Never stack multiple Admins on the same port (Windows can allow it with
    # SO_REUSEADDR; clients then hit a random stale process → plain 404 pages).
    ThreadingHTTPServer.allow_reuse_address = False
    try:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(
            f"ERROR: port {PORT} is already in use ({exc}).\n"
            "Another Update Admin is still running.\n"
            "Close every Update Admin window (or run Update-Admin.bat again — "
            "it stops the old one), then retry.\n"
            f"URL should be http://{HOST}:{PORT}/",
            file=sys.stderr,
        )
        return 3
    url = f"http://{HOST}:{PORT}/"
    print(f"StickLLM Update Admin on {url} (localhost only)")
    print(f"UI build: {UI_BUILD}")
    print(f"Repo: {ROOT}")
    print(f"Static: {STATIC}")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
