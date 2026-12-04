"""Which StickLink signalling service this stick talks to (production by default, lab by config).

One resolver for every consumer (ensure-identity trial/enroll calls, the Method C peer's
WebSocket relay and join URLs, the kiosk's "test service" hint), so switching a stick to the lab
Worker is a config change, never a code change.

Resolution order, first hit wins (re-read on every call, so no restart is needed for new requests):

1. env ``STICKLINK_SIGNALLING_BASE`` (alias ``STICKLINK_API_BASE``)
2. first existing file of ``STICKLINK_ENDPOINT_FILES`` (``:``-separated; default
   ``/etc/stickllm/sticklink-endpoint`` then ``/mnt/stickllm-data/sticklink-endpoint``):
   one URL per file, ``#`` comments and blank lines ignored
3. production, ``https://link.stickllm.com``

Only ``scheme://host[:port]`` is used (any path is dropped). ``https`` is required; plain ``http``
is accepted only for loopback hosts (offline tests). A value that does not validate is ignored and
production is used, so a typo can never leave the stick without a service.
"""
from __future__ import annotations

import os
import re
import urllib.parse

PRODUCTION_BASE = "https://link.stickllm.com"
DEFAULT_FILES = "/etc/stickllm/sticklink-endpoint:/mnt/stickllm-data/sticklink-endpoint"
_ENV_NAMES = ("STICKLINK_SIGNALLING_BASE", "STICKLINK_API_BASE")
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_HOST_RE = re.compile(r"^[A-Za-z0-9.\-]+$|^\[[0-9A-Fa-f:]+\]$")


def normalize_base(raw: object) -> str | None:
    """`scheme://host[:port]` from a configured value, or None when it is unusable."""
    s = str(raw or "").strip().strip("\"'")
    if not s:
        return None
    try:
        u = urllib.parse.urlsplit(s)
        host = u.hostname or ""
        port = u.port
    except ValueError:
        return None
    if u.username or u.password or not host:
        return None
    scheme = (u.scheme or "").lower()
    loopback = host.lower() in _LOOPBACK
    if scheme != "https" and not (scheme == "http" and loopback):
        return None
    netloc = f"[{host}]" if ":" in host else host
    if not _HOST_RE.match(netloc):
        return None
    if port:
        netloc = f"{netloc}:{port}"
    return f"{scheme}://{netloc.lower()}"


def _read_file_value(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#"):
                    return line
    except OSError:
        return None
    return None


def base_url(environ: dict | None = None) -> str:
    env = os.environ if environ is None else environ
    for name in _ENV_NAMES:
        base = normalize_base(env.get(name))
        if base:
            return base
    for path in (env.get("STICKLINK_ENDPOINT_FILES") or DEFAULT_FILES).split(os.pathsep):
        path = path.strip()
        if not path:
            continue
        base = normalize_base(_read_file_value(path))
        if base:
            return base
    return PRODUCTION_BASE


def is_production(environ: dict | None = None) -> bool:
    return base_url(environ) == PRODUCTION_BASE


def host_label(environ: dict | None = None) -> str:
    """Host (and port) for display, e.g. in the kiosk's "test service" hint."""
    return urllib.parse.urlsplit(base_url(environ)).netloc


def ws_url(environ: dict | None = None) -> str:
    base = base_url(environ)
    return ("wss://" if base.startswith("https://") else "ws://") + base.split("://", 1)[1] + "/v1/ws"


def join_public_base(environ: dict | None = None) -> str:
    return base_url(environ)


def api_url(path: str, environ: dict | None = None) -> str:
    return base_url(environ) + "/" + path.lstrip("/")
