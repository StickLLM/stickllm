#!/usr/bin/env python3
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


def run(cmd: str, timeout: int = 30) -> str:
    stdin, stdout, stderr = c.exec_command(cmd, get_pty=True, timeout=timeout)
    buff = b""
    end = time.time() + timeout
    while time.time() < end:
        if stdout.channel.recv_ready():
            chunk = stdout.channel.recv(16384)
            buff += chunk
            if b"[sudo]" in chunk.lower() or b"password for" in chunk.lower():
                stdin.write(pw + "\n")
                stdin.flush()
        elif stdout.channel.exit_status_ready():
            break
        else:
            time.sleep(0.05)
    while stdout.channel.recv_ready():
        buff += stdout.channel.recv(16384)
    return buff.decode("utf-8", "replace").replace(pw, "***")


print(run("cat /run/stickllm/sticklink-join.json; echo ---; curl -s http://127.0.0.1/api/pair/sticklink-join"))
c.close()
