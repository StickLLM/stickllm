"""Break-glass grant: signed, short-lived, per-stick maintenance (ISS-318 / BG1).

Verifies tokens of kind stickllm-break-glass-v1 against the baked
update-pubkey.json (same Ed25519 + stickllm_updater.canonical path as livepatch).
Runs exactly one allow-listed action, then exits. No standing privilege.
"""
from __future__ import annotations

import base64
import configparser
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import stickllm_ed25519 as ed25519
    import stickllm_updater as updater
except ImportError:  # run from the source tree / tests
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import stickllm_ed25519 as ed25519
    import stickllm_updater as updater

TOKEN_KIND = "stickllm-break-glass-v1"
HELPER_VERSION = "1"

# Paths (overridable in tests via env / setattr).
PUBKEY_PATH = Path(os.environ.get("STICKLLM_UPDATE_PUBKEY", "/usr/local/share/stickllm/update-pubkey.json"))
MACHINE_ID_PATH = Path(os.environ.get("STICKLLM_MACHINE_ID", "/etc/machine-id"))
BUILD_KIND_PATH = Path(os.environ.get("STICKLLM_BUILD_KIND_FILE", "/etc/stickllm/build-kind"))
VERSION_PATH = Path(os.environ.get("STICKLLM_VERSION_FILE", "/opt/stickllm/ui/stickllm.json"))
CMDLINE_PATH = Path(os.environ.get("STICKLLM_CMDLINE", "/proc/cmdline"))
ENABLE_FLAG_PATH = Path(
    os.environ.get("STICKLLM_BREAK_GLASS_FLAG", "/etc/stickllm/break-glass-enabled")
)
USED_DIR = Path(os.environ.get("STICKLLM_BREAK_GLASS_USED", "/var/lib/stickllm/break-glass/used"))
LOG_PATH = Path(os.environ.get("STICKLLM_BREAK_GLASS_LOG", "/var/log/stickllm-break-glass.log"))
PIN_DEST = Path("/usr/local/lib/stickllm-qwengine.pin")
PIN_STAGE = Path("/tmp/stickllm-break-glass/stickllm-qwengine.pin")
PIN_BAK_ROOT = Path(
    os.environ.get("STICKLLM_BREAK_GLASS_PIN_BAK", "/var/lib/stickllm/hotfix-pin-bak")
)
HOTFIX_BIN = Path(os.environ.get("STICKLLM_HOTFIX_BIN", "/usr/local/bin/stickllm-hotfix"))
HOTFIX_SRC = Path(os.environ.get("STICKLLM_HOTFIX_SRC", "/tmp/stickllm-hotfix"))

MAX_TOKEN_BYTES = 64 * 1024
MAX_ROOT_SHELL_TTL = 900
DEFAULT_TTL_SECONDS = 900
CLOCK_SKEW_SECONDS = 300  # issued_at may be up to 5 min ahead
HEX64 = re.compile(r"^[0-9a-f]{64}$")
NONCE_RE = re.compile(r"^[0-9a-f]{32}$")  # 128-bit hex
ISO_Z = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?Z$"
)

ACTIONS = frozenset(
    {
        "install_allowlisted_file",
        "run_named_maintenance",
        "root_shell_boxed",
    }
)
MAINTENANCE_NAMES = frozenset({"stickllm-hotfix"})


