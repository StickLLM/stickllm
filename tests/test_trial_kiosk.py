"""Kiosk "Start free 30-day trial": serial read, signed activation, idempotent retry, refusals."""
from __future__ import annotations

import base64
import http.server
import importlib.machinery
import importlib.util
import json
import socket
import sys
import threading
import types
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "overlay/usr/local/bin/stickllm-sticklink-ensure-identity"
GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"
LIB = ROOT / "overlay/usr/local/lib"
sys.path.insert(0, str(LIB))
import stickllm_boot_serial as bs  # noqa: E402

SERIAL = "1496854136690139"


def _load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class TrialSim:
    """Stand-in for POST /v1/trial/activate: verifies the proof, one trial per serial."""

    def __init__(self):
        self.requests: list[dict] = []
        self.grants: dict[str, dict] = {}
        self.disabled: set[str] = set()
        self.script: list = []
        self.now = 1830000000
        sim = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                sim.requests.append(body)
                item = sim.script.pop(0) if sim.script else None
                if item in ("drop", "drop_after"):
                    if item == "drop_after":
                        sim.handle(body)
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                status, doc, headers = item if item else sim.handle(body)
                raw = json.dumps(doc).encode() if doc is not None else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1/trial/activate"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def handle(self, b: dict):
        msg = b"sl1/trial-activate/v1\x00" + f"{b['serial']}\n{b['ts']}\n{b['ak']}".encode()
        try:
            Ed25519PublicKey.from_public_bytes(_unb64u(b["ak"])).verify(_unb64u(b["sig"]), msg)
        except Exception:
            return 401, {"v": 1, "ok": False, "error": "bad_proof"}, {}
        if abs(int(b["ts"]) - self.now) > 300:
            return 400, {"v": 1, "ok": False, "error": "clock_skew", "now": self.now}, {}
        g = self.grants.get(b["serial"])
        if b["ak"] in self.disabled:
            return 403, {"v": 1, "ok": False, "error": "device_disabled"}, {}
        rebound = False
        if g and g["ak"] != b["ak"]:
            if g["ent_until"] <= self.now:
                return 410, {"v": 1, "ok": False, "error": "trial_expired", "ent_until": g["ent_until"]}, {}
            self.disabled.add(g["ak"])
            g.update(ak=b["ak"], dev="DEVBBBBBBBBBBBBBBBBBBB", home="HOMEBBBBBBBBBBBBBBBBBB")
            rebound = True
        replay = g is not None and not rebound
        if g is None:
            g = {"ak": b["ak"], "dev": "DEVAAAAAAAAAAAAAAAAAAA", "home": "HOMEAAAAAAAAAAAAAAAAAA",
                 "ent_until": self.now + 30 * 86400}
            self.grants[b["serial"]] = g
        doc = {"v": 1, "ok": True, "kind": "stick", "dev": g["dev"], "home": g["home"], "ak": g["ak"],
               "cls": "stick", "ent_until": g["ent_until"], "trial": True, "trial_days": 30, "now": self.now}
        if replay:
            doc["replayed"] = True
        if rebound:
            doc["rebound"] = True
        return 200, doc, {}


@pytest.fixture
def sim():
    s = TrialSim()
    yield s
    s.close()


@pytest.fixture
def ident(tmp_path, monkeypatch, sim):
    mod = _load(SCRIPT, f"ensure_identity_trial_{tmp_path.name}")
    root = tmp_path / "sticklink"
    monkeypatch.setattr(mod, "ROOT", root)
    monkeypatch.setattr(mod, "STATUS_PATH", tmp_path / "run" / "sticklink-enroll.json")
    monkeypatch.setattr(mod, "TRIAL_EXPIRED_FLAG", tmp_path / "run" / "sticklink-trial.json")
    monkeypatch.setattr(mod, "TRIAL_URL", sim.url)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(mod, "PERSIST_WAIT_SEC", 0.0)
    monkeypatch.setattr(mod, "PERSIST_ROOT", tmp_path / "data" / "sticklink-identity")
    monkeypatch.setenv("STICKLINK_PERSIST_ROOT", str(tmp_path / "data" / "sticklink-identity"))
    sleeps: list[float] = []
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(time=lambda: sim.now, sleep=sleeps.append))
    mod.sleeps = sleeps
    mod.stage = lambda serial=SERIAL: (
        root.mkdir(parents=True, exist_ok=True),
        (root / "trial-request").write_text(json.dumps({"serial": serial, "at": 1}) + "\n"),
    )
    mod.state = lambda: json.loads(mod.STATUS_PATH.read_text(encoding="utf-8"))
    return mod


