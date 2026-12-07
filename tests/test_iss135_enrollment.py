"""ISS-135 / EN1: per-stick owner-approved enrollment, no shared lab token, release switches off."""
from __future__ import annotations

import base64
import http.server
import importlib.machinery
import importlib.util
import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "overlay/usr/local/bin/stickllm-sticklink-ensure-identity"
GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"
LIB = ROOT / "overlay/usr/local/lib"
CHECK = ROOT / "scripts/lib/check-no-lab-secrets.sh"
sys.path.insert(0, str(LIB))

CODE = "7K2M9-QX4TB-R8WZD"
CODE_TYPED = "  7k2m9 qx4tb-r8wzd "


def _load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class EnrollSim:
    """Local stand-in for POST /v1/enroll that records every request."""

    def __init__(self):
        self.script: list = []
        self.requests: list[dict] = []
        sim = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                sim.requests.append(
                    {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
                )
                item = sim.script.pop(0) if sim.script else (500, {"error": "unscripted"}, {})
                if item == "drop":
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                status, doc, headers = item
                raw = json.dumps(doc).encode() if doc is not None else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                if raw:
                    self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1/enroll"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def sim():
    s = EnrollSim()
    yield s
    s.close()


@pytest.fixture
def ident(tmp_path, monkeypatch, sim):
    mod = _load(SCRIPT, f"ensure_identity_{tmp_path.name}")
    root = tmp_path / "sticklink"
    monkeypatch.setattr(mod, "ROOT", root)
    monkeypatch.setattr(mod, "STATUS_PATH", tmp_path / "run" / "sticklink-enroll.json")
    monkeypatch.setenv("STICKLINK_ENROLL_URL", sim.url)
    sleeps: list[float] = []
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(time=__import__("time").time, sleep=sleeps.append))
    monkeypatch.delenv("STICKLINK_ENROLL_CODE", raising=False)
    mod.sleeps = sleeps
    mod.stage_code = lambda c=CODE_TYPED: (root.mkdir(parents=True, exist_ok=True), (root / "enroll-code").write_text(c + "\n"))
    mod.state = lambda: json.loads(mod.STATUS_PATH.read_text(encoding="utf-8"))
    return mod


def _ok(ak, **extra):
    doc = {"v": 1, "ok": True, "kind": "stick", "dev": "DEVAAAAAAAAAAAAAAAAAAA", "home": "HOMEAAAAAAAAAAAAAAAAAA",
           "ak": ak, "cls": "stick", "ent_until": 1900000000}
    doc.update(extra)
    return doc


class TestCodeNormalization:
    @pytest.mark.parametrize("raw", [CODE, CODE_TYPED, CODE.lower(), CODE.replace("-", "")])
    def test_script_and_gateway_agree_on_valid_input(self, raw):
        ident = _load(SCRIPT, "ens_norm")
        gw = _load(GATEWAY, "gw_norm")
        assert ident.normalize_code(raw) == CODE
        assert gw.sticklink_normalize_enroll_code(raw) == CODE

    def test_look_alikes_fold(self):
        ident = _load(SCRIPT, "ens_norm2")
        assert ident.normalize_code("OIL00-IL1OO-0I1L0") == "01100-11100-01110"

    @pytest.mark.parametrize("raw", ["", "abc", CODE + "X", "7K2M9-QX4TB-R8WZU", "7K2M9-QX4TB-R8WZ!", None])
    def test_rejects_bad_shapes(self, raw):
        ident = _load(SCRIPT, "ens_norm3")
        gw = _load(GATEWAY, "gw_norm3")
        assert ident.normalize_code(raw) is None
        assert gw.sticklink_normalize_enroll_code(raw) is None


