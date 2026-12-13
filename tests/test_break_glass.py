"""ISS-318 / BG1: break-glass grant verify + allow-listed actions."""
from __future__ import annotations

import base64
import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIB))

import stickllm_break_glass as bg  # noqa: E402
import stickllm_ed25519 as ed  # noqa: E402

GOOD_PIN = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm-qwengine.pin"


@pytest.fixture
def env(tmp_path, monkeypatch):
    seed = os.urandom(32)
    pub = tmp_path / "update-pubkey.json"
    key_id = "test-2026-12"
    pub.write_text(
        json.dumps(
            {
                "alg": "ed25519",
                "key_id": key_id,
                "public_key": base64.b64encode(ed.public_key(seed)).decode(),
            }
        ),
        encoding="utf-8",
    )
    machine = tmp_path / "machine-id"
    machine.write_text("aabbccddeeff00112233445566778899\n", encoding="utf-8")
    kind = tmp_path / "build-kind"
    kind.write_text("lab\n", encoding="utf-8")
    ver = tmp_path / "stickllm.json"
    ver.write_text(json.dumps({"version": "0.8.28"}), encoding="utf-8")
    cmdline = tmp_path / "cmdline"
    cmdline.write_text("BOOT_IMAGE=/live/vmlinuz stickllm.ssh quiet\n", encoding="utf-8")
    flag = tmp_path / "break-glass-enabled"
    flag.write_text("", encoding="utf-8")
    used = tmp_path / "used"
    used.mkdir()
    log = tmp_path / "break-glass.log"
    root = tmp_path / "rootfs"
    (root / "usr" / "local" / "lib").mkdir(parents=True)
    (root / "var" / "lib" / "stickllm" / "hotfix-pin-bak").mkdir(parents=True)
    stage_dir = tmp_path / "stage"
    stage_dir.mkdir()
    stage_pin = stage_dir / "stickllm-qwengine.pin"

    monkeypatch.setattr(bg, "PUBKEY_PATH", pub)
    monkeypatch.setattr(bg, "MACHINE_ID_PATH", machine)
    monkeypatch.setattr(bg, "BUILD_KIND_PATH", kind)
    monkeypatch.setattr(bg, "VERSION_PATH", ver)
    monkeypatch.setattr(bg, "CMDLINE_PATH", cmdline)
    monkeypatch.setattr(bg, "ENABLE_FLAG_PATH", flag)
    monkeypatch.setattr(bg, "USED_DIR", used)
    monkeypatch.setattr(bg, "LOG_PATH", log)
    monkeypatch.setattr(bg, "PIN_STAGE", stage_pin)
    monkeypatch.setattr(bg, "PIN_BAK_ROOT", Path("/var/lib/stickllm/hotfix-pin-bak"))

    return {
        "seed": seed,
        "key_id": key_id,
        "stick_id": "aabbccddeeff00112233445566778899",
        "tmp": tmp_path,
        "root": root,
        "stage_pin": stage_pin,
        "used": used,
        "flag": flag,
        "kind": kind,
        "cmdline": cmdline,
        "pub": pub,
    }


def _token(env, *, action="install_allowlisted_file", args=None, **kw):
    payload = bg.build_payload(
        key_id=kw.get("key_id", env["key_id"]),
        stick_id=kw.get("stick_id", env["stick_id"]),
        version=kw.get("version", "0.8.28"),
        build_kind=kw.get("build_kind", "lab"),
        action=action,
        args=args if args is not None else {"path": str(bg.PIN_DEST)},
        nonce=kw.get("nonce"),
        issued_at=kw.get("issued_at"),
        ttl_seconds=kw.get("ttl_seconds", 600),
    )
    if "expires_at" in kw:
        payload["expires_at"] = kw["expires_at"]
    seed = kw.get("seed", env["seed"])
    return bg.sign_payload(payload, seed)