class TestSerial:
    @pytest.mark.parametrize("raw,want", [
        (" 1496854136690139\n", "1496854136690139"),
        ("abc-123_x.y:z", "ABC-123_X.Y:Z"),
        ("0000000005", "0000000005"),
    ])
    def test_usable(self, raw, want):
        assert bs.normalize_serial(raw) == want

    @pytest.mark.parametrize("raw", ["", None, "abc", "0000000000", "FFFFFFFF", "unknown", "-ABCDE", "a b\x01c!", "x" * 65])
    def test_unusable(self, raw):
        assert bs.normalize_serial(raw) is None

    def test_reads_udev_serial_for_the_boot_disk(self, monkeypatch):
        monkeypatch.setattr(bs, "boot_disk_name", lambda: "sdb")
        monkeypatch.setattr(bs, "_udev_props", lambda d: {"ID_BUS": "usb", "ID_SERIAL_SHORT": SERIAL})
        assert bs.read_boot_serial() == (SERIAL, None)

    def test_non_usb_boot_disk_has_no_serial(self, monkeypatch):
        monkeypatch.setattr(bs, "boot_disk_name", lambda: "nvme0n1")
        monkeypatch.setattr(bs, "_udev_props", lambda d: {"ID_BUS": "ata", "ID_SERIAL_SHORT": "WD-123456"})
        assert bs.read_boot_serial() == (None, "not_usb")

    def test_missing_and_placeholder(self, monkeypatch):
        monkeypatch.setattr(bs, "boot_disk_name", lambda: "sdb")
        monkeypatch.setattr(bs, "_sysfs_usb_serial", lambda d: "")
        monkeypatch.setattr(bs, "_udev_props", lambda d: {"ID_BUS": "usb"})
        assert bs.read_boot_serial() == (None, "no_serial")
        monkeypatch.setattr(bs, "_udev_props", lambda d: {"ID_BUS": "usb", "ID_SERIAL_SHORT": "0000000000"})
        assert bs.read_boot_serial() == (None, "unusable_serial")
        monkeypatch.setattr(bs, "boot_disk_name", lambda: "")
        assert bs.read_boot_serial() == (None, "no_boot_medium")


