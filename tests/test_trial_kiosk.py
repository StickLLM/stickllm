"""Verified-email 30-day trial (ISS-162): signed lab contract, crash-safe replay, privacy, endpoint config.

Offline: a loopback HTTP server stands in for the StickLink trial service (`/v1/trial/{start,verify,replace,replay}`
as specified in internal/lab-endpoint.md) and checks every signature the way the service does.
"""
from __future__ import annotations

import base64
import http.server
import importlib
import importlib.machinery
import importlib.util
import json
import secrets
import shutil
import socket
import sys
import threading
import time as real_time
import types
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "overlay/usr/local/bin/stickllm-sticklink-ensure-identity"
GATEWAY = ROOT / "overlay/usr/local/bin/stickllm-gateway"
LIB = ROOT / "overlay/usr/local/lib"
sys.path.insert(0, str(LIB))
import stickllm_sticklink_endpoint as endpoint  # noqa: E402

EMAIL = "Pat.Tester@Example.COM"
EMAIL_LOWER = EMAIL.lower()
HINT = "p***@example.com"
OTP = "493017"
DOMAINS = {
    "start": "sl1/trial-start/v1",
    "verify": "sl1/trial-verify/v1",
    "replace": "sl1/trial-replace/v1",
    "replay": "sl1/trial-replay/v1",
}
SIGNED_FIELDS = {
    "start": ["email"],
    "verify": ["challenge_id", "code", "idempotency_key"],
    "replace": ["recovery_token", "idempotency_key"],
    "replay": ["idempotency_key"],
}


def _load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class TrialSim:
    """The lab trial service: signed requests, 6-digit code, 5 attempts per email across resends,
    idempotent verify/replace, replay, single active device per trial."""

    def __init__(self):
        self.now = 1830000000
        self.requests: list[tuple[str, dict]] = []
        self.script: list = []
        self.accounts: dict[str, dict] = {}
        self.challenges: dict[str, dict] = {}
        self.attempts: dict[str, int] = {}
        self.results: dict[str, dict] = {}
        self.recoveries: dict[str, dict] = {}
        self.disabled: set[str] = set()
        self.replace_cap = False
        self.replace_cooldown = 0
        self.code = OTP
        self._n = 0
        sim = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                kind = self.path.rsplit("/", 1)[-1]
                sim.requests.append((kind, body))
                item = sim.script.pop(0) if sim.script else None
                if item in ("drop", "drop_after"):
                    if item == "drop_after":
                        sim.handle(kind, body)
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                status, doc, headers = item if item else sim.handle(kind, body)
                raw = json.dumps(doc).encode() if doc is not None else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def of(self, kind):
        return [b for k, b in self.requests if k == kind]

    def _id(self, prefix):
        self._n += 1
        return f"{prefix}{self._n:020d}"

    def handle(self, kind: str, b: dict):
        if b.get("v") != 1:
            return 400, {"ok": False, "error": "bad_request"}, {}
        signed = "\n".join([b["ak"]] + [str(b[k]) for k in SIGNED_FIELDS[kind]] + [str(b["ts"])])
        if kind == "start":
            signed = "\n".join([b["ak"], b["email"].strip().lower(), str(b["ts"])])
        msg = DOMAINS[kind].encode() + b"\x00" + signed.encode()
        try:
            Ed25519PublicKey.from_public_bytes(_unb64u(b["ak"])).verify(_unb64u(b["sig"]), msg)
        except Exception:
            return 401, {"ok": False, "error": "bad_sig"}, {}
        if abs(int(b["ts"]) - self.now) > 300:
            return 400, {"ok": False, "error": "clock_skew", "now": self.now}, {}
        return getattr(self, f"do_{kind}")(b)

    def do_start(self, b):
        email = b["email"].strip().lower()
        if "@" not in email:
            return 400, {"ok": False, "error": "bad_email"}, {}
        cid = self._id("CH")
        self.challenges = {k: v for k, v in self.challenges.items() if v["email"] != email}
        self.challenges[cid] = {"email": email, "ak": b["ak"], "used": False}
        return 200, {"ok": True, "challenge_id": cid, "expires_in": 600, "resend_after": 60}, {}

    def _activation(self, acct, status, extra=None):
        doc = {"ok": True, "status": status, "kind": "stick", "dev": acct["dev"], "home": acct["home"], "ak": acct["ak"],
               "cls": "stick", "ent_until": acct["ent_until"], "trial": True,
               "caps": {"bytes_day": 250 * 2**20, "bytes_total": 2 * 2**30}}
        doc.update(extra or {})
        return doc

    def do_verify(self, b):
        key = b["idempotency_key"]
        if key in self.results:
            r = self.results[key]
            if r["ak"] != b["ak"]:
                return 409, {"ok": False, "error": "idempotency_conflict"}, {}
            return 200, dict(r["doc"], committed=True, replayed=True), {}
        ch = self.challenges.get(b["challenge_id"])
        if not ch or ch["ak"] != b["ak"]:
            return 410, {"ok": False, "error": "code_expired"}, {}
        if ch["used"]:
            return 409, {"ok": False, "error": "challenge_used"}, {}
        email = ch["email"]
        if self.attempts.get(email, 0) >= 5:
            return 410, {"ok": False, "error": "code_locked"}, {}
        if b["code"] != self.code:
            self.attempts[email] = self.attempts.get(email, 0) + 1
            if self.attempts[email] >= 5:
                return 410, {"ok": False, "error": "code_locked"}, {}
            return 403, {"ok": False, "error": "bad_code", "attempts_remaining": 5 - self.attempts[email]}, {}
        acct = self.accounts.get(email)
        if acct and acct["ent_until"] <= self.now:
            return 410, {"ok": False, "error": "trial_expired", "ent_until": acct["ent_until"]}, {}
        if acct and acct["ak"] != b["ak"]:
            token = secrets.token_urlsafe(24)
            self.recoveries[token] = {"email": email, "used": False, "ak": b["ak"], "until": self.now + 600}
            doc = {"ok": True, "status": "replacement_required", "recovery_token": token, "recovery_expires_in": 600,
                   "ent_until": acct["ent_until"], "trial": True, "active_device_created": self.now - 86400}
            ch["used"] = True
            self.results[key] = {"ak": b["ak"], "doc": doc}
            return 200, doc, {}
        ch["used"] = True
        if not acct:
            acct = {"ak": b["ak"], "dev": "DEVAAAAAAAAAAAAAAAAAAA", "home": "HOMEAAAAAAAAAAAAAAAAAA", "ent_until": self.now + 30 * 86400}
            self.accounts[email] = acct
        doc = self._activation(acct, "activated")
        self.results[key] = {"ak": b["ak"], "doc": doc}
        return 200, doc, {}

    def do_replace(self, b):
        key = b["idempotency_key"]
        if key in self.results:
            r = self.results[key]
            if r["ak"] != b["ak"]:
                return 409, {"ok": False, "error": "idempotency_conflict"}, {}
            return 200, dict(r["doc"], committed=True, replayed=True), {}
        rec = self.recoveries.get(b["recovery_token"])
        if not rec or rec["ak"] != b["ak"]:
            return 403, {"ok": False, "error": "bad_recovery_token"}, {}
        if rec["used"]:
            return 409, {"ok": False, "error": "recovery_used"}, {}
        if self.now > rec["until"]:
            return 410, {"ok": False, "error": "recovery_expired"}, {}
        if self.replace_cap:
            return 429, {"ok": False, "error": "replace_cap_reached", "support_recovery": True}, {}
        if self.replace_cooldown:
            return 429, {"ok": False, "error": "replace_cooldown", "retry_after": self.replace_cooldown}, {}
        acct = self.accounts[rec["email"]]
        self.disabled.add(acct["ak"])
        acct.update(ak=b["ak"], dev="DEVBBBBBBBBBBBBBBBBBBB", home="HOMEBBBBBBBBBBBBBBBBBB")
        rec["used"] = True
        doc = self._activation(acct, "replaced")
        self.results[key] = {"ak": b["ak"], "doc": doc}
        return 200, doc, {}

    def do_replay(self, b):
        r = self.results.get(b["idempotency_key"])
        if not r:
            return 200, {"ok": True, "committed": False}, {}
        if r["ak"] != b["ak"]:
            return 409, {"ok": False, "error": "idempotency_conflict"}, {}
        if r["ak"] in self.disabled:
            return 410, {"ok": False, "error": "key_replaced"}, {}
        if r["doc"].get("recovery_token"):
            return 200, {"ok": True, "committed": True, "status": "replacement_required", "recovery_token": r["doc"]["recovery_token"],
                         "recovery_expires_in": 600, "ent_until": r["doc"]["ent_until"]}, {}
        return 200, dict(r["doc"], committed=True, replayed=True), {}


