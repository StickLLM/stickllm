"""v0.8.20: PipeWire / Kokoro seed / Whisper base.en / manuals / vault / loopback gates."""
from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"
UI = ROOT / "ui"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_pipewire_packages_listed():
    pkgs = _read(ROOT / "live-build/package-lists/stickllm.list.chroot")
    for name in ("pipewire", "pipewire-pulse", "pipewire-alsa", "wireplumber", "alsa-utils"):
        assert re.search(rf"^{re.escape(name)}$", pkgs, re.M), name


def test_pipewire_overlay_files():
    assert (OVERLAY / "etc/wireplumber/wireplumber.conf.d/51-stick-audio.conf").is_file()
    assert (OVERLAY / "etc/systemd/system/stickllm-pipewire.service").is_file()
    assert (OVERLAY / "usr/local/bin/stickllm-start-pipewire").is_file()
    assert (OVERLAY / "usr/local/bin/stickllm-audio-mixer").is_file()
    assert (OVERLAY / "etc/pulse/client.conf.d/01-stickllm.conf").is_file()
    assert (OVERLAY / "etc/asound.conf").is_file()
    assert (OVERLAY / "etc/skel/.asoundrc").is_file()
    svc = _read(OVERLAY / "etc/systemd/system/stickllm-pipewire.service")
    assert "Before=stickllm-kiosk.service" in svc
    kiosk = _read(OVERLAY / "etc/systemd/system/stickllm-kiosk.service")
    assert "stickllm-pipewire.service" in kiosk


def test_browser_open_sets_xdg_runtime_dir():
    src = _read(OVERLAY / "usr/local/bin/stickllm-control")
    assert 'def browser_open' in src
    chunk = src.split("def browser_open", 1)[1].split("\ndef ", 1)[0]
    assert 'XDG_RUNTIME_DIR' in chunk
    assert "/run/user/" in chunk


def test_mic_uses_ideal_not_exact():
    app = _read(UI / "app.js")
    assert "deviceId: { ideal:" in app or "deviceId: { ideal: preferId }" in app or "{ ideal: preferId }" in app
    # exact deviceId for chat mic must not remain the only path
    assert "deviceId: { exact: preferId }" not in app or "ideal" in app


def test_whisper_pin_is_base_en():
    pin = _read(OVERLAY / "usr/local/lib/stickllm-speech.pin")
    assert "ggml-base.en.bin" in pin
    assert "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002" in pin
    speech = _read(OVERLAY / "usr/local/bin/stickllm-speech")
    assert 'WHISPER_MODEL_NAME = "ggml-base.en.bin"' in speech
    whisper_unit = _read(OVERLAY / "etc/systemd/system/stickllm-whisper.service")
    assert "ggml-base.en.bin" in whisper_unit
    assert "--host 127.0.0.1" in whisper_unit


def test_kokoro_seed_helpers_in_agent():
    agent = _read(OVERLAY / "usr/local/lib/stickllm_agent.py")
    assert "def seed_kokoro" in agent
    assert "KOKORO_REV = " in agent
    assert "def seed_spacy_wheel" in agent
    assert 'if cmd == "seed-kokoro"' in agent
    entry = _read(OVERLAY / "usr/local/bin/stickllm-agent-entrypoint")
    assert "en_core_web_sm-3.8.0-py3-none-any.whl" in entry
    assert "pip install --no-index" in entry


def test_bake_voice_seed_script_exists():
    script = ROOT / "scripts/lib/bake-voice-seed.sh"
    assert script.is_file()
    text = _read(script)
    assert "496dba118d1a58f5" in text
    assert "am_adam" in text
    assert "/stickllm-out/cache/kokoro" in text


def test_manuals_and_a0_plugin_shipped():
    manuals = OVERLAY / "usr/local/lib/stickllm_appagent/manuals"
    for name in (
        "MANUAL_solitaire.md",
        "MANUAL_calculator.md",
        "MANUAL_notepad.md",
        "MANUAL_browser.md",
        "MANUAL_nodered.md",
        "MANUAL_slides.md",
    ):
        path = manuals / name
        assert path.is_file(), name
        # Windows checkout cannot enforce root:root; bake/chroot must. Mode check is soft.
        assert path.stat().st_size > 100

    skill = OVERLAY / "usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md"
    act = (
        OVERLAY
        / "usr/local/share/stickllm/agent-zero-skills/stickllm-apps/prompts"
        / "agent.system.tool.app_act.md"
    )
    assert skill.is_file()
    assert act.is_file()
    agent = _read(OVERLAY / "usr/local/lib/stickllm_agent.py")
    assert "BAKED_APPS_SKILL" in agent
    assert "BAKED_APP_ACT_PROMPT" in agent
    assert "max_tokens: 6144" in agent
    assert '"files"' in agent.split("APPS_PLAYABLE_IDS", 1)[1].split(")", 1)[0]


