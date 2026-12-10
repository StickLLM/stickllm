"""Maintenance sshd config helpers (SSH-ACCESS-PLAN v5.2 follow-up).

Build KexAlgorithms from `sshd -Q kex` (preferred order only; nothing weaker).
PerSourceMaxStartups / PerSourceNetBlockSize always (OpenSSH ≥8.5).
PerSourcePenalties only when this OpenSSH accepts it (9.8+).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Iterable

# Dedicated maintenance SSH account — not the kiosk/desktop user.
TEST_USER = os.environ.get("STICKLLM_SSH_USER", "stickllm-test")

# Preference order from Nink follow-up. Include only if `sshd -Q kex` lists them.
PREFERRED_KEX: tuple[str, ...] = (
    "mlkem768x25519-sha256",
    "sntrup761x25519-sha512@openssh.com",
    "curve25519-sha256",
    "curve25519-sha256@libssh.org",
)

SSHD_DROPIN = Path(
    os.environ.get(
        "STICKLLM_SSHD_DROPIN",
        "/etc/ssh/sshd_config.d/stickllm.conf",
    )
)
KEX_DROPIN = Path(
    os.environ.get(
        "STICKLLM_SSHD_KEX_DROPIN",
        "/etc/ssh/sshd_config.d/stickllm-kex.conf",
    )
)
PENALTIES_DROPIN = Path(
    os.environ.get(
        "STICKLLM_SSHD_PENALTIES_DROPIN",
        "/etc/ssh/sshd_config.d/stickllm-persource-penalties.conf",
    )
)

PER_SOURCE_MAX_STARTUPS = "3"
PER_SOURCE_NET_BLOCK_SIZE = "32:128"


def build_kex_algorithms(available: Iterable[str]) -> str:
    """Return comma-separated KexAlgorithms from preferred list ∩ available."""
    avail = {a.strip() for a in available if a and a.strip()}
    chosen = [name for name in PREFERRED_KEX if name in avail]
    if not chosen:
        raise ValueError("no preferred KexAlgorithms available from sshd -Q kex")
    return ",".join(chosen)


def parse_sshd_q_kex(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def _sshd_bin() -> str:
    for cand in ("/usr/sbin/sshd", "/sbin/sshd", "sshd"):
        if cand.startswith("/") and Path(cand).is_file():
            return cand
        if cand == "sshd":
            return cand
    return "/usr/sbin/sshd"


def query_sshd_kex(*, runner=None) -> list[str]:
    """List KEX names supported by this OpenSSH.

    Prefer ``sshd -Q kex`` when available (newer OpenSSH). Debian 12's
    OpenSSH 9.2 ``sshd`` does not implement ``-Q``; fall back to
    ``ssh -Q kex`` from the same package (same algorithm table).
    """
    runner = runner or _run
    rc, out, err = runner([_sshd_bin(), "-Q", "kex"])
    if rc == 0 and out.strip() and "extra argument" not in err.lower():
        return parse_sshd_q_kex(out)
    # Bookworm: sshd -Q unsupported → use client query from openssh-client.
    last_err = err or out
    for ssh_bin in ("/usr/bin/ssh", "ssh"):
        rc2, out2, err2 = runner([ssh_bin, "-Q", "kex"])
        if rc2 == 0 and out2.strip():
            return parse_sshd_q_kex(out2)
        last_err = err2 or out2 or last_err
    raise RuntimeError(f"sshd/ssh -Q kex failed: {last_err}")


def sshd_accepts_persource_penalties(*, runner=None) -> bool:
    """True when this OpenSSH understands PerSourcePenalties (≈9.8+)."""
    runner = runner or _run
    # Prefer a dry config probe over brittle version strings.
    probe = Path(
        os.environ.get("STICKLLM_SSHD_PROBE_DIR", "/run/stickllm")
    ) / "sshd-persource-probe.conf"
    try:
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text(
            "PerSourcePenalties yes\n"
            "Port 22222\n"
            "HostKey /etc/ssh/ssh_host_ed25519_key\n",
            encoding="utf-8",
        )
    except OSError:
        return False
    rc, _o, _e = runner([_sshd_bin(), "-t", "-f", str(probe)])
    try:
        probe.unlink()
    except OSError:
        pass
    return rc == 0


def render_main_dropin_body(*, kex: str, test_user: str = TEST_USER) -> str:
    """Static maintenance sshd drop-in body (no credentials)."""
    return f"""# StickLLM maintenance SSH (SSH-ACCESS-PLAN v5.2). LAN listener only after grant.