class TestEnsureIdentityTrial:
    def test_activation_saves_identity_and_expiry(self, ident, sim):
        ident.stage()
        assert ident.main() == 0
        req = sim.requests[0]
        assert req["serial"] == SERIAL and req["v"] == 1 and len(req["ak"]) == 43 and len(req["sig"]) == 86
        ids = json.loads((ident.ROOT / "device.ids.json").read_text())
        assert ids == {"dev": "DEVAAAAAAAAAAAAAAAAAAA", "home": "HOMEAAAAAAAAAAAAAAAAAA", "ak": req["ak"]}
        info = json.loads((ident.ROOT / "trial.json").read_text())
        assert info["ent_until"] == sim.now + 30 * 86400
        assert not (ident.ROOT / "trial-request").exists()
        assert not (ident.ROOT / "device-auth-seed.pending").exists()
        assert ident.state()["state"] == "enrolled"

    def test_lost_reply_retry_keeps_original_expiry(self, ident, sim):
        ident.stage()
        sim.script = ["drop_after"]
        assert ident.main() == 1
        assert ident.state()["state"] == "unreachable"
        assert (ident.ROOT / "trial-request").exists() and (ident.ROOT / "device-auth-seed.pending").exists()
        first_until = sim.grants[SERIAL]["ent_until"]
        sim.now += 600
        assert ident.main() == 0
        assert sim.requests[1]["ak"] == sim.requests[0]["ak"] and sim.requests[1]["serial"] == SERIAL
        assert json.loads((ident.ROOT / "trial.json").read_text())["ent_until"] == first_until
        assert sim.grants[SERIAL]["ent_until"] == first_until
    def _reflash(self, ident, tmp_path):
        import shutil
        shutil.rmtree(ident.PERSIST_ROOT, ignore_errors=True)
        other = tmp_path / "other"
        ident.ROOT = other
        other.mkdir()
        (other / "trial-request").write_text(json.dumps({"serial": SERIAL, "at": 1}) + "\n")
        return other

    def test_reflash_rebinds_same_serial_without_extending_expiry(self, ident, sim, tmp_path):
        ident.stage()
        assert ident.main() == 0
        first_until = json.loads((ident.ROOT / "trial.json").read_text())["ent_until"]
        old_ak = sim.requests[0]["ak"]
        sim.now += 5 * 86400
        other = self._reflash(ident, tmp_path)
        assert ident.main() == 0
        assert ident.state()["state"] == "enrolled"
        ids = json.loads((other / "device.ids.json").read_text())
        assert ids["dev"] == "DEVBBBBBBBBBBBBBBBBBBB" and ids["home"] == "HOMEBBBBBBBBBBBBBBBBBB"
        info = json.loads((other / "trial.json").read_text())
        assert info["ent_until"] == first_until and info["rebound"] is True
        assert old_ak in sim.disabled
        assert not (other / "trial-request").exists()

    def test_rebound_to_a_second_time_after_expiry_is_refused(self, ident, sim, tmp_path):
        ident.stage()
        assert ident.main() == 0
        sim.now += 31 * 86400
        other = self._reflash(ident, tmp_path)
        assert ident.main() == 0
        assert ident.state()["state"] == "trial_expired"
        assert not (other / "device.ids.json").exists()

    def test_rebind_cooldown_keeps_request_and_key(self, ident, sim, tmp_path):
        ident.stage()
        assert ident.main() == 0
        other = self._reflash(ident, tmp_path)
        sim.script = [(429, {"v": 1, "ok": False, "error": "rebind_cooldown", "retry_after": 300}, {})]
        assert ident.main() == 1
        st = ident.state()
        assert st["state"] == "rate_limited" and st["retry_after"] == 300
        assert (other / "trial-request").exists() and (other / "device-auth-seed.pending").exists()
        assert ident.main() == 0 and ident.state()["state"] == "enrolled"

    def test_rebind_limit_is_terminal(self, ident, sim):
        ident.stage()
        sim.script = [(409, {"v": 1, "ok": False, "error": "rebind_limit"}, {})]
        assert ident.main() == 0
        assert ident.state()["state"] == "trial_blocked"
        assert not (ident.ROOT / "trial-request").exists()

    def test_serial_in_use_stays_terminal_if_it_ever_appears(self, ident, sim):
        ident.stage()
        sim.script = [(409, {"v": 1, "ok": False, "error": "serial_in_use"}, {})]
        assert ident.main() == 0
        assert ident.state()["state"] == "trial_serial_in_use"

    def test_expired(self, ident, sim):
        ident.stage()
        sim.script = [(410, {"v": 1, "ok": False, "error": "trial_expired", "ent_until": 1}, {})]
        assert ident.main() == 0
        assert ident.state()["state"] == "trial_expired"
        assert not (ident.ROOT / "trial-request").exists()

    def test_clock_skew_resigns_once_with_server_time(self, ident, sim):
        ident.stage()
        sim.script = [(400, {"v": 1, "ok": False, "error": "clock_skew", "now": sim.now}, {})]
        assert ident.main() == 0
        assert len(sim.requests) == 2 and sim.requests[1]["ts"] == sim.now

    def test_rate_limited_keeps_request(self, ident, sim):
        ident.stage()
        sim.script = [(429, {"v": 1, "ok": False, "error": "rate_limited", "retry_after": 42}, {})]
        assert ident.main() == 1
        assert ident.state()["state"] == "rate_limited" and ident.state()["retry_after"] == 42
        assert (ident.ROOT / "trial-request").exists()

    def test_not_deployed_and_server_error_retry(self, ident, sim):
        ident.stage()
        sim.script = [(404, None, {})]
        assert ident.main() == 1 and ident.state()["state"] == "activation_unavailable"
        sim.script = [(503, {"v": 1, "ok": False, "error": "server_error"}, {})]
        assert ident.main() == 1 and (ident.ROOT / "trial-request").exists()

    @pytest.mark.parametrize("status,doc,final", [
        (401, {"error": "bad_proof"}, "trial_blocked"),
        (403, {"error": "device_disabled"}, "trial_blocked"),
        (409, {"error": "identity_has_trial"}, "trial_blocked"),
        (409, {"error": "identity_not_eligible"}, "trial_blocked"),
        (400, {"error": "invalid_input", "field": "serial"}, "no_usb_serial"),
    ])
    def test_terminal_refusals(self, ident, sim, status, doc, final):
        ident.stage()
        sim.script = [(status, dict(doc, v=1, ok=False), {})]
        assert ident.main() == 0
        assert ident.state()["state"] == final
        assert not (ident.ROOT / "trial-request").exists()

    def test_unusable_staged_serial_sends_nothing(self, ident, sim):
        ident.stage("0000000000")
        assert ident.main() == 0
        assert ident.state()["state"] == "no_usb_serial" and sim.requests == []

    def test_no_secret_in_output(self, ident, sim, capsys):
        ident.stage()
        assert ident.main() == 0
        out = capsys.readouterr()
        seed = (ident.ROOT / "device-auth-seed").read_text().strip()
        text = out.out + out.err + ident.STATUS_PATH.read_text()
        assert SERIAL not in text and seed not in text and sim.requests[0]["sig"] not in text


