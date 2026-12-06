#!/usr/bin/env python3
"""Lab demo for zero-identity Wi-Fi pair (ISS-204 / WP1).

Does not print SSH passwords. Pair tokens are redacted unless --show-token.

Examples (from a LAN host that can reach the stick):

  # Public CORS/LNA probe
  python scripts/demo-lan-pair-wp1.py ping --host 10.0.0.165

  # Claim a QR URL already shown on the kiosk (mint there first)
  python scripts/demo-lan-pair-wp1.py claim --url "https://stickllm.com/app/#wp1:C=…&H=10.0.0.165&P=80&S=http&E=…&N=…&V=1"

  # Mint on stick via SSH (loopback + X-StickLLM-Client), then claim + chat from here
  python scripts/demo-lan-pair-wp1.py full --host 10.0.0.165 --ssh stick@10.0.0.165

See docs/WIFI-PAIR-WP1.md.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import unquote, urlparse

STICKAPP_ORIGIN = "https://stickllm.com"
UA = "stickllm-demo-lan-pair-wp1/1.0"


def _redact_token(tok: str | None) -> str:
    if not tok:
        return ""
    if len(tok) <= 12:
        return "***"
    return tok[:6] + "…" + tok[-4:]


def _http_json(
    method: str,
    url: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, Any] | list[Any] | str]:
    data = None
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            code = resp.getcode()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        code = exc.code
    except urllib.error.URLError as exc:
        raise SystemExit(f"request failed: {url}: {exc}") from exc
    text = raw.decode("utf-8", errors="replace")
    try:
        return code, json.loads(text) if text else {}
    except json.JSONDecodeError:
        return code, text


def parse_wp1(url_or_fragment: str) -> dict[str, str]:
    s = (url_or_fragment or "").strip()
    if not s:
        raise SystemExit("empty #wp1: URL/fragment")
    if "#" in s:
        s = s.split("#", 1)[1]
    s = unquote(s)
    if s.startswith("wp1:"):
        payload = s[4:]
    elif s.startswith("wp1"):
        payload = s[3:].lstrip(":")
    else:
        raise SystemExit("expected #wp1:… fragment")
    fields: dict[str, str] = {}
    for part in payload.split("&"):
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        fields[k.strip()] = v.strip()
    need = ("C", "H", "P", "S", "E", "N", "V")
    missing = [k for k in need if not fields.get(k)]
    if missing:
        raise SystemExit(f"missing fragment fields: {', '.join(missing)}")
    if fields["V"] != "1":
        raise SystemExit(f"unsupported V={fields['V']!r} (want 1)")
    if fields["S"] != "http":
        raise SystemExit(f"v1 demo requires S=http (got {fields['S']!r})")
    return fields


def cmd_ping(args: argparse.Namespace) -> int:
    base = f"http://{args.host}:{args.port}"
    code, body = _http_json(
        "GET",
        f"{base}/api/lan-pair/ping",
        headers={"Origin": STICKAPP_ORIGIN},
    )
    print(json.dumps({"http": code, "body": body}, indent=2))
    return 0 if code == 200 and isinstance(body, dict) and body.get("lan_pair") else 1


def cmd_claim(args: argparse.Namespace) -> int:
    fields = parse_wp1(args.url)
    host = args.host or fields["H"]
    port = args.port or int(fields["P"])
    base = f"http://{host}:{port}"
    code, body = _http_json(
        "POST",
        f"{base}/api/lan-pair/claim",
        body={"code": fields["C"], "nonce": fields["N"]},
        headers={"Origin": STICKAPP_ORIGIN},
    )
    out: dict[str, Any]
    if isinstance(body, dict):
        out = dict(body)
        if "token" in out and not args.show_token:
            out["token"] = _redact_token(str(out.get("token") or ""))
    else:
        out = {"raw": body}
    print(json.dumps({"http": code, "body": out}, indent=2))
    if code != 200 or not isinstance(body, dict) or not body.get("token"):
        return 1
    if args.chat:
        return _chat(base, str(body["token"]), args.chat_text, args.show_token)
    return 0


def _chat(base: str, token: str, text: str, show_token: bool) -> int:
    code, body = _http_json(
        "POST",
        f"{base}/api/chat",
        body={"messages": [{"role": "user", "content": text}], "stream": False},
        headers={
            "Authorization": f"Bearer {token}",
            "X-StickLLM-Client": "ui",
            "Origin": STICKAPP_ORIGIN,
        },
        timeout=120.0,
    )
    print(json.dumps({"chat_http": code, "chat_body": body}, indent=2, default=str)[:4000])
    if not show_token:
        print(f"(token used: {_redact_token(token)})")
    return 0 if code == 200 else 1


def _ssh_mint(ssh_target: str, port: int) -> str:
    # Mint on stick loopback — offer is kiosk_only. Do not print passwords.
    remote = (
        "curl -fsS -X POST http://127.0.0.1:%d/api/lan-pair/offer "
        "-H 'Content-Type: application/json' "
        "-H 'X-StickLLM-Client: ui' "
        "-d '{}' "
        "| python3 -c \"import sys,json; print(json.load(sys.stdin).get('url',''))\""
    ) % port
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", ssh_target, remote],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise SystemExit(f"ssh mint failed (rc={proc.returncode}): {err[:500]}")
    url = (proc.stdout or "").strip().splitlines()[-1] if proc.stdout else ""
    if not url or "#wp1:" not in url:
        raise SystemExit(f"ssh mint returned no #wp1: url: {url!r}")
    return url


def cmd_full(args: argparse.Namespace) -> int:
    print("== ping ==")
    if cmd_ping(args) != 0:
        return 1
    print("== mint via ssh (loopback) ==")
    url = _ssh_mint(args.ssh, args.port)
    # Redact code in log
    safe = re.sub(r"(C=)[^&]+", r"\1…", url)
    print(f"offer url: {safe}")
    args.url = url
    args.chat = True
    print("== claim + chat ==")
    return cmd_claim(args)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="10.0.0.165", help="stick LAN IP")
    ap.add_argument("--port", type=int, default=80)
    ap.add_argument(
        "--show-token",
        action="store_true",
        help="print full pair bearer (default redacts)",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ping = sub.add_parser("ping", help="GET /api/lan-pair/ping with StickApp Origin")
    p_ping.set_defaults(func=cmd_ping)

    p_claim = sub.add_parser("claim", help="POST /api/lan-pair/claim from a #wp1: URL")
    p_claim.add_argument("--url", required=True, help="full stickllm.com/app/#wp1:… URL")
    p_claim.add_argument("--chat", action="store_true", help="POST /api/chat after claim")
    p_claim.add_argument(
        "--chat-text",
        default="Reply with exactly: OFFLINE_LAN_OK",
        help="chat user message",
    )
    p_claim.set_defaults(func=cmd_claim)

    p_full = sub.add_parser("full", help="ping + SSH mint + claim + chat")
    p_full.add_argument(
        "--ssh",
        required=True,
        help="ssh target, e.g. stick@10.0.0.165 (BatchMode; key auth)",
    )
    p_full.add_argument(
        "--chat-text",
        default="Reply with exactly: OFFLINE_LAN_OK",
    )
    p_full.set_defaults(func=cmd_full, chat=True, url="")

    args = ap.parse_args()
    if args.cmd == "claim" and args.host and "://" not in args.url:
        # allow host override when fragment has different H
        pass
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
