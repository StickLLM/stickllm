#!/usr/bin/env python3
"""Safe StickLLM live hotfix installer (exact remote paths + sha verify).

Lab lesson 2026-12-08: a flat backup dir let apps/files/index.html overwrite
ui/index.html and a partial Files hotfix shipped UI without gateway/Quantum unit.

Usage (from a checkout of the tip you want on the stick):
  set STICKLLM_SSH_PASS=...
  python scripts/live-hotfix-stick.py --host 10.0.0.165 \\
    --map overlay/opt/stickllm/ui/index.html:/opt/stickllm/ui/index.html \\
    --map overlay/usr/local/bin/stickllm-gateway:/usr/local/bin/stickllm-gateway \\
    --verify-url http://127.0.0.1/ --verify-title StickLLM \\
    --verify-url http://127.0.0.1/apps/files/ --verify-title-not 'Files — StickLLM'

Never prints the password. Maps are local:remote; each remote path is unique.
After install, re-hashes the remote file and optionally checks served HTML titles.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
from pathlib import Path

try:
    import paramiko
except ImportError as e:  # pragma: no cover
    print("NEED_PARAMIKO", e, file=sys.stderr)
    raise SystemExit(2) from e


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_map(s: str) -> tuple[Path, str]:
    if ":" not in s:
        raise argparse.ArgumentTypeError(f"map must be local:remote, got {s!r}")
    # Windows drive letters: C:\path:/remote — split on last : before absolute remote
    if re.match(r"^[A-Za-z]:[\\/]", s) and s.count(":") >= 2:
        # local Windows path + : + remote unix path
        idx = s.index(":/")
        local, remote = s[:idx], s[idx + 1 :]
    else:
        local, remote = s.split(":", 1)
    local_p = Path(local)
    if not remote.startswith("/"):
        raise argparse.ArgumentTypeError(f"remote must be absolute: {remote!r}")
    if not local_p.is_file():
        raise argparse.ArgumentTypeError(f"local missing: {local_p}")
    return local_p, remote


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", required=True)
    ap.add_argument("--user", default="stickllm")
    ap.add_argument(
        "--map",
        action="append",
        required=True,
        type=parse_map,
        dest="maps",
        help="local_path:absolute_remote_path (repeatable)",
    )
    ap.add_argument("--mode", default="0644", help="install mode for files (default 0644)")
    ap.add_argument(
        "--verify-url",
        action="append",
        default=[],
        help="URL on the stick (via SSH python) to fetch after install",
    )
    ap.add_argument(
        "--verify-title",
        action="append",
        default=[],
        help="Required <title> substring for the matching --verify-url (same order)",
    )
    ap.add_argument(
        "--verify-title-not",
        action="append",
        default=[],
        help="Forbidden <title> substring for the matching --verify-url (same order)",
    )
    ap.add_argument("--restart-ui", action="store_true", help="Restart stickllm-ui after install")
    ap.add_argument("--restart-kiosk", action="store_true", help="Restart stickllm-kiosk after install")
    args = ap.parse_args()

    pw = os.environ.get("STICKLLM_SSH_PASS")
    if not pw:
        print("NEED STICKLLM_SSH_PASS", file=sys.stderr)
        return 2

    # Reject ambiguous basename collisions in one run (the flat-backup footgun).
    remotes = [r for _, r in args.maps]
    if len(remotes) != len(set(remotes)):
        print("ERROR: duplicate remote destinations in --map", file=sys.stderr)
        return 2

    mode = int(args.mode, 8)
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(args.host, username=args.user, password=pw, timeout=25, allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()

    def run(cmd: str, t: int = 120) -> tuple[int, str]:
        _i, stdout, stderr = c.exec_command(cmd, timeout=t, get_pty=True)
        out = (stdout.read() + stderr.read()).decode("utf-8", "replace")
        return stdout.channel.recv_exit_status(), out

    def sudo(cmd: str, t: int = 180) -> tuple[int, str]:
        return run(f"printf '%s\\n' {pw!r} | sudo -S -p '' bash -lc {cmd!r}", t=t)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak = f"/var/tmp/live-hotfix-{stamp}"
    sudo(f"mkdir -p {bak!r}")

    installed: list[tuple[str, str]] = []
    for local, remote in args.maps:
        digest = sha256_file(local)
        # Unique tmp name from full remote path — never basename-only.
        safe = remote.strip("/").replace("/", "__")
        tmp = f"/var/tmp/hotfix-{safe}-{digest[:12]}"
        data = local.read_bytes()
        with sftp.file(tmp, "wb") as f:
            f.write(data)
        print(f"PUT {local} -> {remote} sha256={digest[:12]}… bytes={len(data)}")
        rc, out = sudo(
            f"mkdir -p {bak!r} $(dirname {remote!r}); "
            f"if [[ -e {remote!r} ]]; then cp -a {remote!r} {bak!r}/; fi; "
            f"install -m {mode:04o} {tmp!r} {remote!r}; "
            f"python3 -c \"import hashlib; b=open({remote!r},'rb').read(); "
            f"h=hashlib.sha256(b).hexdigest(); print(h); "
            f"assert h=={digest!r}, (h,{digest!r})\""
        )
        if rc != 0:
            print("INSTALL_FAIL", remote, out[-500:], file=sys.stderr)
            return 1
        remote_sha = out.strip().splitlines()[-1].strip()
        if remote_sha != digest:
            print(f"SHA_MISMATCH {remote} want={digest} got={remote_sha}", file=sys.stderr)
            return 1
        print(f"OK  {remote} sha256={digest[:12]}… (matches local)")
        installed.append((remote, digest))

    if args.restart_ui:
        sudo("systemctl restart stickllm-ui.service")
        time.sleep(2)
    if args.restart_kiosk:
        sudo(
            "systemctl stop stickllm-kiosk.service; "
            "pkill -u stickllm -f '/usr/lib/chromium/chromium' || true; "
            "sleep 1; systemctl start stickllm-kiosk.service"
        )
        time.sleep(3)

    # Optional served-page checks (on-stick urllib → same host the kiosk uses).
    for i, url in enumerate(args.verify_url):
        rc, out = run(
            "python3 - <<'PY'\n"
            "import urllib.request,re,sys\n"
            f"url={url!r}\n"
            "b=urllib.request.urlopen(url,timeout=10).read().decode('utf-8','replace')\n"
            "m=re.search(r'<title>(.*?)</title>', b, re.I|re.S)\n"
            "title=(m.group(1).strip() if m else '')\n"
            "print('TITLE', title)\n"
            "print('LEN', len(b))\n"
            "PY"
        )
        print(f"VERIFY {url} rc={rc} {out.strip()}")
        if rc != 0:
            return 1
        title_line = [ln for ln in out.splitlines() if ln.startswith("TITLE ")]
        title = title_line[0][6:] if title_line else ""
        if i < len(args.verify_title) and args.verify_title[i]:
            if args.verify_title[i] not in title:
                print(f"TITLE_WANT {args.verify_title[i]!r} got {title!r}", file=sys.stderr)
                return 1
        if i < len(args.verify_title_not) and args.verify_title_not[i]:
            if args.verify_title_not[i] in title:
                print(f"TITLE_FORBID {args.verify_title_not[i]!r} in {title!r}", file=sys.stderr)
                return 1

    print(f"BACKUP {bak}")
    print("HOTFIX_OK", len(installed), "files")
    sftp.close()
    c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
