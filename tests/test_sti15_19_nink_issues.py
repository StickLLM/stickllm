"""STI-15..19 (ISS-119..123): LAN IP, Wi-Fi Enter, vault create timeouts, Strata hidden, HF token not echoed."""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay/usr/local/bin"
CTL = BIN / "stickllm-control"
APP = ROOT / "ui/app.js"
OV_APP = ROOT / "overlay/opt/stickllm/ui/app.js"
SYSLIB = ROOT / "overlay/usr/local/lib/stickllm_system.py"


def _load_ctl(name, monkeypatch=None):
    if "fcntl" not in sys.modules:
        fake = types.ModuleType("fcntl")
        fake.LOCK_EX = 2
        fake.LOCK_NB = 4
        fake.LOCK_UN = 8
        fake.flock = lambda *a, **k: None
        sys.modules["fcntl"] = fake
    loader = importlib.machinery.SourceFileLoader(name, str(CTL))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ctl():
    return _load_ctl("stickllm_control_sti15_19")


def _js_fn(src: str, start: str, end: str) -> str:
    return src[src.index(start):src.index(end, src.index(start))]


def _node(code: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    p = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


# --- STI-15 / ISS-119: Network never shows a Docker IP -------------------------

def test_lan_ip_fallbacks_do_not_use_hostname_dash_i():
    for name in ("stickllm-wifi-setup", "stickllm-status", "stickllm-bootstatus"):
        src = (BIN / name).read_text(encoding="utf-8")
        assert "hostname -I" not in src, name


def test_wifi_setup_and_status_fallbacks_prefer_physical_ifaces():
    for name in ("stickllm-wifi-setup", "stickllm-status"):
        src = (BIN / name).read_text(encoding="utf-8")
        assert "en|eth|em|wl|wlan" in src, name
        assert "169\\.254" in src, name


def test_bootstatus_route_fallback_skips_virtual_ifaces():
    src = (BIN / "stickllm-bootstatus").read_text(encoding="utf-8")
    for tok in ("docker", "veth", "br-", "virbr", "podman"):
        assert tok in src


def test_system_monitor_net_skip_covers_container_bridges():
    spec = importlib.util.spec_from_file_location("stickllm_system_sti15", SYSLIB)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in ("docker0", "veth1234", "br-abc123", "virbr0", "podman0", "cni0", "lxcbr0", "tailscale0", "lo"):
        assert name.startswith(mod._NET_SKIP), name
    for name in ("enp42s0", "eth0", "wlan0", "wlp3s0"):
        assert not name.startswith(mod._NET_SKIP), name


# --- STI-16 / ISS-120: Wi-Fi step advances without an extra Continue click -----

def test_wizard_wifi_join_auto_advances_and_does_not_rejoin():
    a = APP.read_text(encoding="utf-8")
    assert "joinedSsid" in a and "joinedPass" in a and "secureSsids" in a
    assert 'if (step === STEP_NET && nb && !nb.disabled) nb.click();' in a
    assert 'wiz.ssid === wiz.joinedSsid && wiz.wpass === wiz.joinedPass' in a
    assert 'wiz.secureSsids[typed]' in a


def test_overlay_app_js_mirrors_ui():
    assert APP.read_bytes() == OV_APP.read_bytes()


# --- STI-17 / ISS-121: vault creation cannot hang forever on a slow SSD --------

def test_vault_script_bounds_luks_mkfs_and_settings_helpers():
    src = (BIN / "stickllm-vault").read_text(encoding="utf-8")
    assert 'timeout "${STICKLLM_VAULT_LUKS_TIMEOUT:-600}" cryptsetup' in src
    assert "mkfs_timeout_secs()" in src
    assert 'timeout "$(mkfs_timeout_secs "$size_gb")"' in src
    assert "mkfs.ext4 timed out" in src
    assert "settings_timeout()" in src
    for sub in ("ensure-partition", "open-or-init", "write-computer"):
        assert f'settings_timeout "$helper" {sub}' in src, sub
    assert '"$helper" write-computer' not in src.replace('settings_timeout "$helper" write-computer', "")


def test_control_setup_uses_process_group_deadline():
    src = CTL.read_text(encoding="utf-8")
    assert "_run_vault_setup_bounded([script," in src
    assert "start_new_session=True" in src


def test_failed_setup_progress_is_terminal_error(ctl, tmp_path, monkeypatch):
    prog = tmp_path / "vault-setup-progress.json"
    prog.write_text(json.dumps({"active": True, "stage": "formatting", "blob": "/x/stickllm-vault.img"}), encoding="utf-8")
    monkeypatch.setattr(ctl, "VAULT_SETUP_PROGRESS_FILE", prog)
    ctl._mark_vault_setup_failed("timed out")
    doc = json.loads(prog.read_text(encoding="utf-8"))
    assert doc["active"] is False
    assert doc["stage"] == "error"
    assert doc["error"] == "timed out"
    assert ctl._vault_setup_progress()["active"] is False


def test_partial_blob_removed_only_for_in_flight_stages(ctl, tmp_path, monkeypatch):
    blob = tmp_path / "stickllm-vault.img"
    prog = tmp_path / "p.json"
    monkeypatch.setattr(ctl, "VAULT_SETUP_PROGRESS_FILE", prog)
    monkeypatch.setattr(ctl.subprocess, "run", lambda *a, **k: None)

    blob.write_bytes(b"x")
    prog.write_text(json.dumps({"stage": "formatting", "blob": str(blob)}), encoding="utf-8")
    ctl._cleanup_partial_vault_blob()
    assert not blob.exists()

    blob.write_bytes(b"x")
    prog.write_text(json.dumps({"stage": "done", "blob": str(blob)}), encoding="utf-8")
    ctl._cleanup_partial_vault_blob()
    assert blob.exists()


@pytest.mark.skipif(os.name == "nt", reason="process groups are POSIX")
def test_bounded_runner_kills_hung_child_and_reports_124(ctl, tmp_path, monkeypatch):
    prog = tmp_path / "p.json"
    prog.write_text(json.dumps({"active": True, "stage": "keys"}), encoding="utf-8")
    monkeypatch.setattr(ctl, "VAULT_SETUP_PROGRESS_FILE", prog)
    r = ctl._run_vault_setup_bounded([sys.executable, "-c", "import time; time.sleep(60)"], dict(os.environ), 1)
    assert r.returncode == 124
    assert "timed out" in r.stderr
    assert json.loads(prog.read_text(encoding="utf-8"))["stage"] == "error"


# --- STI-18 / ISS-122: Strata models never appear in the llama.cpp list --------

@pytest.mark.parametrize("path", [
    "/mnt/stickllm-data/models/Ornith-1.5-35B-A3B-Q4_K_M.gguf",
    "/mnt/data/models/ornith-1.5/model.gguf",
    "/mnt/data/models/Strata/foo/model.gguf",
    "/mnt/data/models/strata-models/foo.gguf",
    "/mnt/data/models/ninfer-models/foo.gguf",
    "/mnt/data/packs/foo.gguf",
    "/mnt/data/models/foo.strata",
])
def test_strata_only_paths_detected(ctl, path):
    assert ctl.is_strata_gguf(path)


@pytest.mark.parametrize("path", [
    "/mnt/data/models/Qwen3.5-4B-Q4_K_M.gguf",
    "/mnt/data/models/Inkling-2-Mini-IQ4_NL.gguf",
    "/mnt/data/models/bartowski/Llama-3.1-8B-Q4_K_M.gguf",
    "/mnt/data/models/penstrata/foo.gguf",
])
def test_llama_cpp_models_not_flagged(ctl, path):
    assert not ctl.is_strata_gguf(path)


def test_strata_detected_by_gguf_metadata(ctl):
    assert ctl.is_strata_gguf("/m/renamed.gguf", {"general.name": "Ornith 1.5 35B A3B"})
    assert ctl.is_strata_gguf("/m/renamed.gguf", {"general.architecture": "strata"})
    assert not ctl.is_strata_gguf("/m/renamed.gguf", {"general.architecture": "qwen3", "general.name": "Qwen3"})


def test_gguf_walk_skips_strata_dirs_any_case(ctl, tmp_path):
    (tmp_path / "Strata").mkdir()
    (tmp_path / "Strata" / "a.gguf").write_bytes(b"x")
    (tmp_path / "strata-models").mkdir()
    (tmp_path / "strata-models" / "b.gguf").write_bytes(b"x")
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "c.gguf").write_bytes(b"x")
    names = sorted(p.name for p in ctl._walk_ggufs(tmp_path))
    assert names == ["c.gguf"]


