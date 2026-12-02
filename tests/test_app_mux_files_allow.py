"""ISS-095 / FD1: StickLink mux must allow /api/files and treat /read as attachment."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

from sticklink.app_mux_bridge import path_allowed  # noqa: E402


def test_api_files_paths_allowed():
    assert path_allowed("/api/files/roots")
    assert path_allowed("/api/files/list?root=a0work&path=")
    assert path_allowed("/api/files/read?root=a0work&path=documents/StickLLM.pptx")
    assert path_allowed("/api/files/read")


def test_unrelated_api_still_denied():
    # Broad /api/* is not open — only the allowlisted prefixes.
    assert not path_allowed("/api/system")
    assert not path_allowed("/api/cloud-config")
    assert not path_allowed("/api/control")
    # Direct Chat routes are allowlisted for StickApp (ISS-078 / CW1).
    assert path_allowed("/api/chat")
    assert path_allowed("/api/chat/stop")
    assert path_allowed("/api/chat/status")
    assert path_allowed("/api/chats")
    assert path_allowed("/api/chat-store")