def test_expiry_rejected(env):
    doc = _token(env, issued_at=time.time() - 1200, ttl_seconds=60)
    with pytest.raises(bg.BreakGlassError, match="expired"):
        bg.verify_token(
            doc,
            stick_id=env["stick_id"],
            version="0.8.28",
            build_kind="lab",
            pubkey_doc=bg.load_pubkey_doc(),
        )


def test_replay_rejected(env):
    doc = _token(env, nonce="0123456789abcdef0123456789abcdef")
    env["stage_pin"].write_bytes(GOOD_PIN.read_bytes())
    bg.redeem(json.dumps(doc), test_root=env["root"])
    with pytest.raises(bg.BreakGlassError, match="replay"):
        bg.redeem(json.dumps(doc), test_root=env["root"])


def test_wrong_stick_id(env):
    doc = _token(env, stick_id="00000000000000000000000000000000")
    with pytest.raises(bg.BreakGlassError, match="stick_id"):
        bg.verify_token(
            doc,
            stick_id=env["stick_id"],
            version="0.8.28",
            build_kind="lab",
            pubkey_doc=bg.load_pubkey_doc(),
        )


def test_wrong_version(env):
    doc = _token(env, version="0.8.27")
    with pytest.raises(bg.BreakGlassError, match="version"):
        bg.verify_token(
            doc,
            stick_id=env["stick_id"],
            version="0.8.28",
            build_kind="lab",
            pubkey_doc=bg.load_pubkey_doc(),
        )


def test_wrong_build_kind(env):
    doc = _token(env, build_kind="release")
    with pytest.raises(bg.BreakGlassError, match="build_kind"):
        bg.verify_token(
            doc,
            stick_id=env["stick_id"],
            version="0.8.28",
            build_kind="lab",
            pubkey_doc=bg.load_pubkey_doc(),
        )


def test_bad_signature(env):
    doc = _token(env, seed=os.urandom(32))
    with pytest.raises(bg.BreakGlassError, match="signature"):
        bg.verify_token(
            doc,
            stick_id=env["stick_id"],
            version="0.8.28",
            build_kind="lab",
            pubkey_doc=bg.load_pubkey_doc(),
        )


def test_non_allowlisted_action(env):
    with pytest.raises(bg.BreakGlassError, match="allow-listed"):
        bg.build_payload(
            key_id=env["key_id"],
            stick_id=env["stick_id"],
            version="0.8.28",
            build_kind="lab",
            action="bash_c",
            args={"cmd": "id"},
        )


def test_non_allowlisted_path(env):
    doc = _token(env, args={"path": "/etc/passwd"})
    env["stage_pin"].write_bytes(GOOD_PIN.read_bytes())
    payload = bg.verify_token(
        doc,
        stick_id=env["stick_id"],
        version="0.8.28",
        build_kind="lab",
        pubkey_doc=bg.load_pubkey_doc(),
    )
    with pytest.raises(bg.BreakGlassError, match="not allow-listed"):
        bg.perform_action(payload, test_root=env["root"])


def test_release_disabled_without_flag(env):
    env["kind"].write_text("release\n", encoding="utf-8")
    env["flag"].unlink()
    env["cmdline"].write_text("BOOT_IMAGE=/live/vmlinuz quiet\n", encoding="utf-8")
    assert not bg.is_enabled(build_kind="release")
    doc = _token(env, build_kind="release")
    with pytest.raises(bg.BreakGlassError, match="disabled"):
        bg.redeem(json.dumps(doc), test_root=env["root"])


def test_release_enabled_with_flag(env):
    env["kind"].write_text("release\n", encoding="utf-8")
    env["flag"].write_text("", encoding="utf-8")
    env["cmdline"].write_text("BOOT_IMAGE=/live/vmlinuz quiet\n", encoding="utf-8")
    assert bg.is_enabled(build_kind="release")


def test_release_enabled_with_cmdline(env):
    env["kind"].write_text("release\n", encoding="utf-8")
    env["flag"].unlink()
    env["cmdline"].write_text("BOOT_IMAGE=/live/vmlinuz stickllm.breakglass=1\n", encoding="utf-8")
    assert bg.is_enabled(build_kind="release")