def normalize_root_shell_args(
    args: dict | None,
    token_ttl: int,
    *,
    margin: int = 30,
    default_shell: int = 300,
) -> dict:
    """Fill root_shell_boxed.ttl_seconds; refuse when token TTL cannot cover it.

    Defaults shell TTL to min(300, token_ttl - margin) when omitted so redeem/scp
    still fit inside the grant window (same rules as scripts/sign-break-glass.py).
    """
    out = dict(args or {})
    token_ttl = int(token_ttl)
    if token_ttl <= margin:
        raise BreakGlassError(
            f"token ttl ({token_ttl}) is too short for root_shell_boxed "
            f"(need > {margin}s margin)"
        )
    max_shell = token_ttl - margin
    raw = out.get("ttl_seconds")
    if raw is None or raw == "":
        shell_ttl = min(int(default_shell), max_shell)
    else:
        try:
            shell_ttl = int(raw)
        except (TypeError, ValueError) as e:
            raise BreakGlassError("root_shell_boxed.ttl_seconds must be an integer") from e
    if shell_ttl < 1 or shell_ttl > MAX_ROOT_SHELL_TTL:
        raise BreakGlassError(
            f"root_shell_boxed.ttl_seconds must be 1..{MAX_ROOT_SHELL_TTL}"
        )
    if shell_ttl > token_ttl:
        raise BreakGlassError(
            f"args.ttl_seconds ({shell_ttl}) exceeds token ttl ({token_ttl})"
        )
    if shell_ttl > max_shell:
        raise BreakGlassError(
            f"args.ttl_seconds ({shell_ttl}) leaves less than {margin}s margin "
            f"under token ttl ({token_ttl}); max {max_shell}"
        )
    out["ttl_seconds"] = shell_ttl
    return out


class BreakGlassError(Exception):
    """Rejected grant or failed action; message is safe for stderr/log."""


# ---- identity / enablement -------------------------------------------------------------------

def read_stick_id(path: Path | None = None) -> str:
    p = path or MACHINE_ID_PATH
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise BreakGlassError(f"cannot read stick_id ({p}): {exc}") from exc


def read_build_kind(path: Path | None = None) -> str:
    p = path or BUILD_KIND_PATH
    try:
        kind = p.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise BreakGlassError(f"cannot read build-kind ({p}): {exc}") from exc
    if kind not in ("lab", "release"):
        raise BreakGlassError(f"bad build-kind {kind!r}")
    return kind


def read_version(path: Path | None = None) -> str:
    p = path or VERSION_PATH
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BreakGlassError(f"cannot read version ({p}): {exc}") from exc
    ver = str(doc.get("version") or "").strip()
    if not ver:
        raise BreakGlassError("stickllm.json has no version")
    return ver.lstrip("v")


def read_cmdline(path: Path | None = None) -> str:
    p = path or CMDLINE_PATH
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def is_enabled(
    *,
    build_kind: str | None = None,
    cmdline: str | None = None,
    flag_path: Path | None = None,
) -> bool:
    """Lab: flag file or stickllm.ssh. Release: flag file or stickllm.breakglass=1."""
    flag = flag_path or ENABLE_FLAG_PATH
    if flag.is_file():
        return True
    cmd = cmdline if cmdline is not None else read_cmdline()
    tokens = set(cmd.split())
    if "stickllm.breakglass=1" in tokens:
        return True
    kind = build_kind if build_kind is not None else (
        read_build_kind() if BUILD_KIND_PATH.is_file() else ""
    )
    if kind == "lab" and "stickllm.ssh" in tokens:
        return True
    return False


def load_pubkey_doc(path: Path | None = None) -> dict:
    p = path or PUBKEY_PATH
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BreakGlassError(f"update public key unusable ({p}): {exc}") from exc
    if doc.get("alg") != "ed25519":
        raise BreakGlassError("update key is not an Ed25519 key")
    if not doc.get("key_id"):
        raise BreakGlassError("update key is missing key_id")
    key = updater.b64d(doc["public_key"])
    if len(key) != 32:
        raise BreakGlassError("update key has the wrong length")
    return doc


# ---- token parse / verify --------------------------------------------------------------------

def _parse_utc(text: str, field: str) -> float:
    m = ISO_Z.match(str(text or "").strip())
    if not m:
        raise BreakGlassError(f"{field} must be UTC ISO-8601 ending in Z")
    y, mo, d, h, mi, s = (int(x) for x in m.groups())
    return datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp()


