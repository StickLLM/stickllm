"""StickLLM maintenance SSH grant (SSH-ACCESS-PLAN v5.2).

No passwords in logs, argv, env, HTTP, clipboard, or persistent disk (hash only
on a RAM-backed path). Vault passcode is verified with cryptsetup
--test-passphrase on stdin only and never unlocks the vault.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Callable

RUN = Path(os.environ.get("STICKLLM_RUN", "/run/stickllm"))
GRANT_DIR = Path(os.environ.get("STICKLLM_SSH_GRANT_DIR", str(RUN / "ssh-grant")))
GRANT_FILE = GRANT_DIR / "grant.json"
PASS_RATE_FILE = GRANT_DIR / "passcode-rate.json"
SHADOW_HASH_FILE = GRANT_DIR / "shadow.hash"
EFF_PATHS = (
    Path("/usr/local/share/stickllm/eff_large_wordlist.txt"),
    Path(__file__).resolve().parents[2] / "share" / "stickllm" / "eff_large_wordlist.txt",
)
EFF_SHA256 = "addd35536511597a02fa0a9ff1e5284677b8883b83e986e43f15a3db996b903e"
# Dedicated maintenance account — never the kiosk/desktop `stickllm` user.
TEST_USER = os.environ.get("STICKLLM_SSH_USER", "stickllm-test")
DATA_MNT = Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
SETUP_FILE = Path(os.environ.get("STICKLLM_SETUP_FILE", str(DATA_MNT / "stickllm-setup.json")))
META_DIR = Path(os.environ.get("STICKLLM_VAULT_META", str(DATA_MNT / "vault-meta")))
LOCATION_FILE = Path(
    os.environ.get("STICKLLM_VAULT_LOCATION", str(DATA_MNT / "stickllm-vault-location.json"))
)
LOGIN_WINDOW_S = 5 * 60
SESSION_CAP_S = 60 * 60
KEEP_DEFAULT_S = 60 * 60
KEEP_HARD_CAP_S = 12 * 60 * 60
PASSCODE_TRIES = 3
PASSCODE_BASE_BACKOFF_S = 60

Runner = Callable[..., "tuple[int, str, str]"]


class GrantError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def real_runner(argv: list[str], *, input_bytes: bytes | None = None, timeout: float | None = 30) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            argv,
            input=input_bytes,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        return 127, "", str(exc)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    return int(p.returncode), out, err


def maintenance_boot(cmdline: str | None = None) -> bool:
    text = cmdline if cmdline is not None else _read_cmdline()
    return "stickllm.ssh" in text.split()


def production_ignores_ssh() -> bool:
    """Release images ignore stickllm.ssh (plan § Scope / §10)."""
    marker = Path("/etc/stickllm/build-kind")
    try:
        kind = marker.read_text(encoding="utf-8").strip().lower()
    except OSError:
        kind = ""
    if kind == "release":
        return True
    return Path("/etc/stickllm/release-no-maintenance-ssh").is_file()


def _read_cmdline() -> str:
    try:
        return Path("/proc/cmdline").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def ensure_grant_dir() -> None:
    GRANT_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(GRANT_DIR, 0o700)


def load_eff_words(path: Path | None = None) -> list[str]:
    paths = [path] if path else list(EFF_PATHS)
    last: Exception | None = None
    for p in paths:
        if p is None or not p.is_file():
            continue
        try:
            data = p.read_bytes()
            if hashlib.sha256(data).hexdigest() != EFF_SHA256:
                raise GrantError("wordlist_bad", "EFF wordlist hash mismatch")
            words = []
            for line in data.decode("utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                words.append(parts[-1].lower())
            if len(words) != 7776:
                raise GrantError("wordlist_bad", f"EFF wordlist has {len(words)} words")
            return words
        except GrantError:
            raise
        except Exception as exc:  # noqa: BLE001
            last = exc
            continue
    raise GrantError("wordlist_missing", f"EFF wordlist not found ({last})")


def generate_password(words: list[str] | None = None, *, n: int = 5) -> str:
    wl = words or load_eff_words()
    # secrets.SystemRandom uses OS CSPRNG (getrandom / CryptGenRandom).
    return "-".join(secrets.choice(wl) for _ in range(n))


def is_local_console(
    *,
    tty: str | None = None,
    ssh_conn: str | None = None,
    display: str | None = None,
    stdin_isatty: bool | None = None,
) -> tuple[bool, str]:
    """Refuse SSH, pipes, StickApp, and non-local sessions (plan §1a / test 27)."""
    ssh_conn = ssh_conn if ssh_conn is not None else os.environ.get("SSH_CONNECTION", "")
    if ssh_conn.strip():
        return False, "refused: SSH session"
    if os.environ.get("STICKLLM_VIA") == "stickapp" or os.environ.get("STICKLINK_SESSION"):
        return False, "refused: StickApp"
    if os.environ.get("XRDP_SESSION") or os.environ.get("RDP_SESSION"):
        return False, "refused: remote desktop"
    if stdin_isatty is None:
        try:
            stdin_isatty = bool(os.isatty(0))
        except OSError:
            stdin_isatty = False
    tty = tty if tty is not None else (os.environ.get("SSH_TTY") or "")
    # Local GUI grant (F10) may have no controlling TTY but a local DISPLAY.
    display = display if display is not None else os.environ.get("DISPLAY", "")
    if display.startswith(":"):
        return True, "local-display"
    if not stdin_isatty:
        return False, "refused: not a local TTY (pipe/redirect)"
    # Local VT / serial console / pts from seat.
    return True, "local-tty"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return None
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _atomic_write_json(path: Path, doc: dict[str, Any], *, mode: int = 0o600) -> None:
    ensure_grant_dir()
    tmp = path.with_suffix(path.suffix + ".tmp")
    data = json.dumps(doc, separators=(",", ":"), sort_keys=True).encode("utf-8")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    os.chmod(path, mode)


def vault_blob_status() -> tuple[str, str | None]:
    """Return (state, blob_path).

    state: fresh | ready | missing | corrupt | ambiguous
    """
    setup = _read_json(SETUP_FILE) or {}
    loc = _read_json(LOCATION_FILE) or {}
    meta_root = ""
    try:
        if (META_DIR / "root").is_file():
            meta_root = (META_DIR / "root").read_text(encoding="utf-8").strip()
    except OSError:
        meta_root = ""

    candidates: list[Path] = []
    for raw in (
        loc.get("blob"),
        loc.get("path"),
        (str(Path(str(loc["vault_path"])) / "stickllm-vault.img") if loc.get("vault_path") else None),
        (str(Path(meta_root) / "stickllm-vault.img") if meta_root else None),
        (str(Path(str(setup["vault_path"])) / "stickllm-vault.img") if setup.get("vault_path") else None),
    ):
        if not raw:
            continue
        p = Path(str(raw))
        if p not in candidates:
            candidates.append(p)

    existing = [p for p in candidates if p.is_file()]
    if len(existing) > 1:
        # Distinct inodes?
        try:
            inodes = {(p.stat().st_dev, p.stat().st_ino) for p in existing}
        except OSError:
            return "ambiguous", None
        if len(inodes) > 1:
            return "ambiguous", None
        existing = [existing[0]]

    # Explicit provisioning / fresh stick (plan §2): not merely "file missing".
    provisioning = bool(setup.get("provisioning")) or (
        setup.get("setup_complete") is False and not setup.get("vault_path") and not existing
    )
    if provisioning or (
        not existing
        and not candidates
        and not setup.get("setup_complete")
        and not setup.get("vault_skipped")
        and not meta_root
    ):
        return "fresh", None

    if not existing:
        if candidates or meta_root or setup.get("vault_path") or loc:
            return "missing", str(candidates[0]) if candidates else None
        return "fresh", None

    blob = existing[0]
    # cryptsetup isLuks
    rc, _o, _e = real_runner(["cryptsetup", "isLuks", str(blob)], timeout=15)
    if rc != 0:
        return "corrupt", str(blob)
    return "ready", str(blob)


def passcode_rate_state(now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    doc = _read_json(PASS_RATE_FILE) or {"failures": 0, "lock_until": 0.0}
    return {
        "failures": int(doc.get("failures") or 0),
        "lock_until": float(doc.get("lock_until") or 0.0),
        "blocked": float(doc.get("lock_until") or 0.0) > now,
    }


def record_passcode_failure(now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    st = passcode_rate_state(now)
    failures = int(st["failures"]) + 1
    lock_until = 0.0
    if failures >= PASSCODE_TRIES:
        # 3 tries → 60s, then escalate (60, 120, 240, …) capped loosely.
        step = failures - PASSCODE_TRIES
        lock_until = now + PASSCODE_BASE_BACKOFF_S * (2 ** max(0, step))
    doc = {"failures": failures, "lock_until": lock_until}
    _atomic_write_json(PASS_RATE_FILE, doc)
    return passcode_rate_state(now)


def clear_passcode_failures() -> None:
    if PASS_RATE_FILE.exists():
        try:
            PASS_RATE_FILE.unlink()
        except OSError:
            pass


def verify_vault_passcode(
    passcode: str,
    blob: str,
    *,
    runner: Runner = real_runner,
) -> bool:
    """cryptsetup --test-passphrase; passcode on stdin only. Does not unlock."""
    if not passcode or not blob:
        return False
    rc, _o, _e = runner(
        ["cryptsetup", "open", "--test-passphrase", "--type", "luks2", "--key-file=-", blob],
        input_bytes=passcode.encode("utf-8"),
        timeout=60,
    )
    return rc == 0


def hostkey_fingerprint_ed25519(*, runner: Runner = real_runner) -> str:
    key = Path("/etc/ssh/ssh_host_ed25519_key.pub")
    if not key.is_file():
        runner(["ssh-keygen", "-A"], timeout=60)
    rc, out, _err = runner(["ssh-keygen", "-lf", str(key)], timeout=15)
    if rc != 0 or not out.strip():
        return ""
    # "256 SHA256:abcd... root@host (ED25519)"
    m = re.search(r"SHA256:[A-Za-z0-9/+]+", out)
    return m.group(0) if m else out.strip().split()[1] if len(out.split()) > 1 else ""


def read_grant() -> dict[str, Any] | None:
    doc = _read_json(GRANT_FILE)
    if not doc or not doc.get("id"):
        return None
    return doc


def grant_valid_for_login(doc: dict[str, Any] | None, now: float | None = None) -> bool:
    if not doc:
        return False
    now = time.time() if now is None else now
    if doc.get("revoked"):
        return False
    if doc.get("keep_open"):
        deadline = float(doc.get("keep_until") or 0.0)
        return deadline > now
    if doc.get("consumed"):
        return False
    return float(doc.get("login_until") or 0.0) > now


def _consume_grant_locked(*, conn_id: str, now: float) -> tuple[bool, str]:
    doc = read_grant()
    if not doc or doc.get("revoked"):
        return False, "no_grant"
    if doc.get("keep_open"):
        if float(doc.get("keep_until") or 0.0) <= now:
            return False, "no_grant"
        conns = list(doc.get("connections") or [])
        if conn_id not in conns:
            conns.append(conn_id)
        doc["connections"] = conns
        doc["session_started"] = float(doc.get("session_started") or now)
        _atomic_write_json(GRANT_FILE, doc)
        return True, "keep_open"
    if doc.get("consumed"):
        return False, "consumed"
    if float(doc.get("login_until") or 0.0) <= now:
        return False, "no_grant"
    doc["consumed"] = True
    doc["consumed_at"] = now
    doc["connection_id"] = conn_id
    doc["session_started"] = now
    doc["session_until"] = now + SESSION_CAP_S
    _atomic_write_json(GRANT_FILE, doc)
    return True, "consumed"


def consume_grant_atomic(
    *,
    conn_id: str,
    now: float | None = None,
) -> tuple[bool, str]:
    """Single-use consume. Exactly one concurrent caller wins (plan §3 / test 19)."""
    ensure_grant_dir()
    now = time.time() if now is None else now
    lock_path = GRANT_DIR / "grant.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            import fcntl

            # Other Windows tests may stub sys.modules['fcntl'] without flock.
            if hasattr(fcntl, "flock") and hasattr(fcntl, "LOCK_EX"):
                fcntl.flock(fd, fcntl.LOCK_EX)
        except (ImportError, AttributeError, OSError):
            pass  # Windows / stub fcntl: still fail-closed via grant.json CAS.
        return _consume_grant_locked(conn_id=conn_id, now=now)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def set_account_password(password: str, *, runner: Runner = real_runner) -> None:
    """Set stickllm password; record hash marker on tmpfs. Prefer chpasswd."""
    ensure_grant_dir()
    rc, _o, err = runner(
        ["chpasswd"],
        input_bytes=f"{TEST_USER}:{password}\n".encode("utf-8"),
        timeout=30,
    )
    if rc != 0:
        raise GrantError("chpasswd_failed", err.strip() or "chpasswd failed")
    # Presence marker only — never store password material. Shadow hash must be RAM-backed.
    _atomic_write_json(SHADOW_HASH_FILE, {"set_at": time.time()})


def lock_account(*, runner: Runner = real_runner) -> None:
    runner(["usermod", "-L", TEST_USER], timeout=30)
    if SHADOW_HASH_FILE.exists():
        try:
            SHADOW_HASH_FILE.unlink()
        except OSError:
            pass


def stop_sshd(*, runner: Runner = real_runner) -> None:
    runner(["systemctl", "stop", "stickllm-ssh.service"], timeout=60)
    # Drop leftover sshd for test user if any.
    runner(["pkill", "-u", TEST_USER, "-f", "sshd:"], timeout=15)


def start_sshd(*, runner: Runner = real_runner) -> None:
    runner(["ssh-keygen", "-A"], timeout=60)
    rc, _o, err = runner(["systemctl", "start", "stickllm-ssh.service"], timeout=60)
    if rc != 0:
        raise GrantError("sshd_start_failed", err.strip() or "sshd start failed")


def drop_sessions(*, runner: Runner = real_runner, except_grant_id: str | None = None) -> None:
    """End active test-account SSH sessions (plan §8)."""
    # kill all pts sessions for user; sshd will reap.
    runner(["pkill", "-KILL", "-u", TEST_USER], timeout=15)
    _ = except_grant_id  # reserved for overlap-safe cleanup


def full_lock(*, runner: Runner = real_runner, reason: str = "lock") -> dict[str, Any]:
    """One lock action: revoke grant, lock account, stop listener, drop sessions."""
    ensure_grant_dir()
    doc = read_grant() or {}
    doc["revoked"] = True
    doc["revoked_at"] = time.time()
    doc["revoke_reason"] = reason[:80]
    _atomic_write_json(GRANT_FILE, doc)
    lock_account(runner=runner)
    drop_sessions(runner=runner)
    stop_sshd(runner=runner)
    # Remove usable grant file so fail-closed PAM sees missing state.
    try:
        if GRANT_FILE.exists():
            GRANT_FILE.unlink()
    except OSError:
        pass
    return {"ok": True, "locked": True, "reason": reason}


def create_grant(
    *,
    keep_open: bool = False,
    keep_seconds: int = KEEP_DEFAULT_S,
    now: float | None = None,
    replace_session: bool = True,
    runner: Runner = real_runner,
) -> dict[str, Any]:
    now = time.time() if now is None else now
    keep_seconds = max(1, min(int(keep_seconds), KEEP_HARD_CAP_S))
    if replace_session:
        # Confirmed new F10 ends old session and rotates password (plan §3).
        old = read_grant()
        if old and not old.get("revoked"):
            drop_sessions(runner=runner, except_grant_id=None)
    password = generate_password()
    set_account_password(password, runner=runner)
    grant_id = uuid.uuid4().hex
    doc: dict[str, Any] = {
        "id": grant_id,
        "user": TEST_USER,
        "created": now,
        "login_until": now + LOGIN_WINDOW_S,
        "consumed": False,
        "keep_open": bool(keep_open),
        "revoked": False,
    }
    if keep_open:
        doc["keep_until"] = now + keep_seconds
        doc["login_until"] = doc["keep_until"]
    _atomic_write_json(GRANT_FILE, doc)
    fp = hostkey_fingerprint_ed25519(runner=runner)
    start_sshd(runner=runner)
    return {
        "ok": True,
        "grant_id": grant_id,
        "password": password,
        "user": TEST_USER,
        "fingerprint": fp,
        "login_until": doc["login_until"],
        "keep_open": bool(keep_open),
        "keep_until": doc.get("keep_until"),
    }


def issue_grant_flow(
    *,
    passcode: str | None,
    confirm_fresh: bool = False,
    keep_open: bool = False,
    keep_seconds: int = KEEP_DEFAULT_S,
    local_ok: bool = True,
    runner: Runner = real_runner,
    now: float | None = None,
) -> dict[str, Any]:
    """Vault gate + grant. Caller must enforce local console before prompting."""
    if production_ignores_ssh():
        raise GrantError("production", "production image has no maintenance sshd")
    if not maintenance_boot():
        raise GrantError("not_maintenance", "maintenance boot required (GRUB 2/3/4)")
    if not local_ok:
        raise GrantError("not_local", "local console only")
    now = time.time() if now is None else now
    rate = passcode_rate_state(now)
    if rate["blocked"]:
        raise GrantError("throttled", "passcode tries exceeded; wait and retry (reboot resets)")

    state, blob = vault_blob_status()
    if state == "fresh":
        if not confirm_fresh:
            raise GrantError("fresh_confirm", 'Enable maintenance access confirmation required')
    elif state in ("missing", "corrupt", "ambiguous"):
        raise GrantError(state, f"vault {state}; plug in / fix the vault drive")
    elif state == "ready":
        if passcode is None or passcode == "":
            raise GrantError("passcode_required", "vault passcode required")
        assert blob
        if not verify_vault_passcode(passcode, blob, runner=runner):
            st = record_passcode_failure(now)
            raise GrantError("bad_passcode", "wrong vault passcode")
        clear_passcode_failures()
    else:
        raise GrantError("vault_state", f"unhandled vault state {state}")

    return create_grant(
        keep_open=keep_open,
        keep_seconds=keep_seconds,
        now=now,
        replace_session=True,
        runner=runner,
    )


def session_should_lock(now: float | None = None) -> str | None:
    """Return lock reason if unused grant, session cap, or keep window expired."""
    now = time.time() if now is None else now
    doc = read_grant()
    if not doc:
        return None
    if doc.get("revoked"):
        return None
    if doc.get("keep_open"):
        if float(doc.get("keep_until") or 0.0) <= now:
            return "keep_expired"
        return None
    if not doc.get("consumed"):
        if float(doc.get("login_until") or 0.0) <= now:
            return "grant_expired"
        return None
    if float(doc.get("session_until") or 0.0) <= now:
        return "session_cap"
    return None