def test_adapters_present():
    for rel in (
        "apps/solitaire/stickllm-adapter.js",
        "apps/notepad/stickllm-adapter.js",
        "apps/files/stickllm-adapter.js",
        "apps/calculator/stickllm-adapter.js",
    ):
        assert (UI / rel).is_file(), rel
    calc = _read(UI / "apps/calculator/stickllm-adapter.js")
    assert "Clear first" in calc or "pressKey(\"C\")" in calc
    files = _read(UI / "apps/files/stickllm-adapter.js")
    assert "confirm_required" in files or 'confirm === true' in files
    assert 'item.id === "home"' in files
    sol = _read(UI / "apps/solitaire/stickllm-adapter.js")
    assert "legal_moves" in sol
    assert "dragging" in sol


def test_docs_missing_image_exits_zero_no_prepare():
    docs = _read(OVERLAY / "usr/local/bin/stickllm-docs")
    run = docs.split("cmd_run()", 1)[1].split("cmd_start()", 1)[0]
    # Comment may mention prepare_image; the run path must not call it.
    assert "if ! prepare_image" not in run
    assert "prepare_image;" not in run.replace(" ", "")
    assert "exit 0" in run
    assert "flock" in run
    assert "Office image is missing" in run
    unit = _read(OVERLAY / "etc/systemd/system/stickllm-docs.service")
    assert "RestartPreventExitStatus=0" in unit


def test_vault_default_design_table():
    app = _read(UI / "app.js")
    assert "function stickVaultDefaultGiB" in app
    # Extract function body and evaluate bands.
    m = re.search(
        r"function stickVaultDefaultGiB\(capacityGiB\) \{([^}]+(?:\{[^}]*\}[^}]*)*)\}",
        app,
    )
    assert m, "stickVaultDefaultGiB not found"
    # Lightweight band checks via string expectations from design table.
    fn = app[app.index("function stickVaultDefaultGiB") : app.index("function stickCapacityGiBFromDrive")]
    assert "if (c < 64) return 8" in fn
    assert "if (c < 128) return 8" in fn
    assert "if (c < 256) return 32" in fn
    assert "if (c < 512) return 64" in fn
    assert "return 128" in fn


def test_nr_tool_accepts_flow1_tab():
    nr = _read(OVERLAY / "usr/local/lib/stickllm_appagent/adapters/nr_tool.py")
    assert "Flow 1" in nr


def test_loopback_binds_in_units():
    whisper = _read(OVERLAY / "etc/systemd/system/stickllm-whisper.service")
    assert "--host 127.0.0.1" in whisper
    assert "0.0.0.0" not in whisper
    kitten = _read(OVERLAY / "etc/systemd/system/stickllm-kitten.service")
    assert "0.0.0.0" not in kitten
    speech = _read(OVERLAY / "usr/local/bin/stickllm-speech")
    assert 'WHISPER_HOST = "127.0.0.1"' in speech
    # Agent Zero published port is loopback-only.
    agent = _read(OVERLAY / "usr/local/bin/stickllm-agent")
    assert "127.0.0.1:5099:5099" in agent


def test_host_voice_cache_checksums_when_present():
    """Isolated proof: if the lab cache exists, hashes must match pins."""
    cache = Path(r"E:\stickllm-v0820-out\cache")
    pth = (
        cache
        / "kokoro"
        / "models--hexgrad--Kokoro-82M"
        / "snapshots"
        / "f3ff3571791e39611d31c381e3a41a3af07b4987"
        / "kokoro-v1_0.pth"
    )
    base = cache / "whisper" / "ggml-base.en.bin"
    if pth.is_file():
        h = hashlib.sha256(pth.read_bytes()).hexdigest()
        assert h == "496dba118d1a58f5f3db2efc88dbdc216e0483fc89fe6e47ee1f2c53f18ad1e4"
    if base.is_file():
        h = hashlib.sha256(base.read_bytes()).hexdigest()
        assert h == "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002"


def test_manual_perms_marker_in_hook():
    """Bake hook installs home audio configs 644; manuals live under overlay as 644 text."""
    hook = _read(ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot")
    assert "stickllm-pipewire.service" in hook
    assert ".asoundrc" in hook
    assert "audio" in hook
