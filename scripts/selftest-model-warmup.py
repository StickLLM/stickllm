#!/usr/bin/env python3
"""On-stick self-test for ITEM 38 / ISS-308 (WARM1): model ready after load.

Runs ON THE STICK (kiosk Terminal or SSH as stickllm-test). Read-only: it never
loads, unloads or restarts anything itself.

  python3 selftest-model-warmup.py boot      # after a boot with "Load at startup" on
  python3 selftest-model-warmup.py manual    # then press Load on a model in Models

PASS when, within 60 s of llama-server logging "model loaded":
  * /api/health says model_loaded=true (the UI shows the model name, no load bar), and
  * llama-warmup.json has left "queued"/"waiting"/"running" (ready, or a visible error).
A warmup "error" is reported as WARN (the UI shows it) but does not fail the test.
Exit 0 = PASS, 1 = FAIL, 2 = could not run.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HEALTH_URL = os.environ.get("STICKLLM_SELFTEST_HEALTH", "http://127.0.0.1/api/health")
LIMIT_S = float(os.environ.get("STICKLLM_SELFTEST_LIMIT", "60"))
WAIT_S = float(os.environ.get("STICKLLM_SELFTEST_WAIT", "900"))
IN_FLIGHT = ("queued", "waiting", "running")


def evaluate(loaded_at: float | None, ready_at: float | None, warm_status: str,
             warm_settled_at: float | None, limit: float = LIMIT_S) -> tuple[str, str]:
    """Pure verdict: (PASS|WARN|FAIL, reason)."""
    if loaded_at is None:
        return "FAIL", "llama never logged 'model loaded'"
    if ready_at is None:
        return "FAIL", "UI never reported the model as loaded (model_loaded stayed false)"
    lag = max(0.0, ready_at - loaded_at)
    if lag > limit:
        return "FAIL", f"model_loaded {lag:.0f} s after 'model loaded' (limit {limit:.0f} s)"
    st = (warm_status or "").lower()
    if st in IN_FLIGHT or warm_settled_at is None:
        return "FAIL", f"warmup still '{st or 'unknown'}' — would show as stuck"
    wlag = max(0.0, warm_settled_at - loaded_at)
    if wlag > limit:
        return "FAIL", f"warmup settled {wlag:.0f} s after 'model loaded' (limit {limit:.0f} s)"
    if st == "error":
        return "WARN", f"model ready in {lag:.0f} s; warmup error shown in UI"
    return "PASS", f"model ready in {lag:.0f} s; warmup '{st}' in {wlag:.0f} s"


def health() -> dict:
    req = urllib.request.Request(HEALTH_URL, headers={"X-StickLLM-Client": "selftest"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001
        return {"_error": str(e)[:160]}


def last_model_loaded_ts(since: float | None = None) -> float | None:
    """Unix time of the newest llama-server 'model loaded' line this boot."""
    cmds = (["journalctl", "-u", "stickllm-llama.service", "-b", "-o", "short-unix", "--no-pager"],
            ["sudo", "-n", "journalctl", "-u", "stickllm-llama.service", "-b", "-o", "short-unix", "--no-pager"])
    for cmd in cmds:
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        best = None
        for line in (p.stdout or "").splitlines():
            if not re.search(r"model loaded", line, re.I):
                continue
            try:
                ts = float(line.split(None, 1)[0])
            except (ValueError, IndexError):
                continue
            if since is None or ts >= since:
                best = ts
        if best is not None:
            return best
    return None


def run(mode: str) -> int:
    print(f"ITEM 38 self-test ({mode}); limit {LIMIT_S:.0f} s; health {HEALTH_URL}")
    start = time.time()
    since = None
    if mode == "manual":
        print("Now press Load on a model in Models (waiting up to %d s)…" % WAIT_S)
        since = start
    loaded_at = ready_at = settled_at = None
    warm = ""
    last_line = ""
    while time.time() - start < WAIT_S:
        doc = health()
        now = time.time()
        if loaded_at is None:
            loaded_at = last_model_loaded_ts(since)
        model_loaded = bool(doc.get("model_loaded"))
        if mode == "manual" and loaded_at is None:
            model_loaded = False  # the old model does not count
        w = doc.get("llama_warmup") or {}
        warm = str(w.get("status") or "")
        if loaded_at is not None:
            if model_loaded and ready_at is None:
                ready_at = now
            if warm and warm.lower() not in IN_FLIGHT and settled_at is None and ready_at is not None:
                settled_at = now
        line = (f"llama_ok={doc.get('llama_ok')} model_listed={doc.get('model_listed')} "
                f"model_loaded={doc.get('model_loaded')} warmup={warm or '-'} "
                f"err={(w.get('error') or doc.get('_error') or '')[:80]}")
        if line != last_line:
            print(time.strftime("%H:%M:%S"), line)
            last_line = line
        if loaded_at is not None and ready_at is not None and settled_at is not None:
            break
        if loaded_at is not None and now - loaded_at > LIMIT_S + 30:
            break
        time.sleep(1)
    if mode == "boot" and loaded_at is not None and ready_at is not None and ready_at - start < 2:
        print("note: model was already loaded when the test started; lag is an upper bound")
    verdict, why = evaluate(loaded_at, ready_at, warm, settled_at)
    print(f"{verdict}: {why}")
    try:
        print("llama-warmup.json:", open("/run/stickllm/llama-warmup.json", encoding="utf-8").read().strip())
    except OSError:
        pass
    return 0 if verdict in ("PASS", "WARN") else 1


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "boot"
    if mode not in ("boot", "manual"):
        print(__doc__)
        return 2
    return run(mode)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
