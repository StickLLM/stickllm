"""A0 readiness poller + hang helpers (ISS-261 / ISS-262 / ISS-263).

Never dies on empty a0-init.log (the old bash errexit/pipefail killer).
Ready = HTTP 200 from http://127.0.0.1:5099/api/health only.
No credentials in status or logs.
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

STATUS_PATH = Path(os.environ.get("STICKLLM_AGENT_STATUS", "/run/stickllm/agent-status.json"))
A0_INIT_LOG = Path(os.environ.get("STICKLLM_A0_INIT_LOG", "/run/stickllm/a0-init.log"))
HEALTH_URL = os.environ.get("STICKLLM_A0_HEALTH_URL", "http://127.0.0.1:5099/api/health")
POLLER_STALE_S = float(os.environ.get("STICKLLM_A0_POLLER_STALE_S", "15"))
# ISS-321 / A0SLOW1: default matches first-install budget. Slow USB / cold
# Docker pulls often need >6 minutes at phase=health (UI 94%); the old 360 s
# deadline wrote a0_state=error while A0 was still booting.
DEFAULT_DEADLINE_S = float(os.environ.get("STICKLLM_A0_READY_DEADLINE_S", "600"))
FIRST_INSTALL_DEADLINE_S = float(os.environ.get("STICKLLM_A0_READY_FIRST_DEADLINE_S", "600"))
WATCHDOG_DEADLINE_S = float(os.environ.get("STICKLLM_A0_WATCHDOG_DEADLINE_S", "240"))
POLL_INTERVAL_S = float(os.environ.get("STICKLLM_A0_POLL_INTERVAL_S", "2"))
MAX_WATCHDOG_RESTARTS = int(os.environ.get("STICKLLM_A0_WATCHDOG_RESTARTS", "2"))
BACKOFF_S = (10.0, 30.0)

HttpGet = Callable[[str, float], tuple[int | None, str]]
STALE_POLLER_MESSAGE = "Agent Zero status monitor stopped"


def _default_http_get(url: str, timeout: float) -> tuple[int | None, str]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — fixed loopback URL
            code = getattr(resp, "status", None) or resp.getcode()
            body = resp.read(256).decode("utf-8", "replace")
            return int(code), body
    except urllib.error.HTTPError as exc:
        return int(exc.code), ""
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, ValueError):
        return None, ""


def health_ok(url: str = HEALTH_URL, *, timeout: float = 2.0, http_get: HttpGet | None = None) -> bool:
    getter = http_get or _default_http_get
    code, _body = getter(url, timeout)
    return code == 200


def init_log_detail(path: Path | None = None) -> str:
    """Best-effort last interesting line; never raises; empty → default waiting text."""
    path = path or A0_INIT_LOG
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return "waiting for Agent Zero to answer (first start can take a few minutes)"
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "waiting for Agent Zero to answer (first start can take a few minutes)"
    needles = (
        "Permission denied",
        "repairing scipy",
        "Updating framework",
        "Local TTS",
        "Preparing web",
        "Initializing Agent",
        "Starting UI",
        "Uvicorn running",
        "Agent Zero is running",
        "a0-entrypoint",
        "stat /bin/bash",
        "create shim",
        "Preload completed",
    )
    last = ""
    for line in text.splitlines():
        clean = line.replace("\r", "").strip()
        if any(n in clean for n in needles):
            last = clean[:140]
    return last or "waiting for Agent Zero to answer (first start can take a few minutes)"


def read_status(path: Path | None = None) -> dict:
    path = path or STATUS_PATH
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return {}


def write_status_atomic(state: str, *, path: Path | None = None, **extra: Any) -> dict:
    """Replace status file atomically. Never store secret-looking keys."""
    path = path or STATUS_PATH
    doc: dict[str, Any] = {"state": state}
    for key, value in extra.items():
        if key in ("api_key", "token", "password", "passcode", "secret"):
            continue
        if "password" in key.lower() or "secret" in key.lower() or key.endswith("_key"):
            continue
        doc[key] = value
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o644)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
    return doc


def merge_status_fields(*, path: Path | None = None, **fields: Any) -> dict:
    """Merge into agent-status.json; preserve unrelated keys (start_count, etc.)."""
    path = path or STATUS_PATH
    cur = read_status(path)
    state = str(fields.pop("state", None) or cur.get("state") or "starting")
    merged = dict(cur)
    merged.update(fields)
    return write_status_atomic(state, path=path, **{k: v for k, v in merged.items() if k != "state"})


AGENT_UNITS = (
    "stickllm-agent-install.service",
    "stickllm-agent.service",
    "stickllm-agent-ready.service",
)


def agent_units_activating(units: tuple[str, ...] = AGENT_UNITS) -> bool:
    """True while systemd still reports any Agent Zero unit as activating."""
    import subprocess

    try:
        p = subprocess.run(
            ["systemctl", "is-active", *units],
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return any(s in ("activating", "reloading") for s in (p.stdout or "").split())


def _at_health_step(saved: dict) -> bool:
    """Only step 6 (phase health) has a poller; steps 1–5 never heartbeat."""
    phase = str(saved.get("phase") or "")
    if phase:
        return phase == "health"
    step = saved.get("step")
    if step in (None, ""):
        return True
    try:
        return int(step) == 6
    except (TypeError, ValueError):
        return True


def poller_stale(saved: dict | None, *, now: float | None = None, max_age: float = POLLER_STALE_S) -> bool:
    """True when step 6 is starting and poller_ts is missing or older than max_age."""
    if not saved or str(saved.get("state") or "") != "starting":
        return False
    if not _at_health_step(saved):
        return False
    now = time.time() if now is None else now
    try:
        ts = float(saved.get("poller_ts") or 0.0)
    except (TypeError, ValueError):
        return True
    if ts <= 0:
        # Step 6 was just written; the poller gets max_age to send its first beat.
        try:
            return (now - STATUS_PATH.stat().st_mtime) > max_age
        except OSError:
            return True
    return (now - ts) > max_age


def apply_stale_poller_to_status_doc(
    doc: dict,
    saved: dict | None,
    *,
    now: float | None = None,
    activating_fn: Callable[[], bool] | None = None,
) -> dict:
    """When the poller heartbeat is stale, surface a visible error (not hidden)."""
    if not poller_stale(saved, now=now):
        return doc
    # If A0 itself is already answering, prefer running over monitor-stopped.
    if doc.get("state") == "running" or doc.get("running") is True:
        return doc
    # A unit still activating is progress, not a dead monitor.
    if (activating_fn or agent_units_activating)():
        return doc
    out = dict(doc)
    out["state"] = "error"
    out["running"] = False
    out["message"] = STALE_POLLER_MESSAGE
    out["poller_stale"] = True
    return out


def a0_readiness_loop(
    *,
    deadline_s: float | None = None,
    interval_s: float = POLL_INTERVAL_S,
    health_url: str = HEALTH_URL,
    http_get: HttpGet | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    now_fn: Callable[[], float] = time.time,
    write_fn: Callable[..., dict] | None = None,
    detail_fn: Callable[[], str] | None = None,
    status_path: Path | None = None,
    attempt: int = 1,
    attempts: int = 1,
) -> dict:
    """Poll until health 200 or deadline. Always heartbeats. Never raises out."""
    path = status_path or STATUS_PATH

    def _write(**kw: Any) -> dict:
        if write_fn is not None:
            return write_fn(**kw)
        return merge_status_fields(path=path, **kw)

    detail = detail_fn or (lambda: init_log_detail())
    deadline_s = DEFAULT_DEADLINE_S if deadline_s is None else float(deadline_s)
    start = now_fn()
    deadline = start + max(1.0, deadline_s)
    pid = os.getpid()
    n = 0
    while True:
        n += 1
        try:
            now = now_fn()
            ok = health_ok(health_url, timeout=min(2.0, max(0.5, interval_s)), http_get=http_get)
            msg_detail = detail()
            if attempts > 1:
                msg = f"Starting Agent Zero… step 6 of 6 — attempt {attempt} of {attempts}: {msg_detail}"
            else:
                msg = f"Starting Agent Zero… step 6 of 6: {msg_detail}"
            if ok:
                _write(
                    state="running",
                    phase="health",
                    step=6,
                    steps=6,
                    image_present=True,
                    low_space=False,
                    message="Agent",
                    poller_ts=now,
                    poller_pid=pid,
                    attempt=n,
                    deadline=deadline,
                    start_attempt=attempt,
                    start_attempts=attempts,
                )
                return {"ok": True, "state": "running", "attempts": n}
            _write(
                state="starting",
                phase="health",
                step=6,
                steps=6,
                image_present=True,
                low_space=False,
                message=msg,
                poller_ts=now,
                poller_pid=pid,
                attempt=n,
                deadline=deadline,
                start_attempt=attempt,
                start_attempts=attempts,
            )
            if now >= deadline:
                # ISS-321 / A0SLOW1: mid-watchdog deadlines must not publish
                # state=error (startup-model + UI treat that as final while the
                # hang watchdog is about to restart). Only the last attempt
                # writes error; earlier attempts stay "starting" with a retry note.
                if attempt < attempts:
                    _write(
                        state="starting",
                        phase="health",
                        step=6,
                        steps=6,
                        image_present=True,
                        low_space=False,
                        message=(
                            f"Agent Zero still starting… will retry "
                            f"({attempt} of {attempts})."
                        ),
                        poller_ts=now,
                        poller_pid=pid,
                        attempt=n,
                        deadline=deadline,
                        start_attempt=attempt,
                        start_attempts=attempts,
                        progress=None,
                    )
                    return {
                        "ok": False,
                        "state": "starting",
                        "attempts": n,
                        "reason": "deadline",
                    }
                _write(
                    state="error",
                    phase="",
                    step=None,
                    steps=None,
                    image_present=True,
                    message=(
                        "Agent Zero did not answer in time (still on step 6). "
                        "Check DATA space or Retry."
                    ),
                    poller_ts=now,
                    poller_pid=pid,
                    attempt=n,
                    deadline=deadline,
                    start_attempt=attempt,
                    start_attempts=attempts,
                    progress=None,
                )
                return {"ok": False, "state": "error", "attempts": n, "reason": "deadline"}
        except Exception as exc:  # noqa: BLE001 — never die silently
            try:
                _write(
                    state="starting",
                    phase="health",
                    step=6,
                    steps=6,
                    image_present=True,
                    message=f"Starting Agent Zero… step 6 of 6: poller retry ({type(exc).__name__})",
                    poller_ts=now_fn(),
                    poller_pid=pid,
                    attempt=n,
                    deadline=deadline,
                )
            except Exception:  # noqa: BLE001
                pass
        try:
            sleep_fn(interval_s)
        except Exception:  # noqa: BLE001
            pass


def first_install_deadline_s(*, marker_path: Path | None = None) -> float:
    """600 s on first start after install; else default (or watchdog) deadline."""
    # Reuse existing install-marker logic path when present.
    candidates = []
    if marker_path is not None:
        candidates.append(marker_path)
    candidates.extend(
        [
            Path("/run/stickllm/a0-first-install"),
            Path("/mnt/stickllm-data/stickllm-state/a0-first-install"),
            Path("/var/lib/stickllm/a0-first-install"),
        ]
    )
    for p in candidates:
        try:
            if p.is_file():
                return FIRST_INSTALL_DEADLINE_S
        except OSError:
            continue
    return WATCHDOG_DEADLINE_S


def cli_a0_readiness(argv: list[str]) -> int:
    deadline = None
    attempt = 1
    attempts = 1
    i = 0
    while i < len(argv):
        if argv[i] == "--deadline" and i + 1 < len(argv):
            deadline = float(argv[i + 1])
            i += 2
            continue
        if argv[i] == "--attempt" and i + 1 < len(argv):
            attempt = int(argv[i + 1])
            i += 2
            continue
        if argv[i] == "--attempts" and i + 1 < len(argv):
            attempts = int(argv[i + 1])
            i += 2
            continue
        i += 1
    if deadline is None:
        deadline = first_install_deadline_s()
    res = a0_readiness_loop(deadline_s=deadline, attempt=attempt, attempts=attempts)
    print(json.dumps(res))
    return 0 if res.get("ok") else 1
