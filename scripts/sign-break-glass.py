#!/usr/bin/env python3
"""Sign a stickllm-break-glass-v1 grant with the update signing seed.

  python scripts/sign-break-glass.py --seed-file <path outside the repo> \\
    --stick-id <machine-id> --version 0.8.28 --build-kind lab \\
    --action install_allowlisted_file \\
    --arg path=/usr/local/lib/stickllm-qwengine.pin \\
    [--arg sha256=<hex>] [--ttl 600] [--out grant.json]

Writes a JSON token {payload, sig} (to --out or stdout). The seed is read from
the file you point at and never printed or copied. The stick verifies with
/usr/local/share/stickllm/update-pubkey.json (same key and canonical encoding
as livepatch / A/B updates). Key guard: seed must match --pubkey (default:
overlay update-pubkey.json in this tree).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay/usr/local/lib"))

import stickllm_break_glass as bg  # noqa: E402
import stickllm_ed25519 as ed25519  # noqa: E402
import stickllm_updater as updater  # noqa: E402


def _parse_arg(items: list[str]) -> dict:
    out: dict = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"--arg must be key=value (got {item!r})")
        k, _, v = item.partition("=")
        k, v = k.strip(), v.strip()
        if not k:
            raise SystemExit(f"bad --arg {item!r}")
        if k == "ttl_seconds":
            out[k] = int(v)
        else:
            out[k] = v
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed-file", required=True, help="32-byte Ed25519 seed (kept outside the repo)")
    ap.add_argument(
        "--pubkey",
        default=str(ROOT / "overlay/usr/local/share/stickllm/update-pubkey.json"),
        help="update-pubkey.json the stick will trust (key_id + public_key)",
    )
    ap.add_argument("--stick-id", required=True, help="target /etc/machine-id (trimmed)")
    ap.add_argument("--version", required=True, help="target StickLLM version (e.g. 0.8.28)")
    ap.add_argument("--build-kind", required=True, choices=("lab", "release"))
    ap.add_argument(
        "--action",
        required=True,
        choices=sorted(bg.ACTIONS),
    )
    ap.add_argument("--arg", action="append", default=[], help="action arg key=value (repeatable)")
    ap.add_argument("--ttl", type=int, default=bg.DEFAULT_TTL_SECONDS, help="token TTL seconds (max 900)")
    ap.add_argument("--nonce", default=None, help="optional 32-hex nonce (default: random)")
    ap.add_argument("--out", default=None, help="write token JSON here (default: stdout)")
    a = ap.parse_args(argv)

    seed_path = Path(a.seed_file).expanduser()
    if ROOT in seed_path.resolve().parents or seed_path.resolve() == ROOT:
        print("refusing a seed file inside the repo", file=sys.stderr)
        return 1
    seed = seed_path.read_bytes()
    if len(seed) != 32:
        print("seed file must hold exactly 32 bytes", file=sys.stderr)
        return 1

    pub_path = Path(a.pubkey)
    try:
        pub_doc = bg.load_pubkey_doc(pub_path)
    except bg.BreakGlassError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    # Key guard: seed must produce the baked public key (same spirit as Update Admin).
    got = ed25519.public_key(seed)
    want = updater.b64d(pub_doc["public_key"])
    if got != want:
        print(
            "seed does not match --pubkey key_id=%s (wrong seed for this image)"
            % pub_doc.get("key_id"),
            file=sys.stderr,
        )
        return 1

    args = _parse_arg(a.arg)
    if a.action == "install_allowlisted_file" and "path" not in args:
        print("install_allowlisted_file requires --arg path=…", file=sys.stderr)
        return 1
    if a.action == "run_named_maintenance" and args.get("name") != "stickllm-hotfix":
        print("run_named_maintenance requires --arg name=stickllm-hotfix", file=sys.stderr)
        return 1
    # root_shell_boxed: shell budget must be < token TTL (stick checks
    # ttl_seconds <= remaining). Default sanely; refuse mismatched args early.
    if a.action == "root_shell_boxed":
        margin = 30
        if a.ttl <= margin:
            print(
                f"--ttl {a.ttl} is too short for root_shell_boxed "
                f"(need > {margin}s margin). Try --ttl 900.",
                file=sys.stderr,
            )
            return 1
        max_shell = a.ttl - margin
        if "ttl_seconds" not in args:
            args["ttl_seconds"] = min(300, max_shell)
            print(
                f"note: defaulting --arg ttl_seconds={args['ttl_seconds']} "
                f"(token --ttl={a.ttl}, margin {margin}s)",
                file=sys.stderr,
            )
        else:
            try:
                shell_ttl = int(args["ttl_seconds"])
            except (TypeError, ValueError):
                print("args.ttl_seconds must be an integer", file=sys.stderr)
                return 1
            if shell_ttl > a.ttl:
                print(
                    f"ERROR: args.ttl_seconds={shell_ttl} exceeds token --ttl={a.ttl}. "
                    f"The stick rejects this with "
                    f"'args.ttl_seconds exceeds remaining token TTL'. "
                    f"Use e.g. --ttl 900 --arg ttl_seconds=300 "
                    f"(shell must be ≤ token TTL minus ~{margin}s).",
                    file=sys.stderr,
                )
                return 1
            if shell_ttl > max_shell:
                print(
                    f"ERROR: args.ttl_seconds={shell_ttl} leaves less than "
                    f"{margin}s margin under --ttl={a.ttl} "
                    f"(max recommended {max_shell}).",
                    file=sys.stderr,
                )
                return 1

    try:
        payload = bg.build_payload(
            key_id=str(pub_doc["key_id"]),
            stick_id=a.stick_id,
            version=a.version,
            build_kind=a.build_kind,
            action=a.action,
            args=args,
            nonce=a.nonce,
            ttl_seconds=a.ttl,
        )
        doc = bg.sign_payload(payload, seed)
    except bg.BreakGlassError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    text = json.dumps(doc, indent=2) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print("wrote %s (action=%s stick_id=%s expires=%s)" % (
            a.out, a.action, a.stick_id, payload["expires_at"]
        ))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
