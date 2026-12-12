"""A0 hang diagnostics + watchdog (ISS-262 / ISS-263).

Never wipe images/layers/volumes. Never capture Config.Env or secrets.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

CONTAINER = os.environ.get("STICKLLM_A0_CONTAINER", "stickllm-agent-zero")
DOCKER_SOCK = os.environ.get("STICKLLM_AGENT_DOCKER_SOCK", "/run/stickllm/agent-docker.sock")
RUN_DIR = Path(os.environ.get("STICKLLM_AGENT_RUN", "/run/stickllm"))
DATA_LOGS = Path(
    os.environ.get(
        "STICKLLM_A0_HANG_LOG_DIR",
        "/mnt/stickllm-data/stickllm-logs",
    )
)
A0_INIT_LOG = Path(os.environ.get("STICKLLM_A0_INIT_LOG", "/run/stickllm/a0-init.log"))
EGRESS_EVENTS = Path(os.environ.get("STICKLLM_EGRESS_EVENTS", "/run/stickllm/agent-egress-events.json"))
MAX_KEEP = int(os.environ.get("STICKLLM_A0_HANG_KEEP", "5"))
PLANTED_SECRET_DENY = ("password", "passcode", "api_key", "token", "secret", "Config.Env", "Env")

RunFn = Callable[..., subprocess.CompletedProcess]


def _run(cmd: list[str], *, timeout: float = 30.0, runner: RunFn | None = None) -> subprocess.CompletedProcess:
    fn = runner or subprocess.run
    try:
        return fn(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 1, "", str(exc)[:200])


def docker_cmd(*args: str) -> list[str]:
    return ["docker", "-H", f"unix://{DOCKER_SOCK}", *args]


def _chmod0600(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def find_run_ui_host_pid(*, runner: RunFn | None = None) -> int | None:
    """Host PID of run_ui.py inside the A0 container (supervisord is PID 1)."""
    top = _run(docker_cmd("top", CONTAINER, "-eo", "pid,cmd"), timeout=15.0, runner=runner)
    if top.returncode != 0:
        return None
    for line in (top.stdout or "").splitlines():
        if "run_ui.py" not in line:
            continue
        parts = line.split()
        if not parts:
            continue
        try:
            return int(parts[0])
        except ValueError:
            continue
    return None


def signal_run_ui_stacks(*, runner: RunFn | None = None) -> dict[str, Any]:
    """Send SIGUSR2 to run_ui.py via host pid (docker kill -s USR2 hits supervisord)."""
    pid = find_run_ui_host_pid(runner=runner)
    if not pid:
        return {"ok": False, "error": "run_ui_pid_not_found"}
    try:
        os.kill(pid, signal.SIGUSR2)
        return {"ok": True, "pid": pid}
    except OSError as exc:
        # Fallback: nsenter kill inside the container namespace.
        alt = _run(
            ["nsenter", "-t", str(pid), "-p", "-m", "kill", "-USR2", "1"],
            timeout=10.0,
            runner=runner,
        )
        return {"ok": alt.returncode == 0, "pid": pid, "fallback": True, "error": str(exc)[:120]}


def _safe_write(path: Path, text: str) -> None:
    # Scrub anything that looks like env assignment of secrets.
    scrubbed = re.sub(
        r"(?i)(password|passcode|api[_-]?key|token|secret)\s*[:=]\s*\S+",
        r"\1=[redacted]",
        text,
    )
    scrubbed = re.sub(r"(?i)Config\.Env", "[redacted-config-env]", scrubbed)
    scrubbed = re.sub(r"planted-secret-\w+", "[redacted]", scrubbed)
    path.write_text(scrubbed, encoding="utf-8", errors="replace")
    _chmod0600(path)


def capture_hang_diagnostics(
    *,
    ts: str | None = None,
    runner: RunFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Capture stacks + proc + net into /run and DATA. Mode 0600. No Env."""
    ts = ts or time.strftime("%Y%m%dT%H%M%S")
    run_dest = RUN_DIR / f"a0-hang-{ts}"
    data_dest = DATA_LOGS / f"a0-hang-{ts}"
    run_dest.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(run_dest, 0o700)
    except OSError:
        pass

    sig = signal_run_ui_stacks(runner=runner)
    sleep_fn(2.0)
    pid = sig.get("pid")

    # a0-stacks.log from the bind-mounted logs dir if present.
    for candidate in (
        Path("/var/lib/stickllm/vault/addons/agent-zero/logs/a0-stacks.log"),
        Path("/run/stickllm/ephemeral-addon/logs/a0-stacks.log"),
        RUN_DIR / "a0-stacks.log",
    ):
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                shutil.copy2(candidate, run_dest / "a0-stacks.log")
                _chmod0600(run_dest / "a0-stacks.log")
                break
        except OSError:
            continue
    else:
        (run_dest / "a0-stacks.log").write_text("# no stacks captured\n", encoding="utf-8")
        _chmod0600(run_dest / "a0-stacks.log")

    if isinstance(pid, int) and pid > 1:
        task = Path(f"/proc/{pid}/task")
        lines: list[str] = []
        try:
            for tdir in sorted(task.iterdir())[:64]:
                bits = []
                for name in ("comm", "wchan", "syscall", "stat"):
                    try:
                        bits.append(f"{name}={(tdir / name).read_text(encoding='utf-8', errors='replace').strip()}")
                    except OSError:
                        bits.append(f"{name}=?")
                lines.append(f"tid={tdir.name} " + " ".join(bits))
        except OSError:
            lines.append("proc_task_unreadable")
        _safe_write(run_dest / "proc-tasks.txt", "\n".join(lines) + "\n")
        ss = _run(["nsenter", "-t", str(pid), "-n", "ss", "-tanpu"], timeout=10.0, runner=runner)
        _safe_write(run_dest / "ss.txt", (ss.stdout or "") + (ss.stderr or ""))

    # Host net / resolv (no secrets).
    for label, cmd in (
        ("ip-addr.txt", ["ip", "-br", "a"]),
        ("ip-route.txt", ["ip", "r"]),
    ):
        r = _run(cmd, timeout=10.0, runner=runner)
        _safe_write(run_dest / label, (r.stdout or "") + (r.stderr or ""))
    try:
        resolv = Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        resolv = ""
    _safe_write(run_dest / "resolv.conf", resolv)

    try:
        egress = EGRESS_EVENTS.read_text(encoding="utf-8", errors="replace")[-8000:]
    except OSError:
        egress = ""
    _safe_write(run_dest / "egress-events-tail.txt", egress)

    try:
        init = A0_INIT_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
        _safe_write(run_dest / "a0-init-tail.txt", "\n".join(init) + "\n")
    except OSError:
        _safe_write(run_dest / "a0-init-tail.txt", "")

    # docker inspect State + HostConfig only — never Config.Env
    insp = _run(
        docker_cmd("inspect", "--format", "{{json .State}} {{json .HostConfig}}", CONTAINER),
        timeout=20.0,
        runner=runner,
    )
    body = (insp.stdout or "") + (insp.stderr or "")
    for deny in PLANTED_SECRET_DENY:
        if deny in body and "Config.Env" in deny:
            body = "[redacted-inspect]"
            break
    # Drop any accidental Env blobs.
    body = re.sub(r'"Env"\s*:\s*\[[^\]]*\]', '"Env":["[redacted]"]', body)
    _safe_write(run_dest / "docker-inspect-state-hostconfig.json", body)

    frame = top_frame_from_stacks(run_dest / "a0-stacks.log")
    meta = {"ok": True, "dir": str(run_dest), "signal": sig, "top_frame": frame, "ts": ts}
    _safe_write(run_dest / "meta.json", json.dumps(meta, indent=2) + "\n")

    # Copy to DATA; keep last 5.
    try:
        DATA_LOGS.mkdir(parents=True, exist_ok=True)
        if data_dest.exists():
            shutil.rmtree(data_dest, ignore_errors=True)
        shutil.copytree(run_dest, data_dest)
        for root, _dirs, files in os.walk(data_dest):
            for name in files:
                _chmod0600(Path(root) / name)
        try:
            os.chmod(data_dest, 0o700)
        except OSError:
            pass
        keep = sorted(
            [p for p in DATA_LOGS.glob("a0-hang-*") if p.is_dir()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in keep[MAX_KEEP:]:
            shutil.rmtree(old, ignore_errors=True)
        meta["data_dir"] = str(data_dest)
    except OSError as exc:
        meta["data_copy_error"] = str(exc)[:120]

    return meta


def top_frame_from_stacks(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "unknown"
    # Prefer the deepest frame of Thread 0 / MainThread.
    frames = re.findall(r'File "[^"]+", line \d+, in (\w+)', text)
    if frames:
        return frames[-1]
    if "Event.wait" in text:
        return "Event.wait"
    if "result_sync" in text:
        return "result_sync"
    return "unknown"


def docker_restart_a0(*, runner: RunFn | None = None) -> dict[str, Any]:
    r = _run(docker_cmd("restart", CONTAINER), timeout=120.0, runner=runner)
    return {"ok": r.returncode == 0, "stdout": (r.stdout or "")[:200], "stderr": (r.stderr or "")[:200]}


def watchdog_loop(
    *,
    readiness_fn: Callable[..., dict],
    capture_fn: Callable[..., dict] | None = None,
    restart_fn: Callable[..., dict] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_restarts: int = 2,
    backoff_s: tuple[float, ...] = (10.0, 30.0),
    deadline_s: float = 240.0,
    write_fn: Callable[..., dict] | None = None,
) -> dict[str, Any]:
    """Poll; on deadline capture + restart up to max_restarts; then error."""
    capture = capture_fn or capture_hang_diagnostics
    restart = restart_fn or docker_restart_a0
    attempts_total = max_restarts + 1
    last_frame = "unknown"
    diag: dict[str, Any] = {}
    for attempt in range(1, attempts_total + 1):
        res = readiness_fn(deadline_s=deadline_s, attempt=attempt, attempts=attempts_total)
        if res.get("ok") or res.get("state") == "running":
            return {"ok": True, "state": "running", "attempt": attempt, "diagnostics": diag}
        if attempt > max_restarts:
            break
        diag = capture()
        last_frame = str(diag.get("top_frame") or "unknown")
        if write_fn:
            write_fn(
                state="starting",
                phase="health",
                step=6,
                steps=6,
                message=f"Starting Agent Zero… step 6 of 6 — attempt {attempt + 1} of {attempts_total}: recovering",
                start_attempt=attempt + 1,
                start_attempts=attempts_total,
                start_reason="watchdog",
            )
        restart()
        delay = backoff_s[min(attempt - 1, len(backoff_s) - 1)]
        sleep_fn(delay)
    msg = (
        f"Agent Zero did not start (hung in {last_frame}). "
        "Diagnostics saved. Retry or reboot."
    )
    if write_fn:
        # ISS-321: clear phase/progress so UI does not keep showing 94% health.
        write_fn(
            state="error",
            phase="",
            step=None,
            steps=None,
            progress=None,
            message=msg,
            start_attempt=attempts_total,
            start_attempts=attempts_total,
            hang_frame=last_frame,
            hang_diagnostics=str((diag or {}).get("dir") or ""),
        )
    return {"ok": False, "state": "error", "message": msg, "diagnostics": diag, "top_frame": last_frame}


def cli_a0_hang_capture(_argv: list[str]) -> int:
    res = capture_hang_diagnostics()
    print(json.dumps({k: v for k, v in res.items() if k != "signal"}))
    return 0 if res.get("ok") else 1


def _load_readiness():
    try:
        import stickllm_a0_readiness as m  # type: ignore

        return m
    except ImportError:
        import importlib.util

        path = Path(__file__).resolve().with_name("stickllm_a0_readiness.py")
        spec = importlib.util.spec_from_file_location("stickllm_a0_readiness", path)
        if not spec or not spec.loader:
            raise
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m


def cli_a0_watchdog(argv: list[str]) -> int:
    ready = _load_readiness()
    deadline = ready.first_install_deadline_s()
    i = 0
    while i < len(argv):
        if argv[i] == "--deadline" and i + 1 < len(argv):
            deadline = float(argv[i + 1])
            i += 2
            continue
        i += 1

    def readiness_fn(**kw):
        return ready.a0_readiness_loop(**kw)

    res = watchdog_loop(
        readiness_fn=readiness_fn,
        deadline_s=deadline,
        write_fn=ready.merge_status_fields,
    )
    print(json.dumps({k: v for k, v in res.items() if k != "diagnostics"}))
    return 0 if res.get("ok") else 1
