"""OS updates for the A/B image: signed manifest, staged download, write to the inactive slot, trial boot.

Rules this module keeps:

* The manifest is signed offline (Ed25519). Nothing is downloaded or written without a valid signature.
* The check is started by the user (kiosk "Check for updates") and sends the channel and the
  installed version, nothing else.
* The inactive slot is the only thing ever written. The committed slot is not touched until
  the new slot has booted and passed the health check (`commit`).
* An interrupted or corrupt download never affects the installed version: the staged file is
  verified (size, SHA-256) before it is used, and the written slot is read back and re-hashed.
* The update is never applied unattended: the user restarts when the kiosk asks.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import time
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

try:
    import stickllm_ed25519 as ed25519
    import stickllm_layout as layout
except ImportError:  # run from the source tree
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import stickllm_ed25519 as ed25519
    import stickllm_layout as layout

GIB = 1 << 30
DATA_MNT = Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
UPDATES_DIR = Path(os.environ.get("STICKLLM_UPDATES_DIR", str(DATA_MNT / "stickllm" / "updates")))
RUN_DIR = Path(os.environ.get("STICKLLM_RUN", "/run/stickllm"))
STATUS_PATH = Path(os.environ.get("STICKLLM_UPDATE_STATUS", str(RUN_DIR / "update.json")))
PUBKEY_PATH = Path(os.environ.get("STICKLLM_UPDATE_PUBKEY", "/usr/local/share/stickllm/update-pubkey.json"))
VERSION_PATH = Path(os.environ.get("STICKLLM_VERSION_FILE", "/opt/stickllm/ui/stickllm.json"))
CMDLINE_PATH = Path("/proc/cmdline")
CHANNEL = os.environ.get("STICKLLM_UPDATE_CHANNEL", "stable")
# The manifest address is ONE config value, resolved in this order (first hit wins):
#   1. env STICKLLM_UPDATE_URL
#   2. file $DATA/stickllm/update-url (first non-comment line; persists across updates, no rebuild)
#   3. "manifest_url" in /usr/local/share/stickllm/update-config.json (baked default)
#   4. DEFAULT_MANIFEST_URL below
# The default host is PLANNED, NOT LIVE: updates.stickllm.com has no DNS or server yet (2026-12-04).
UPDATE_CONFIG_PATH = Path(os.environ.get("STICKLLM_UPDATE_CONFIG", "/usr/local/share/stickllm/update-config.json"))
URL_OVERRIDE_PATH = Path(os.environ.get("STICKLLM_UPDATE_URL_FILE", str(DATA_MNT / "stickllm" / "update-url")))
DEFAULT_MANIFEST_URL = "https://updates.stickllm.com/v1/{channel}/manifest.json"
# ISS-218 / UPK1: idle copy when no server / already latest.
NO_SERVER_MESSAGE = "Current Version"
CURRENT_VERSION_MESSAGE = "Current Version"
CHECK_TIMEOUT_S = 10
CHECK_COOLDOWN_S = 60
DATA_FORMAT = 1
MAX_MANIFEST_BYTES = 64 * 1024
SLOT_FILES = ("live/vmlinuz", "live/initrd.img", "live/filesystem.squashfs")
SLOT_MANIFEST = "SLOT-MANIFEST"
CHUNK = 1 << 20
STATES = ("idle", "available", "downloading", "verifying", "staged", "installing", "trial", "failed")

Runner = Callable[..., "tuple[int, str]"]


class UpdateError(RuntimeError):
    pass


class ManifestError(UpdateError):
    pass


def real_runner(argv: list[str], input: str | None = None, timeout: int = 1800) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


# ---- manifest -------------------------------------------------------------------------------

def b64d(text: str) -> bytes:
    s = str(text).strip()
    return base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_" if ("-" in s or "_" in s) else None)


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def load_pubkey(path: Path | None = None) -> bytes:
    doc = json.loads(Path(path or PUBKEY_PATH).read_text(encoding="utf-8"))
    if doc.get("alg") != "ed25519":
        raise ManifestError("update key is not an Ed25519 key")
    key = b64d(doc["public_key"])
    if len(key) != 32:
        raise ManifestError("update key has the wrong length")
    return key


def version_tuple(text: str) -> tuple[int, ...]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(text or "").strip())
    if not m:
        raise ManifestError(f"bad version {text!r}")
    return tuple(int(x) for x in m.groups())


def sign_manifest(payload: dict, secret_key: bytes) -> dict:
    sig = ed25519.sign(secret_key, canonical(payload))
    return {"payload": payload, "sig": base64.b64encode(sig).decode("ascii")}


def verify_manifest(doc: dict, pubkey: bytes) -> dict:
    """Return the payload of a correctly signed manifest or raise ManifestError."""
    if not isinstance(doc, dict) or not isinstance(doc.get("payload"), dict) or not doc.get("sig"):
        raise ManifestError("manifest is malformed")
    payload = doc["payload"]
    try:
        sig = b64d(doc["sig"])
    except Exception as exc:
        raise ManifestError("manifest signature is not valid base64") from exc
    if len(sig) != 64 or not ed25519.verify(pubkey, canonical(payload), sig):
        raise ManifestError("manifest signature is invalid")
    for key in ("version", "os_image_url", "os_image_sha256", "os_image_bytes", "min_version_to_update_from", "data_format"):
        if key not in payload:
            raise ManifestError(f"manifest is missing {key}")
    version_tuple(payload["version"])
    version_tuple(payload["min_version_to_update_from"])
    if not re.fullmatch(r"[0-9a-f]{64}", str(payload["os_image_sha256"])):
        raise ManifestError("manifest sha256 is malformed")
    if not isinstance(payload["os_image_bytes"], int) or payload["os_image_bytes"] <= 0:
        raise ManifestError("manifest size is malformed")
    if not str(payload["os_image_url"]).startswith("https://"):
        raise ManifestError("update URL must be https")
    return payload


def evaluate(payload: dict, installed: str, data_format: int = DATA_FORMAT) -> dict:
    """available / current / blocked, with a plain reason for blocked."""
    new_v, cur_v = version_tuple(payload["version"]), version_tuple(installed)
    if new_v <= cur_v:
        return {"result": "current", "message": CURRENT_VERSION_MESSAGE}
    if cur_v < version_tuple(payload["min_version_to_update_from"]):
        return {
            "result": "blocked",
            "message": f"Version {payload['version']} cannot be installed over {installed}. "
            f"Update to {payload['min_version_to_update_from']} first or re-flash.",
        }
    if int(payload["data_format"]) != int(data_format):
        return {
            "result": "blocked",
            "message": f"Version {payload['version']} needs a different data format; re-flash instead.",
        }
    return {"result": "available", "message": f"StickLLM {payload['version']} is available."}


class ManifestNotFound(ManifestError):
    """The server answered but not with a manifest (HTML parking page, empty body)."""


def valid_manifest_url(url: str) -> bool:
    u = str(url or "").strip()
    if u.startswith("https://"):
        return len(u) > len("https://")
    return bool(re.match(r"http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?/", u))


def manifest_url() -> str:
    env = os.environ.get("STICKLLM_UPDATE_URL", "").strip()
    if env:
        return env
    try:
        for line in URL_OVERRIDE_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                return line
    except OSError:
        pass
    try:
        cfg = json.loads(UPDATE_CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(cfg, dict) and str(cfg.get("manifest_url") or "").strip():
            return str(cfg["manifest_url"]).strip()
    except (OSError, ValueError):
        pass
    return DEFAULT_MANIFEST_URL


# ISS-300 / CHAN1: the only two addresses the channel switch writes. Anything else in the
# override file shows as "custom" and is never written by this code.
CHANNEL_URLS = {
    "lab": "https://updates.stickllm.com/v1/lab/manifest.json",
    "stable": "https://updates.stickllm.com/v1/stable/manifest.json",
}
BUILD_KIND_PATH = Path(os.environ.get("STICKLLM_BUILD_KIND_FILE", "/etc/stickllm/build-kind"))


def resolved_manifest_url() -> str:
    return manifest_url().replace("{channel}", CHANNEL)


def channel_info() -> dict:
    """Which channel this stick checks: lab, stable or custom, and the exact URL."""
    url = resolved_manifest_url()
    override = ""
    try:
        for line in URL_OVERRIDE_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.strip().startswith("#"):
                override = line.strip()
                break
    except OSError:
        pass
    name = next((k for k, v in CHANNEL_URLS.items() if v == url), "custom")
    return {"channel": name, "url": url, "override": bool(override), "lab_allowed": lab_channel_allowed()}


def lab_channel_allowed(cmdline: str | None = None) -> bool:
    """Lab builds may follow lab; release builds only on a test-mode boot (stickllm.ssh)."""
    try:
        kind = BUILD_KIND_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        kind = ""
    if kind == "lab":
        return True
    cl = cmdline if cmdline is not None else (CMDLINE_PATH.read_text(encoding="utf-8") if CMDLINE_PATH.exists() else "")
    return "stickllm.ssh" in cl.split()


def set_channel(name: str, cmdline: str | None = None) -> dict:
    """Write (lab) or remove (stable / --default) the update-url override, atomically."""
    if name not in CHANNEL_URLS:
        raise UpdateError("channel must be lab or stable")
    if name == "lab":
        if not lab_channel_allowed(cmdline):
            raise UpdateError("the lab channel is only for lab builds or test-mode boots")
        URL_OVERRIDE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = URL_OVERRIDE_PATH.with_name(URL_OVERRIDE_PATH.name + ".tmp")
        tmp.write_text(CHANNEL_URLS["lab"] + "\n", encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, URL_OVERRIDE_PATH)
    else:
        try:
            URL_OVERRIDE_PATH.unlink()
        except FileNotFoundError:
            pass
    return channel_info()


def fetch_json(url: str, installed: str, opener=urllib.request.urlopen, timeout: int = CHECK_TIMEOUT_S) -> dict:
    req = urllib.request.Request(
        url, headers={"User-Agent": f"StickLLM/{installed}", "Accept": "application/json"}
    )
    with opener(req, timeout=timeout) as resp:
        raw = resp.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ManifestError("manifest is too large")
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise ManifestNotFound("server did not return a manifest") from exc


# ---- status ---------------------------------------------------------------------------------

def installed_version(path: Path | None = None) -> str:
    try:
        v = str(json.loads(Path(path or VERSION_PATH).read_text(encoding="utf-8")).get("version") or "")
        return v.lstrip("v")
    except (OSError, ValueError):
        return ""


def write_status(doc: dict, path: Path | None = None) -> dict:
    out = dict(doc)
    if out.get("state") not in STATES:
        raise ValueError(f"unknown state {out.get('state')!r}")
    out["updated"] = int(time.time())
    p = Path(path or STATUS_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    return out


def read_status(path: Path | None = None) -> dict:
    try:
        return json.loads(Path(path or STATUS_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "idle"}


# ---- check ----------------------------------------------------------------------------------

def check(
    installed: str | None = None,
    pubkey: bytes | None = None,
    url: str | None = None,
    opener=urllib.request.urlopen,
    status_path: Path | None = None,
    channel: str | None = None,
    now: float | None = None,
    cooldown: float = CHECK_COOLDOWN_S,
) -> dict:
    installed = installed if installed is not None else installed_version()
    ch = channel or CHANNEL
    now = time.time() if now is None else now
    prior = read_status(status_path)
    if (
        cooldown
        and prior.get("server_available") is False
        and 0 <= now - float(prior.get("updated") or 0) < cooldown
    ):
        return prior

    def no_server(detail: str) -> dict:
        # Not an error: the host is planned and may not exist yet. One attempt, no retries.
        return write_status(
            {"state": "idle", "stage": "check", "message": NO_SERVER_MESSAGE, "server_available": False,
             "detail": detail[:160], "installed": installed, "channel": ch}, status_path)

    target = (url or manifest_url()).strip()
    if not valid_manifest_url(target.replace("{channel}", ch)):
        return write_status(
            {"state": "failed", "stage": "check", "message": "The update address is not valid (https required).",
             "installed": installed, "channel": ch}, status_path)
    try:
        pub = pubkey if pubkey is not None else load_pubkey()
    except (OSError, ValueError, ManifestError) as exc:
        return write_status(
            {"state": "failed", "stage": "check", "message": "The update key is missing or unreadable.",
             "detail": str(exc)[:160], "installed": installed, "channel": ch}, status_path)
    try:
        doc = fetch_json(target.format(channel=ch), installed, opener)
        payload = verify_manifest(doc, pub)
        verdict = evaluate(payload, installed)
    except urllib.error.HTTPError as exc:
        return no_server(f"HTTP {exc.code}")
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
        return no_server(str(getattr(exc, "reason", exc)))
    except ManifestNotFound as exc:
        return no_server(str(exc))
    except (ManifestError, ValueError, KeyError) as exc:
        return write_status(
            {"state": "failed", "stage": "check", "message": "The update information could not be trusted.",
             "detail": str(exc)[:160], "installed": installed, "channel": ch}, status_path)
    if verdict["result"] == "available":
        return write_status(
            {"state": "available", "message": verdict["message"], "installed": installed, "channel": ch,
             "version": payload["version"], "bytes": payload["os_image_bytes"], "notes": payload.get("notes", ""),
             "manifest": doc}, status_path)
    return write_status(
        {"state": "idle", "message": verdict["message"], "blocked": verdict["result"] == "blocked",
         "installed": installed, "channel": ch}, status_path)


# ---- stage (resumable, verified) ------------------------------------------------------------

def sha256_file(path: Path, limit: int | None = None) -> str:
    h = hashlib.sha256()
    left = limit
    with open(path, "rb") as fh:
        while True:
            n = CHUNK if left is None else min(CHUNK, left)
            if n == 0:
                break
            block = fh.read(n)
            if not block:
                break
            h.update(block)
            if left is not None:
                left -= len(block)
    return h.hexdigest()


def progress_percent(done: int | float, total: int | float) -> int:
    """ISS-239 / UPB1: 0–100 inclusive; 100 only when done >= total > 0."""
    t = float(total)
    if t <= 0:
        return 0
    return max(0, min(100, int(100 * float(done) / t)))


def cleanup_staging(payload: dict | None = None, base: Path | None = None) -> None:
    """ISS-238 / STG1: remove staged OS tars after a successful install (free DATA)."""
    root = Path(base or UPDATES_DIR) / "staging"
    if not root.is_dir():
        return
    for pat in ("StickLLM-os-*.tar", "os-*.tar", "*.tar", "*.tar.part"):
        for junk in root.glob(pat):
            try:
                if junk.is_file():
                    junk.unlink()
            except OSError:
                pass


def staging_paths(payload: dict, base: Path | None = None) -> tuple[Path, Path, Path]:
    d = Path(base or UPDATES_DIR) / "staging"
    stem = f"os-{payload['version']}"
    return d, d / f"{stem}.tar", d / f"{stem}.tar.part"


def stage(
    payload: dict,
    free_bytes: int,
    opener=urllib.request.urlopen,
    base: Path | None = None,
    status_path: Path | None = None,
    progress_every: float = 1.0,
) -> Path:
    """Download (with HTTP range resume), then verify size and SHA-256. Returns the staged tar."""
    need = int(payload["os_image_bytes"])
    d, final, part = staging_paths(payload, base)
    d.mkdir(parents=True, exist_ok=True)
    if final.exists():
        if final.stat().st_size == need and sha256_file(final) == payload["os_image_sha256"]:
            return final
        final.unlink()
    have = part.stat().st_size if part.exists() else 0
    if have > need:
        part.unlink()
        have = 0
    if free_bytes < (need - have) + GIB // 4:
        write_status({"state": "failed", "stage": "stage",
                      "message": f"Not enough free space for the update (needs {need / GIB:.1f} GiB).",
                      "version": payload["version"]}, status_path)
        raise UpdateError("not enough free space for the update")
    last = 0.0
    req = urllib.request.Request(payload["os_image_url"], headers={"User-Agent": "StickLLM-updater"})
    if have:
        req.add_header("Range", f"bytes={have}-")
    try:
        with opener(req, timeout=30) as resp:
            code = getattr(resp, "status", 200)
            if have and code != 206:
                have = 0  # server ignored the range: start again
            mode = "ab" if have else "wb"
            with open(part, mode) as out:
                while True:
                    block = resp.read(CHUNK)
                    if not block:
                        break
                    out.write(block)
                    have += len(block)
                    if have > need:
                        raise UpdateError("download is larger than the manifest says")
                    now = time.time()
                    if now - last >= progress_every:
                        last = now
                        write_status({"state": "downloading", "version": payload["version"], "bytes": need,
                                      "done": have, "progress_percent": progress_percent(have, need),
                                      "message": "Downloading the update..."}, status_path)
                out.flush()
                os.fsync(out.fileno())
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        write_status({"state": "failed", "stage": "download", "version": payload["version"],
                      "message": "The download was interrupted. Your installed version is unchanged; try again to resume.",
                      "detail": str(exc)[:160], "done": have, "bytes": need,
                      "progress_percent": progress_percent(have, need)}, status_path)
        raise UpdateError("download interrupted") from exc
    # Hit 100% before verify so the bar does not freeze mid-download then vanish (ISS-239 / UPB1).
    write_status({"state": "downloading", "version": payload["version"], "bytes": need, "done": need,
                  "progress_percent": 100, "message": "Download complete."}, status_path)
    write_status({"state": "verifying", "version": payload["version"], "bytes": need, "done": need,
                  "progress_percent": 100, "message": "Checking the download..."}, status_path)
    size = part.stat().st_size
    if size != need or sha256_file(part) != payload["os_image_sha256"]:
        part.unlink(missing_ok=True)
        write_status({"state": "failed", "stage": "verify", "version": payload["version"],
                      "message": "The download was damaged and has been discarded. Your installed version is unchanged."},
                     status_path)
        raise UpdateError("staged update failed its size/hash check")
    part.replace(final)
    write_status({"state": "staged", "version": payload["version"], "bytes": need,
                  "message": f"Update {payload['version']} is downloaded and verified."}, status_path)
    return final


# ---- install into the inactive slot ---------------------------------------------------------

def safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    allowed = set(SLOT_FILES) | {SLOT_MANIFEST}
    out = []
    for m in tar.getmembers():
        name = m.name.lstrip("./")
        if m.isdir() and name in ("live", ""):
            continue
        if name not in allowed or not m.isreg():
            raise UpdateError(f"unexpected entry in update: {m.name!r}")
        out.append(m)
    got = {m.name.lstrip("./") for m in out}
    if not allowed <= got:
        raise UpdateError("update is missing required files")
    return out


def verify_tree(root: Path, expect_version: str) -> dict:
    """Check every file against SLOT-MANIFEST (also used for the read-back)."""
    doc = json.loads((root / SLOT_MANIFEST).read_text(encoding="utf-8"))
    if str(doc.get("version", "")).lstrip("v") != str(expect_version).lstrip("v"):
        raise UpdateError("slot manifest is for a different version")
    files = doc.get("files") or {}
    if set(files) != set(SLOT_FILES):
        raise UpdateError("slot manifest lists the wrong files")
    for rel, want in files.items():
        if sha256_file(root / rel) != want:
            raise UpdateError(f"{rel} does not match its checksum")
    return doc


def booted_slot_and_env(env_path: Path, cmdline: str) -> tuple[str, dict]:
    return layout.booted_slot(cmdline), layout.read_env_file(env_path)


def install(
    payload: dict,
    staged: Path,
    run: Runner = real_runner,
    cmdline: str | None = None,
    esp_mount: Path | None = None,
    slot_mount: Path | None = None,
    status_path: Path | None = None,
    sync: Callable[[], None] = lambda: os.sync() if hasattr(os, "sync") else None,
    drop_caches: Callable[[], None] | None = None,
) -> dict:
    """Write the staged update to the inactive slot, read it back, then mark it for trial boot."""
    cl = cmdline if cmdline is not None else (CMDLINE_PATH.read_text(encoding="utf-8") if CMDLINE_PATH.exists() else "")
    if layout.layout_mode(cl) != "ab":
        raise UpdateError("this is not the A/B image; updates are not available here")
    booted = layout.booted_slot(cl)
    if booted not in layout.SLOT_LABELS:
        raise UpdateError("cannot tell which slot is running")
    esp = Path(esp_mount or RUN_DIR / "esp")
    mnt = Path(slot_mount or RUN_DIR / "slot-target")
    esp.mkdir(parents=True, exist_ok=True)
    mnt.mkdir(parents=True, exist_ok=True)

    def sh(argv, **kw):
        rc, out = run(argv, **kw)
        if rc != 0:
            raise UpdateError(f"{argv[0]} failed: {out.strip()[-200:]}")
        return out

    def blk(label: str) -> str:
        return sh(["blkid", "-L", label]).strip()

    esp_dev = blk(layout.LABEL_ESP)
    # Boot often leaves ESP mounted RO at /run/stickllm/esp. A plain
    # `mount -o rw` on an already-mounted path does not make it writable
    # (Errno 30 on grubenv.tmp). Remount rw if mounted; else fresh mount.
    # (ISS-229 / ESP1; Path L lab: umount-then-rw also works.)
    rc_mnt, _opts = run(["findmnt", "-n", str(esp)])
    if rc_mnt == 0:
        sh(["mount", "-o", "remount,rw", str(esp)])
    else:
        sh(["mount", "-o", "rw", esp_dev, str(esp)])
    try:
        env_path = esp / "EFI" / "stickllm" / "grubenv"
        env = layout.read_env_file(env_path)
        if env.get("slot") != booted:
            raise UpdateError("the running slot is not the committed slot; finish or roll back the pending update first")
        target = layout.other_slot(booted)
        target_dev = blk(layout.SLOT_LABELS[target])
        # ISS-239 / UPB1: keep a visible bar during install (not only during download).
        write_status({"state": "installing", "version": payload["version"], "progress_percent": 0,
                      "message": "Preparing the unused slot..."}, status_path)
        sh(["mkfs.ext4", "-q", "-F", "-L", layout.SLOT_LABELS[target], target_dev])
        write_status({"state": "installing", "version": payload["version"], "progress_percent": 5,
                      "message": "Installing the update..."}, status_path)
        sh(["mount", "-o", "rw", target_dev, str(mnt)])
        try:
            with tarfile.open(staged) as tar:
                members = safe_members(tar)
                total = sum(int(m.size) for m in members) or 1
                written = 0
                last = 0.0
                for m in members:
                    dest = mnt / m.name.lstrip("./")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    src = tar.extractfile(m)
                    with open(dest, "wb") as out:
                        while True:
                            block = src.read(CHUNK)
                            if not block:
                                break
                            out.write(block)
                            written += len(block)
                            now = time.time()
                            if now - last >= 0.5:
                                last = now
                                # Map extract into 5–90% so prepare/verify still move the bar.
                                pct = 5 + progress_percent(written, total) * 85 // 100
                                write_status({"state": "installing", "version": payload["version"],
                                              "bytes": total, "done": written, "progress_percent": pct,
                                              "message": "Installing the update..."}, status_path)
                        out.flush()
                        os.fsync(out.fileno())
            write_status({"state": "installing", "version": payload["version"], "progress_percent": 90,
                          "message": "Checking the installed files..."}, status_path)
            sync()
            verify_tree(mnt, payload["version"])
        finally:
            run(["umount", str(mnt)])
        if drop_caches:
            drop_caches()
        else:
            try:
                Path("/proc/sys/vm/drop_caches").write_text("3\n")
            except OSError:
                pass
        write_status({"state": "installing", "version": payload["version"], "progress_percent": 95,
                      "message": "Verifying the unused slot..."}, status_path)
        sh(["mount", "-o", "ro", target_dev, str(mnt)])
        try:
            verify_tree(mnt, payload["version"])  # read-back from the device
        finally:
            run(["umount", str(mnt)])
        write_status({"state": "installing", "version": payload["version"], "progress_percent": 100,
                      "message": "Finishing install..."}, status_path)
        layout.write_env_file(env_path, layout.begin_trial(env, target))
        sync()
    except UpdateError as exc:
        write_status({"state": "failed", "stage": "install", "version": payload.get("version"),
                      "message": "The update could not be installed. Your installed version is unchanged.",
                      "detail": str(exc)[:200]}, status_path)
        raise
    finally:
        run(["umount", str(esp)])
    cleanup_staging(payload)  # ISS-238 / STG1
    return write_status({"state": "trial", "version": payload["version"], "reboot_required": True,
                         "slot": target,
                         "message": f"Update {payload['version']} is installed. Restart to finish; "
                                    "it rolls back automatically if it does not start."}, status_path)


# ---- commit / rollback report ---------------------------------------------------------------

def commit_slot(env_path: Path, booted: str) -> bool:
    """Commit the trial slot after a healthy boot. True if something was committed."""
    env = layout.read_env_file(env_path)
    if env.get("trial_slot") != booted:
        return False
    layout.write_env_file(env_path, layout.commit(env, booted))
    return True


def health_ok(probe: Callable[[str], bool]) -> tuple[bool, list[str]]:
    bad = [name for name in ("data_mounted", "ui", "gateway", "control") if not probe(name)]
    return (not bad), bad


def real_probe(name: str) -> bool:
    try:
        if name == "data_mounted":
            return subprocess.run(["findmnt", "-n", str(DATA_MNT)], capture_output=True).returncode == 0
        if name in ("ui", "gateway"):
            with urllib.request.urlopen("http://127.0.0.1:80/health", timeout=3) as r:
                return r.status == 200
        if name == "control":
            return subprocess.run(["systemctl", "is-active", "--quiet", "stickllm-control.service"]).returncode == 0
    except Exception:
        return False
    return False


def ensure_trial_default_model() -> None:
    """ISS-226 / TRIAL1: best-effort load baked default so /health can reach 200 on trial boots.

    /health stays 503 until a model is Running. Commit used to wait forever on a cold trial.
    Never raises; never logs secrets.
    """
    try:
        body = json.dumps(
            {"action": "model_activate", "params": {"id": "spark-x26-4b-q8"}}
        ).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1/api/control",
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-StickLLM-Client": "ui",
                "User-Agent": "StickLLM-os-commit/1",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45):
            pass
    except Exception:
        return


def os_commit(
    run: Runner = real_runner,
    cmdline: str | None = None,
    probe: Callable[[str], bool] = real_probe,
    esp_mount: Path | None = None,
    status_path: Path | None = None,
    wait_s: float = 480.0,
    sleep: Callable[[float], None] = time.sleep,
    ensure_model: Callable[[], None] | None = ensure_trial_default_model,
) -> dict:
    """Run at every boot of the A/B image: commit a healthy trial, report a rolled-back one."""
    cl = cmdline if cmdline is not None else (CMDLINE_PATH.read_text(encoding="utf-8") if CMDLINE_PATH.exists() else "")
    if layout.layout_mode(cl) != "ab":
        return {"state": "na"}
    booted = layout.booted_slot(cl)
    esp = Path(esp_mount or RUN_DIR / "esp")
    esp.mkdir(parents=True, exist_ok=True)
    rc, out = run(["blkid", "-L", layout.LABEL_ESP])
    if rc != 0:
        return {"state": "failed", "message": "boot partition not found", "detail": out.strip()[-120:]}
    rc, mout = run(["mount", "-o", "ro", out.strip(), str(esp)])
    if rc != 0:
        return {"state": "failed", "message": "boot partition could not be mounted", "detail": mout.strip()[-120:]}
    try:
        env_path = esp / "EFI" / "stickllm" / "grubenv"
        env = layout.read_env_file(env_path)
        if env.get("trial_slot") == booted:
            deadline = time.monotonic() + wait_s
            kicked = False
            while True:
                ok, bad = health_ok(probe)
                if ok:
                    rc, rout = run(["mount", "-o", "remount,rw", str(esp)])
                    if rc != 0:
                        return write_status({"state": "trial", "slot": booted,
                                             "message": "The new version is healthy but could not be confirmed.",
                                             "detail": rout.strip()[-120:]}, status_path)
                    commit_slot(env_path, booted)
                    return write_status({"state": "idle", "committed": booted, "installed": installed_version(),
                                         "message": "Update installed and confirmed."}, status_path)
                if not kicked and ensure_model is not None:
                    ensure_model()
                    kicked = True
                if time.monotonic() >= deadline:
                    return write_status({"state": "trial", "slot": booted, "unhealthy": bad,
                                         "message": "The new version has not passed its health check yet."}, status_path)
                sleep(5.0)
        if env.get("failed_slot") and env.get("failed_slot") != booted:
            failed = env["failed_slot"]
            return write_status({"state": "failed", "stage": "trial", "rolled_back": True, "failed_slot": failed,
                                 "message": "The update did not start correctly, so StickLLM went back to the "
                                            "previous version. Nothing was lost.",
                                 "installed": installed_version()}, status_path)
        return {"state": "idle", "committed": env.get("slot", booted)}
    finally:
        run(["umount", str(esp)])


# ---- CLI ------------------------------------------------------------------------------------

def free_bytes(path: Path) -> int:
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize


def cmd_stage_install(status_path: Path | None = None) -> int:
    st = read_status(status_path)
    doc = st.get("manifest")
    if st.get("state") not in ("available", "staged") or not doc:
        print("no update is available; run check first", file=sys.stderr)
        return 2
    payload = verify_manifest(doc, load_pubkey())
    if evaluate(payload, installed_version())["result"] != "available":
        print("update is no longer applicable", file=sys.stderr)
        return 2
    try:
        staged = stage(payload, free_bytes(DATA_MNT), status_path=status_path)
        install(payload, staged, status_path=status_path)
    except UpdateError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "set-url":
        # Exactly: set-url --default | set-url --channel lab | set-url --channel stable
        rest = argv[2:]
        if rest == ["--default"]:
            name = "stable"
        elif len(rest) == 2 and rest[0] == "--channel" and rest[1] in CHANNEL_URLS:
            name = rest[1]
        else:
            print("usage: stickllm-updater set-url --default | --channel lab|stable", file=sys.stderr)
            return 2
        try:
            print(json.dumps(set_channel(name)))
            return 0
        except PermissionError:
            print("stickllm-updater: must run as root (sudo -n stickllm-updater set-url ...)", file=sys.stderr)
            return 1
        except (UpdateError, OSError) as exc:
            print("stickllm-updater: %s" % " ".join(str(exc).split()), file=sys.stderr)
            return 1
    if cmd == "channel":
        print(json.dumps(channel_info()))
        return 0
    if cmd in ("check", "install", "commit") and hasattr(os, "geteuid") and os.geteuid() != 0:
        if not os.access(STATUS_PATH.parent, os.W_OK):
            print("stickllm-updater: must run as root (sudo -n stickllm-updater %s)" % cmd, file=sys.stderr)
            return 1
    try:
        return _main(cmd)
    except PermissionError as exc:
        print("stickllm-updater: must run as root (%s)" % (exc.filename or exc.strerror), file=sys.stderr)
        return 1
    except (UpdateError, OSError) as exc:
        print("stickllm-updater: %s" % " ".join(str(exc).split()), file=sys.stderr)
        return 1


def _main(cmd: str) -> int:
    if cmd == "check":
        doc = check()
        print(json.dumps({k: v for k, v in doc.items() if k != "manifest"}))
        return 0 if doc.get("state") != "failed" else 1
    if cmd == "install":
        return cmd_stage_install()
    if cmd == "commit":
        doc = os_commit()
        print(json.dumps(doc))
        return 0
    if cmd == "status":
        print(json.dumps({k: v for k, v in read_status().items() if k != "manifest"}))
        return 0
    print("usage: stickllm_updater.py check|install|commit|status|channel|set-url", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