@pytest.fixture
def sim(monkeypatch):
    s = TrialSim()
    monkeypatch.setenv("STICKLINK_SIGNALLING_BASE", s.base)
    yield s
    s.close()


@pytest.fixture
def ident(tmp_path, monkeypatch, sim):
    mod = _load(SCRIPT, f"ensure_identity_trial_{tmp_path.name}")
    root = tmp_path / "sticklink"
    run = tmp_path / "run"
    monkeypatch.setattr(mod, "ROOT", root)
    monkeypatch.setattr(mod, "STATUS_PATH", run / "sticklink-enroll.json")
    monkeypatch.setattr(mod, "CHALLENGE_PATH", run / "sticklink-trial-challenge.json")
    monkeypatch.setattr(mod, "RECOVERY_PATH", run / "sticklink-trial-recovery.json")
    monkeypatch.setattr(mod, "TRIAL_EXPIRED_FLAG", run / "sticklink-trial.json")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(mod, "PERSIST_WAIT_SEC", 0.0)
    monkeypatch.setattr(mod, "PERSIST_ROOT", tmp_path / "data" / "sticklink-identity")
    monkeypatch.setenv("STICKLINK_PERSIST_ROOT", str(tmp_path / "data" / "sticklink-identity"))
    sleeps: list[float] = []
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(time=lambda: sim.now, sleep=sleeps.append, monotonic=real_time.monotonic))
    mod.sleeps = sleeps
    mod.state = lambda: json.loads(mod.STATUS_PATH.read_text(encoding="utf-8"))
    mod.tmp = tmp_path
    return mod


def start_and_verify(ident, code=OTP):
    assert ident.trial_start(EMAIL)["ok"]
    return ident.trial_verify(code)


def all_text(*dirs: Path) -> str:
    out = []
    for d in dirs:
        if d.exists():
            for p in d.rglob("*"):
                if p.is_file():
                    out.append(p.read_bytes().decode("utf-8", "replace"))
    return "\n".join(out)


class TestSignedRequests:
    def test_start_is_signed_over_lowercased_email(self, ident, sim):
        res = ident.trial_start("  " + EMAIL + " ")
        assert res["ok"] and res["state"] == "code_sent"
        assert res["email_hint"] == HINT and res["expires_in"] == 600 and res["resend_after"] == 60
        (body,) = sim.of("start")
        assert body["v"] == 1 and body["email"] == EMAIL_LOWER and set(body) >= {"ak", "ts", "sig"}
        st = ident.state()
        assert st["state"] == "trial_code_sent" and st["email_hint"] == HINT
        assert st["expires_at"] == sim.now + 600 and st["resend_at"] == sim.now + 60

    def test_every_call_uses_its_own_domain(self, ident, sim):
        start_and_verify(ident)
        assert [k for k, _ in sim.requests] == ["start", "verify"]  # signature checked by the sim (bad_sig would fail)

    def test_wrong_domain_is_rejected_by_the_service(self, ident, sim):
        ident.DOMAIN_VERIFY = DOMAINS["start"]
        ident.trial_start(EMAIL)
        res = ident.trial_verify(OTP)
        assert not res["ok"] and res["error"] != "code_invalid"

    def test_clock_skew_is_resigned_once_with_service_time(self, ident, sim, monkeypatch):
        monkeypatch.setattr(ident, "time", types.SimpleNamespace(time=lambda: sim.now + 4000, sleep=lambda s: None, monotonic=real_time.monotonic))
        res = ident.trial_start(EMAIL)
        assert res["ok"]
        assert len(sim.of("start")) == 2

    def test_invalid_email_never_leaves_the_stick(self, ident, sim):
        for bad in ("", "nope", "a b@c.de", "x@y", None, "a" * 300 + "@x.com"):
            assert ident.trial_start(bad) == {"ok": False, "error": "invalid_email"}
        assert sim.requests == []

    def test_malformed_otp_never_leaves_the_stick(self, ident, sim):
        ident.trial_start(EMAIL)
        for bad in ("", "12345", "1234567", "abcdef", None):
            assert ident.trial_verify(bad)["error"] == "code_invalid"
        assert sim.of("verify") == []

    def test_otp_may_be_typed_with_spaces_or_dashes(self, ident, sim):
        ident.trial_start(EMAIL)
        assert ident.trial_verify("493 017")["state"] == "enrolled"

    @pytest.mark.parametrize("status,doc,err", [
        (422, {"error": "email_undeliverable"}, "email_undeliverable"),
        (503, {"error": "email_delivery_failed"}, "email_delivery_failed"),
        (429, {"error": "rate_limited", "retry_after": 37}, "rate_limited"),
        (401, {"error": "bad_sig"}, "error"),
    ])
    def test_start_errors_map(self, ident, sim, status, doc, err):
        sim.script = [(status, dict(doc, ok=False), {})]
        res = ident.trial_start(EMAIL)
        assert res["error"] == err
        if err == "rate_limited":
            assert res["retry_after"] == 37

    def test_unreachable_service_is_reported_not_raised(self, ident, sim):
        sim.script = ["drop"]
        assert ident.trial_start(EMAIL)["error"] == "unreachable"


