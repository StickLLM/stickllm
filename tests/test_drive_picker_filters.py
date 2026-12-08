"""Hide StickLLM A/B system partitions + drop stale host mounts from vault_devices."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "overlay/usr/local/bin/stickllm-vault"
APP = ROOT / "ui/app.js"


def test_list_devices_hides_system_and_drops_stale():
    s = VAULT.read_text(encoding="utf-8")
    assert "STICK_SYSTEM_LABELS" in s
    assert "STICKLLM-OSA" in s and "STICKLLM-OSB" in s
    assert "is_hidden_system_mount" in s
    assert "/var/lib/stickllm" in s
    assert "is_stale_source" in s
    assert '["umount", "-l"' in s
    assert "dropped_stale" in s
    assert "refusing StickLLM system partition" in s
    m = re.search(r"list_devices\(\) \{\n  python3 <<'PY'\n(.*?)PY\n\}", s, re.S)
    assert m, "list_devices python block missing"
    compile(m.group(1), "list_devices.py", "exec")


def test_ui_picker_also_filters_osa_osb_experimental():
    s = APP.read_text(encoding="utf-8")
    assert "STICKLLM-OS[AB]" in s
    assert 'norm.startsWith("/var/lib/stickllm")' in s
