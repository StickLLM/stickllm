"""FileBrowser Quantum: pair-gated /fb proxy + dynamic sources (no Quantum login)."""
from __future__ import annotations

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FB_LIB = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_filebrowser.py"
GATEWAY = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-gateway"


def _load_fb():
    spec = importlib.util.spec_from_file_location("stickllm_filebrowser", FB_LIB)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_gateway_pair_gates_filebrowser_and_sets_forwarded_user():
    text = GATEWAY.read_text(encoding="utf-8")
    assert "FILEBROWSER_PREFIX" in text
    assert 'FILEBROWSER_PREFIX = os.environ.get("STICKLLM_FILEBROWSER_PREFIX", "/fb")' in text
    assert "def _proxy_filebrowser" in text
    assert "def _filebrowser_allowed" in text
    assert 'X-Forwarded-User' in text
    assert "FILEBROWSER_USER" in text
    # Must strip/override client identity — gateway sets the header itself.
    assert '"X-Forwarded-User": FILEBROWSER_USER' in text
    assert "pair_required" in text
    assert 'Location", "/"' in text or 'Location", "/"' in text.replace("'", '"')
    # Public Host (not 127.0.0.1:8088) so cookies/links follow the browser address.
    assert "def _filebrowser_public_host" in text
    assert '"Host": public_host' in text
    assert 'f"127.0.0.1:{FILEBROWSER_PORT}"' not in text.split("def _proxy_filebrowser", 1)[1].split("def _system_status", 1)[0]
    assert "_skip_stick_headers = True" in text.split("def _proxy_filebrowser", 1)[1].split("def _system_status", 1)[0]
    assert "_filebrowser_fix_set_cookie" in text


def test_desktop_files_icon_points_at_fb():
    index = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'href="/fb/"' in index
    assert 'data-starter="files"' in index


def test_quantum_config_disables_password_enables_proxy():
    fb = _load_fb()
    yaml = fb.render_config_yaml([])
    assert "password:" in yaml
    assert "enabled: false" in yaml
    assert "proxy:" in yaml
    assert "enabled: true" in yaml
    assert "X-Forwarded-User" in yaml
    assert "listen: 127.0.0.1" in yaml
    assert "baseURL: /fb" in yaml
    assert "adminUsername: stickllm" in yaml


def test_build_sources_adds_vault_when_open(tmp_path, monkeypatch):
    fb = _load_fb()
    data = tmp_path / "ssd"
    models = data / "models"
    models.mkdir(parents=True)
    (data / "Strata-data").mkdir()
    (data / "experimental").mkdir()
    host = tmp_path / "host"
    usb = host / "QWEN4-sdb1"
    usb.mkdir(parents=True)
    vault = tmp_path / "vault"
    vault.mkdir()

    monkeypatch.setattr(fb, "HOST_MNT", host)
    monkeypatch.setattr(fb, "VAULT_MNT", vault)
    monkeypatch.setattr(fb, "MODELS_FILE", tmp_path / "missing.json")
    monkeypatch.setenv("STICKLLM_MODELS_DIR", str(data))

    monkeypatch.setattr(fb, "vault_is_open", lambda mounts_text=None: True)
    monkeypatch.setattr(fb, "host_mount_points", lambda mounts_text=None: [usb])
    sources = fb.build_sources("")
    names = {s["name"] for s in sources}
    paths = {Path(s["path"]).resolve() for s in sources}
    assert "Data models" in names
    assert "Vault" in names
    assert vault.resolve() in paths
    assert "USB QWEN4" in names or any("QWEN4" in n for n in names)


def test_build_sources_omits_vault_when_locked(tmp_path, monkeypatch):
    fb = _load_fb()
    data = tmp_path / "ssd"
    (data / "models").mkdir(parents=True)
    monkeypatch.setattr(fb, "HOST_MNT", tmp_path / "host")
    (tmp_path / "host").mkdir()
    monkeypatch.setattr(fb, "VAULT_MNT", tmp_path / "vault")
    monkeypatch.setenv("STICKLLM_MODELS_DIR", str(data))
    monkeypatch.setattr(fb, "vault_is_open", lambda mounts_text=None: False)
    sources = fb.build_sources("")
    assert all(s["name"] != "Vault" for s in sources)


def test_no_upstream_quantum_patches_in_tree():
    """Pinned upstream binary only — no Quantum source forks in this repo."""
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        name = path.name.lower()
        if "filebrowser" in name and path.suffix in {".go", ".patch", ".diff"}:
            raise AssertionError(f"unexpected Quantum patch/source: {path}")