def parse_token(raw: bytes | str) -> dict:
    if isinstance(raw, str):
        raw_b = raw.encode("utf-8")
    else:
        raw_b = raw
    if len(raw_b) > MAX_TOKEN_BYTES:
        raise BreakGlassError(f"token larger than {MAX_TOKEN_BYTES} bytes")
    try:
        doc = json.loads(raw_b.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BreakGlassError(f"token is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("payload"), dict) or not doc.get("sig"):
        raise BreakGlassError("token is malformed (need payload + sig)")
    return doc


def verify_token(
    doc: dict,
    *,
    stick_id: str,
    version: str,
    build_kind: str,
    pubkey_doc: dict | None = None,
    now: float | None = None,
) -> dict:
    """Return verified payload or raise BreakGlassError."""
    payload = doc["payload"]
    if payload.get("kind") != TOKEN_KIND:
        raise BreakGlassError(f"unknown token kind {payload.get('kind')!r}")
    pub_doc = pubkey_doc if pubkey_doc is not None else load_pubkey_doc()
    if str(payload.get("key_id") or "") != str(pub_doc.get("key_id") or ""):
        raise BreakGlassError("token key_id does not match baked update-pubkey.json")
    try:
        sig = updater.b64d(doc["sig"])
    except Exception as exc:
        raise BreakGlassError("token signature is not valid base64") from exc
    pub = updater.b64d(pub_doc["public_key"])
    if len(sig) != 64 or not ed25519.verify(pub, updater.canonical(payload), sig):
        raise BreakGlassError("token signature is invalid")

    for key in (
        "stick_id",
        "version",
        "build_kind",
        "action",
        "args",
        "nonce",
        "issued_at",
        "expires_at",
    ):
        if key not in payload:
            raise BreakGlassError(f"token is missing {key}")

    if str(payload["stick_id"]).strip() != stick_id:
        raise BreakGlassError("token stick_id does not match this stick")
    want_ver = str(payload["version"]).strip().lstrip("v")
    if want_ver != version.lstrip("v"):
        raise BreakGlassError("token version does not match this stick")
    if str(payload["build_kind"]).strip() != build_kind:
        raise BreakGlassError("token build_kind does not match this stick")

    action = str(payload["action"]).strip()
    if action not in ACTIONS:
        raise BreakGlassError(f"action not allow-listed: {action}")
    args = payload["args"]
    if not isinstance(args, dict):
        raise BreakGlassError("token args must be an object")

    nonce = str(payload["nonce"]).strip().lower()
    if not NONCE_RE.match(nonce):
        raise BreakGlassError("token nonce must be 32 hex chars (128-bit)")

    t_now = time.time() if now is None else float(now)
    issued = _parse_utc(payload["issued_at"], "issued_at")
    expires = _parse_utc(payload["expires_at"], "expires_at")
    if issued > t_now + CLOCK_SKEW_SECONDS:
        raise BreakGlassError("token issued_at is too far in the future")
    if expires <= t_now:
        raise BreakGlassError("token has expired")
    if expires <= issued:
        raise BreakGlassError("token expires_at must be after issued_at")
    remaining = int(expires - t_now)
    payload = dict(payload)
    payload["_remaining_ttl"] = remaining
    return payload


def claim_nonce(nonce: str, used_dir: Path | None = None) -> Path:
    """Atomically record nonce; raise on replay."""
    root = used_dir or USED_DIR
    root.mkdir(parents=True, exist_ok=True)
    path = root / nonce
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise BreakGlassError("token nonce already used (replay)") from exc
    try:
        os.write(fd, b"1\n")
    finally:
        os.close(fd)
    return path


def log_line(line: str, log_path: Path | None = None) -> None:
    p = log_path or LOG_PATH
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), line))
    except OSError:
        pass


# ---- PINHF1-shaped pin validation + install --------------------------------------------------