class TestIdentityPersistence:
    NAMES = {"device-auth-seed", "device-auth-pub", "device.ids.json", "DEVAAAAAAAAAAAAAAAAAAA.ids.json", "trial.json"}

    def _wipe_ram(self, ident):
        import shutil
        shutil.rmtree(ident.ROOT)
        ident.STATUS_PATH.unlink(missing_ok=True)

    def test_activation_mirrors_identity_to_data_partition(self, ident):
        ident.stage()
        assert ident.main() == 0
        assert {p.name for p in ident.PERSIST_ROOT.iterdir()} == self.NAMES
        for n in self.NAMES:
            assert (ident.PERSIST_ROOT / n).read_bytes() == (ident.ROOT / n).read_bytes()
        assert not (ident.PERSIST_ROOT / "trial-request").exists()
        assert not (ident.PERSIST_ROOT / "device-auth-seed.pending").exists()

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
    def test_mirror_is_private(self, ident):
        ident.stage()
        assert ident.main() == 0
        assert (ident.PERSIST_ROOT.stat().st_mode & 0o777) == 0o700
        for n in self.NAMES:
            assert ((ident.PERSIST_ROOT / n).stat().st_mode & 0o777) == 0o600

    def test_reboot_restores_identity_without_a_new_activation(self, ident, sim):
        ident.stage()
        assert ident.main() == 0
        seed = (ident.ROOT / "device-auth-seed").read_bytes()
        until = json.loads((ident.ROOT / "trial.json").read_text())["ent_until"]
        self._wipe_ram(ident)
        assert ident.main() == 0
        assert len(sim.requests) == 1
        assert (ident.ROOT / "device-auth-seed").read_bytes() == seed
        assert json.loads((ident.ROOT / "trial.json").read_text())["ent_until"] == until
        assert ident.state()["state"] == "enrolled"

    def test_no_data_partition_means_no_restore(self, ident, tmp_path, monkeypatch):
        ident.stage()
        assert ident.main() == 0
        self._wipe_ram(ident)
        monkeypatch.setattr(ident, "PERSIST_ROOT", tmp_path / "missing" / "sticklink-identity")
        monkeypatch.setenv("STICKLINK_PERSIST_ROOT", str(ident.PERSIST_ROOT))
        assert ident.main() == 0
        assert ident.state()["state"] == "needs_enrollment"
        assert not (ident.ROOT / "device-auth-seed").exists()

    def test_incomplete_mirror_is_ignored(self, ident):
        ident.stage()
        assert ident.main() == 0
        (ident.PERSIST_ROOT / "device.ids.json").write_text('{"dev": "x"}')
        self._wipe_ram(ident)
        assert ident.main() == 0
        assert ident.state()["state"] == "needs_enrollment"
        assert not (ident.ROOT / "device-auth-seed").exists()

    def test_replaced_identity_drops_stale_mirror_files(self, ident):
        ident.stage()
        assert ident.main() == 0
        (ident.PERSIST_ROOT / "OLDDEVICE.ids.json").write_text("{}")
        ident.persist_mirror_identity()
        assert {p.name for p in ident.PERSIST_ROOT.iterdir()} == self.NAMES

    def test_unprovisioned_stick_mirrors_nothing(self, ident):
        ident.ROOT.mkdir(parents=True)
        ident.persist_mirror_identity()
        assert not ident.PERSIST_ROOT.exists()