class TestEnsureIdentityFlow:
    def test_no_code_waits_without_network(self, ident, sim):
        assert ident.main() == 0
        assert ident.state()["state"] == "needs_enrollment"
        assert sim.requests == []

    def test_malformed_code_is_refused_locally(self, ident, sim):
        ident.stage_code("not-a-code")
        assert ident.main() == 0
        assert ident.state()["state"] == "bad_code"
        assert sim.requests == []
        assert not (ident.ROOT / "enroll-code").exists()

    def test_success_promotes_the_pending_seed(self, ident, sim, capsys):
        ident.stage_code()
        seen: dict = {}
        real_post = ident.post_enroll

        def spy(code, ak):
            # The seed is on disk before the first request leaves.
            seen["pending"] = (ident.ROOT / "device-auth-seed.pending").read_text().strip()
            return real_post(code, ak)

        ident.post_enroll = spy

        class Echo(list):
            def pop(self, i=0):
                ak = sim.requests[-1]["body"]["ak"]
                return (200, _ok(ak), {})

        sim.script = Echo([0])
        assert ident.main() == 0
        req = sim.requests[0]
        assert req["body"]["v"] == 1 and req["body"]["code"] == CODE
        assert "authorization" not in req["headers"]
        assert len(req["body"]["ak"]) == 43
        ids = json.loads((ident.ROOT / "device.ids.json").read_text())
        assert ids == {"dev": "DEVAAAAAAAAAAAAAAAAAAA", "home": "HOMEAAAAAAAAAAAAAAAAAA", "ak": req["body"]["ak"]}
        assert (ident.ROOT / "device-auth-seed").read_text().strip() == seen["pending"]
        assert (ident.ROOT / "device-auth-pub").read_text().strip() == req["body"]["ak"]
        assert (ident.ROOT / "DEVAAAAAAAAAAAAAAAAAAA.ids.json").is_file()
        assert not (ident.ROOT / "device-auth-seed.pending").exists()
        assert not (ident.ROOT / "enroll-code").exists()
        assert ident.state()["state"] == "enrolled"
        # Public key really belongs to the persisted seed.
        assert ident._public_key(base64.urlsafe_b64decode(seen["pending"] + "==")) == req["body"]["ak"]
        out = capsys.readouterr()
        text = out.out + out.err + ident.STATUS_PATH.read_text()
        assert CODE not in text and CODE.lower() not in text and seen["pending"] not in text

    def test_lost_reply_retries_with_the_same_seed(self, ident, sim):
        ident.stage_code()
        sim.script = ["drop"]
        assert ident.main() == 1
        assert ident.state()["state"] == "unreachable"
        assert (ident.ROOT / "enroll-code").exists()
        assert (ident.ROOT / "device-auth-seed.pending").exists()

        class Echo(list):
            def pop(self, i=0):
                return (200, _ok(sim.requests[-1]["body"]["ak"], replayed=True), {})

        sim.script = Echo([0])
        assert ident.main() == 0
        assert sim.requests[0]["body"]["ak"] == sim.requests[1]["body"]["ak"]
        assert ident.state()["state"] == "enrolled"

    def test_already_provisioned_never_calls_out(self, ident, sim):
        ident.ROOT.mkdir(parents=True)
        (ident.ROOT / "device.ids.json").write_text(json.dumps({"dev": "d", "home": "h", "ak": "a"}))
        (ident.ROOT / "device-auth-seed").write_text("seed")
        ident.stage_code()
        assert ident.main() == 0
        assert sim.requests == []
        assert ident.state()["state"] == "enrolled"

    def test_env_code_is_accepted(self, ident, sim, monkeypatch):
        monkeypatch.setenv("STICKLINK_ENROLL_CODE", CODE)
        sim.script = [(403, {"error": "bad_code"}, {})]
        assert ident.main() == 0
        assert sim.requests[0]["body"]["code"] == CODE

    @pytest.mark.parametrize(
        "status,body,state,code_kept,seed_kept,rc",
        [
            (403, {"error": "bad_code"}, "bad_code", False, True, 0),
            (410, {"error": "code_expired"}, "code_expired", False, True, 0),
            (409, {"error": "code_used"}, "code_used", False, False, 0),
            (400, {"error": "bad_request"}, "error", False, True, 0),
            (503, {"error": "server_error"}, "error", True, True, 1),
            (404, None, "enroll_unavailable", True, True, 1),
            (405, {"error": "method"}, "error", True, True, 1),
        ],
    )
    def test_error_mapping(self, ident, sim, status, body, state, code_kept, seed_kept, rc):
        ident.stage_code()
        sim.script = [(status, body, {})]
        assert ident.main() == rc
        assert ident.state()["state"] == state
        assert (ident.ROOT / "enroll-code").exists() is code_kept
        assert (ident.ROOT / "device-auth-seed.pending").exists() is seed_kept
        assert not (ident.ROOT / "device.ids.json").exists()

    def test_rate_limited_keeps_code_and_seed_and_waits(self, ident, sim):
        ident.stage_code()
        sim.script = [(429, {"error": "rate_limited", "retry_after": 7}, {})]
        assert ident.main() == 1
        st = ident.state()
        assert st["state"] == "rate_limited" and st["retry_after"] == 7
        assert ident.sleeps == [7]
        assert (ident.ROOT / "enroll-code").exists()
        assert (ident.ROOT / "device-auth-seed.pending").exists()

    def test_rate_limit_wait_is_capped(self, ident, sim):
        ident.stage_code()
        sim.script = [(429, {"error": "rate_limited", "retry_after": 3600}, {})]
        assert ident.main() == 1
        assert ident.sleeps == [ident.RATE_LIMIT_SLEEP_CAP]
        assert ident.state()["retry_after"] == 3600

    def test_ak_in_use_generates_a_new_key_and_retries(self, ident, sim):
        ident.stage_code()

        class Script(list):
            n = 0

            def pop(self, i=0):
                Script.n += 1
                if Script.n == 1:
                    return (409, {"error": "ak_in_use"}, {})
                return (200, _ok(sim.requests[-1]["body"]["ak"]), {})

        sim.script = Script([0])
        assert ident.main() == 0
        assert len(sim.requests) == 2
        assert sim.requests[0]["body"]["ak"] != sim.requests[1]["body"]["ak"]
        assert ident.state()["state"] == "enrolled"

    def test_code_used_then_new_code_gets_a_new_key(self, ident, sim):
        ident.stage_code()
        sim.script = [(409, {"error": "code_used"}, {})]
        assert ident.main() == 0
        first_ak = sim.requests[0]["body"]["ak"]
        ident.stage_code("AAAAA-BBBBB-CCCCC")
        sim.script = [(403, {"error": "bad_code"}, {})]
        assert ident.main() == 0
        assert sim.requests[1]["body"]["ak"] != first_ak

    def test_final_refusal_stays_visible_until_a_new_code(self, ident, sim):
        ident.stage_code()
        sim.script = [(410, {"error": "code_expired"}, {})]
        ident.main()
        assert ident.main() == 0
        assert ident.state()["state"] == "code_expired"

    def test_bad_200_body_is_not_trusted(self, ident, sim):
        ident.stage_code()
        sim.script = [(200, {"ok": True, "ak": "someone-elses-key", "dev": "d", "home": "h"}, {})]
        assert ident.main() == 1
        assert not (ident.ROOT / "device.ids.json").exists()

    def test_network_error_exit_code_keeps_iss149_retry(self, ident, sim):
        ident.stage_code()
        sim.script = ["drop"]
        assert ident.main() == 1
        assert ident.sleeps == []

    def test_seed_file_is_owner_only(self, ident, sim):
        if sys.platform == "win32":
            pytest.skip("POSIX modes")
        ident.stage_code()
        sim.script = ["drop"]
        ident.main()
        assert (ident.ROOT / "device-auth-seed.pending").stat().st_mode & 0o777 == 0o600


