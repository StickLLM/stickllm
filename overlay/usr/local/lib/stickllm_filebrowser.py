#!/usr/bin/env python3
"""Build FileBrowser Quantum sources from live StickLLM data location + mounts.

Lab / product helper for Quantum (hot-test and future ISO). Sources are not
static: they follow ML4 preferred models dir (data location) and currently
mounted host volumes under ``/mnt/stickllm-host``. Vault, StickLink identity,
settings, Docker, and ``/opt`` stay out of the source list and are excluded
by name rules when browsing a volume root.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

HOST_MNT = Path(os.environ.get("STICKLLM_HOST_MNT", "/mnt/stickllm-host"))
DATA_MNT = Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
VAULT_MNT = Path(os.environ.get("STICKLLM_VAULT_MNT", "/var/lib/stickllm/vault"))
MODELS_FILE = Path(os.environ.get("STICKLLM_MODELS_DIR_FILE", "/run/stickllm/models-dir.json"))
MOUNTS_FILE = Path(os.environ.get("STICKLLM_MOUNTS_FILE", "/proc/mounts"))
FB_ROOT = Path(
    os.environ.get(
        "STICKLLM_FILEBROWSER_ROOT",
        "/mnt/stickllm-data/stickllm/filebrowser-quantum",
    )
)
FB_CONFIG = Path(
    os.environ.get("STICKLLM_FILEBROWSER_CONFIG", str(FB_ROOT / "config.yaml"))
)
FB_SERVICE = os.environ.get("STICKLLM_FILEBROWSER_SERVICE", "stickllm-filebrowser-quantum.service")
# External path on the StickLLM gateway (pair-gated reverse proxy).
# Canonical path is /apps/files so StickApp (TUNNEL_PREFIXES=/apps only) gets Quantum
# with no client change; /fb stays a gateway alias that rewrites to this baseURL.
FB_BASE_URL = os.environ.get("STICKLLM_FILEBROWSER_BASE_URL", "/apps/files")
FB_LISTEN = os.environ.get("STICKLLM_FILEBROWSER_LISTEN", "127.0.0.1")
FB_PORT = int(os.environ.get("STICKLLM_FILEBROWSER_PORT", "8088"))

PROTECTED_FOLDER_NAMES = (
    "System Volume Information",
    "$RECYCLE.BIN",
    "lost+found",
    "stickllm-docker",
    "sticklink",
    "sticklink-identity",
    "vault",
    "vault-meta",
    ".stickllm",
    "opt",
    "identity",
)
PROTECTED_FILE_NAMES = (
    "vault.key",
    "stickllm-vault-location.json",
    "stickllm-settings-part.json",
)
DEFAULT_PERMS = {
    "view": True,
    "download": True,
    "modify": True,
    "delete": True,
    "create": True,
}


def _read_mounts(text: str | None = None) -> str:
    if text is not None:
        return text
    try:
        return MOUNTS_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _usable_dir(path: Path | None) -> Path | None:
    if path is None:
        return None
    try:
        if path.is_symlink() or not path.is_dir():
            return None
    except OSError:
        return None
    banned = {"/", "/mnt", "/etc", "/home", "/var", "/root", "/usr", "/opt", "/dev", "/proc", "/sys"}
    if str(path) in banned:
        return None
    return path


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def preferred_models_dir() -> Path | None:
    env = os.environ.get("STICKLLM_MODELS_DIR", "").strip()
    if env:
        got = _usable_dir(Path(env))
        if got is not None:
            return got
    try:
        doc = json.loads(MODELS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        doc = None
    if isinstance(doc, dict) and doc.get("path"):
        return _usable_dir(Path(str(doc["path"])))
    # Fallback: stick DATA models
    return _usable_dir(DATA_MNT / "models")


def data_volume_from_models(models: Path | None) -> Path | None:
    if models is None:
        return None
    if models.name.lower() == "models":
        return _usable_dir(models.parent)
    # Preferred path may be the volume root (ML4 data location on SSD).
    child = _usable_dir(models / "models")
    if child is not None:
        return _usable_dir(models)
    return _usable_dir(models)


def data_models_path(models: Path | None, volume: Path | None) -> Path | None:
    """Folder shown as 'Data models' (prefer …/models under the data location)."""
    if models is not None and models.name.lower() == "models":
        return _usable_dir(models)
    if volume is not None:
        nested = _usable_dir(volume / "models")
        if nested is not None:
            return nested
    return _usable_dir(models)


def vault_is_open(mounts_text: str | None = None) -> bool:
    target = str(VAULT_MNT)
    if os.path.ismount(target):
        return True
    for line in _read_mounts(mounts_text).splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].replace("\\040", " ") == target:
            return True
    return False


# StickLLM A/B / ESP / settings — never expose as Files sources (DRV1 / ISS-246).
_STICK_SYSTEM_MOUNT_RE = re.compile(
    r"(?i)(^|/)(STICKLLM-OSA|STICKLLM-OSB|STICKLLM-BT|STICKLLM-SETTINGS?)([-/]|$)"
)


def _is_stick_system_mount(path: Path) -> bool:
    name = path.name
    if _STICK_SYSTEM_MOUNT_RE.search(name):
        return True
    if name.upper().startswith("STICKLLM-OS"):
        return True
    return False


def host_mount_points(mounts_text: str | None = None) -> list[Path]:
    root = str(HOST_MNT)
    found: list[Path] = []
    for line in _read_mounts(mounts_text).splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        mp = parts[1].replace("\\040", " ")
        if mp == root:
            continue
        if not mp.startswith(root + "/"):
            continue
        p = _usable_dir(Path(mp))
        if p is None:
            continue
        if _is_stick_system_mount(p):
            continue
        if p not in found:
            found.append(p)
    return found


def _safe_source_name(name: str) -> str:
    """Quantum treats '/' in a source name as source/path — never put '/' in names.

    A label like ``SSD / Data drive`` made the UI request ``source=SSD`` and
    toast ``403: source name not found: SSD``.
    """
    cleaned = re.sub(r"\s*/\s*", " - ", str(name or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned or "Source"


def _label_for_mount(path: Path) -> str:
    base = path.name
    # Strip trailing -sdXN uniqueness suffix StickLLM adds: Name-sdc2
    m = re.match(r"^(?P<label>.+)-(?P<dev>sd[a-z]+\d+)$", base)
    label = m.group("label") if m else base
    label = label.replace("_", " ").strip() or base
    if label.lower() in {"basic data partition", "basic-data-partition"}:
        return _safe_source_name("USB host volume")
    return _safe_source_name(f"USB {label}")


def _rules_block() -> list[dict]:
    rules: list[dict] = []
    for name in PROTECTED_FOLDER_NAMES:
        rules.append({"folderName": name})
    for name in PROTECTED_FILE_NAMES:
        rules.append({"fileName": name})
    rules.append({"fileEndsWith": ".img"})
    return rules


def _source(path: Path, name: str) -> dict:
    return {
        "path": str(path),
        "name": _safe_source_name(name),
        "config": {
            "defaultEnabled": True,
            "defaultPermissions": dict(DEFAULT_PERMS),
            "rules": _rules_block(),
        },
    }


def build_sources(mounts_text: str | None = None) -> list[dict]:
    """Live Quantum sources: data location, vault (when open), USB/host mounts."""
    models = preferred_models_dir()
    volume = data_volume_from_models(models)
    sources: list[dict] = []
    seen_paths: set[str] = set()

    def add(path: Path | None, name: str, *, allow_vault: bool = False) -> None:
        path = _usable_dir(path)
        if path is None:
            return
        key = str(path.resolve()) if path.exists() else str(path)
        if key in seen_paths:
            return
        text = str(path).replace("\\", "/")
        banned = (
            "/mnt/stickllm-settings",
            "/opt/stickllm",
            "/mnt/stickllm-data/sticklink",
            "/mnt/stickllm-data/sticklink-identity",
            "/mnt/stickllm-data/stickllm-docker",
            "/mnt/stickllm-data/vault",
        )
        if not allow_vault:
            banned = banned + ("/var/lib/stickllm/vault",)
        for prefix in banned:
            if text == prefix or text.startswith(prefix + "/"):
                return
        # Never expose the raw vault image path as a browse root.
        if path.name.lower().startswith("stickllm-vault") and path.suffix.lower() in {".img", ".bak"}:
            return
        seen_paths.add(key)
        sources.append(_source(path, name))

    # Same roots the Files app exposes for storage, plus Vault when unlocked.
    # Optional Home (stickllm home) so an adapter root of "home" is not a 403.
    home = Path("/home/stickllm")
    if home.is_dir():
        add(home, "Home")
    add(data_models_path(models, volume), "Data models")
    if volume is not None:
        add(volume / "Strata-data", "Strata-data")
        add(volume / "experimental", "Experimental")
        # No slash: Quantum splits source names on '/' (was "SSD / Data drive" →
        # UI requested source=SSD → 403). Same volume; hard excludes stay in rules.
        add(volume, "SSD Data drive")
    if vault_is_open(mounts_text):
        add(VAULT_MNT, "Vault", allow_vault=True)

    for mp in host_mount_points(mounts_text):
        try:
            same_vol = (
                volume is not None
                and (
                    _under(mp, volume)
                    or _under(volume, mp)
                    or mp.resolve() == volume.resolve()
                )
            )
        except OSError:
            same_vol = False
        if same_vol:
            continue
        add(mp, _label_for_mount(mp))

    return sources


def sources_fingerprint(sources: list[dict]) -> str:
    # Include auth/bind so a lab password→proxy cutover always rewrites config.
    # Sort deterministically so order flips do not restart Quantum every timer tick.
    rows = sorted((s.get("name"), s.get("path")) for s in sources)
    return json.dumps(
        {
            "v": 5,  # bump: sorted sources; no restart on identical set
            "auth": "proxy",
            "listen": FB_LISTEN,
            "port": FB_PORT,
            "base": FB_BASE_URL,
            "sources": rows,
        },
        sort_keys=True,
    )


def render_config_yaml(sources: list[dict], *, database_path: str | None = None) -> str:
    """Minimal Quantum v2 config YAML (no PyYAML dependency)."""
    db = database_path or str(FB_ROOT / "database.sqlite")

    def dump_val(v, indent: int) -> list[str]:
        sp = " " * indent
        if isinstance(v, bool):
            return [f"{sp}{'true' if v else 'false'}"]
        if isinstance(v, (int, float)):
            return [f"{sp}{v}"]
        if isinstance(v, str):
            # Quote when needed
            if v == "" or any(c in v for c in ":#{}[]&*!|>'\"%@`") or v.strip() != v:
                esc = v.replace("\\", "\\\\").replace('"', '\\"')
                return [f'{sp}"{esc}"']
            if v.startswith("$"):
                return [f"{sp}'{v}'"]
            return [f"{sp}{v}"]
        if isinstance(v, list):
            if not v:
                return [f"{sp}[]"]
            lines: list[str] = []
            for item in v:
                if isinstance(item, dict):
                    lines.append(f"{sp}-")
                    for kk, vv in item.items():
                        sub = dump_map_entry(kk, vv, indent + 2)
                        lines.extend(sub)
                else:
                    val_lines = dump_val(item, 0)
                    lines.append(f"{sp}- {val_lines[0].lstrip()}")
            return lines
        if isinstance(v, dict):
            lines = []
            for kk, vv in v.items():
                lines.extend(dump_map_entry(kk, vv, indent))
            return lines
        return [f"{sp}{v!r}"]

    def dump_map_entry(key: str, val, indent: int) -> list[str]:
        sp = " " * indent
        if isinstance(val, dict):
            if not val:
                return [f"{sp}{key}: {{}}"]
            lines = [f"{sp}{key}:"]
            for kk, vv in val.items():
                lines.extend(dump_map_entry(kk, vv, indent + 2))
            return lines
        if isinstance(val, list):
            if not val:
                return [f"{sp}{key}: []"]
            lines = [f"{sp}{key}:"]
            lines.extend(dump_val(val, indent + 2))
            return lines
        val_lines = dump_val(val, 0)
        return [f"{sp}{key}: {val_lines[0].lstrip()}"]

    # Pair/apps-session is enforced by stickllm-gateway; Quantum trusts
    # X-Forwarded-User only (loopback bind). No separate user login.
    doc = {
        "server": {
            "database": {"path": db},
            "sources": sources,
        },
        "auth": {
            "adminUsername": "stickllm",
            "methods": {
                "password": {
                    "enabled": False,
                    "signup": False,
                },
                "proxy": {
                    "enabled": True,
                    "header": "X-Forwarded-User",
                },
                "noauth": False,
            }
        },
        "http": {
            "port": FB_PORT,
            "listen": FB_LISTEN,
            "baseURL": FB_BASE_URL.rstrip("/") or "/fb",
            "trustProxyHeaders": True,
        },
        "userDefaults": {
            "listing": {"deleteWithoutConfirming": False},
        },
        "frontend": {"name": "StickLLM Files"},
    }
    lines = [
        "# Generated by stickllm-filebrowser-sync — do not hand-edit; sync overwrites.",
        "# Sources follow ML4 data location + /mnt/stickllm-host mounts.",
    ]
    for key, val in doc.items():
        lines.extend(dump_map_entry(key, val, 0))
    lines.append("")
    return "\n".join(lines)


def write_config_if_changed(sources: list[dict] | None = None) -> dict:
    """Write Quantum config.yaml when the source set changes."""
    sources = sources if sources is not None else build_sources()
    FB_ROOT.mkdir(parents=True, exist_ok=True)
    text = render_config_yaml(sources)
    fp = sources_fingerprint(sources)
    marker = FB_ROOT / "sources.fingerprint"
    old = ""
    try:
        old = marker.read_text(encoding="utf-8").strip()
    except OSError:
        old = ""
    changed = old != fp
    if changed or not FB_CONFIG.is_file():
        tmp = FB_CONFIG.with_suffix(".yaml.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(FB_CONFIG)
        marker.write_text(fp + "\n", encoding="utf-8")
    return {
        "ok": True,
        "changed": changed or not old,
        "fingerprint": fp,
        "config": str(FB_CONFIG),
        "sources": [{"name": s["name"], "path": s["path"]} for s in sources],
    }


def restart_filebrowser() -> dict:
    """Restart Quantum so new sources load. JWT lives in SQLite — sessions keep."""
    try:
        subprocess.run(
            ["systemctl", "restart", FB_SERVICE],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "service": FB_SERVICE}


def ensure_proxy_user(sources: list[dict] | None = None) -> dict:
    """Grant the gateway proxy user (stickllm) API + source access.

    Quantum creates ``stickllm`` on first proxy login with perm_api=0; the UI then
    hits ``/api/access`` → 403 and shows “I don't have access to files” for every
    paired remote session. adminUsername is stickllm — keep that user admin-capable
    with scopes for every live source.
    """
    import sqlite3

    sources = sources if sources is not None else build_sources()
    db = FB_ROOT / "database.sqlite"
    if not db.is_file():
        return {"ok": False, "error": "no_database", "path": str(db)}
    scopes = []
    links = []
    perms = {
        "view": True,
        "download": True,
        "modify": True,
        "delete": True,
        "create": True,
        "configured": True,
    }
    backend = {}
    for src in sources:
        path = str(src.get("path") or "")
        name = _safe_source_name(str(src.get("name") or path))
        if not path:
            continue
        scopes.append({"path": path, "scope": "/", "permissions": dict(perms)})
        # Quantum keys source permissions by source name (not path).
        backend[name] = dict(perms)
        backend[path] = dict(perms)
        links.append(
            {
                "name": name,
                "category": "source",
                "target": "/",
                "icon": "",
                "sourceName": name,
            }
        )
    user_data = {
        "backendScopes": scopes,
        "loginMethod": "proxy",
        "otpEnabled": False,
        "version": 6,
        "showFirstLogin": False,
        "profile": {
            "sidebar": {
                "disableQuickToggles": False,
                "hideFileActions": False,
                "disableHideOnPreview": False,
                "sticky": True,
                "hideFiles": False,
                "showTools": True,
            },
            "listing": {
                "deleteWithoutConfirming": False,
                "viewMode": "normal",
                "showHidden": False,
            },
            "ui": {"darkMode": True, "locale": "en"},
            "account": {
                "permissions": {"api": True, "admin": True, "share": False, "realtime": True},
                "disableSettings": True,
            },
        },
        "settings": {
            "sidebarLinks": links,
            "deleteWithoutConfirming": False,
        },
        "backendSourcePermissions": backend,
        "share": False,
    }
    blob = json.dumps(user_data, separators=(",", ":")).encode("utf-8")
    try:
        con = sqlite3.connect(str(db))
        try:
            row = con.execute(
                "SELECT user_id, perm_api, perm_admin, perm_realtime, user_data FROM users WHERE username = ?",
                ("stickllm",),
            ).fetchone()
            if row:
                old_blob = row[4] or b""
                if isinstance(old_blob, str):
                    old_blob = old_blob.encode("utf-8")
                same = (
                    int(row[1] or 0) == 1
                    and int(row[2] or 0) == 1
                    and int(row[3] or 0) == 1
                    and old_blob == blob
                )
                if same:
                    updated = False
                else:
                    con.execute(
                        "UPDATE users SET perm_api = 1, perm_admin = 1, perm_realtime = 1, user_data = ? WHERE username = ?",
                        (blob, "stickllm"),
                    )
                    updated = True
            else:
                # Quantum assigns ids; use a stable non-colliding decimal string.
                uid = "4556385227364603848"
                con.execute(
                    "INSERT INTO users (user_id, username, perm_api, perm_admin, perm_realtime, user_data) VALUES (?, ?, 1, 1, 1, ?)",
                    (uid, "stickllm", blob),
                )
                updated = False
            con.commit()
        finally:
            con.close()
    except (OSError, sqlite3.Error) as e:
        return {"ok": False, "error": str(e)}
    return {
        "ok": True,
        "username": "stickllm",
        "updated": updated,
        "sources": len(scopes),
        "perm_api": 1,
        "perm_admin": 1,
    }


def sync(*, restart: bool = True, force: bool = False) -> dict:
    """Regenerate sources, fix proxy user rights, restart Quantum when needed."""
    if force:
        marker = FB_ROOT / "sources.fingerprint"
        try:
            marker.unlink()
        except OSError:
            pass
    sources = build_sources()
    result = write_config_if_changed(sources)
    if not result.get("ok"):
        return result
    user = ensure_proxy_user(sources)
    result["proxy_user"] = user
    if not user.get("ok"):
        result["ok"] = False
        result["error"] = user.get("error") or "proxy_user"
        return result
    # Restart only when sources/config actually changed (or force). Do not bounce
    # Quantum every timer tick just because ensure_proxy_user rewrote identical rows.
    need_restart = bool(result.get("changed")) or force
    if restart and need_restart:
        rr = restart_filebrowser()
        result["restarted"] = bool(rr.get("ok"))
        if not rr.get("ok"):
            result["restart_error"] = rr.get("error")
            result["ok"] = False
    else:
        result["restarted"] = False
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse

    p = argparse.ArgumentParser(description="Sync FileBrowser Quantum sources from StickLLM mounts")
    p.add_argument("--write-only", action="store_true", help="Write config.yaml; do not restart")
    p.add_argument("--force", action="store_true", help="Rewrite config even if fingerprint matches")
    p.add_argument("--print-sources", action="store_true", help="Print source list as JSON and exit")
    args = p.parse_args(argv)
    if args.print_sources:
        print(json.dumps({"ok": True, "sources": build_sources()}, indent=2))
        return 0
    out = sync(restart=not args.write_only, force=args.force)
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
