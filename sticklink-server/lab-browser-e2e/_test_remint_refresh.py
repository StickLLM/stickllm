#!/usr/bin/env python3
"""Exercise StickLink remint-on-Refresh end-to-end."""
from pathlib import Path
import time

import paramiko

pw = Path.home().joinpath(".grokbot", "s60pw").read_text(encoding="utf-8").strip()
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(
    "192.168.72.50",
    username="stickllm",
    password=pw,
    timeout=20,
    allow_agent=False,
    look_for_keys=False,
)


def sh(cmd: str) -> str:
    _in, out, _err = c.exec_command(cmd, timeout=30)
    return out.read().decode("utf-8", "replace")


before = sh("cat /run/stickllm/sticklink-join.json").strip()
print("BEFORE", before[:220])
print(
    "REFRESH",
    sh(
        "curl -s -X POST -H 'Content-Type: application/json' "
        "-H 'X-StickLLM-Client: ui' -d '{}' "
        "http://127.0.0.1/api/pair/sticklink-join-refresh"
    ),
)
print("REQ", sh("ls -la /run/stickllm/sticklink-join-remint.req 2>&1"))

deadline = time.time() + 75
after = before
while time.time() < deadline:
    time.sleep(2)
    after = sh("cat /run/stickllm/sticklink-join.json").strip()
    if after and after != before:
        break
    print("…waiting", sh("cat /run/stickllm/sticklink-join-remint.json 2>/dev/null || echo none").strip()[:120])

print("AFTER", after[:220])
print("CHANGED", after != before)
print("REQ_GONE", sh("test -f /run/stickllm/sticklink-join-remint.req && echo YES || echo NO").strip())
c.close()