def validate_qwengine_pin_bytes(raw: bytes) -> None:
    """Same content gate as stickllm-hotfix PINHF1 (refuse bad pin before write)."""
    if b"\x00" in raw:
        raise BreakGlassError("refusing pin: NUL byte")
    text = raw.decode("utf-8")
    if text.startswith("\ufeff"):
        raise BreakGlassError("refusing pin: UTF-8 BOM")
    cp = configparser.ConfigParser(
        interpolation=None, comment_prefixes=("#",), inline_comment_prefixes=None
    )
    try:
        cp.read_string(text)
    except configparser.Error as e:
        raise BreakGlassError(f"refusing pin: parse error: {e}") from e
    if "engine" not in cp:
        raise BreakGlassError("refusing pin: missing [engine]")
    if (cp["engine"].get("id") or "").strip() != "qwengine":
        raise BreakGlassError("refusing pin: engine.id must be qwengine")
    for arch in ("sm_86", "sm_89", "sm_120a"):
        sec = "artifact.%s" % arch
        if sec not in cp:
            raise BreakGlassError(f"refusing pin: missing [{sec}]")
        sha = (cp[sec].get("sha256") or "").strip()
        if sha and not HEX64.match(sha):
            raise BreakGlassError(f"refusing pin: bad sha256 in [{sec}]")
        nbytes = (cp[sec].get("bytes") or "").strip()
        if nbytes and not nbytes.isdigit():
            raise BreakGlassError(f"refusing pin: bad bytes in [{sec}]")
        url = (cp[sec].get("url") or "").strip()
        if url and not url.startswith("https://updates.stickllm.com/"):
            raise BreakGlassError(
                f"refusing pin: url must be https://updates.stickllm.com/… in [{sec}]"
            )


def _dest_under_root(abs_path: Path, test_root: Path | None) -> Path:
    if test_root is None:
        return abs_path
    # Map absolute stick paths under a temp root for unit tests (POSIX + Windows).
    rel = str(abs_path).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p and p != ":"]
    # Drop a Windows drive letter fragment if Path("/usr/...") became "C:/usr/...".
    if parts and len(parts[0]) == 1 and parts[0].isalpha() and len(parts) > 1:
        # e.g. ["C", "usr", "local", ...] from some Path normalizations — keep usr…
        if parts[1] in ("usr", "var", "etc", "tmp", "opt"):
            parts = parts[1:]
    out = test_root
    for p in parts:
        out = out / p
    return out


