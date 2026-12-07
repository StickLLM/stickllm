"""v0.8.15: A0 keys never on plain DATA (ISS-172), no A0 at boot (ISS-170),
never mkfs an existing DATA (ISS-171)."""
from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay" / "usr" / "local" / "bin"
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
AGENT_SH = BIN / "stickllm-agent"
USB_CLAIM = BIN / "stickllm-usb-claim"
JOURNAL = BIN / "stickllm-journal-persist"
UNIT = ROOT / "overlay" / "etc" / "systemd" / "system" / "stickllm-agent.service"
HOOK = ROOT / "live-build" / "hooks" / "normal" / "0100-stickllm-setup.hook.chroot"


def _agent_mod():
    sys.path.insert(0, str(LIB))
    spec = importlib.util.spec_from_file_location("stickllm_agent_t0815", LIB / "stickllm_agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_bash() -> str | None:
    for cand in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash")):
        if cand and Path(cand).is_file() and "WindowsApps" not in cand:
            return cand
    return None


def test_usb_claim_never_mkfs_existing_data_iss171():
    text = USB_CLAIM.read_text(encoding="utf-8")
    body = text.split("mount_existing_data() {", 1)[1].split("\n}\n", 1)[0]
    assert "mkfs" not in re.sub(r"(?m)^\s*#.*$", "", body)
    assert "soft_exit" in body and "not reformatting" in body
    assert "ISS-171" in body
    # the only mkfs left builds a brand-new partition
    assert text.count("mkfs.ext4 -F -L") == 1


def test_agent_zero_not_started_at_boot_iss170():
    unit = UNIT.read_text(encoding="utf-8")
    assert "[Install]" not in unit and "WantedBy=" not in re.sub(r"(?m)^#.*$", "", unit)
    assert "ExecStart=/usr/local/bin/stickllm-agent run" in unit
    hook = HOOK.read_text(encoding="utf-8")
    assert "systemctl enable stickllm-agent.service" not in hook
    assert "systemctl disable stickllm-agent.service" in hook
    vault = (BIN / "stickllm-vault").read_text(encoding="utf-8")
    body = vault.split("start_agent_addon()", 1)[1].split("stop_vault_addons()", 1)[0]
    assert "stickllm-agent start" in body, "unlock must still start A0"


def test_a0_container_keeps_keys_off_plain_data_iss172():
    src = AGENT_SH.read_text(encoding="utf-8")
    run = src.split("a0_docker_run() {", 1)[1].split("\n  }\n", 1)[0]
    assert "--log-driver none" in run, "docker json/local logs live on plain DATA"
    assert "--log-driver local" not in run
    for needle in (
        '-v "${PORTABLE}/.env:/a0/usr/.env"',
        '-v "${PORTABLE}/settings.json:/a0/usr/settings.json"',
        '-v "${ADDON}/state:/a0/usr"',
        "--tmpfs /tmp:",
    ):
        assert needle in run
    assert not re.search(r"-e\s+\"?[A-Z_]*(API_KEY|TOKEN|SECRET)", run), "keys must not go in docker -e"
    assert src.index("scrub-secrets") < src.index("a0_docker_run() {")
    assert not re.search(r"docker\w*\s+logs\b", src)


def test_scrub_unencrypted_agent_secrets_iss172(tmp_path: Path):
    mod = _agent_mod()
    layer = tmp_path / "stickllm-docker" / "overlay2" / "abc" / "diff" / "a0"
    (layer / "usr").mkdir(parents=True)
    (layer / "tmp").mkdir()
    (layer / "usr" / ".env").write_text("API_KEY_OPENAI=sk-test-1234567890abcdef\n")
    (layer / "usr" / "secrets.env").write_text("X=1\n")
    (layer / "tmp" / "settings.json").write_text('{"api_key":"z"}')
    keep = layer / "plugins" / "_model_config" / "api" / "api_keys.py"
    keep.parent.mkdir(parents=True)
    keep.write_text("# code, not a secret\n")
    models = tmp_path / "models" / "m.gguf"
    models.parent.mkdir()
    models.write_text("weights")
    legacy = tmp_path / "agent-zero"
    legacy.mkdir()
    (legacy / ".env").write_text("HF_TOKEN=hf_abcdefghijklmnopqrstuvwxyz\n")

    removed = mod.scrub_unencrypted_agent_secrets(tmp_path)
    assert sorted(removed) == sorted(
        [
            str(Path("stickllm-docker/overlay2/abc/diff/a0/usr/.env")),
            str(Path("stickllm-docker/overlay2/abc/diff/a0/usr/secrets.env")),
            str(Path("stickllm-docker/overlay2/abc/diff/a0/tmp/settings.json")),
            str(Path("agent-zero/.env")),
        ]
    )
    assert keep.is_file() and models.is_file()
    assert mod.scrub_unencrypted_agent_secrets(tmp_path) == []


def test_scrub_is_noop_without_data(tmp_path: Path):
    assert _agent_mod().scrub_unencrypted_agent_secrets(tmp_path / "missing") == []


def test_journal_redacts_api_keys_and_tokens_iss172(tmp_path: Path):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash not available on this host")
    sample = tmp_path / "in.txt"
    sample.write_text(
        "a api_key=sk-abcdefghijklmnopqrstuv end\n"
        "API_KEY_OPENAI=hunter2secretvalue\n"
        '{"api_key": "abc123SECRETxyz", "model": "m"}\n'
        "Authorization: Bearer abcdefghijklmnop1234\n"
        "hf_abcdefghijklmnopqrstuvwxyz1234 leaked\n"
        "HF_TOKEN='tok123456' ok\n"
        "wifi ssid nink connected\n",
        encoding="utf-8",
    )
    script = tmp_path / "r.sh"
    func = JOURNAL.read_text(encoding="utf-8").split("redact() {", 1)[1].split("\n}\n", 1)[0]
    script.write_text("redact() {" + func + "\n}\nredact < in.txt\n", encoding="utf-8", newline="\n")
    out = subprocess.run([bash, "r.sh"], cwd=tmp_path, capture_output=True, text=True).stdout
    for secret in ("sk-abcdefghijklmnopqrstuv", "hunter2secretvalue", "abc123SECRETxyz", "abcdefghijklmnop1234",
                   "hf_abcdefghijklmnopqrstuvwxyz1234", "tok123456"):
        assert secret not in out
    assert "wifi ssid nink connected" in out