class TestUnitAndScriptHygiene:
    def test_unit_has_no_secret_environment_file(self):
        unit = (ROOT / "overlay/etc/systemd/system/stickllm-sticklink-ensure-identity.service").read_text(encoding="utf-8")
        assert "EnvironmentFile" not in unit
        assert "StartLimitIntervalSec=0" in unit and "RestartSec=15" in unit

    def test_script_sends_no_authorization_and_logs_no_secrets(self):
        src = SCRIPT.read_text(encoding="utf-8")
        assert not re.search(r"[\"']Authorization[\"']", src) and "Bearer " not in src.split('"""', 2)[2]
        assert "device-provision" not in src
        for m in re.finditer(r"(?:_log|print)\((.*)\)", src):
            assert not re.search(r"\{(raw_code|code|seed|ak)\b", m.group(1)), m.group(0)


@pytest.fixture
def gw(tmp_path, monkeypatch):
    mod = _load(GATEWAY, f"gw_en1_{tmp_path.name}")
    monkeypatch.setattr(mod, "STICKLINK_ROOT", tmp_path / "sticklink")
    monkeypatch.setattr(mod, "RUN_DIR", tmp_path / "run")
    monkeypatch.setattr(mod, "STICKLINK_ENROLL_STATUS", tmp_path / "run" / "sticklink-enroll.json")
    monkeypatch.setattr(mod, "STICKLINK_ENROLL_CODE_FILE", tmp_path / "sticklink" / "enroll-code")
    monkeypatch.setattr(mod, "_sticklink_identity_kick_at", -1e9)
    monkeypatch.setattr(mod, "_sticklink_enroll_submits", [])
    calls: list[list[str]] = []

    class R:
        returncode = 0

    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, *a, **k: (calls.append(list(cmd)), R())[1])
    mod.calls = calls
    return mod