@pytest.fixture
def gw(tmp_path, monkeypatch):
    mod = _load(GATEWAY, f"gw_trial_{tmp_path.name}")
    root = tmp_path / "sticklink"
    monkeypatch.setattr(mod, "STICKLINK_ROOT", root)
    monkeypatch.setattr(mod, "RUN_DIR", tmp_path / "run")
    monkeypatch.setattr(mod, "STICKLINK_ENROLL_STATUS", tmp_path / "run" / "sticklink-enroll.json")
    monkeypatch.setattr(mod, "STICKLINK_ENROLL_CODE_FILE", root / "enroll-code")
    monkeypatch.setattr(mod, "STICKLINK_TRIAL_REQUEST_FILE", root / "trial-request")
    monkeypatch.setattr(mod, "STICKLINK_TRIAL_INFO_FILE", root / "trial.json")
    monkeypatch.setattr(mod, "STICKLINK_TRIAL_EXPIRED_FLAG", tmp_path / "run" / "sticklink-trial.json")
    monkeypatch.setattr(mod, "_sticklink_identity_kick_at", -1e9)
    monkeypatch.setattr(mod, "_sticklink_trial_submits", [])
    calls: list[list[str]] = []

    class R:
        returncode = 0

    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, *a, **k: (calls.append(list(cmd)), R())[1])
    mod.calls = calls
    return mod


