"""StickLLM-owned sitecustomize for the A0 venv (ISS-263).

Bind-mounted read-only into the A0 image site-packages as sitecustomize.py.
Fully guarded: import/runtime failures must never break A0 startup.
"""
from __future__ import annotations

# Entire module body wrapped so a partial write / bad mount cannot brick A0.
try:
    import os
    import signal
    import sys
    import threading
    import time
    import urllib.request

    def _stickllm_a0_install_hang_hooks() -> None:
        argv = " ".join(sys.argv)
        if "run_ui.py" not in argv:
            return
        try:
            import faulthandler
        except Exception:
            return
        log_path = os.environ.get("STICKLLM_A0_STACKS_LOG", "/a0/usr/logs/a0-stacks.log")
        try:
            os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
            log_f = open(log_path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        except Exception:
            return
        try:
            faulthandler.register(signal.SIGUSR2, file=log_f, all_threads=True)
        except Exception:
            try:
                log_f.close()
            except Exception:
                pass
            return
        try:
            faulthandler.dump_traceback_later(180, repeat=False, file=log_f)
        except Exception:
            pass

        def _cancel_when_healthy() -> None:
            url = os.environ.get("STICKLLM_A0_HEALTH_URL", "http://127.0.0.1:5099/api/health")
            deadline = time.time() + 600
            while time.time() < deadline:
                try:
                    with urllib.request.urlopen(url, timeout=2) as resp:  # noqa: S310
                        if getattr(resp, "status", None) == 200 or resp.getcode() == 200:
                            try:
                                faulthandler.cancel_dump_traceback_later()
                            except Exception:
                                pass
                            return
                except Exception:
                    pass
                time.sleep(2)

        try:
            t = threading.Thread(target=_cancel_when_healthy, name="stickllm-a0-dump-cancel", daemon=True)
            t.start()
        except Exception:
            pass

    _stickllm_a0_install_hang_hooks()
except Exception:
    # Never raise from sitecustomize.
    pass