def _status(gw, doc):
    gw.STICKLINK_ENROLL_STATUS.parent.mkdir(parents=True, exist_ok=True)
    gw.STICKLINK_ENROLL_STATUS.write_text(json.dumps(doc), encoding="utf-8")


class TestGatewayEnrollState:
    def test_default_is_needs_enrollment_not_the_internet_message(self, gw):
        st = gw.sticklink_enroll_state()
        assert st["state"] == "needs_enrollment" and st["needs_enrollment"] is True
        assert "internet" not in st["message"]
        nid = gw._sticklink_no_identity_status()
        assert nid["no_identity"] is True and nid["needs_enrollment"] is True
        assert nid["enroll_state"] == "needs_enrollment"

    @pytest.mark.parametrize("state", ["bad_code", "code_expired", "code_used"])
    def test_refused_codes_ask_for_a_new_one(self, gw, state):
        _status(gw, {"state": state})
        st = gw.sticklink_enroll_state()
        assert st["state"] == state and st["needs_enrollment"] is True

    @pytest.mark.parametrize("state", ["enrolling", "rate_limited", "unreachable", "enroll_unavailable"])
    def test_in_flight_states_do_not_ask_for_a_code(self, gw, state):
        _status(gw, {"state": state, "retry_after": 30, "at": __import__("time").time()})
        st = gw.sticklink_enroll_state()
        assert st["state"] == state and st["needs_enrollment"] is False

    def test_unreachable_keeps_the_iss149_message(self, gw):
        _status(gw, {"state": "unreachable"})
        assert "internet" in gw.sticklink_enroll_state()["message"]

    def test_rate_limited_reports_remaining_seconds(self, gw):
        now = __import__("time").time()
        _status(gw, {"state": "rate_limited", "retry_after": 100, "at": now - 40})
        assert 55 <= gw.sticklink_enroll_state()["retry_after"] <= 61

    def test_identity_present_means_enrolled(self, gw, tmp_path):
        root = tmp_path / "sticklink"
        root.mkdir()
        (root / "device.ids.json").write_text("{}")
        (root / "device-auth-seed").write_text("x")
        assert gw.sticklink_enroll_state()["state"] == "enrolled"

    def test_status_payload_never_carries_a_code(self, gw):
        gw.sticklink_submit_enroll_code(CODE_TYPED)
        blob = json.dumps(gw._sticklink_enroll_public()) + json.dumps(gw.sticklink_enroll_state())
        assert CODE not in blob


class TestGatewaySubmit:
    def test_stages_normalized_code_and_restarts_the_unit(self, gw):
        status, body = gw.sticklink_submit_enroll_code(CODE_TYPED)
        assert status == 202 and body["state"] == "enrolling"
        assert gw.STICKLINK_ENROLL_CODE_FILE.read_text().strip() == CODE
        assert CODE not in json.dumps(body)
        unit = "stickllm-sticklink-ensure-identity.service"
        assert ["systemctl", "restart", "--no-block", unit] in gw.calls
        assert json.loads(gw.STICKLINK_ENROLL_STATUS.read_text())["state"] == "enrolling"
        assert gw.sticklink_enroll_state()["state"] == "enrolling"

    def test_bad_shape_is_400_and_stages_nothing(self, gw):
        status, body = gw.sticklink_submit_enroll_code("nope")
        assert status == 400 and body["error"] == "bad_code_format"
        assert not gw.STICKLINK_ENROLL_CODE_FILE.exists()
        assert gw.calls == []

    def test_already_enrolled_is_409(self, gw, tmp_path):
        root = tmp_path / "sticklink"
        root.mkdir()
        (root / "device.ids.json").write_text("{}")
        (root / "device-auth-seed").write_text("x")
        assert gw.sticklink_submit_enroll_code(CODE)[0] == 409

    def test_local_rate_limit(self, gw):
        assert gw.sticklink_submit_enroll_code(CODE)[0] == 202
        status, body = gw.sticklink_submit_enroll_code(CODE)
        assert status == 429 and body["error"] == "slow_down"
        now = __import__("time").time()
        gw._sticklink_enroll_submits[:] = [now - 10 - i for i in range(10)]
        status, body = gw.sticklink_submit_enroll_code(CODE)
        assert status == 429 and body["error"] == "too_many_attempts"

    def test_normal_kick_still_uses_start(self, gw):
        gw._sticklink_kick_identity()
        assert ["systemctl", "start", "--no-block", "stickllm-sticklink-ensure-identity.service"] in gw.calls