# Generated/updated by stickllm-ssh-render-config — do not put secrets here.
PermitRootLogin no
AllowUsers {test_user}
PasswordAuthentication yes
KbdInteractiveAuthentication no
PubkeyAuthentication no
AuthorizedKeysFile none
AuthenticationMethods password
ChallengeResponseAuthentication no
UsePAM yes
X11Forwarding no
AllowTcpForwarding no
AllowAgentForwarding no
PermitTunnel no
GatewayPorts no
PermitUserEnvironment no
MaxAuthTries 3
MaxStartups 3:50:6
LoginGraceTime 20
PerSourceMaxStartups {PER_SOURCE_MAX_STARTUPS}
PerSourceNetBlockSize {PER_SOURCE_NET_BLOCK_SIZE}
KexAlgorithms {kex}
HostKeyAlgorithms ssh-ed25519
PubkeyAcceptedAlgorithms ssh-ed25519
"""


def write_sshd_dropins(
    *,
    available_kex: Iterable[str] | None = None,
    test_user: str = TEST_USER,
    runner=None,
    dropin: Path | None = None,
    kex_dropin: Path | None = None,
    penalties_dropin: Path | None = None,
) -> dict:
    """Write stickllm.conf (+ optional penalties). Returns summary (no secrets)."""
    runner = runner or _run
    dropin = dropin or SSHD_DROPIN
    kex_dropin = kex_dropin or KEX_DROPIN
    penalties_dropin = penalties_dropin or PENALTIES_DROPIN
    if available_kex is None:
        available_kex = query_sshd_kex(runner=runner)
    kex = build_kex_algorithms(available_kex)
    body = render_main_dropin_body(kex=kex, test_user=test_user)
    dropin.parent.mkdir(parents=True, exist_ok=True)
    dropin.write_text(body, encoding="utf-8")
    # Remove older mlkem-only probe file if present.
    for stale in (kex_dropin, Path("/etc/ssh/sshd_config.d/stickllm-kex-mlkem.conf")):
        try:
            if stale.is_file():
                stale.unlink()
        except OSError:
            pass
    penalties = False
    if sshd_accepts_persource_penalties(runner=runner):
        penalties_dropin.write_text(
            "# OpenSSH ≥9.8 — PerSourcePenalties (SSH-ACCESS-PLAN §9).\n"
            "PerSourcePenalties yes\n",
            encoding="utf-8",
        )
        penalties = True
    else:
        try:
            if penalties_dropin.is_file():
                penalties_dropin.unlink()
        except OSError:
            pass
    return {
        "ok": True,
        "kexalgorithms": kex,
        "allowusers": test_user,
        "persourcemaxstartups": PER_SOURCE_MAX_STARTUPS,
        "persourcenetblocksize": PER_SOURCE_NET_BLOCK_SIZE,
        "persourcepenalties": penalties,
        "dropin": str(dropin),
    }


def shadow_locked_for_user(shadow_text: str, user: str = TEST_USER) -> bool:
    """True if user's shadow password field is locked (! or * or !!)."""
    for line in shadow_text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if parts[0] == user and len(parts) > 1:
            field = parts[1]
            return field.startswith("!") or field == "*" or field == "!!" or field == ""
    return False


def is_dedicated_test_account(username: str = TEST_USER) -> bool:
    """True only for the dedicated maintenance SSH account (not kiosk/services)."""
    return username == "stickllm-test"


def _run(argv: list[str]) -> tuple[int, str, str]:
    try:
        p = subprocess.run(argv, capture_output=True, check=False, timeout=30)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)
    return (
        int(p.returncode),
        (p.stdout or b"").decode("utf-8", "replace"),
        (p.stderr or b"").decode("utf-8", "replace"),
    )


def parse_sshd_T(text: str) -> dict[str, str]:
    """Parse `sshd -T` key value lines (lowercase keys)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^(\S+)\s+(.+)$", line)
        if m:
            out[m.group(1).lower()] = m.group(2).strip()
    return out
