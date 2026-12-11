"""ISS-300 / CHAN1: lab / production update channel picker.

The updater only ever writes one of two fixed manifest URLs (or removes the
override); release builds refuse lab unless booted in test mode; the kiosk
reaches it through a fixed systemd unit, never through sudo or a free-form URL.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

import stickllm_updater as U  # noqa: E402

GATEWAY = (ROOT / "overlay/usr/local/bin/stickllm-gateway").read_text(encoding="utf-8")
BOOTSTRAP = (ROOT / "overlay/usr/local/bin/stickllm-ssh-bootstrap").read_text(encoding="utf-8")
UNIT = (ROOT / "overlay/etc/systemd/system/stickllm-updater-channel@.service").read_text(encoding="utf-8")
APP = (ROOT / "overlay/opt/stickllm/ui/app.js").read_text(encoding="utf-8")
HTML = (ROOT / "overlay/opt/stickllm/ui/index.html").read_text(encoding="utf-8")


@pytest.fixture
def stick(tmp_path, monkeypatch):
    monkeypatch.delenv("STICKLLM_UPDATE_URL", raising=False)
    monkeypatch.setattr(U, "URL_OVERRIDE_PATH", tmp_path / "data" / "stickllm" / "update-url")
    monkeypatch.setattr(U, "UPDATE_CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(U, "BUILD_KIND_PATH", tmp_path / "build-kind")
    monkeypatch.setattr(U, "CMDLINE_PATH", tmp_path / "cmdline")
    monkeypatch.setattr(U, "CHANNEL", "stable")
    (tmp_path / "cmdline").write_text("boot=live stickllm.layout=ab\n", encoding="utf-8")

    def kind(k: str) -> None:
        (tmp_path / "build-kind").write_text(k + "\n", encoding="utf-8")

    return kind


def test_default_is_stable(stick):
    stick("release")
    info = U.channel_info()
    assert info["channel"] == "stable"
    assert info["url"] == U.CHANNEL_URLS["stable"]
    assert info["override"] is False


def test_lab_build_switches_to_lab_and_back(stick):
    stick("lab")
    info = U.set_channel("lab")
    assert info["channel"] == "lab"
    assert U.URL_OVERRIDE_PATH.read_text(encoding="utf-8") == U.CHANNEL_URLS["lab"] + "\n"
    assert not U.URL_OVERRIDE_PATH.with_name("update-url.tmp").exists()
    info = U.set_channel("stable")
    assert info["channel"] == "stable"
    assert not U.URL_OVERRIDE_PATH.exists()


def test_release_build_refuses_lab_without_test_mode(stick):
    stick("release")
    with pytest.raises(U.UpdateError, match="lab channel"):
        U.set_channel("lab")
    assert not U.URL_OVERRIDE_PATH.exists()
    assert U.channel_info()["lab_allowed"] is False


def test_release_build_allows_lab_on_test_mode_boot(stick):
    stick("release")
    assert U.set_channel("lab", cmdline="boot=live stickllm.ssh stickllm.layout=ab")["channel"] == "lab"


def test_missing_kind_marker_counts_as_release(stick):
    with pytest.raises(U.UpdateError):
        U.set_channel("lab")


def test_custom_override_reported_not_rewritten(stick):
    stick("lab")
    U.URL_OVERRIDE_PATH.parent.mkdir(parents=True)
    U.URL_OVERRIDE_PATH.write_text("http://127.0.0.1:8099/v1/lab/manifest.json\n", encoding="utf-8")
    info = U.channel_info()
    assert info["channel"] == "custom"
    assert info["override"] is True


@pytest.mark.parametrize(
    "args",
    [
        ["set-url"],
        ["set-url", "--channel"],
        ["set-url", "--channel", "beta"],
        ["set-url", "--channel", "https://evil.example/manifest.json"],
        ["set-url", "https://evil.example/manifest.json"],
        ["set-url", "--url", "https://evil.example/manifest.json"],
        ["set-url", "--default", "--channel", "lab"],
        ["set-url", "--channel", "lab", "extra"],
    ],
)
def test_cli_refuses_anything_but_the_fixed_forms(stick, args, capsys):
    stick("lab")
    assert U.main(["stickllm-updater", *args]) == 2
    assert not U.URL_OVERRIDE_PATH.exists()
    assert "usage" in capsys.readouterr().err


def test_cli_set_url_default_removes_override(stick, capsys):
    stick("lab")
    assert U.main(["stickllm-updater", "set-url", "--channel", "lab"]) == 0
    assert U.URL_OVERRIDE_PATH.exists()
    assert U.main(["stickllm-updater", "set-url", "--default"]) == 0
    assert not U.URL_OVERRIDE_PATH.exists()
    assert U.main(["stickllm-updater", "channel"]) == 0
    assert '"channel": "stable"' in capsys.readouterr().out.strip().splitlines()[-1]


def test_cli_lab_on_release_build_fails_nonzero(stick, capsys):
    stick("release")
    assert U.main(["stickllm-updater", "set-url", "--channel", "lab"]) == 1
    assert not U.URL_OVERRIDE_PATH.exists()


def test_unit_runs_only_the_fixed_command():
    assert "ExecStart=/usr/local/bin/stickllm-updater set-url --channel %i\n" in UNIT
    assert "Type=oneshot" in UNIT


def test_testmode_sudo_lists_exact_commands_no_wildcards():
    line = next(l for l in BOOTSTRAP.splitlines() if l.startswith("Cmnd_Alias STICKLLM_TESTMODE"))
    for cmd in (
        "/usr/local/bin/stickllm-updater channel",
        "/usr/local/bin/stickllm-updater set-url --default",
        "/usr/local/bin/stickllm-updater set-url --channel lab",
        "/usr/local/bin/stickllm-updater set-url --channel stable",
    ):
        assert cmd in line
    assert "*" not in line
    assert "stickllm-updater set-url," not in line
    assert not re.search(r"stickllm-updater set-url\s*$", line)


def test_gateway_post_is_kiosk_only_and_fixed():
    i = GATEWAY.index('if path == "/api/update/channel":\n            if (\n')
    block = GATEWAY[i : i + 900]
    for gate in ("ab_layout_active()", "self._is_loopback()", "not self._is_sticklink_proxy()", "stickllm_ui_client(self.headers)"):
        assert gate in block
    assert 'name not in ("lab", "stable")' in block
    fn = GATEWAY[GATEWAY.index("def set_update_channel") :][:900]
    assert 'f"stickllm-updater-channel@{name}.service"' in fn
    assert '"sudo"' not in fn


def test_gateway_post_does_not_read_body_twice():
    i = GATEWAY.index('if path == "/api/update/channel":\n            if (\n')
    assert "rfile.read" not in GATEWAY[i : i + 900]


def test_settings_picker_confirms_lab():
    assert 'id="updChannel"' in HTML and 'value="lab"' in HTML and 'value="stable"' in HTML
    assert "window.confirm(" in APP[APP.index("function chanPaint") :][:3000]
    assert '"/api/update/channel"' in APP