class TestGatewayRoutes:
    src = GATEWAY.read_text(encoding="utf-8")

    def test_pair_status_exposes_enroll_state(self):
        assert self.src.count('"sticklink_enroll": _sticklink_enroll_public()') == 2

    def test_post_route_is_ui_only_and_not_for_phone_sessions(self):
        block = self.src.split('if path == "/api/pair/sticklink-enroll":', 2)[2].split("sticklink-join-refresh", 1)[0]
        assert "stickllm_ui_client" in block and "_is_sticklink_proxy()" in block
        assert "pair_required" in block

    def test_lab_route_is_gone_and_grant_is_loopback_only(self):
        assert "/api/pair/sticklink-lab" not in self.src
        block = self.src.split('if path == "/api/pair/sticklink-grant":', 1)[1].split("auth[", 1)[0]
        assert "self._is_loopback()" in block


class TestPeer:
    def test_blob_separates_enrollment_from_connectivity(self, tmp_path, monkeypatch):
        from sticklink import methodc_peer as peer

        st = tmp_path / "enroll.json"
        monkeypatch.setattr(peer, "ENROLL_STATUS", st)
        assert peer.no_identity_blob()["needs_enrollment"] is True
        st.write_text('{"state":"unreachable"}')
        blob = peer.no_identity_blob()
        assert blob["needs_enrollment"] is False and "internet" in blob["message"]
        st.write_text('{"state":"code_used"}')
        blob = peer.no_identity_blob()
        assert blob["needs_enrollment"] is True and "internet" not in blob["message"]

    def test_peer_has_no_dev_switches(self):
        src = (LIB / "sticklink/methodc_peer.py").read_text(encoding="utf-8")
        assert "METHODC_DEV_AUTH" not in src.replace("METHODC_DEV_AUTH (ISS-135", "")
        assert "DEV_AUTH" not in src.replace("METHODC_DEV_AUTH (ISS-135", "")
        assert not re.search(r'setdefault\("STICKLINK_(TESTING|LAB|FAST_KDF)"', src)
        assert "lab-grant" not in src and "sticklink-lab" not in src


SWITCHES = ("METHODC_DEV_AUTH", "STICKLINK_TESTING", "STICKLINK_LAB", "STICKLINK_FAST_KDF")