def test_lab_enabled_with_flag(env):
    env["cmdline"].write_text("BOOT_IMAGE=/live/vmlinuz quiet\n", encoding="utf-8")
    assert env["flag"].is_file()
    assert bg.is_enabled(build_kind="lab")


def test_lab_enabled_with_ssh_cmdline_without_flag(env):
    env["flag"].unlink()
    env["cmdline"].write_text("BOOT_IMAGE=/live/vmlinuz stickllm.ssh\n", encoding="utf-8")
    assert bg.is_enabled(build_kind="lab")
    # release must not treat stickllm.ssh as enablement
    assert not bg.is_enabled(build_kind="release", cmdline=env["cmdline"].read_text())


def test_good_pin_install_action(env):
    good = GOOD_PIN.read_bytes()
    assert good.startswith(b"# Stick")
    env["stage_pin"].write_bytes(good)
    prior = b"# prior\n[engine]\nid = qwengine\n"
    dest = env["root"] / "usr" / "local" / "lib" / "stickllm-qwengine.pin"
    dest.write_bytes(prior)
    doc = _token(env)
    result = bg.redeem(json.dumps(doc), test_root=env["root"])
    assert "installed" in result
    assert "rollback: cp -a" in result
    assert dest.read_bytes() == good
    baks = list((env["root"] / "var" / "lib" / "stickllm" / "hotfix-pin-bak").glob("*/stickllm-qwengine.pin"))
    assert baks and baks[0].read_bytes() == prior


def test_root_shell_ttl_capped_by_token(env):
    doc = _token(
        env,
        action="root_shell_boxed",
        args={"ttl_seconds": 800},
        ttl_seconds=60,
    )
    payload = bg.verify_token(
        doc,
        stick_id=env["stick_id"],
        version="0.8.28",
        build_kind="lab",
        pubkey_doc=bg.load_pubkey_doc(),
    )
    # remaining ~60; request 800 → refuse
    with pytest.raises(bg.BreakGlassError, match="remaining token TTL"):
        bg.perform_action(payload, runner=lambda *a, **k: type("R", (), {"returncode": 0})())


def test_root_shell_max_900(env):
    with pytest.raises(bg.BreakGlassError, match="max is 900"):
        bg.root_shell_boxed({"ttl_seconds": 901}, remaining_ttl=900)


def test_signer_script_key_guard(tmp_path):
    seed = os.urandom(32)
    other = os.urandom(32)
    seed_path = tmp_path / "seed.bin"
    seed_path.write_bytes(seed)
    pub = tmp_path / "pub.json"
    pub.write_text(
        json.dumps(
            {
                "alg": "ed25519",
                "key_id": "lab-test",
                "public_key": base64.b64encode(ed.public_key(other)).decode(),
            }
        ),
        encoding="utf-8",
    )
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "sign_break_glass", ROOT / "scripts" / "sign-break-glass.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rc = mod.main(
        [
            "--seed-file",
            str(seed_path),
            "--pubkey",
            str(pub),
            "--stick-id",
            "aa",
            "--version",
            "0.8.28",
            "--build-kind",
            "lab",
            "--action",
            "install_allowlisted_file",
            "--arg",
            "path=/usr/local/lib/stickllm-qwengine.pin",
        ]
    )
    assert rc == 1


