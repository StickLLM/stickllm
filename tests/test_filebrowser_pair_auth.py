"""FileBrowser Quantum: pair-gated /apps/files proxy + dynamic sources (no Quantum login)."""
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
    assert 'FILEBROWSER_PREFIX = os.environ.get("STICKLLM_FILEBROWSER_PREFIX", "/apps/files")' in text
    assert "FILEBROWSER_ALIAS_PREFIX" in text
    assert 'FILEBROWSER_ALIAS_PREFIX = os.environ.get("STICKLLM_FILEBROWSER_ALIAS_PREFIX", "/fb")' in text
    assert "def _proxy_filebrowser" in text
    assert "def _filebrowser_allowed" in text
    assert "def _filebrowser_upstream_path" in text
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
    # StickApp tunnels /apps/* only — Quantum must live under /apps/files.
    assert 'FILES_LEGACY_PREFIX = "/apps/files-legacy"' in text
    # Dec 8: Quantum injects the live adapter path (files-legacy was never routed → 404).
    assert "/apps/stickllm-files-adapter.js" in text
    assert "/apps/files-legacy/stickllm-adapter.js" not in text.split("def _proxy_filebrowser", 1)[1].split("def _system_status", 1)[0]
    # Quantum SPA often has no </body>; inject must fall back to </html> / append.
    proxy = text.split("def _proxy_filebrowser", 1)[1].split("def _system_status", 1)[0]
    assert 'rfind(b"</body>")' in proxy
    assert 'rfind(b"</html>")' in proxy


def test_desktop_files_icon_points_at_apps_files():
    index = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'data-starter="files" href="/apps/files/"' in index.replace("\n", " ") or (
        'data-starter="files"' in index and 'href="/apps/files/"' in index
    )
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert 'openAppWithUrl("files", "/apps/files/"' in js
    assert (ROOT / "ui" / "apps" / "files-legacy" / "stickllm-adapter.js").is_file()


def test_quantum_config_disables_password_enables_proxy():
    fb = _load_fb()
    yaml = fb.render_config_yaml([])
    assert "password:" in yaml
    assert "enabled: false" in yaml
    assert "proxy:" in yaml
    assert "enabled: true" in yaml
    assert "X-Forwarded-User" in yaml
    assert "listen: 127.0.0.1" in yaml
    assert "baseURL: /apps/files" in yaml
    assert "adminUsername: stickllm" in yaml


def test_ensure_proxy_user_sets_api_admin(tmp_path, monkeypatch):
    fb = _load_fb()
    import json
    import sqlite3

    db = tmp_path / "database.sqlite"
    con = sqlite3.connect(str(db))
    con.execute(
        "CREATE TABLE users (user_id TEXT, username TEXT, perm_api INTEGER, perm_admin INTEGER, perm_realtime INTEGER, user_data BLOB)"
    )
    con.execute(
        "INSERT INTO users VALUES ('1','stickllm',0,0,0,X'')"
    )
    con.commit()
    con.close()
    monkeypatch.setattr(fb, "FB_ROOT", tmp_path)
    monkeypatch.setattr(fb, "build_sources", lambda: [{"name": "Data models", "path": "/data/models"}])
    out = fb.ensure_proxy_user()
    assert out["ok"] is True
    assert out["perm_api"] == 1
    con = sqlite3.connect(str(db))
    row = con.execute("SELECT perm_api, perm_admin, user_data FROM users WHERE username='stickllm'").fetchone()
    con.close()
    assert row[0] == 1 and row[1] == 1
    ud = json.loads(row[2])
    assert ud["settings"]["sidebarLinks"][0]["sourceName"] == "Data models"
    assert "Data models" in ud["backendSourcePermissions"]


def test_source_names_forbid_slash():
    fb = _load_fb()
    assert fb._safe_source_name("SSD / Data drive") == "SSD - Data drive"
    assert "/" not in fb._safe_source_name("USB / host volume")
    assert fb._source(Path("/tmp"), "SSD / Data drive")["name"] == "SSD - Data drive"


def test_gateway_decompresses_and_short_circuits_events():
    text = GATEWAY.read_text(encoding="utf-8")
    assert "def _filebrowser_maybe_decompress" in text
    assert "def _filebrowser_events_short_circuit" in text
    assert '"Accept-Encoding": "identity"' in text
    assert "stickllm-events-disabled" in text
    assert 'SameSite=Lax' in text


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


def test_stick_system_mount_filter_skips_osa_osb():
    fb = _load_fb()
    from pathlib import Path

    assert fb._is_stick_system_mount(Path("/mnt/stickllm-host/STICKLLM-OSA-sde2"))
    assert fb._is_stick_system_mount(Path("/mnt/stickllm-host/STICKLLM-OSB-sdc3"))
    assert fb._is_stick_system_mount(Path("/mnt/stickllm-host/STICKLLM-BT-sdb1"))
    assert not fb._is_stick_system_mount(Path("/mnt/stickllm-host/QWEN4-sdd1"))
    assert not fb._is_stick_system_mount(Path("/mnt/stickllm-host/Basic-data-partition-sda2"))
    assert not fb._is_stick_system_mount(Path("/mnt/stickllm-host/STICKLLM-DATA-sde5"))


def test_storage_targets_hides_osa_osb():
    """list_storage_targets must skip StickLLM A/B mounts (ISS-246 / DRV1)."""
    ctrl = (ROOT / "overlay/usr/local/bin/stickllm-control").read_text(encoding="utf-8")
    assert "_is_stick_system_storage_path" in ctrl
    assert "STICKLLM-OSA" in ctrl and "STICKLLM-OSB" in ctrl
    assert "if _is_stick_system_storage_path(ent):" in ctrl


def test_bake_hook_fails_when_pin_missing():
    hook = (ROOT / "live-build/hooks/normal/0130-filebrowser-quantum-pin.hook.chroot").read_text(
        encoding="utf-8"
    )
    assert "FileBrowser Quantum bake requires the pin" in hook
    assert "/usr/share/stickllm/filebrowser-quantum.pin" in hook
    assert "exit 1" in hook
    assert "skipping FileBrowser Quantum pin" not in hook


def test_gateway_retries_filebrowser_connect_refused():
    proxy = GATEWAY.read_text(encoding="utf-8").split("def _proxy_filebrowser", 1)[1].split(
        "def _system_status", 1
    )[0]
    assert "for attempt in range(8):" in proxy
    assert "ConnectionRefusedError" in proxy
    assert "time.sleep(0.5)" in proxy