class TestCodeAttempts:
    def test_wrong_code_reports_remaining_attempts(self, ident, sim):
        ident.trial_start(EMAIL)
        res = ident.trial_verify("000000")
        assert res["error"] == "code_invalid" and res["attempts_remaining"] == 4
        assert ident.trial_verify("111111")["attempts_remaining"] == 3

    def test_attempts_are_enforced_across_resends(self, ident, sim):
        ident.trial_start(EMAIL)
        assert ident.trial_verify("000000")["attempts_remaining"] == 4
        assert ident.trial_start(EMAIL, resend=True)["resent"] is True
        assert ident.trial_verify("000000")["attempts_remaining"] == 3
        ident.trial_start(EMAIL, resend=True)
        ident.trial_verify("000000")
        ident.trial_start(EMAIL, resend=True)
        assert ident.trial_verify("000000")["attempts_remaining"] == 1
        ident.trial_start(EMAIL, resend=True)
        res = ident.trial_verify("000000")
        assert res["error"] == "code_locked"
        assert not ident.CHALLENGE_PATH.exists()
        res = ident.trial_verify(OTP)
        assert res["error"] == "code_expired"  # no challenge left locally; nothing reaches the service

    def test_correct_code_after_locked_stays_locked_server_side(self, ident, sim):
        ident.trial_start(EMAIL)
        for _ in range(5):
            ident.trial_verify("000000")
        ident.trial_start(EMAIL, resend=True)
        assert ident.trial_verify(OTP)["error"] == "code_locked"
        assert not (ident.ROOT / "device.ids.json").exists()

    def test_expired_or_used_code_asks_for_a_new_one(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = [(410, {"ok": False, "error": "code_expired"}, {})]
        assert ident.trial_verify(OTP)["error"] == "code_expired"
        assert not ident.CHALLENGE_PATH.exists()
        ident.trial_start(EMAIL, resend=True)
        sim.script = [(409, {"ok": False, "error": "challenge_used"}, {})]
        assert ident.trial_verify(OTP)["error"] == "code_expired"


class TestActivation:
    def test_first_activation_promotes_identity_and_clears_pending(self, ident, sim):
        res = start_and_verify(ident)
        assert res["ok"] and res["state"] == "enrolled" and res["status"] == "activated"
        ids = json.loads((ident.ROOT / "device.ids.json").read_text())
        assert ids["dev"] == "DEVAAAAAAAAAAAAAAAAAAA" and ids["home"] == "HOMEAAAAAAAAAAAAAAAAAA"
        assert (ident.ROOT / "device-auth-seed").is_file() and (ident.ROOT / "device-auth-pub").read_text().strip() == ids["ak"]
        info = json.loads((ident.ROOT / "trial.json").read_text())
        assert info["ent_until"] == sim.now + 30 * 86400 and info["caps"]["bytes_day"] == 250 * 2**20
        assert not (ident.ROOT / "device-auth-seed.pending").exists() and not (ident.ROOT / "pending-trial.json").exists()
        assert not ident.CHALLENGE_PATH.exists()
        assert ident.state()["state"] == "enrolled"

    def test_verify_body_has_challenge_code_and_idempotency_key(self, ident, sim):
        start_and_verify(ident)
        (v,) = sim.of("verify")
        assert v["code"] == OTP and v["challenge_id"].startswith("CH") and 16 <= len(v["idempotency_key"]) <= 128
        assert v["ak"] == json.loads((ident.ROOT / "device.ids.json").read_text())["ak"]

    def test_activation_is_mirrored_to_the_data_partition(self, ident, sim):
        start_and_verify(ident)
        names = {p.name for p in ident.PERSIST_ROOT.iterdir()}
        assert names == {"device-auth-seed", "device-auth-pub", "device.ids.json", "DEVAAAAAAAAAAAAAAAAAAA.ids.json", "trial.json"}

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
    def test_mirror_and_pending_files_are_private(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop"]
        ident.trial_verify(OTP)
        for p in (ident.ROOT / "pending-trial.json", ident.ROOT / "device-auth-seed.pending", ident.PERSIST_ROOT / "pending-trial.json"):
            assert (p.stat().st_mode & 0o777) == 0o600
        assert (ident.PERSIST_ROOT.stat().st_mode & 0o777) == 0o700

    def test_expired_trial_is_final(self, ident, sim):
        sim.accounts[EMAIL_LOWER] = {"ak": "other", "dev": "D", "home": "H", "ent_until": sim.now - 10}
        res = start_and_verify(ident)
        assert res["error"] == "trial_expired"
        assert ident.state()["state"] == "trial_expired"
        assert not (ident.ROOT / "device-auth-seed.pending").exists()

    @pytest.mark.parametrize("status,doc,state", [
        (403, {"error": "account_suspended"}, "trial_blocked"),
        (403, {"error": "device_disabled"}, "trial_blocked"),
    ])
    def test_blocked_is_final(self, ident, sim, status, doc, state):
        ident.trial_start(EMAIL)
        sim.script = [(status, dict(doc, ok=False), {})]
        res = ident.trial_verify(OTP)
        assert res["error"] == "trial_blocked" and ident.state()["state"] == state

    def test_ak_in_use_gets_a_new_key_next_time(self, ident, sim):
        ident.trial_start(EMAIL)
        old = (ident.ROOT / "device-auth-seed.pending").read_text()
        sim.script = [(409, {"ok": False, "error": "ak_in_use"}, {})]
        assert ident.trial_verify(OTP)["error"] == "retry"
        assert not (ident.ROOT / "device-auth-seed.pending").exists() or (ident.ROOT / "device-auth-seed.pending").read_text() != old

    def test_a_started_trial_is_refused_on_an_enrolled_stick(self, ident, sim):
        start_and_verify(ident)
        n = len(sim.requests)
        assert ident.trial_start(EMAIL)["error"] == "already_enrolled"
        assert len(sim.requests) == n

    def test_cancel_clears_the_session(self, ident, sim):
        ident.trial_start(EMAIL)
        assert ident.trial_cancel()["state"] == "needs_enrollment"
        assert not ident.CHALLENGE_PATH.exists() and not (ident.ROOT / "device-auth-seed.pending").exists()
        assert ident.state()["state"] == "needs_enrollment"


class TestLostReplyReplay:
    def test_reply_lost_after_the_service_committed(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop_after"]
        res = ident.trial_verify(OTP)
        assert res["error"] == "pending_retry" and ident.state()["state"] == "trial_pending_retry"
        pending = json.loads((ident.ROOT / "pending-trial.json").read_text())
        assert pending["mode"] == "activate" and pending["email_hint"] == HINT and pending["v"] == 1
        assert (ident.PERSIST_ROOT / "pending-trial.json").is_file() and (ident.PERSIST_ROOT / "device-auth-seed.pending").is_file()
        assert ident.main() == 0
        assert ident.state()["state"] == "enrolled"
        assert (ident.ROOT / "device.ids.json").is_file()
        assert len(sim.of("replay")) == 1
        assert sim.of("replay")[0]["idempotency_key"] == pending["idempotency_key"]
        assert len([a for a in sim.accounts.values()]) == 1
        assert not (ident.ROOT / "pending-trial.json").exists() and not (ident.PERSIST_ROOT / "pending-trial.json").exists()

    def test_reply_lost_before_the_service_saw_it(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop"]
        assert ident.trial_verify(OTP)["error"] == "pending_retry"
        assert ident.main() == 0
        st = ident.state()
        assert st["state"] == "trial_code_sent" and not (ident.ROOT / "pending-trial.json").exists()
        assert sim.accounts == {}
        assert ident.trial_verify(OTP)["state"] == "enrolled"

    def test_retrying_verify_resolves_the_pending_request_first(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop_after"]
        ident.trial_verify(OTP)
        res = ident.trial_verify(OTP)
        assert res["state"] == "enrolled"
        assert len(sim.of("verify")) == 1 and len(sim.of("replay")) == 1

    def test_unreachable_service_keeps_pending_for_the_next_boot(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop_after", "drop"]
        ident.trial_verify(OTP)
        assert ident.main() == 1
        assert (ident.ROOT / "pending-trial.json").is_file() and ident.state()["state"] == "trial_pending_retry"
        assert ident.main() == 0 and ident.state()["state"] == "enrolled"

    def test_power_loss_between_verify_and_save_recovers_from_the_data_partition(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop_after"]
        ident.trial_verify(OTP)
        shutil.rmtree(ident.ROOT)
        shutil.rmtree(ident.STATUS_PATH.parent)
        assert ident.main() == 0
        assert ident.state()["state"] == "enrolled"
        assert (ident.ROOT / "device.ids.json").is_file()
        assert sim.accounts[EMAIL_LOWER]["ak"] == json.loads((ident.ROOT / "device.ids.json").read_text())["ak"]

    def test_boot_without_pending_sends_nothing(self, ident, sim):
        assert ident.main() == 0
        assert sim.requests == [] and ident.state()["state"] == "needs_enrollment"

    def test_replay_for_a_replaced_key_clears_pending_and_says_so(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop_after"]
        ident.trial_verify(OTP)
        sim.disabled.add(json.loads((ident.ROOT / "pending-trial.json").read_text())["ak"])
        assert ident.main() == 0
        assert ident.state()["state"] == "trial_key_replaced"
        assert not (ident.ROOT / "pending-trial.json").exists() and not (ident.PERSIST_ROOT / "pending-trial.json").exists()
        assert not (ident.ROOT / "device.ids.json").exists()

    def test_replay_with_a_foreign_key_is_dropped(self, ident, sim):
        ident.trial_start(EMAIL)
        sim.script = ["drop_after"]
        ident.trial_verify(OTP)
        sim.results[json.loads((ident.ROOT / "pending-trial.json").read_text())["idempotency_key"]]["ak"] = "someone-else"
        assert ident.main() == 0
        assert not (ident.ROOT / "device.ids.json").exists()
        assert not (ident.ROOT / "pending-trial.json").exists()


class TestReplacement:
    def _other_device(self, sim, ent=None):
        sim.accounts[EMAIL_LOWER] = {"ak": "oldkey", "dev": "DEVOLDOLDOLDOLDOLDOLD", "home": "HOMEOLDOLDOLDOLDOLDOL",
                                     "ent_until": ent or sim.now + 12 * 86400}

    def test_active_trial_elsewhere_requires_confirmation(self, ident, sim):
        self._other_device(sim)
        res = start_and_verify(ident)
        assert res["ok"] and res["state"] == "replace_required"
        assert res["recovery_expires_at"] == sim.now + 600 and res["ent_until"] == sim.accounts[EMAIL_LOWER]["ent_until"]
        assert sim.accounts[EMAIL_LOWER]["ak"] == "oldkey" and not sim.disabled, "old device stays active until the move is confirmed"
        assert not (ident.ROOT / "device.ids.json").exists()
        st = ident.state()
        assert st["state"] == "trial_replace_required" and st["recovery_expires_at"] == sim.now + 600
        assert "recovery_token" not in json.dumps(st)

    def test_confirming_moves_the_trial_and_keeps_the_original_expiry(self, ident, sim):
        self._other_device(sim)
        start_and_verify(ident)
        res = ident.trial_replace()
        assert res["state"] == "enrolled" and res["replaced"] is True
        assert res["ent_until"] == sim.accounts[EMAIL_LOWER]["ent_until"] == sim.now + 12 * 86400
        assert "oldkey" in sim.disabled
        info = json.loads((ident.ROOT / "trial.json").read_text())
        assert info["replaced"] is True and info["ent_until"] == sim.now + 12 * 86400
        assert not ident.RECOVERY_PATH.exists()
        (r,) = sim.of("replace")
        assert 16 <= len(r["idempotency_key"]) <= 128 and r["recovery_token"]

    def test_replace_reply_lost_is_replayed(self, ident, sim):
        self._other_device(sim)
        start_and_verify(ident)
        sim.script = ["drop_after"]
        assert ident.trial_replace()["error"] == "pending_retry"
        assert json.loads((ident.ROOT / "pending-trial.json").read_text())["mode"] == "replace"
        assert ident.main() == 0 and ident.state()["state"] == "enrolled"
        assert len(sim.of("replace")) == 1

    def test_confirmation_window_expires(self, ident, sim):
        self._other_device(sim)
        start_and_verify(ident)
        sim.now += 601
        res = ident.trial_replace()
        assert res["error"] == "recovery_expired" and sim.of("replace") == []
        assert ident.state()["state"] == "needs_enrollment" and not ident.RECOVERY_PATH.exists()

    def test_rolling_cap_shows_support_recovery(self, ident, sim):
        self._other_device(sim)
        start_and_verify(ident)
        sim.replace_cap = True
        res = ident.trial_replace()
        assert res["error"] == "replace_cap_reached" and res["support_recovery"] is True
        st = ident.state()
        assert st["state"] == "trial_support"
        assert not (ident.ROOT / "device.ids.json").exists()

    def test_cooldown_reports_how_long_to_wait(self, ident, sim):
        self._other_device(sim)
        start_and_verify(ident)
        sim.replace_cooldown = 90
        res = ident.trial_replace()
        assert res["error"] == "replace_cooldown" and res["retry_after"] == 90

    def test_an_old_device_replaced_then_asks_with_its_key(self, ident, sim):
        self._other_device(sim)
        start_and_verify(ident)
        ident.trial_replace()
        assert sim.handle("replay", _signed(ident, "replay", {"idempotency_key": "x" * 20}))[1]["committed"] is False


def _signed(ident, kind, fields):
    seed = ident._load_or_create_pending_seed()
    ak = ident._public_key(seed)
    ts = ident.time.time()
    signed = "\n".join([ak] + [str(fields[k]) for k in SIGNED_FIELDS[kind]] + [str(ts)])
    return {"v": 1, "ak": ak, **fields, "ts": ts, "sig": ident._sign(seed, DOMAINS[kind], signed)}


class TestReflashRecovery:
    def test_same_email_new_key_after_a_wipe_moves_the_trial(self, ident, sim):
        start_and_verify(ident)
        first_expiry = sim.accounts[EMAIL_LOWER]["ent_until"]
        shutil.rmtree(ident.ROOT)
        shutil.rmtree(ident.PERSIST_ROOT)
        sim.now += 5 * 86400
        res = start_and_verify(ident)
        assert res["state"] == "replace_required" and res["ent_until"] == first_expiry
        assert ident.trial_replace()["ent_until"] == first_expiry

    def test_reset_replaced_requires_the_peer_flag(self, ident, sim):
        start_and_verify(ident)
        assert ident.trial_reset_replaced()["error"] == "not_replaced"
        assert (ident.ROOT / "device.ids.json").is_file()

    def test_reset_replaced_clears_the_dead_identity(self, ident, sim):
        start_and_verify(ident)
        ident.TRIAL_EXPIRED_FLAG.parent.mkdir(parents=True, exist_ok=True)
        ident.TRIAL_EXPIRED_FLAG.write_text(json.dumps({"state": "key_replaced"}))
        res = ident.trial_reset_replaced()
        assert res["state"] == "needs_enrollment"
        assert not (ident.ROOT / "device-auth-seed").exists() and not (ident.ROOT / "device.ids.json").exists()
        assert list(ident.PERSIST_ROOT.iterdir()) == []
        assert not ident.TRIAL_EXPIRED_FLAG.exists()
        assert ident.state()["state"] == "needs_enrollment"


class TestIdentityPersistence:
    def test_reboot_restores_identity_without_a_new_activation(self, ident, sim):
        start_and_verify(ident)
        seed = (ident.ROOT / "device-auth-seed").read_bytes()
        until = json.loads((ident.ROOT / "trial.json").read_text())["ent_until"]
        shutil.rmtree(ident.ROOT)
        ident.STATUS_PATH.unlink(missing_ok=True)
        n = len(sim.requests)
        assert ident.main() == 0
        assert len(sim.requests) == n
        assert (ident.ROOT / "device-auth-seed").read_bytes() == seed
        assert json.loads((ident.ROOT / "trial.json").read_text())["ent_until"] == until
        assert ident.state()["state"] == "enrolled"

    def test_no_data_partition_means_no_restore(self, ident, sim, tmp_path, monkeypatch):
        start_and_verify(ident)
        shutil.rmtree(ident.ROOT)
        monkeypatch.setattr(ident, "PERSIST_ROOT", tmp_path / "missing" / "sticklink-identity")
        monkeypatch.setenv("STICKLINK_PERSIST_ROOT", str(ident.PERSIST_ROOT))
        assert ident.main() == 0
        assert ident.state()["state"] == "needs_enrollment" and not (ident.ROOT / "device-auth-seed").exists()

    def test_incomplete_mirror_is_ignored(self, ident, sim):
        start_and_verify(ident)
        (ident.PERSIST_ROOT / "device.ids.json").write_text('{"dev": "x"}')
        shutil.rmtree(ident.ROOT)
        assert ident.main() == 0
        assert ident.state()["state"] == "needs_enrollment" and not (ident.ROOT / "device-auth-seed").exists()

    def test_in_place_upgrade_keeps_identity_and_pairing(self, ident, sim):
        start_and_verify(ident)
        before = {p.name: p.read_bytes() for p in ident.ROOT.iterdir() if p.is_file()}
        n = len(sim.requests)
        assert ident.main() == 0
        assert len(sim.requests) == n
        after = {p.name: p.read_bytes() for p in ident.ROOT.iterdir() if p.is_file()}
        for name in ("device-auth-seed", "device-auth-pub", "device.ids.json", "trial.json"):
            assert after[name] == before[name]

    def test_unprovisioned_stick_mirrors_nothing(self, ident):
        ident.ROOT.mkdir(parents=True)
        ident.persist_mirror_identity()
        assert not ident.PERSIST_ROOT.exists()


class TestPrivacy:
    def test_no_email_or_code_is_ever_written_or_printed(self, ident, sim, capsys):
        ident.trial_start(EMAIL)
        ident.trial_verify("718293")
        sim.script = ["drop_after"]
        ident.trial_verify(OTP)
        mid = all_text(ident.tmp)
        assert HINT in mid and EMAIL_LOWER not in mid and OTP not in mid
        ident.main()
        out = capsys.readouterr()
        seed = (ident.ROOT / "device-auth-seed").read_text().strip()
        disk = all_text(ident.tmp)
        for secret in (EMAIL, EMAIL_LOWER, "Pat.Tester", "pat.tester", "example.com", OTP, "718293"):
            if secret == "example.com":
                continue  # the masked hint legitimately carries the domain
            assert secret not in disk, secret
            assert secret not in out.out + out.err, secret
        assert seed not in out.out + out.err + ident.STATUS_PATH.read_text()

    def test_recovery_token_never_reaches_the_status_file(self, ident, sim, capsys):
        sim.accounts[EMAIL_LOWER] = {"ak": "oldkey", "dev": "D", "home": "H", "ent_until": sim.now + 86400}
        start_and_verify(ident)
        token = json.loads(ident.RECOVERY_PATH.read_text())["recovery_token"]
        out = capsys.readouterr()
        assert token not in ident.STATUS_PATH.read_text() and token not in out.out + out.err
        assert token not in all_text(ident.ROOT) + all_text(ident.PERSIST_ROOT)

    def test_serial_reading_is_gone(self):
        text = SCRIPT.read_text() + GATEWAY.read_text()
        assert not (LIB / "stickllm_boot_serial.py").exists()
        assert "boot_serial" not in text and "ID_SERIAL" not in text and "trial-request" not in text


class TestEndpointConfig:
    def test_default_is_production(self, tmp_path):
        env = {"STICKLINK_ENDPOINT_FILES": str(tmp_path / "none")}
        assert endpoint.base_url(env) == "https://link.stickllm.com"
        assert endpoint.is_production(env)
        assert endpoint.api_url("/v1/trial/start", env) == "https://link.stickllm.com/v1/trial/start"
        assert endpoint.ws_url(env) == "wss://link.stickllm.com/v1/ws"

    def test_config_file_selects_the_lab_worker(self, tmp_path):
        f = tmp_path / "sticklink-endpoint"
        f.write_text("# lab\n\nhttps://sticklink-signalling-lab.stickllm.workers.dev/some/path\n")
        env = {"STICKLINK_ENDPOINT_FILES": str(f)}
        assert endpoint.base_url(env) == "https://sticklink-signalling-lab.stickllm.workers.dev"
        assert not endpoint.is_production(env)
        assert endpoint.host_label(env) == "sticklink-signalling-lab.stickllm.workers.dev"
        assert endpoint.ws_url(env) == "wss://sticklink-signalling-lab.stickllm.workers.dev/v1/ws"
        assert endpoint.join_public_base(env) == "https://sticklink-signalling-lab.stickllm.workers.dev"

    def test_env_wins_over_files_and_files_are_tried_in_order(self, tmp_path):
        a, b = tmp_path / "a", tmp_path / "b"
        b.write_text("https://b.example.org\n")
        import os
        env = {"STICKLINK_ENDPOINT_FILES": os.pathsep.join([str(a), str(b)])}
        assert endpoint.base_url(env) == "https://b.example.org"
        a.write_text("https://a.example.org\n")
        assert endpoint.base_url(env) == "https://a.example.org"
        env["STICKLINK_SIGNALLING_BASE"] = "https://env.example.org"
        assert endpoint.base_url(env) == "https://env.example.org"
        del env["STICKLINK_SIGNALLING_BASE"]
        env["STICKLINK_API_BASE"] = "https://alias.example.org"
        assert endpoint.base_url(env) == "https://alias.example.org"

    @pytest.mark.parametrize("bad", ["http://link.example.org", "ftp://x.example.org", "https://u:p@x.example.org", "not a url", "https://", "javascript:alert(1)"])
    def test_invalid_values_fall_back_to_production(self, bad, tmp_path):
        assert endpoint.base_url({"STICKLINK_SIGNALLING_BASE": bad, "STICKLINK_ENDPOINT_FILES": str(tmp_path / "x")}) == "https://link.stickllm.com"

    def test_plain_http_is_allowed_for_loopback_only(self):
        assert endpoint.base_url({"STICKLINK_SIGNALLING_BASE": "http://127.0.0.1:8787"}) == "http://127.0.0.1:8787"
        assert endpoint.ws_url({"STICKLINK_SIGNALLING_BASE": "http://127.0.0.1:8787"}) == "ws://127.0.0.1:8787/v1/ws"

    def test_trial_calls_follow_the_configured_service(self, ident, sim, tmp_path, monkeypatch):
        other = TrialSim()
        try:
            monkeypatch.delenv("STICKLINK_SIGNALLING_BASE")
            f = tmp_path / "sticklink-endpoint"
            f.write_text(other.base + "\n")
            monkeypatch.setenv("STICKLINK_ENDPOINT_FILES", str(f))
            assert ident.trial_start(EMAIL)["ok"]
            assert len(other.of("start")) == 1 and sim.requests == []
            assert ident.state()["service"].startswith("127.0.0.1:")
        finally:
            other.close()

    def test_production_status_has_no_service_hint(self, ident, monkeypatch, tmp_path):
        monkeypatch.delenv("STICKLINK_SIGNALLING_BASE")
        monkeypatch.setenv("STICKLINK_ENDPOINT_FILES", str(tmp_path / "none"))
        ident.write_status("needs_enrollment")
        assert "service" not in ident.state()


@pytest.fixture
def gw(tmp_path, monkeypatch):
    mod = _load(GATEWAY, f"gw_trial_{tmp_path.name}")
    root = tmp_path / "sticklink"
    monkeypatch.setattr(mod, "STICKLINK_ROOT", root)
    monkeypatch.setattr(mod, "RUN_DIR", tmp_path / "run")
    monkeypatch.setattr(mod, "STICKLINK_ENROLL_STATUS", tmp_path / "run" / "sticklink-enroll.json")
    monkeypatch.setattr(mod, "STICKLINK_ENROLL_CODE_FILE", root / "enroll-code")
    monkeypatch.setattr(mod, "STICKLINK_TRIAL_PENDING_FILE", root / "pending-trial.json")
    monkeypatch.setattr(mod, "STICKLINK_TRIAL_INFO_FILE", root / "trial.json")
    monkeypatch.setattr(mod, "STICKLINK_TRIAL_EXPIRED_FLAG", tmp_path / "run" / "sticklink-trial.json")
    monkeypatch.setattr(mod, "_sticklink_identity_kick_at", -1e9)
    monkeypatch.setattr(mod, "_sticklink_trial_submits", [])
    monkeypatch.setenv("STICKLINK_ENDPOINT_FILES", str(tmp_path / "none"))
    monkeypatch.delenv("STICKLINK_SIGNALLING_BASE", raising=False)
    calls: list[dict] = []
    mod.calls = calls
    mod.reply = None

    class R:
        returncode = 0

        def __init__(self, out):
            self.stdout = out
            self.stderr = ""

    def fake_run(cmd, *a, **k):
        calls.append({"cmd": list(cmd), "input": k.get("input")})
        if cmd and cmd[0] == mod.STICKLINK_ENSURE_IDENTITY_BIN:
            if isinstance(mod.reply, Exception):
                raise mod.reply
            return R("noise\n" + json.dumps(mod.reply) + "\n")
        return R("")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    return mod


class TestGatewayTrial:
    def test_start_passes_the_email_on_stdin_only(self, gw):
        gw.reply = {"ok": True, "state": "code_sent", "email_hint": HINT, "expires_in": 600, "resend_after": 60}
        status, body = gw.sticklink_trial_action("start", {"email": EMAIL})
        assert status == 200 and body["email_hint"] == HINT
        (c,) = gw.calls
        assert c["cmd"][-1] == "--trial-start" and EMAIL not in " ".join(c["cmd"])
        assert json.loads(c["input"]) == {"email": EMAIL}

    def test_verify_passes_only_the_code(self, gw):
        gw.reply = {"ok": True, "state": "enrolled"}
        status, _ = gw.sticklink_trial_action("verify", {"code": OTP, "email": EMAIL})
        assert status == 200
        assert json.loads(gw.calls[0]["input"]) == {"code": OTP} and OTP not in " ".join(gw.calls[0]["cmd"])

    @pytest.mark.parametrize("res,status,keys", [
        ({"ok": False, "error": "code_invalid", "attempts_remaining": 3}, 422, {"attempts_remaining": 3}),
        ({"ok": False, "error": "code_locked"}, 410, {}),
        ({"ok": False, "error": "rate_limited", "retry_after": 41}, 429, {"retry_after": 41}),
        ({"ok": False, "error": "replace_cap_reached", "support_recovery": True}, 409, {"support_recovery": True}),
        ({"ok": False, "error": "replace_cooldown", "retry_after": 90}, 429, {"retry_after": 90}),
        ({"ok": False, "error": "recovery_expired"}, 410, {}),
        ({"ok": False, "error": "trial_expired", "ent_until": 5}, 410, {"ent_until": 5}),
        ({"ok": False, "error": "unreachable"}, 503, {}),
        ({"ok": False, "error": "something_new"}, 502, {}),
    ])
    def test_errors_map_to_http_with_kiosk_copy(self, gw, res, status, keys):
        gw.reply = res
        got, body = gw.sticklink_trial_action("verify", {"code": OTP})
        assert got == status and body["ok"] is False and body["message"]
        for k, v in keys.items():
            assert body[k] == v
        assert "recovery_token" not in body and "email" not in body

    def test_replace_required_is_a_success_response(self, gw):
        gw.reply = {"ok": True, "state": "replace_required", "recovery_expires_at": 1830000600, "ent_until": 1832592000}
        status, body = gw.sticklink_trial_action("verify", {"code": OTP})
        assert status == 200 and body["state"] == "replace_required" and "recovery_token" not in body

    def test_enrolled_stick_is_refused(self, gw):
        gw.STICKLINK_ROOT.mkdir(parents=True)
        (gw.STICKLINK_ROOT / "device-auth-seed").write_text("x")
        (gw.STICKLINK_ROOT / "device.ids.json").write_text("{}")
        status, body = gw.sticklink_trial_action("start", {"email": EMAIL})
        assert status == 409 and body["error"] == "already_enrolled" and gw.calls == []

    def test_unknown_action_and_spacing(self, gw):
        assert gw.sticklink_trial_action("serial", {})[0] == 404
        gw.reply = {"ok": True, "state": "code_sent"}
        assert gw.sticklink_trial_action("start", {"email": EMAIL})[0] == 200
        status, body = gw.sticklink_trial_action("resend", {"email": EMAIL})
        assert status == 429 and body["retry_after"] == 2

    def test_hourly_cap_on_code_emails(self, gw):
        gw.reply = {"ok": True, "state": "code_sent"}
        now = real_time.time()
        gw._sticklink_trial_submits[:] = [now - 3000 + i for i in range(20)]
        status, body = gw.sticklink_trial_action("start", {"email": EMAIL})
        assert status == 429 and body["error"] == "too_many_attempts" and body["retry_after"] > 0

    def test_verify_timeout_is_pending_retry_and_kicks_identity(self, gw):
        gw.reply = gw.subprocess.TimeoutExpired("x", 1)
        status, body = gw.sticklink_trial_action("verify", {"code": OTP})
        assert status == 202 and body["error"] == "pending_retry" and body["state"] == "trial_pending_retry"
        assert any("restart" in c["cmd"] for c in gw.calls)
        gw.reply = gw.subprocess.TimeoutExpired("x", 1)
        status, body = gw.sticklink_trial_action("start", {"email": EMAIL})
        assert status == 504 and body["error"] == "timeout"

    @pytest.mark.parametrize("state,terminal", [
        ("trial_expired", True), ("trial_blocked", True), ("trial_support", True),
        ("trial_key_replaced", False), ("trial_code_sent", False), ("trial_replace_required", False),
    ])
    def test_state_flags(self, gw, state, terminal):
        gw.STICKLINK_ENROLL_STATUS.parent.mkdir(parents=True, exist_ok=True)
        gw.STICKLINK_ENROLL_STATUS.write_text(json.dumps({"state": state, "at": 1}))
        st = gw.sticklink_enroll_state()
        assert st["state"] == state and st["needs_enrollment"] is True and st["trial_available"] is (not terminal)
        assert st["message"]

    def test_code_sent_state_carries_the_hint_and_deadlines(self, gw):
        gw.STICKLINK_ENROLL_STATUS.parent.mkdir(parents=True, exist_ok=True)
        gw.STICKLINK_ENROLL_STATUS.write_text(json.dumps({"state": "trial_code_sent", "email_hint": HINT, "expires_at": 9, "resend_at": 5, "at": 1}))
        st = gw.sticklink_enroll_state()
        assert (st["email_hint"], st["expires_at"], st["resend_at"]) == (HINT, 9, 5)
        pub = gw._sticklink_enroll_public()
        assert pub["email_hint"] == HINT and "at" not in pub

    def test_pending_activation_is_visible_to_the_kiosk(self, gw):
        gw.STICKLINK_ROOT.mkdir(parents=True)
        gw.STICKLINK_TRIAL_PENDING_FILE.write_text("{}")
        st = gw.sticklink_enroll_state()
        assert st["trial_pending"] is True and st["needs_enrollment"] is False
        gw.STICKLINK_ENROLL_STATUS.parent.mkdir(parents=True, exist_ok=True)
        gw.STICKLINK_ENROLL_STATUS.write_text(json.dumps({"state": "unreachable", "at": 1}))
        assert "internet" in gw.sticklink_enroll_state()["message"].lower() or "reconnecting" in gw.sticklink_enroll_state()["message"].lower()

    def test_runtime_flags_reach_the_kiosk(self, gw):
        gw.STICKLINK_ROOT.mkdir(parents=True)
        (gw.STICKLINK_ROOT / "device-auth-seed").write_text("x")
        (gw.STICKLINK_ROOT / "device.ids.json").write_text("{}")
        gw.STICKLINK_TRIAL_INFO_FILE.write_text(json.dumps({"ent_until": 1832592000, "replaced": True}))
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.parent.mkdir(parents=True, exist_ok=True)
        t = gw.sticklink_enroll_state()["trial"]
        assert t == {"ent_until": 1832592000, "replaced": True, "expired": False}
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.write_text(json.dumps({"state": "expired"}))
        assert gw.sticklink_enroll_state()["trial"]["expired"] is True
        future = int(real_time.time()) + 3600
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.write_text(json.dumps({"state": "relay_cap", "scope": "day", "resets_at": future}))
        assert gw.sticklink_enroll_state()["trial"]["relay_cap"] == {"scope": "day", "resets_at": future}
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.write_text(json.dumps({"state": "relay_cap", "scope": "total"}))
        assert gw.sticklink_enroll_state()["trial"]["relay_cap"] == {"scope": "total"}
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.write_text(json.dumps({"state": "relay_cap", "scope": "day", "resets_at": 10}))
        assert "relay_cap" not in gw.sticklink_enroll_state()["trial"], "an elapsed daily cap is not shown"
        gw.STICKLINK_TRIAL_EXPIRED_FLAG.write_text(json.dumps({"state": "key_replaced"}))
        assert gw.sticklink_enroll_state()["trial"]["key_replaced"] is True

    def test_lab_service_is_visible_to_the_kiosk(self, gw, monkeypatch):
        gw.STICKLINK_ENROLL_STATUS.parent.mkdir(parents=True, exist_ok=True)
        gw.STICKLINK_ENROLL_STATUS.write_text(json.dumps({"state": "needs_enrollment", "at": 1}))
        assert "service" not in gw.sticklink_enroll_state()
        monkeypatch.setenv("STICKLINK_SIGNALLING_BASE", "https://sticklink-signalling-lab.stickllm.workers.dev")
        assert gw.sticklink_enroll_state()["service"] == "sticklink-signalling-lab.stickllm.workers.dev"

    def test_typing_an_enrollment_code_still_works(self, gw, monkeypatch):
        monkeypatch.setattr(gw, "_sticklink_enroll_submits", [])
        status, body = gw.sticklink_submit_enroll_code("7K2M9-QX4TB-R8WZD")
        assert status == 202 and body["state"] == "enrolling"


class TestPeer:
    @pytest.fixture
    def peer(self, tmp_path, monkeypatch):
        pytest.importorskip("websockets")
        sys.path.insert(0, str(LIB))
        mod = importlib.import_module("sticklink.methodc_peer")
        monkeypatch.setattr(mod, "RUN", tmp_path / "run")
        monkeypatch.setattr(mod, "TRIAL_EXPIRED_FLAG", tmp_path / "run" / "sticklink-trial.json")
        return mod

    def test_recognises_the_close_codes(self, peer):
        assert peer.is_trial_expired(RuntimeError("err while waiting ready: {'t': 'err', 'code': 'trial_expired'}"))
        assert peer.is_trial_expired(Exception("received 4402 (private use) trial_expired"))
        assert not peer.is_trial_expired(Exception("mailbox 144021 closed"))
        assert peer.is_relay_cap(Exception("received 4413 (private use) relay_cap"))
        assert peer.is_relay_cap({"t": "err", "code": "relay_cap"})
        assert not peer.is_relay_cap(Exception("mailbox 144131 closed"))
        assert peer.is_key_replaced(Exception("received 4410 (private use) key_replaced"))
        assert not peer.is_key_replaced(Exception("mailbox 144101 closed"))

    def test_relay_cap_writes_a_flag_and_bounds_the_wait(self, peer):
        wait = peer.note_relay_cap("day", int(real_time.time()) + 7200)
        assert 60 <= wait <= peer.RELAY_CAP_RECHECK_MAX_SEC
        flag = peer.read_trial_flag()
        assert flag["state"] == "relay_cap" and flag["scope"] == "day"
        assert peer.note_relay_cap("total", None) == peer.RELAY_CAP_RECHECK_MAX_SEC
        assert peer.read_trial_flag()["scope"] == "total"

    def test_relay_cap_clears_only_after_the_reset(self, peer):
        peer.note_relay_cap("day", int(real_time.time()) + 3600)
        peer.clear_relay_cap_if_reset()
        assert peer.read_trial_flag()["state"] == "relay_cap"
        peer.note_relay_cap("day", int(real_time.time()) - 5)
        peer.clear_relay_cap_if_reset()
        assert peer.read_trial_flag() == {}

    def test_total_cap_is_never_cleared_by_the_clock(self, peer):
        peer.note_relay_cap("total", None)
        peer.clear_relay_cap_if_reset()
        assert peer.read_trial_flag()["scope"] == "total"

    def test_key_replaced_flags_for_the_kiosk(self, peer, monkeypatch):
        monkeypatch.setattr(peer, "clear_remint_req", lambda: None)
        monkeypatch.setattr(peer, "publish_remint_status", lambda *a, **k: None)
        peer.enter_key_replaced()
        assert peer.read_trial_flag()["state"] == "key_replaced"

    def test_endpoints_follow_the_configuration(self, peer, tmp_path, monkeypatch):
        monkeypatch.delenv("SL_WS", raising=False)
        monkeypatch.delenv("SL_JOIN_PUBLIC_BASE", raising=False)
        f = tmp_path / "ep"
        f.write_text("https://sticklink-signalling-lab.stickllm.workers.dev\n")
        monkeypatch.setenv("STICKLINK_ENDPOINT_FILES", str(f))
        monkeypatch.delenv("STICKLINK_SIGNALLING_BASE", raising=False)
        assert peer.resolve_endpoints() == ("wss://sticklink-signalling-lab.stickllm.workers.dev/v1/ws", "https://sticklink-signalling-lab.stickllm.workers.dev")
        f.unlink()
        assert peer.resolve_endpoints() == ("wss://link.stickllm.com/v1/ws", "https://link.stickllm.com")
        monkeypatch.setenv("SL_WS", "wss://override.example.org/v1/ws")
        assert peer.resolve_endpoints()[0] == "wss://override.example.org/v1/ws"