class TestGatewayTrial:
    def test_no_serial_is_an_error_before_anything_is_staged(self, gw, monkeypatch):
        monkeypatch.setattr(bs, "read_boot_serial", lambda disk=None: (None, "no_serial"))
        status, body = gw.sticklink_start_trial()
        assert status == 422 and body["error"] == "no_usb_serial"
        assert not gw.STICKLINK_TRIAL_REQUEST_FILE.exists()
        assert gw.calls == []

    def test_stages_serial_and_kicks_identity_unit(self, gw, monkeypatch):
        monkeypatch.setattr(bs, "read_boot_serial", lambda disk=None: (SERIAL, None))
        status, body = gw.sticklink_start_trial()
        assert status == 202 and body["state"] == "trial_activating"
        assert json.loads(gw.STICKLINK_TRIAL_REQUEST_FILE.read_text())["serial"] == SERIAL
        assert (gw.STICKLINK_TRIAL_REQUEST_FILE.stat().st_mode & 0o777) == 0o600 or sys.platform == "win32"
        assert any("restart" in c for c in gw.calls)
        st = gw.sticklink_enroll_state()
        assert st["state"] == "trial_activating" and st["trial_pending"] is True and st["needs_enrollment"] is False

    def test_second_press_is_idempotent(self, gw, monkeypatch):
        monkeypatch.setattr(bs, "read_boot_serial", lambda disk=None: (SERIAL, None))
        gw.sticklink_start_trial()
        before = gw.STICKLINK_TRIAL_REQUEST_FILE.read_text()
        status, _ = gw.sticklink_start_trial()
        assert status == 202 and gw.STICKLINK_TRIAL_REQUEST_FILE.read_text() == before

    def test_enrolled_stick_is_refused(self, gw):
        gw.STICKLINK_ROOT.mkdir(parents=True)
        (gw.STICKLINK_ROOT / "device-auth-seed").write_text("x")
        (gw.STICKLINK_ROOT / "device.ids.json").write_text("{}")
        status, body = gw.sticklink_start_trial()
        assert status == 409 and body["error"] == "already_enrolled"

    def test_typing_a_code_cancels_a_pending_trial(self, gw, monkeypatch):
        monkeypatch.setattr(bs, "read_boot_serial", lambda disk=None: (SERIAL, None))
        monkeypatch.setattr(gw, "_sticklink_enroll_submits", [])
        gw.sticklink_start_trial()
        status, _ = gw.sticklink_submit_enroll_code("7K2M9-QX4TB-R8WZD")
        assert status == 202 and not gw.STICKLINK_TRIAL_REQUEST_FILE.exists()

    @pytest.mark.parametrize("state", ["trial_serial_in_use", "trial_expired", "trial_blocked"])
    def test_terminal_states_hide_the_trial_button(self, gw, state):
        gw.STICKLINK_ENROLL_STATUS.parent.mkdir(parents=True, exist_ok=True)
        gw.STICKLINK_ENROLL_STATUS.write_text(json.dumps({"state": state, "at": 1}))
        st = gw.sticklink_enroll_state()
        assert st["state"] == state and st["needs_enrollment"] is True and st["trial_available"] is False

    def test_unreachable_with_pending_trial_says_it_will_start_when_online(self, gw):
        gw.STICKLINK_ROOT.mkdir(parents=True)
        gw.STICKLINK_TRIAL_REQUEST_FILE.write_text("{}")
        gw.STICKLINK_ENROLL_STATUS.parent.mkdir(parents=True, exist_ok=True)
        gw.STICKLINK_ENROLL_STATUS.write_text(json.dumps({"state": "unreachable", "at": 1}))
        st = gw.sticklink_enroll_state()
        assert st["trial_pending"] is True and "internet" in st["message"].lower()

    def test_expired_flag_is_reported_on_an_enrolled_trial_stick(self, gw):
        gw.STICKLINK_ROOT.mkdir(parents=True)
        (gw.STICKLINK_ROOT / "device-auth-seed").write_text("x")
        (gw.STICKLINK_ROOT / "device.ids.json").write_text("{}")
        gw.STICKLINK_TRIAL_INFO_FILE.write_text(json.dumps({"ent_until": 1832592000}))
        assert gw.sticklink_enroll_state()["trial"] == {"ent_until": 1832592000, "expired": False}
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.parent.mkdir(parents=True, exist_ok=True)
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.write_text(json.dumps({"state": "expired"}))
        assert gw.sticklink_enroll_state()["trial"]["expired"] is True


def test_peer_recognises_trial_expiry():
    pytest.importorskip("websockets")
    pytest.importorskip("aiortc")
    sys.path.insert(0, str(LIB / "sticklink" / ".."))
    peer = importlib.import_module("sticklink.methodc_peer")
    assert peer.is_trial_expired(RuntimeError("err while waiting ready: {'t': 'err', 'code': 'trial_expired'}"))
    assert peer.is_trial_expired(Exception("received 4402 (private use) trial_expired"))
    assert not peer.is_trial_expired(Exception("mailbox 144021 closed"))
