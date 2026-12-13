"""preflight-bake.sh is wired into build.sh and covers required cache paths."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_SH = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
PRE = (ROOT / "scripts" / "preflight-bake.sh").read_text(encoding="utf-8")


def test_preflight_script_exists_and_is_executable_text():
    assert (ROOT / "scripts" / "preflight-bake.sh").is_file()
    assert "PREFLIGHT" in PRE or "preflight-bake" in PRE
    assert "kokoro-onnx" in PRE
    assert "Spark-X2.6-4B-Q8_0.gguf" in PRE
    assert "stickllm-a0-seed-work" in PRE
    assert "LEGACY_SHA256" in PRE or "PIN_LEGACY_SHA256" in PRE or "LEGACY_SHA256" in PRE


def test_build_sh_calls_preflight_before_docker_gates():
    assert "preflight-bake.sh" in BUILD_SH
    assert "STICKLLM_PREFLIGHT_SKIP_GATES=1" in BUILD_SH
    assert "REFUSE: preflight-bake.sh failed" in BUILD_SH
    # Preflight must appear before the NVIDIA gate section.
    assert BUILD_SH.index("preflight-bake.sh") < BUILD_SH.index(
        "NVIDIA driver gate: live-build/nvidia-driver.pin"
    )


def test_preflight_mentions_last_found_hint():
    assert "last found" in PRE.lower() or "HINT_ROOTS" in PRE


def test_preflight_checks_data_flash_headroom():
    assert "Data flash budget" in PRE or "DATA−1 GiB" in PRE or "DATA-1 GiB" in PRE
    assert "staged_data_fits" in PRE or "data_flash_usable_bytes" in PRE


def test_preflight_sets_msys_no_pathconv_before_docker_gguf():
    # Git Bash path conversion false-fails the Docker Spark GGUF bind check.
    assert "MSYS_NO_PATHCONV" in PRE
    assert PRE.index("MSYS_NO_PATHCONV") < PRE.index("Docker bind-mount sees Spark GGUF")