def install_allowlisted_file(
    args: dict,
    *,
    test_root: Path | None = None,
    stage_path: Path | None = None,
) -> str:
    path = str(args.get("path") or "").strip()
    if path != str(PIN_DEST):
        raise BreakGlassError(f"path not allow-listed: {path}")
    src = stage_path or PIN_STAGE
    if not src.is_file() or src.is_symlink():
        raise BreakGlassError(f"staged pin missing or not a regular file: {src}")
    raw = src.read_bytes()
    # Normalize CRLF for validation (do not rewrite stage silently beyond check).
    if raw.startswith(b"\xef\xbb\xbf"):
        raise BreakGlassError("refusing pin: UTF-8 BOM")
    if b"\r" in raw:
        raw = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    validate_qwengine_pin_bytes(raw)
    src_sha = hashlib.sha256(raw).hexdigest()
    want = str(args.get("sha256") or "").strip().lower()
    if want:
        if not HEX64.match(want):
            raise BreakGlassError("args.sha256 must be 64 hex characters")
        if want != src_sha:
            raise BreakGlassError("staged pin sha256 does not match token args.sha256")

    dest = _dest_under_root(PIN_DEST, test_root)
    bak_root = _dest_under_root(PIN_BAK_ROOT, test_root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    bak_root.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    bak_dir = bak_root / ts
    bak_dir.mkdir(parents=True, exist_ok=True)
    base = PIN_DEST.name
    rollback = ""
    if dest.exists() or dest.is_symlink():
        if dest.is_symlink():
            raise BreakGlassError(f"refusing to replace symlink at {dest}")
        bak = bak_dir / base
        shutil.copy2(dest, bak)
        rollback = f"rollback: cp -a {bak} {dest}"
    else:
        rollback = f"rollback: rm -f {dest}  # no prior pin; cold boot restores squashfs copy"

    tmp = dest.with_name(dest.name + f".tmp.{os.getpid()}")
    tmp.write_bytes(raw)
    tmp.chmod(0o644)
    if hashlib.sha256(tmp.read_bytes()).hexdigest() != src_sha:
        tmp.unlink(missing_ok=True)
        raise BreakGlassError("staged sha256 mismatch before replace")
    os.replace(tmp, dest)
    dest_sha = hashlib.sha256(dest.read_bytes()).hexdigest()
    if dest_sha != src_sha:
        if (bak_dir / base).is_file():
            shutil.copy2(bak_dir / base, dest)
        raise BreakGlassError(f"installed pin sha256 mismatch (got {dest_sha} want {src_sha})")
    return f"installed {dest} sha256={dest_sha}; {rollback}"


def run_named_maintenance(args: dict, *, runner: Any = None) -> str:
    name = str(args.get("name") or "").strip()
    if name not in MAINTENANCE_NAMES:
        raise BreakGlassError(f"maintenance name not allow-listed: {name}")
    if name == "stickllm-hotfix":
        if not HOTFIX_SRC.is_dir():
            raise BreakGlassError(f"hotfix staging tree missing: {HOTFIX_SRC}")
        env = os.environ.copy()
        env["STICKLLM_HOTFIX_SRC"] = str(HOTFIX_SRC)
        argv = [str(HOTFIX_BIN)]
        run = runner or subprocess.run
        try:
            p = run(argv, capture_output=True, text=True, env=env, timeout=1800, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BreakGlassError(f"stickllm-hotfix failed to start: {exc}") from exc
        out = (p.stdout or "") + (p.stderr or "")
        if p.returncode != 0:
            raise BreakGlassError(
                f"stickllm-hotfix exited {p.returncode}: {' '.join(out.split())[:500]}"
            )
        return f"stickllm-hotfix ok: {' '.join(out.split())[:500]}"
    raise BreakGlassError(f"maintenance name not allow-listed: {name}")


def root_shell_boxed(
    args: dict,
    *,
    remaining_ttl: int,
    runner: Any = None,
) -> str:
    try:
        ttl = int(args.get("ttl_seconds"))
    except (TypeError, ValueError) as exc:
        raise BreakGlassError("args.ttl_seconds must be an integer") from exc
    if ttl <= 0:
        raise BreakGlassError("args.ttl_seconds must be positive")
    if ttl > MAX_ROOT_SHELL_TTL:
        raise BreakGlassError(f"args.ttl_seconds max is {MAX_ROOT_SHELL_TTL}")
    if ttl > remaining_ttl:
        raise BreakGlassError("args.ttl_seconds exceeds remaining token TTL")
    # Time-boxed interactive root shell: script(1) when available, else bash -i.
    # Wall clock enforced by `timeout`.
    shell = os.environ.get("STICKLLM_BREAK_GLASS_SHELL", "/bin/bash")
    argv = ["timeout", "--foreground", f"{ttl}s", shell, "-i"]
    run = runner or subprocess.run
    try:
        p = run(argv, check=False)
    except OSError as exc:
        raise BreakGlassError(f"root shell failed to start: {exc}") from exc
    return f"root_shell_boxed finished rc={getattr(p, 'returncode', 0)} ttl={ttl}"


def perform_action(payload: dict, *, test_root: Path | None = None, runner: Any = None) -> str:
    action = payload["action"]
    args = payload["args"]
    remaining = int(payload.get("_remaining_ttl") or 0)
    if action == "install_allowlisted_file":
        return install_allowlisted_file(args, test_root=test_root)
    if action == "run_named_maintenance":
        return run_named_maintenance(args, runner=runner)
    if action == "root_shell_boxed":
        return root_shell_boxed(args, remaining_ttl=remaining, runner=runner)
    raise BreakGlassError(f"action not allow-listed: {action}")


def redeem(
    raw: bytes | str,
    *,
    test_root: Path | None = None,
    now: float | None = None,
    runner: Any = None,
    skip_enable_check: bool = False,
) -> str:
    """Full redeem path: enablement → verify → claim nonce → one action → log."""
    if not skip_enable_check and not is_enabled():
        raise BreakGlassError(
            "break-glass disabled on this image "
            "(release default off; need /etc/stickllm/break-glass-enabled "
            "or stickllm.breakglass=1, or lab stickllm.ssh)"
        )
    stick_id = read_stick_id()
    version = read_version()
    build_kind = read_build_kind()
    pub_doc = load_pubkey_doc()
    doc = parse_token(raw)
    payload = verify_token(
        doc,
        stick_id=stick_id,
        version=version,
        build_kind=build_kind,
        pubkey_doc=pub_doc,
        now=now,
    )
    claim_nonce(str(payload["nonce"]).strip().lower())
    args_digest = hashlib.sha256(updater.canonical(payload["args"])).hexdigest()[:16]
    try:
        result = perform_action(payload, test_root=test_root, runner=runner)
        log_line(
            "ok key_id=%s stick_id=%s action=%s args=%s nonce=%s helper=%s result=%s"
            % (
                payload.get("key_id"),
                stick_id,
                payload.get("action"),
                args_digest,
                payload.get("nonce"),
                HELPER_VERSION,
                " ".join(result.split())[:200],
            )
        )
        return result
    except BreakGlassError as exc:
        log_line(
            "fail key_id=%s stick_id=%s action=%s args=%s nonce=%s helper=%s err=%s"
            % (
                payload.get("key_id"),
                stick_id,
                payload.get("action"),
                args_digest,
                payload.get("nonce"),
                HELPER_VERSION,
                " ".join(str(exc).split())[:200],
            )
        )
        raise


def build_payload(
    *,
    key_id: str,
    stick_id: str,
    version: str,
    build_kind: str,
    action: str,
    args: dict,
    nonce: str | None = None,
    issued_at: float | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> dict:
    if action not in ACTIONS:
        raise BreakGlassError(f"action not allow-listed: {action}")
    if build_kind not in ("lab", "release"):
        raise BreakGlassError("build_kind must be lab or release")
    if ttl_seconds <= 0 or ttl_seconds > MAX_ROOT_SHELL_TTL:
        raise BreakGlassError(f"ttl_seconds must be 1..{MAX_ROOT_SHELL_TTL}")
    t0 = time.time() if issued_at is None else float(issued_at)
    n = nonce or hashlib.sha256(os.urandom(32)).hexdigest()[:32]
    if not NONCE_RE.match(n):
        raise BreakGlassError("nonce must be 32 hex chars")

    def fmt(ts: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))

    return {
        "kind": TOKEN_KIND,
        "key_id": key_id,
        "stick_id": stick_id.strip(),
        "version": str(version).strip().lstrip("v"),
        "build_kind": build_kind,
        "action": action,
        "args": args,
        "nonce": n,
        "issued_at": fmt(t0),
        "expires_at": fmt(t0 + ttl_seconds),
    }


def sign_payload(payload: dict, seed: bytes) -> dict:
    if len(seed) != 32:
        raise BreakGlassError("seed must be exactly 32 bytes")
    sig = ed25519.sign(seed, updater.canonical(payload))
    return {"payload": payload, "sig": base64.b64encode(sig).decode("ascii")}