class TestReleaseHygiene:
    def test_no_release_unit_or_env_sets_dev_switches(self):
        files = list((ROOT / "overlay/etc").rglob("*"))
        bad = []
        for p in files:
            if not p.is_file():
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            for sw in SWITCHES:
                if re.search(rf"^\s*(Environment=)?\"?{sw}=", text, re.M) and not text.lstrip().startswith("#"):
                    bad.append(f"{p.relative_to(ROOT)}:{sw}")
        assert bad == []

    def test_no_baked_credential_names_anywhere_in_the_image_tree(self):
        pat = re.compile(r"PROVISION_TOKEN|sticklink-factory|device-provision|lab-provision-token")
        bad = []
        for base in ("overlay", "live-build", "config"):
            for p in (ROOT / base).rglob("*"):
                if p.is_file() and p.stat().st_size < 4_000_000:
                    try:
                        text = p.read_text(encoding="utf-8")
                    except (UnicodeDecodeError, OSError):
                        continue
                    if pat.search(text):
                        bad.append(str(p.relative_to(ROOT)))
        assert bad == []

    def test_build_scripts_do_not_read_or_pass_the_token(self):
        for rel in ("scripts/build.sh", "scripts/lib/docker-build-live.sh",
                    "live-build/hooks/normal/0110-methodc-venv.hook.chroot"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            assert "PROVISION_TOKEN" not in text and "sticklink-factory" not in text, rel
            assert "sticklink-secrets" not in text, rel
        live = (ROOT / "scripts/lib/docker-build-live.sh").read_text(encoding="utf-8")
        assert live.count("check-no-lab-secrets.sh") == 2
        assert live.index("check-no-lab-secrets.sh config/includes.chroot") < live.index("\nlb build\n")

    def test_grant_helper_is_root_only_without_env_gate(self):
        text = (ROOT / "overlay/usr/local/bin/stickllm-sticklink-grant").read_text(encoding="utf-8")
        assert 'id -u' in text and "METHODC_DEV_AUTH" not in text
        assert not (ROOT / "overlay/usr/local/bin/stickllm-sticklink-lab-grant").exists()
        assert not (LIB / "sticklink/pair_qr_lab.py").exists()


def _git_bash() -> str | None:
    for cand in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash") or ""):
        if cand and Path(cand).is_file() and "WindowsApps" not in cand:
            try:
                r = subprocess.run([cand, "-c", "echo ok"], capture_output=True, text=True, timeout=20)
            except Exception:
                continue
            if r.stdout.strip() == "ok":
                return cand
    return None


@pytest.mark.skipif(_git_bash() is None, reason="needs a working bash")
class TestSecretCheckScript:
    TOKEN = "tok-" + "Zq7Lm2Xp9Vb4Nc8R" * 2

    def _run(self, root: Path, env_extra=None):
        import os

        env = dict(os.environ)
        env.pop("STICKLINK_LAB_TOKEN_CHECK_FILE", None)
        env.update(env_extra or {})
        return subprocess.run(
            [_git_bash(), str(CHECK).replace("\\", "/"), str(root).replace("\\", "/"), "t"],
            capture_output=True, text=True, timeout=60, env=env,
        )

    def test_clean_tree_passes(self, tmp_path):
        (tmp_path / "etc/stickllm").mkdir(parents=True)
        (tmp_path / "etc/stickllm/methodc-peer.env").write_text("SL_X=1\n")
        r = self._run(tmp_path)
        assert r.returncode == 0, r.stderr

    def test_factory_env_fails(self, tmp_path):
        (tmp_path / "etc/stickllm").mkdir(parents=True)
        (tmp_path / "etc/stickllm/sticklink-factory.env").write_text("x\n")
        assert self._run(tmp_path).returncode == 1

    def test_token_name_fails(self, tmp_path):
        (tmp_path / "opt").mkdir()
        (tmp_path / "opt/a.py").write_text("os.environ['STICKLINK_LAB_PROVISION_TOKEN']\n")
        r = self._run(tmp_path)
        assert r.returncode == 1 and "opt/a.py" in r.stderr.replace("\\", "/")

    def test_token_value_fails_without_printing_it(self, tmp_path):
        tree = tmp_path / "tree"
        (tree / "usr").mkdir(parents=True)
        (tree / "usr/blob").write_bytes(b"\x00\x01prefix" + self.TOKEN.encode() + b"suffix\x02")
        tokfile = tmp_path / "tok"
        tokfile.write_text(self.TOKEN + "\r\n")
        r = self._run(tree, {"STICKLINK_LAB_TOKEN_CHECK_FILE": str(tokfile).replace("\\", "/")})
        assert r.returncode == 1
        assert self.TOKEN not in r.stdout + r.stderr
        assert "usr/blob" in r.stderr.replace("\\", "/")

    def test_token_value_absent_passes(self, tmp_path):
        tree = tmp_path / "tree"
        tree.mkdir()
        (tree / "f").write_text("nothing here\n")
        tokfile = tmp_path / "tok"
        tokfile.write_text(self.TOKEN)
        assert self._run(tree, {"STICKLINK_LAB_TOKEN_CHECK_FILE": str(tokfile).replace("\\", "/")}).returncode == 0


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_kiosk_enrollment_screen():
    p = subprocess.run(["node", str(ROOT / "tests" / "sticklink_enroll_ui.test.js")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "sticklink_enroll_ui ok" in p.stdout