def test_app_js_hides_ornith_and_strata_under_llama_cpp():
    a = APP.read_text(encoding="utf-8")
    fn = _js_fn(a, "function isStrataModel(m) {", "function fitOf(m) {")
    code = fn + """
const rows = {
  flagged: isStrataModel({ strata_only: true }),
  name: isStrataModel({ name: "Ornith-1.5-35B-A3B Q4_K_M", path: "/mnt/models/x.gguf" }),
  hfFile: isStrataModel({ hf_files: ["Ornith-1.5-35B-A3B-Q4_K_M.gguf"] }),
  dir: isStrataModel({ path: "/mnt/models/Strata/x/model.gguf" }),
  plain: isStrataModel({ name: "Qwen3.5 4B", path: "/mnt/models/qwen.gguf" }),
  inkling: isStrataModel({ name: "Inkling-2-Mini", path: "/mnt/models/inkling.gguf" }),
};
console.log(JSON.stringify(rows));
"""
    out = json.loads(_node(code))
    assert out == {"flagged": True, "name": True, "hfFile": True, "dir": True, "plain": False, "inkling": False}


# --- STI-19 / ISS-123: the saved HF token is never echoed into the page --------

def test_status_never_returns_hf_token_value():
    src = CTL.read_text(encoding="utf-8")
    assert '"hf_token": read_hf_token()' not in src
    assert '"hf_token_saved": bool(read_hf_token())' in src


def test_models_box_has_no_token_field_and_never_prefills():
    for p in (APP, OV_APP):
        a = p.read_text(encoding="utf-8")
        assert "tok.value = st.hf_token" not in a
        assert '$("#hfToken")' not in a and "hf_token_value" not in a
        assert '$("#hfOpenKeys")' in a
