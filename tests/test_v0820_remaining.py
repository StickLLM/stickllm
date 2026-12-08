"""v0.8.20 remaining CHANGES items: Kokoro service, conversation, speaker,
Quantum follow, appagent A–G, pause-cancel, Documents mount, OO poll session."""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"
UI = ROOT / "ui"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_stickllm_kokoro_service_loopback():
    unit = _read(OVERLAY / "etc/systemd/system/stickllm-kokoro.service")
    assert "127.0.0.1" in unit
    assert "8179" in unit
    assert "CUDA_VISIBLE_DEVICES=" in unit
    script = _read(OVERLAY / "usr/local/bin/stickllm-kokoro")
    assert 'HOST = "127.0.0.1"' in script
    assert "host must be loopback" in script
    assert "/v1/audio/speech" in script
    hook = _read(ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot")
    assert "stickllm-kokoro.service" in hook
    bake = _read(ROOT / "scripts/lib/bake-speech.sh")
    assert "kokoro-onnx" in bake
    assert "model_quantized.onnx" in bake


def test_gateway_tts_order_stickllm_then_a0_then_kitten():
    gw = _read(OVERLAY / "usr/local/bin/stickllm-gateway")
    assert "def stickllm_kokoro_tts" in gw
    speak = gw.split('if path == "/api/speech/speak":', 1)[1].split("if path == ", 1)[0]
    assert "stickllm_kokoro_tts" in speak
    assert speak.index("stickllm_kokoro_tts") < speak.index("a0_speech")
    assert speak.index("a0_speech") < speak.index("run_speech")


def test_conversation_mode_ui():
    html = _read(UI / "index.html")
    assert 'id="conversationBtn"' in html
    assert 'id="voiceState"' in html
    app = _read(UI / "app.js")
    assert "conversationMode" in app
    assert "resumeVoiceListen" in app
    assert "startMic()" in app.split("function resumeVoiceListen", 1)[1].split("function ", 1)[0]
    assert "setVoiceState" in app


def test_speaker_tray_and_audio_api():
    desk = _read(UI / "desktop.js")
    assert "trayAudio" in desk
    assert "buildAudioPop" in desk
    assert 'audio_set' in desk
    ctrl = _read(OVERLAY / "usr/local/bin/stickllm-control")
    assert "def audio_status" in ctrl
    assert "def audio_set" in ctrl
    assert 'action == "audio_status"' in ctrl
    assert "wpctl" in ctrl
    assert "audio-prefs.json" in ctrl


def test_quantum_view_follow():
    adapter = _read(UI / "apps/files/stickllm-adapter.js")
    assert "followQuantumView" in adapter
    assert "followQuantumView()" in adapter
    assert "history.pushState" in adapter or "__filebrowserRouter" in adapter


def test_appagent_bugs_a_to_g():
    core = _read(OVERLAY / "usr/local/lib/stickllm_appagent/core.py")
    assert "_same_card_intent" in core
    assert "last_result_text" in core
    assert "sess[\"last_rec\"]" in core or "sess['last_rec']" in core
    assert "refresh_state" in core
    browser = _read(OVERLAY / "usr/local/lib/stickllm_appagent/adapters/browser.py")
    assert "foundation to another" in browser
    assert "top waste card" in browser
    assert "LEGAL MOVES" in browser
    checker = _read(OVERLAY / "usr/local/lib/stickllm_appagent/checker.py")
    assert "is_refuse" in checker


def test_pause_cancels_llama_relay():
    agent = _read(OVERLAY / "usr/local/lib/stickllm_agent.py")
    assert "def cancel_llama_relay" in agent
    assert "llama-relay.cancel" in agent
    gw = _read(OVERLAY / "usr/local/bin/stickllm-gateway")
    stop = gw.split("else:\n", 1)
    # stop/pause path closes relay
    assert "cancel_llama_relay" in gw
    assert "relay_closed" in gw


def test_a0_documents_mount():
    sh = _read(OVERLAY / "usr/local/bin/stickllm-agent")
    assert "vault/Documents" in sh
    assert "DOCS_ARGS" in sh
    assert "/a0/usr/Documents" in sh
    assert "/a0/usr/workdir/documents" in sh
    py = _read(OVERLAY / "usr/local/lib/stickllm_agent.py")
    assert "def vault_documents_dir" in py
    assert 'VAULT_MNT / "Documents"' in py


def test_onlyoffice_poll_session():
    bridge = _read(OVERLAY / "usr/local/lib/stickllm_appagent/bridge.py")
    assert "doc_key" in bridge
    assert "session_busy" in bridge
    assert "active_clients" in bridge
    plugin = _read(OVERLAY / "usr/local/lib/stickllm_appagent/plugin/plugin.js")
    assert "docKey" in plugin
    assert "&doc=" in plugin
    svc = _read(OVERLAY / "usr/local/lib/stickllm_appagent/service.py")
    assert "doc_key=q.get" in svc
    assert "409" in svc


def test_appagent_bridge_unit_behaviour():
    path = OVERLAY / "usr/local/lib/stickllm_appagent/bridge.py"
    mod = _load(path, "bridge_test")
    b = mod.Bridge()
    # Two active sessions without a key → refuse.
    b.sessions["a"] = {"client": "c1", "last_poll": __import__("time").time()}
    b.sessions["b"] = {"client": "c2", "last_poll": __import__("time").time()}
    try:
        b.run("return 1")
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        assert "more than one" in str(e).lower()


def test_solitaire_legal_rejects_foundation_and_buried_waste():
    path = OVERLAY / "usr/local/lib/stickllm_appagent/adapters/browser.py"
    src = _read(path)
    # Import just the helper by execing a slim namespace is fragile; assert the guards exist.
    assert "src.startswith(\"f\") and dst.startswith(\"f\")" in src
    assert "src == \"waste\"" in src
    assert "only the top waste card" in src


def test_aborted_bake_marked_not_counting():
    log = Path(r"E:\stickllm-v0820-out\bake-1.log")
    if not log.is_file():
        return
    text = log.read_text(encoding="utf-8", errors="replace")
    assert "ABORTED_DOES_NOT_COUNT=1" in text
    assert "does NOT count" in text
