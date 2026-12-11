"""ISS-264: offline-safe A0 docker run defaults."""
from pathlib import Path

AGENT_SH = Path(__file__).resolve().parents[1] / "overlay" / "usr" / "local" / "bin" / "stickllm-agent"


def test_offline_env_and_local_log_driver_and_loopback_publish():
    src = AGENT_SH.read_text(encoding="utf-8")
    assert 'HF_HUB_OFFLINE="${STICKLLM_HF_OFFLINE:-1}"' in src
    assert "TRANSFORMERS_OFFLINE=" in src
    assert "HF_DATASETS_OFFLINE=" in src
    assert "HF_HUB_ETAG_TIMEOUT=5" in src
    assert "HF_HUB_DOWNLOAD_TIMEOUT=10" in src
    assert "LITELLM_LOCAL_MODEL_COST_MAP=True" in src
    assert "--log-driver local" in src
    assert "HF_HOME=/a0/cache/hf" in src
    assert "SENTENCE_TRANSFORMERS_HOME=/a0/cache/st" in src
    assert "-v \"${ADDON}/cache/hf:/a0/cache/hf\"" in src or "-v ${ADDON}/cache/hf:/a0/cache/hf" in src
    # Only loopback publish for A0 UI.
    assert "-p 127.0.0.1:5099:5099" in src
    # No bare -p without 127.0.0.1 for 5099.
    for line in src.splitlines():
        if "-p " in line and "5099" in line:
            assert "127.0.0.1" in line
