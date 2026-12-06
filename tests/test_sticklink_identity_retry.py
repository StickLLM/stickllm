"""ISS-149 / JK1: "Create join key" did nothing when first-boot identity never registered."""
from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UNIT = ROOT / "overlay/etc/systemd/system/stickllm-sticklink-ensure-identity.service"
GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"
LIB = ROOT / "overlay/usr/local/lib"
sys.path.insert(0, str(LIB))


def _sections(path: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    cur = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1]
            out.setdefault(cur, [])
        else:
            out.setdefault(cur, []).append(line)
    return out


def _load_gateway(name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(GATEWAY))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _write_identity(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "device.ids.json").write_text("{}", encoding="utf-8")
    (root / "device-auth-seed").write_text("seed", encoding="utf-8")


class TestEnsureIdentityUnit:
    def test_retries_forever_with_start_limit_in_unit_section(self):
        sec = _sections(UNIT)
        assert "StartLimitIntervalSec=0" in sec["Unit"]
        assert not any(ln.startswith("StartLimitBurst") for ln in sec["Unit"])
        for ln in sec["Service"]:
            assert not ln.startswith("StartLimit"), ln

    def test_restart_policy(self):
        svc = _sections(UNIT)["Service"]
        assert "Restart=on-failure" in svc
        assert "RestartSec=15" in svc


class TestGatewayKicksIdentity:
    @pytest.fixture
    def gw(self, tmp_path, monkeypatch):
        mod = _load_gateway(f"gw_jk1_{tmp_path.name}")
        monkeypatch.setattr(mod, "STICKLINK_ROOT", tmp_path / "sticklink")
        monkeypatch.setattr(mod, "STICKLINK_JOIN_REMINT_REQ", tmp_path / "remint.req")
        monkeypatch.setattr(mod, "_sticklink_identity_kick_at", -1e9)
        monkeypatch.setattr(mod, "STICKLINK_ENROLL_STATUS", tmp_path / "enroll.json")
        monkeypatch.setattr(mod, "STICKLINK_ENROLL_CODE_FILE", tmp_path / "sticklink" / "enroll-code")
        return mod

    def test_identity_present_needs_ids_and_seed(self, gw, tmp_path):
        root = tmp_path / "sticklink"
        assert not gw._sticklink_identity_present()
        root.mkdir()
        (root / "device.ids.json").write_text("{}", encoding="utf-8")
        assert not gw._sticklink_identity_present()
        (root / "device-auth-seed").write_text("x", encoding="utf-8")
        assert gw._sticklink_identity_present()

    def test_generate_without_identity_kicks_and_explains(self, gw, tmp_path, monkeypatch):
        calls: list[list[str]] = []

        def fake_run(cmd, *a, **k):
            calls.append(list(cmd))

            class R:
                returncode = 0
                stdout = b""
                stderr = b""

            return R()

        monkeypatch.setattr(gw.subprocess, "run", fake_run)
        monkeypatch.setattr(gw, "_sticklink_peer_active", lambda: True)
        # EN1: the "connect to the internet" message is for network failures only.
        (tmp_path / "enroll.json").write_text('{"state":"unreachable"}', encoding="utf-8")
        st = gw.request_sticklink_join_remint()
        assert st["no_identity"] is True
        assert st["needs_enrollment"] is False
        assert "internet" in st["message"]
        assert not (tmp_path / "remint.req").exists()
        unit = "stickllm-sticklink-ensure-identity.service"
        assert ["systemctl", "reset-failed", unit] in calls
        assert ["systemctl", "start", "--no-block", unit] in calls

    def test_kick_is_rate_limited(self, gw, monkeypatch):
        calls: list[list[str]] = []
        monkeypatch.setattr(gw.subprocess, "run", lambda cmd, *a, **k: calls.append(list(cmd)))
        assert gw._sticklink_kick_identity() is True
        assert gw._sticklink_kick_identity() is False
        assert len(calls) == 2

    def test_generate_with_identity_does_not_kick(self, gw, tmp_path, monkeypatch):
        _write_identity(tmp_path / "sticklink")
        calls: list[list[str]] = []
        monkeypatch.setattr(gw.subprocess, "run", lambda cmd, *a, **k: calls.append(list(cmd)))
        monkeypatch.setattr(gw, "_sticklink_peer_active", lambda: True)
        st = gw.request_sticklink_join_remint()
        assert not st.get("no_identity")
        assert not any("ensure-identity" in " ".join(c) for c in calls)

    def test_routes_report_no_identity(self):
        src = GATEWAY.read_text(encoding="utf-8")
        assert '(status or {}).get("no_identity")' in src
        assert '"error": "no_identity"' in src


class TestPeerWaitsForIdentity:
    def test_peer_waits_instead_of_raising(self, tmp_path, monkeypatch):
        from sticklink import methodc_peer as peer

        monkeypatch.setattr(peer, "ROOT", tmp_path / "sticklink")
        monkeypatch.setattr(peer, "RUN", tmp_path / "run")
        monkeypatch.setattr(peer, "IDENTITY_WAIT_POLL_SEC", 0.01)
        sleeps = {"n": 0}
        real_sleep = asyncio.sleep

        async def fake_sleep(sec):
            sleeps["n"] += 1
            if sleeps["n"] == 3:
                _write_identity(tmp_path / "sticklink")
            await real_sleep(0)

        monkeypatch.setattr(peer.asyncio, "sleep", fake_sleep)
        asyncio.run(peer.wait_for_identity())
        assert sleeps["n"] >= 3
        assert peer.identity_present()

    def test_run_one_session_waits_before_load_identity(self):
        src = (LIB / "sticklink/methodc_peer.py").read_text(encoding="utf-8")
        body = src.split("async def run_one_session(", 1)[1]
        assert body.index("await wait_for_identity()") < body.index("load_identity()")