def test_sign_break_glass_refuses_shell_ttl_above_token_ttl(tmp_path):
    """Lab pain: args.ttl_seconds > --ttl must fail at sign time, not on stick."""
    import base64
    import importlib.util

    seed = os.urandom(32)
    seed_path = tmp_path / "seed.bin"
    seed_path.write_bytes(seed)
    pub = tmp_path / "update-pubkey.json"
    pub.write_text(
        json.dumps(
            {
                "alg": "ed25519",
                "key_id": "lab-test",
                "public_key": base64.b64encode(ed.public_key(seed)).decode(),
            }
        ),
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location(
        "sign_break_glass_ttl", ROOT / "scripts" / "sign-break-glass.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = tmp_path / "grant.json"
    rc = mod.main(
        [
            "--seed-file",
            str(seed_path),
            "--pubkey",
            str(pub),
            "--stick-id",
            "aa" * 16,
            "--version",
            "0.8.29",
            "--build-kind",
            "lab",
            "--action",
            "root_shell_boxed",
            "--ttl",
            "300",
            "--arg",
            "ttl_seconds=900",
            "--out",
            str(out),
        ]
    )
    assert rc == 1
    assert not out.exists()


def test_sign_break_glass_defaults_shell_ttl(tmp_path):
    import base64
    import importlib.util

    seed = os.urandom(32)
    seed_path = tmp_path / "seed.bin"
    seed_path.write_bytes(seed)
    pub = tmp_path / "update-pubkey.json"
    pub.write_text(
        json.dumps(
            {
                "alg": "ed25519",
                "key_id": "lab-test",
                "public_key": base64.b64encode(ed.public_key(seed)).decode(),
            }
        ),
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location(
        "sign_break_glass_default", ROOT / "scripts" / "sign-break-glass.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = tmp_path / "grant.json"
    rc = mod.main(
        [
            "--seed-file",
            str(seed_path),
            "--pubkey",
            str(pub),
            "--stick-id",
            "bb" * 16,
            "--version",
            "0.8.29",
            "--build-kind",
            "lab",
            "--action",
            "root_shell_boxed",
            "--ttl",
            "900",
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["payload"]["args"]["ttl_seconds"] == 300


def test_docker_build_writes_lab_flag_only():
    text = (ROOT / "scripts" / "lib" / "docker-build-live.sh").read_text(encoding="utf-8")
    assert "break-glass-enabled" in text
    assert 'KIND" == "release"' in text or "KIND\" == \"release\"" in text
    # Lab creates the flag; release removes it.
    assert ": > config/includes.chroot/etc/stickllm/break-glass-enabled" in text
    assert "rm -f config/includes.chroot/etc/stickllm/break-glass-enabled" in text


def test_helper_source_requires_root_and_shows_stick_id():
    text = (ROOT / "overlay" / "usr" / "local" / "sbin" / "stickllm-break-glass").read_text(
        encoding="utf-8"
    )
    assert "must run as root" in text
    assert "--stick-id" in text
    assert "stickllm-break-glass-v1" in text or "TOKEN_KIND" in (
        ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_break_glass.py"
    ).read_text(encoding="utf-8")


def test_lab_testmode_sudoers_allows_break_glass_helper_only():
    """ISS-322 / BG2: lab SSH can sudo -n the helper; not hotfix/ALL; release never writes the file."""
    from test_testmode_livepatch_sudo import _render_runtime_sudoers, _sudo_decision

    files = _render_runtime_sudoers()
    body = files["stickllm-testmode"]
    rules = "\n".join(ln for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith("#"))
    assert "/usr/local/sbin/stickllm-break-glass" in rules
    assert "stickllm-hotfix" not in rules
    assert "NOPASSWD: ALL" not in rules
    assert "*" not in rules
    # Bare helper path in sudoers → any args (redeem …) are NOPASSWD.
    assert (
        _sudo_decision(files, "stickllm-test", "/usr/local/sbin/stickllm-break-glass redeem /tmp/grant.json")
        == "NOPASSWD"
    )
    assert _sudo_decision(files, "stickllm-test", "/usr/local/sbin/stickllm-break-glass --stick-id") == "NOPASSWD"
    assert _sudo_decision(files, "stickllm-test", "/usr/local/bin/stickllm-hotfix") is None
    # Release path removes testmode sudoers (same bootstrap; no stickllm.ssh → file not installed).
    boot = (ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-ssh-bootstrap").read_text(encoding="utf-8")
    prod = boot.split("release-no-maintenance-ssh", 1)[1].split("ssh-keygen", 1)[0]
    assert "/etc/sudoers.d/stickllm-testmode" in prod
