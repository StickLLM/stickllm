#!/usr/bin/env python3
"""Desktop file roots for StickLLM.

The file manager, notepad, and media player may touch only these places:

- ``/home/stickllm``
- the unlocked vault mount (``/var/lib/stickllm/vault``)
- Agent Zero's work folder inside that vault (``…/addons/agent-zero/work``),
  shown as its own root so users need not dig under ``addons/``
- the host SSD apps folder beside the models directory the product already
  recorded (``<models>/../apps``), and only while that SSD is mounted
- the Models data location, sibling ``Strata-data``, ``experimental/``, and the
  SSD / Data drive volume (browse + delete with protected-path rules)

A locked vault or an unmounted SSD is absent. Those roots are never replaced
with ``/``, ``/mnt``, or another disk. Symlinks that resolve outside a root
are refused. This module does not log file contents.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HOME_ROOT = Path(os.environ.get("STICKLLM_HOME", "/home/stickllm"))
VAULT_MNT = Path(os.environ.get("STICKLLM_VAULT_MNT", "/var/lib/stickllm/vault"))
EPHEMERAL_A0_WORK = Path(os.environ.get("STICKLLM_A0_EPHEMERAL", "/run/stickllm/a0-ephemeral")) / "work"
HOST_MNT = Path(os.environ.get("STICKLLM_HOST_MNT", "/mnt/stickllm-host"))
MODELS_FILE = Path(os.environ.get("STICKLLM_MODELS_DIR_FILE", "/run/stickllm/models-dir.json"))
MOUNTS_FILE = Path(os.environ.get("STICKLLM_MOUNTS_FILE", "/proc/mounts"))
DATA_MNT = Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
MAX_BYTES = 32 * 1024 * 1024
TEXT_MAX = 1024 * 1024

# Roots where large model / scratch trees may be deleted (with protection).
STORAGE_ROOTS = frozenset({"data", "strata_data", "experimental", "ssd_drive"})
PROTECTED_ENTRY_NAMES = frozenset(
    {
        "stickllm-vault.img",
        "stickllm-vault.img.bak",
        "stickllm-settings",
        "sticklink",
        "sticklink-identity",
        "identity",
        "stickllm-docker",
        "lost+found",
        "vault",
        "$recycle.bin",
        "system volume information",
    }
)
PROTECTED_PREFIXES = (
    "/opt/stickllm",
    "/mnt/stickllm-settings",
    "/var/lib/stickllm/vault",
    "/var/lib/stickllm/sticklink",
)

# Allowlisted file types for structured A0/chat attachments (never HTML/JS/SVG/scripts).
ATTACHMENT_ALLOWLIST: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".pdf": "application/pdf",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
}

# Notepad may save only under these ids. The SSD apps folder is for the
# file manager and the media player, not for notepad's save button.
NOTEPAD_ROOTS = frozenset({"home", "vault"})

INLINE_TYPES = {
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
}

# Office / archive downloads keep a real MIME (still attachment, not inline).
DOWNLOAD_TYPES = {
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".ppt": "application/vnd.ms-powerpoint",
}


class FilesError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _read_mounts(text: str | None = None) -> str:
    if text is not None:
        return text
    try:
        return MOUNTS_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _host_mounts(mounts_text: str | None = None) -> list[str]:
    root = str(HOST_MNT)
    found: list[str] = []
    for line in _read_mounts(mounts_text).splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        mp = parts[1].replace("\\040", " ")
        if mp == root or mp.startswith(root + "/"):
            if mp not in found:
                found.append(mp)
    return found


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def vault_is_open(mounts_text: str | None = None) -> bool:
    """True only when the vault path is an actual mount. A plain directory is locked."""
    target = str(VAULT_MNT)
    if os.path.ismount(target):
        return True
    for line in _read_mounts(mounts_text).splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].replace("\\040", " ") == target:
            return True
    return False


def _recorded_models() -> list[Path]:
    out: list[Path] = []
    env = os.environ.get("STICKLLM_MODELS_DIR", "").strip()
    if env:
        out.append(Path(env))
    try:
        doc = json.loads(MODELS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = None
    if isinstance(doc, dict) and doc.get("path"):
        out.append(Path(str(doc["path"])))
    return out


def ssd_apps_dir(mounts_text: str | None = None) -> Path | None:
    """The apps directory beside a recorded models folder, on the host SSD only.

    Missing SSD, missing models record, or a path that is the disk itself:
    the root is absent. This function does not create the directory.
    """
    override = os.environ.get("STICKLLM_SSD_APPS", "").strip()
    if override:
        path = Path(override)
        if path.is_symlink() or not path.is_dir():
            return None
        if str(path) in {"/", "/mnt", "/etc", "/home", "/var", "/root"}:
            return None
        if _under(path, VAULT_MNT):
            return None
        return path
    mounts = _host_mounts(mounts_text)
    if not mounts:
        return None
    for models in _recorded_models():
        try:
            if models.is_symlink() or not models.is_dir():
                continue
        except OSError:
            continue
        if _under(models, VAULT_MNT):
            continue
        on_host = False
        for mp in mounts:
            if _under(models, Path(mp)):
                on_host = True
                break
        if not on_host:
            continue
        apps = models.parent / "apps"
        if apps.name != "apps" or apps.is_symlink():
            continue
        if any(apps == Path(mp) for mp in mounts):
            continue
        if str(apps) in {"/", "/mnt", "/etc", "/home", "/var"}:
            continue
        parent_on_host = any(_under(models.parent, Path(mp)) for mp in mounts)
        if not parent_on_host:
            continue
        if _under(apps, VAULT_MNT):
            continue
        return apps
    return None


def _usable_dir(path: Path | None) -> Path | None:
    if path is None:
        return None
    try:
        if path.is_symlink() or not path.is_dir():
            return None
    except OSError:
        return None
    if str(path) in {"/", "/mnt", "/etc", "/home", "/var", "/root", "/usr", "/opt"}:
        return None
    return path


def data_volume_dir(mounts_text: str | None = None) -> Path | None:
    """SSD / Data volume that holds the preferred Models data location."""
    mounts = _host_mounts(mounts_text)
    for recorded in _recorded_models():
        try:
            if recorded.is_symlink() or not recorded.is_dir():
                continue
        except OSError:
            continue
        if _under(recorded, VAULT_MNT):
            continue
        volume = recorded.parent if recorded.name.lower() == "models" else recorded
        volume = _usable_dir(volume)
        if volume is None:
            continue
        # Prefer host SSD mounts; also allow STICKLLM-DATA.
        on_host = any(_under(volume, Path(mp)) for mp in mounts) if mounts else False
        on_stick = _under(volume, DATA_MNT) or volume == DATA_MNT
        if on_host or on_stick:
            return volume
        # Unit tests / no /proc/mounts: still expose a recorded path that exists.
        if mounts_text is None and _usable_dir(volume) is not None:
            return volume
    if mounts_text is None and _usable_dir(DATA_MNT) is not None:
        return DATA_MNT
    return None


def data_models_dir(mounts_text: str | None = None) -> Path | None:
    """Preferred models folder (``…/models``), never the vault blob itself."""
    volume = data_volume_dir(mounts_text)
    if volume is None:
        return None
    for recorded in _recorded_models():
        try:
            if recorded.is_symlink() or not recorded.is_dir():
                continue
        except OSError:
            continue
        if not (_under(recorded, volume) or recorded == volume or recorded.parent == volume):
            continue
        if recorded.name.lower() == "models":
            return _usable_dir(recorded)
        child = recorded / "models"
        got = _usable_dir(child)
        if got is not None:
            return got
    return _usable_dir(volume / "models")


def strata_data_dir(mounts_text: str | None = None) -> Path | None:
    volume = data_volume_dir(mounts_text)
    if volume is None:
        return None
    return _usable_dir(volume / "Strata-data")


def experimental_data_dir(mounts_text: str | None = None) -> Path | None:
    volume = data_volume_dir(mounts_text)
    if volume is None:
        return None
    return _usable_dir(volume / "experimental")


def path_is_protected(path: Path) -> tuple[bool, str]:
    """Vault / identity / settings / Docker / /opt must not be deleted from Files."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    text = str(resolved).replace("\\", "/")
    for prefix in PROTECTED_PREFIXES:
        if text == prefix or text.startswith(prefix.rstrip("/") + "/"):
            return True, "protected system path"
    name = resolved.name.lower()
    if name in PROTECTED_ENTRY_NAMES:
        return True, "protected (vault / identity / settings / Docker)"
    if "stickllm-vault" in name and name.endswith((".img", ".img.bak")):
        return True, "protected vault image"
    return False, ""


def root_map(mounts_text: str | None = None) -> dict[str, Path | None]:
    home = HOME_ROOT if HOME_ROOT.is_dir() and not HOME_ROOT.is_symlink() else None
    vault = VAULT_MNT if vault_is_open(mounts_text) and not VAULT_MNT.is_symlink() else None
    ssd = ssd_apps_dir(mounts_text)
    if ssd is not None and ssd.is_symlink():
        ssd = None
    # Same bytes as /a0/usr/workdir inside the Agent Zero container.
    a0work = (vault / "addons" / "agent-zero" / "work") if vault is not None else None
    if a0work is not None and a0work.is_symlink():
        a0work = None
    data = data_models_dir(mounts_text)
    strata = strata_data_dir(mounts_text)
    experimental = experimental_data_dir(mounts_text)
    ssd_drive = data_volume_dir(mounts_text)
    return {
        "a0work": a0work,
        "home": home,
        "vault": vault,
        "ssd": ssd,
        "data": data,
        "strata_data": strata,
        "experimental": experimental,
        "ssd_drive": ssd_drive,
    }


def roots_document(mounts_text: str | None = None) -> dict:
    found = root_map(mounts_text)
    rows = []
    labels = {
        "a0work": "Agent Zero",
        "home": "Home",
        "vault": "Vault",
        "ssd": "SSD apps",
        "data": "Data models",
        "strata_data": "Strata-data",
        "experimental": "Experimental",
        "ssd_drive": "SSD / Data drive",
    }
    # Agent Zero first — that is where the agent writes PDFs and other files.
    # Storage roots follow so the drive switcher can reach ML4 / Strata scratch.
    for key in ("a0work", "home", "vault", "ssd", "data", "strata_data", "experimental", "ssd_drive"):
        path = found[key]
        rows.append(
            {
                "id": key,
                "label": labels[key],
                "available": path is not None,
                "exists": bool(path is not None and path.is_dir()),
                "storage": key in STORAGE_ROOTS,
                "path": str(path) if path is not None else "",
            }
        )
    return {"ok": True, "roots": rows}


def _root_path(root_id: str, mounts_text: str | None = None) -> Path:
    found = root_map(mounts_text)
    if root_id not in found:
        raise FilesError("bad_root", "That folder is not one of the allowed roots.")
    path = found[root_id]
    if path is None:
        raise FilesError(
            "root_absent",
            "That folder is not available. A locked vault or an unmounted drive is left out.",
            404,
        )
    return path


def resolve_inside(root: Path, rel: str) -> Path:
    """Resolve ``rel`` and require the result to stay inside ``root``.

    ``..``, absolute paths, NUL bytes, and symlinks that leave the root fail.
    """
    if root.is_symlink():
        raise FilesError("bad_root", "The root is a symlink and is not used.")
    text = str(rel or "")
    if "\x00" in text:
        raise FilesError("bad_path", "That path is not allowed.")
    text = text.replace("\\", "/").strip()
    if text.startswith("/") or (len(text) >= 2 and text[1] == ":"):
        raise FilesError("bad_path", "That path is outside the allowed folders.")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise FilesError("bad_path", "That path is outside the allowed folders.")
    try:
        root_real = root.resolve()
    except OSError as exc:
        raise FilesError("bad_root", "That folder is not available.", 404) from exc
    candidate = root_real.joinpath(*parts) if parts else root_real
    # Walk so a symlink in the middle cannot escape before the final check.
    current = root_real
    for part in parts:
        nxt = current / part
        if nxt.is_symlink():
            try:
                landed = nxt.resolve()
            except OSError as exc:
                raise FilesError("bad_path", "That path is outside the allowed folders.") from exc
            if landed != root_real and root_real not in landed.parents:
                raise FilesError("bad_path", "That path is outside the allowed folders.")
            current = landed
        else:
            current = nxt
    try:
        resolved = current.resolve() if current.exists() else current
    except OSError as exc:
        raise FilesError("bad_path", "That path is outside the allowed folders.") from exc
    if resolved != root_real and root_real not in resolved.parents and resolved != candidate:
        raise FilesError("bad_path", "That path is outside the allowed folders.")
    if resolved != root_real:
        try:
            resolved.relative_to(root_real)
        except ValueError as exc:
            raise FilesError("bad_path", "That path is outside the allowed folders.") from exc
    return resolved


def list_dir(root_id: str, rel: str = "", mounts_text: str | None = None) -> dict:
    root = _root_path(root_id, mounts_text)
    target = resolve_inside(root, rel)
    if not target.exists():
        if rel.strip() in ("", "."):
            return {
                "ok": True,
                "root": root_id,
                "path": "",
                "entries": [],
                "exists": False,
                "storage": root_id in STORAGE_ROOTS,
            }
        raise FilesError("not_found", "That folder is not there.", 404)
    if not target.is_dir() or target.is_symlink():
        raise FilesError("not_a_dir", "That path is not a folder.")
    entries = []
    try:
        def _sort_key(child: Path):
            try:
                folder = child.is_dir() and not child.is_symlink()
            except OSError:
                folder = False
            return (not folder, child.name.lower())

        children = sorted(target.iterdir(), key=_sort_key)
    except OSError as exc:
        raise FilesError("unavailable", "That folder cannot be read.", 403) from exc
    storage = root_id in STORAGE_ROOTS
    for child in children:
        link = child.is_symlink()
        try:
            if link:
                landed = child.resolve()
                root_real = root.resolve()
                outside = landed != root_real and root_real not in landed.parents
                protected, reason = path_is_protected(child)
                entries.append(
                    {
                        "name": child.name,
                        "dir": False,
                        "symlink": True,
                        "outside": outside,
                        "size": 0,
                        "deletable": False,
                        "protected": True,
                        "protected_reason": reason or "symlink",
                    }
                )
                continue
            is_dir = child.is_dir()
            size = _entry_size_bytes(child, is_dir=is_dir) if storage else (
                int(child.stat().st_size) if not is_dir else 0
            )
            protected, reason = path_is_protected(child)
            # Never offer Delete for protected names on the SSD / Data drive.
            deletable = (not protected) and (not link)
            if storage and is_dir and child.name.lower() in PROTECTED_ENTRY_NAMES:
                deletable = False
                protected = True
                reason = reason or "protected (vault / identity / settings / Docker)"
            entries.append(
                {
                    "name": child.name,
                    "dir": is_dir,
                    "symlink": False,
                    "outside": False,
                    "size": size,
                    "deletable": deletable,
                    "protected": protected,
                    "protected_reason": reason,
                }
            )
        except OSError:
            continue
    shown = "" if target == root.resolve() else str(target.relative_to(root.resolve())).replace("\\", "/")
    return {
        "ok": True,
        "root": root_id,
        "path": shown,
        "entries": entries,
        "exists": True,
        "storage": storage,
    }


def read_file(root_id: str, rel: str, mounts_text: str | None = None) -> tuple[Path, str, bool]:
    """Return ``(path, content_type, inline)``. Does not read the bytes."""
    root = _root_path(root_id, mounts_text)
    target = resolve_inside(root, rel)
    if target.is_symlink() or not target.is_file():
        raise FilesError("not_found", "That file is not there.", 404)
    suffix = target.suffix.lower()
    if suffix in INLINE_TYPES:
        return target, INLINE_TYPES[suffix], True
    if suffix in DOWNLOAD_TYPES:
        return target, DOWNLOAD_TYPES[suffix], False
    return target, "application/octet-stream", False


def write_text(root_id: str, rel: str, text: str, mounts_text: str | None = None) -> dict:
    """Notepad/agent text save. Home, unlocked vault, or storage roots (when writable)."""
    if root_id not in (NOTEPAD_ROOTS | STORAGE_ROOTS):
        raise FilesError("bad_root", "Text saves only in Home, vault, or storage roots.")
    if not isinstance(text, str):
        raise FilesError("bad_text", "Notepad saves plain text only.")
    if len(text.encode("utf-8")) > TEXT_MAX:
        raise FilesError("too_large", "That note is over the 1 MB limit.", 413)
    if "\x00" in text:
        raise FilesError("bad_text", "Notepad saves plain text only.")
    root = _root_path(root_id, mounts_text)
    name = str(rel or "").replace("\\", "/").split("/")[-1]
    if not name.lower().endswith(".txt") or name in {".txt", "."}:
        raise FilesError("bad_name", "Notepad saves .txt files only.")
    target = resolve_inside(root, rel)
    if target == root.resolve():
        raise FilesError("bad_path", "That path is outside the allowed folders.")
    if target.exists() and (target.is_symlink() or not target.is_file()):
        raise FilesError("bad_path", "That name is already a folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Re-check the parent stayed inside the root after mkdir.
    resolve_inside(root, str(target.parent.relative_to(root.resolve())).replace("\\", "/") if target.parent != root.resolve() else "")
    target.write_text(text, encoding="utf-8")
    shown = str(target.relative_to(root.resolve())).replace("\\", "/")
    return {"ok": True, "root": root_id, "path": shown, "bytes": target.stat().st_size}


def _ensure_root_dir(root: Path) -> None:
    """Create the apps directory itself when a user writes into it.

    Listing does not create anything. The parent must already exist, and the
    new directory's name stays ``apps``.
    """
    if root.is_dir() and not root.is_symlink():
        return
    if root.exists():
        raise FilesError("bad_root", "That folder is not available.", 404)
    parent = root.parent
    if parent.is_symlink() or not parent.is_dir() or root.name != "apps":
        raise FilesError("root_absent", "That folder is not available.", 404)
    root.mkdir(mode=0o750)


def write_bytes(root_id: str, rel: str, data: bytes, mounts_text: str | None = None) -> dict:
    if not isinstance(data, (bytes, bytearray)):
        raise FilesError("bad_body", "Nothing was written.")
    if len(data) > MAX_BYTES:
        raise FilesError("too_large", "That file is over the 32 MB limit.", 413)
    root = _root_path(root_id, mounts_text)
    _ensure_root_dir(root)
    target = resolve_inside(root, rel)
    if target == root.resolve():
        raise FilesError("bad_path", "Choose a file name inside the folder.")
    if target.exists() and (target.is_symlink() or target.is_dir()):
        raise FilesError("bad_path", "That name is a folder.")
    if not target.parent.exists():
        raise FilesError("not_found", "That folder is not there.", 404)
    resolve_inside(root, "" if target.parent == root.resolve() else str(target.parent.relative_to(root.resolve())).replace("\\", "/"))
    target.write_bytes(bytes(data))
    shown = str(target.relative_to(root.resolve())).replace("\\", "/")
    return {"ok": True, "root": root_id, "path": shown, "bytes": len(data)}


def make_dir(root_id: str, rel: str, mounts_text: str | None = None) -> dict:
    root = _root_path(root_id, mounts_text)
    _ensure_root_dir(root)
    target = resolve_inside(root, rel)
    if target == root.resolve():
        raise FilesError("bad_path", "That folder is the root itself.")
    if target.exists():
        raise FilesError("exists", "That name is already there.")
    if target.parent.is_symlink():
        raise FilesError("bad_path", "That path is outside the allowed folders.")
    target.mkdir(parents=False)
    shown = str(target.relative_to(root.resolve())).replace("\\", "/")
    return {"ok": True, "root": root_id, "path": shown}


def _entry_size_bytes(path: Path, *, is_dir: bool, file_budget: int = 40_000) -> int:
    """Best-effort size for Files list / delete confirm (dirs: bounded walk)."""
    try:
        if path.is_symlink():
            return 0
        if not is_dir:
            return int(path.stat().st_size)
    except OSError:
        return 0
    total = 0
    seen = 0
    try:
        for root, dirs, files in os.walk(path, followlinks=False):
            dirs[:] = [d for d in dirs if d.lower() not in PROTECTED_ENTRY_NAMES]
            for name in files:
                seen += 1
                if seen > file_budget:
                    return total
                try:
                    fp = Path(root) / name
                    if fp.is_symlink():
                        continue
                    total += int(fp.stat().st_size)
                except OSError:
                    continue
    except OSError:
        pass
    return total


def remove_path(
    root_id: str,
    rel: str,
    mounts_text: str | None = None,
    *,
    confirm: str = "",
) -> dict:
    """Delete a path under an allowed root.

    UI confirmation is Yes/No in the Files app (no typed phrase). ``confirm`` is
    ignored; protected paths are still refused server-side.
    """
    del confirm  # kept for API compat; never require a typed phrase
    root = _root_path(root_id, mounts_text)
    target = resolve_inside(root, rel)
    if target == root.resolve() or not str(rel or "").strip():
        raise FilesError("bad_path", "The folder root is not deleted.")
    protected, reason = path_is_protected(target)
    if protected:
        raise FilesError("protected", reason or "That item is protected and cannot be deleted.", 403)
    storage = root_id in STORAGE_ROOTS
    if target.is_symlink():
        target.unlink()
    elif target.is_file():
        target.unlink()
    elif target.is_dir():
        try:
            empty = not any(target.iterdir())
        except OSError as exc:
            raise FilesError("unavailable", "That folder cannot be read.", 403) from exc
        if empty:
            target.rmdir()
        elif storage:
            # Refuse if any immediate child is a protected name (vault blob, etc.).
            try:
                for child in target.iterdir():
                    bad, why = path_is_protected(child)
                    if bad:
                        raise FilesError(
                            "protected",
                            f"Folder contains protected item {child.name}: {why}",
                            403,
                        )
            except FilesError:
                raise
            except OSError as exc:
                raise FilesError("unavailable", "That folder cannot be read.", 403) from exc
            shutil.rmtree(target)
        else:
            raise FilesError("not_empty", "That folder is not empty.")
    else:
        raise FilesError("not_found", "That file is not there.", 404)
    return {"ok": True, "root": root_id, "deleted": str(rel).replace("\\", "/")}


def rename_path(
    root_id: str,
    rel: str,
    new_name: str,
    mounts_text: str | None = None,
) -> dict:
    """Rename a file/folder within the same parent (same hard excludes as delete)."""
    name = str(new_name or "").strip().replace("\\", "/").split("/")[-1]
    if not name or name in {".", ".."} or "/" in name:
        raise FilesError("bad_path", "That new name is not allowed.")
    root = _root_path(root_id, mounts_text)
    src = resolve_inside(root, rel)
    if src == root.resolve() or not str(rel or "").strip():
        raise FilesError("bad_path", "The folder root is not renamed.")
    protected, reason = path_is_protected(src)
    if protected:
        raise FilesError("protected", reason or "That item is protected.", 403)
    if not src.exists():
        raise FilesError("not_found", "That file is not there.", 404)
    dest = src.parent / name
    if dest.exists():
        raise FilesError("exists", "That name is already there.")
    # Keep the destination inside the allowed root.
    resolve_inside(root, str(dest.relative_to(root.resolve())).replace("\\", "/"))
    src.rename(dest)
    shown = str(dest.relative_to(root.resolve())).replace("\\", "/")
    return {"ok": True, "root": root_id, "path": shown, "from": str(rel).replace("\\", "/")}


def move_path(
    root_id: str,
    rel: str,
    dest_rel: str,
    mounts_text: str | None = None,
) -> dict:
    """Move a file/folder under the same root (excludes apply to source and dest)."""
    root = _root_path(root_id, mounts_text)
    src = resolve_inside(root, rel)
    if src == root.resolve() or not str(rel or "").strip():
        raise FilesError("bad_path", "The folder root is not moved.")
    protected, reason = path_is_protected(src)
    if protected:
        raise FilesError("protected", reason or "That item is protected.", 403)
    if not src.exists():
        raise FilesError("not_found", "That file is not there.", 404)
    dest = resolve_inside(root, dest_rel)
    if dest == root.resolve() and not str(dest_rel or "").strip():
        dest = root / src.name
    if dest.exists():
        if dest.is_dir() and not dest.is_symlink():
            dest = dest / src.name
        if dest.exists():
            raise FilesError("exists", "That destination already exists.")
    protected_d, reason_d = path_is_protected(dest)
    if protected_d:
        raise FilesError("protected", reason_d or "That destination is protected.", 403)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    shown = str(Path(dest).resolve().relative_to(root.resolve())).replace("\\", "/")
    return {"ok": True, "root": root_id, "path": shown, "from": str(rel).replace("\\", "/")}


def search_entries(
    root_id: str,
    query: str,
    rel: str = "",
    mounts_text: str | None = None,
    *,
    limit: int = 80,
) -> dict:
    """Case-insensitive name search under a root (skips protected names)."""
    q = str(query or "").strip().lower()
    if not q:
        raise FilesError("bad_query", "Search needs a query.")
    root = _root_path(root_id, mounts_text)
    start = resolve_inside(root, rel) if str(rel or "").strip() else root.resolve()
    if not start.is_dir():
        raise FilesError("not_found", "That folder is not there.", 404)
    hits: list[dict] = []
    try:
        for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
            dirnames[:] = [d for d in dirnames if d.lower() not in PROTECTED_ENTRY_NAMES]
            base = Path(dirpath)
            for name, is_dir in [(d, True) for d in dirnames] + [(f, False) for f in filenames]:
                if name.lower() in PROTECTED_ENTRY_NAMES:
                    continue
                if q not in name.lower():
                    continue
                fp = base / name
                protected, _ = path_is_protected(fp)
                if protected:
                    continue
                try:
                    shown = str(fp.resolve().relative_to(root.resolve())).replace("\\", "/")
                except (OSError, ValueError):
                    continue
                hits.append({"name": name, "path": shown, "dir": is_dir})
                if len(hits) >= max(1, min(int(limit or 80), 200)):
                    return {"ok": True, "root": root_id, "query": query, "hits": hits, "truncated": True}
    except OSError as exc:
        raise FilesError("unavailable", "That folder cannot be searched.", 403) from exc
    return {"ok": True, "root": root_id, "query": query, "hits": hits, "truncated": False}


def grant_vault_to_user(user: str = "stickllm") -> dict:
    """Let the files helper read the unlocked vault. Refuses every other path.

    Runs as root from the service start hook. It changes ownership of the
    vault mount directory and its immediate real subdirectories only.
    """
    import pwd

    try:
        ent = pwd.getpwnam(user)
    except KeyError as exc:
        raise FilesError("no_user", "The stickllm user is not on this system.", 500) from exc
    if VAULT_MNT.is_symlink():
        return {"ok": True, "changed": False, "reason": "symlink"}
    if not vault_is_open():
        return {"ok": True, "changed": False, "reason": "locked"}
    try:
        real = VAULT_MNT.resolve()
    except OSError as exc:
        raise FilesError("bad_root", "The vault path is not usable.", 500) from exc
    if real != VAULT_MNT or str(real) in {"/", "/mnt", "/etc", "/home", "/var"}:
        return {"ok": False, "changed": False, "reason": "refused"}
    os.chown(real, ent.pw_uid, ent.pw_gid)
    os.chmod(real, 0o750)
    changed = [str(real)]
    try:
        children = list(real.iterdir())
    except OSError:
        children = []
    for child in children:
        if child.is_symlink():
            continue
        try:
            landed = child.resolve()
        except OSError:
            continue
        if landed != real and real not in landed.parents:
            continue
        if child.is_dir():
            os.chown(child, ent.pw_uid, ent.pw_gid)
            os.chmod(child, 0o750)
            changed.append(str(child))
            # ISS-100: Programs HTML saved by root gateway must stay readable by
            # stickllm-files (User=stickllm). Chown immediate files in Programs.
            if child.name == "Programs":
                try:
                    for page in child.iterdir():
                        if page.is_symlink() or not page.is_file():
                            continue
                        if not page.name.lower().endswith((".html", ".htm")):
                            continue
                        try:
                            os.chown(page, ent.pw_uid, ent.pw_gid)
                            os.chmod(page, 0o640)
                            changed.append(str(page))
                        except OSError:
                            continue
                except OSError:
                    pass
        else:
            # Rare: a file directly under the vault mount.
            try:
                os.chown(child, ent.pw_uid, ent.pw_gid)
                os.chmod(child, 0o640)
                changed.append(str(child))
            except OSError:
                continue
    return {"ok": True, "changed": True, "paths": changed}


# ---------------------------------------------------------------------------
# Structured Attachments + Byte-Range Helpers (StickApp / Direct Chat-free A0)
# ---------------------------------------------------------------------------

_RANGE_RE = re.compile(r"^\s*bytes=(\d*)-(\d*)\s*$", re.IGNORECASE)
_FILE_TOKEN_RE = re.compile(
    r"(?:(?:/a0/(?:usr/)?(?:workdir|work_dir)|vault/Documents|Documents)/)?[A-Za-z0-9._/-]+\.(?:png|jpe?g|pdf|pptx|xlsx|csv|docx|txt|webp|gif)\b",
    re.IGNORECASE,
)


def parse_http_range(header: str | None, total_size: int) -> tuple[int, int] | None:
    """Parse single HTTP Range header into inclusive ``(start, end)``.

    Returns ``None`` when no Range header was sent.
    Raises ``FilesError(..., 416)`` if invalid or out of bounds.
    """
    if not header or not str(header).strip():
        return None
    raw = str(header).strip()
    if "," in raw:
        raise FilesError("range_not_satisfiable", "Multiple byte ranges are not supported.", 416)
    m = _RANGE_RE.match(raw)
    if not m:
        raise FilesError("range_not_satisfiable", "Invalid byte range.", 416)
    s_raw, e_raw = m.group(1), m.group(2)
    if total_size <= 0:
        raise FilesError("range_not_satisfiable", "Requested byte range is out of bounds.", 416)
    if not s_raw and not e_raw:
        raise FilesError("range_not_satisfiable", "Invalid byte range.", 416)
    if not s_raw:
        suffix = int(e_raw)
        if suffix <= 0:
            raise FilesError("range_not_satisfiable", "Requested byte range is out of bounds.", 416)
        start = max(0, total_size - suffix)
        end = total_size - 1
        return start, end
    start = int(s_raw)
    if start >= total_size:
        raise FilesError("range_not_satisfiable", "Requested byte range is out of bounds.", 416)
    end = int(e_raw) if e_raw else (total_size - 1)
    if end < start:
        raise FilesError("range_not_satisfiable", "Requested byte range is out of bounds.", 416)
    end = min(end, total_size - 1)
    return start, end


def attachment_type_info(path_or_name: str | Path) -> tuple[str, str]:
    """Return ``(mime_type, ext_without_dot)`` for an allowlisted file type."""
    suffix = Path(str(path_or_name)).suffix.lower()
    mime = ATTACHMENT_ALLOWLIST.get(suffix)
    if not mime:
        raise FilesError("unsupported_file_type", "That file type is not allowlisted for attachment transfer.", 403)
    return mime, suffix.lstrip(".")


def a0_attachment_roots(
    *,
    mode: str,
    vault_open: bool,
    mounts_text: str | None = None,
    ephemeral_work: Path | None = None,
    vault_mnt: Path | None = None,
) -> list[tuple[str, Path, bool]]:
    """Return active safe ``(root_kind, root_path, vault_required)`` tuples for A0 files."""
    roots: list[tuple[str, Path, bool]] = []
    vmnt = vault_mnt if vault_mnt is not None else VAULT_MNT
    m = str(mode or "ephemeral").strip().lower()
    if m == "vault" and vault_open and (mounts_text is None or vault_is_open(mounts_text) or vmnt.is_dir()):
        if vmnt.is_dir() and not vmnt.is_symlink():
            a0w = vmnt / "addons" / "agent-zero" / "work"
            if a0w.is_dir() and not a0w.is_symlink():
                roots.append(("a0work", a0w, True))
            vdocs = vmnt / "Documents"
            if vdocs.is_dir() and not vdocs.is_symlink():
                roots.append(("vault_docs", vdocs, True))
            roots.append(("vault", vmnt, True))
        return roots
    eph = ephemeral_work if ephemeral_work is not None else EPHEMERAL_A0_WORK
    if eph.is_dir() and not eph.is_symlink():
        roots.append(("ephemeral_a0work", eph, False))
    return roots


class AttachmentRegistry:
    """In-memory + revocable registry mapping opaque ``file_id`` to safe files."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._epoch = 1
        self._entries: dict[str, dict] = {}
        self._by_key: dict[tuple[str, str, int], str] = {}

    @property
    def epoch(self) -> int:
        with self._lock:
            return self._epoch

    def invalidate_all(self, reason: str = "mode_changed") -> int:
        with self._lock:
            self._epoch += 1
            for entry in self._entries.values():
                if not entry.get("revoked"):
                    entry["revoked"] = True
                    entry["revoked_reason"] = str(reason or "mode_changed")
            self._by_key.clear()
            return self._epoch

    def register(
        self,
        *,
        root_kind: str,
        root_path: Path,
        rel_path: str,
        mode: str,
        vault_required: bool,
        display_name: str | None = None,
        context_id: str = "",
    ) -> dict:
        target = resolve_inside(root_path, rel_path)
        if target.is_symlink() or not target.is_file():
            raise FilesError("not_found", "Attachment file is missing.", 404)
        size = int(target.stat().st_size)
        if size > MAX_BYTES:
            raise FilesError("too_large", "Attachment exceeds the 32 MB limit.", 413)
        mime, ext = attachment_type_info(target)
        norm_rel = str(target.relative_to(root_path.resolve())).replace("\\", "/")
        name = (display_name or target.name).strip() or target.name
        m = str(mode or "ephemeral").strip().lower()
        with self._lock:
            key = (str(target.resolve()), m, self._epoch)
            existing_id = self._by_key.get(key)
            if existing_id and existing_id in self._entries and not self._entries[existing_id].get("revoked"):
                entry = self._entries[existing_id]
                entry["size"] = size
                return self._format_meta(entry)
            file_id = "att_" + secrets.token_hex(12)
            entry = {
                "file_id": file_id,
                "root_kind": root_kind,
                "root_path": root_path,
                "rel_path": norm_rel,
                "display_name": name,
                "mime_type": mime,
                "ext": ext,
                "size": size,
                "mode": m,
                "vault_required": bool(vault_required),
                "epoch": self._epoch,
                "context_id": str(context_id or ""),
                "created_at": int(time.time()),
                "revoked": False,
                "revoked_reason": "",
            }
            self._entries[file_id] = entry
            self._by_key[key] = file_id
            return self._format_meta(entry)

    @staticmethod
    def _format_meta(entry: dict) -> dict:
        fid = entry["file_id"]
        mime = entry["mime_type"]
        ext = entry["ext"]
        return {
            "file_id": fid,
            "display_name": entry["display_name"],
            "mime_type": mime,
            "ext": ext,
            "file_type": {"mime": mime, "ext": ext},
            "size": int(entry["size"]),
            "mode": entry["mode"],
            "accept_ranges": True,
            "url": f"/api/files/attachments/{fid}/content",
            "meta_url": f"/api/files/attachments/{fid}",
        }

    def resolve_open(
        self,
        file_id: str,
        *,
        current_mode: str,
        vault_open: bool,
        mounts_text: str | None = None,
    ) -> tuple[Path, dict]:
        fid = str(file_id or "").strip()
        if not fid:
            raise FilesError("not_found", "Unknown attachment.", 404)
        with self._lock:
            entry = self._entries.get(fid)
            cur_epoch = self._epoch
            entry_copy = dict(entry) if entry else None
        if not entry_copy:
            raise FilesError("not_found", "Attachment was not found.", 404)
        if entry_copy.get("vault_required") and not vault_open:
            raise FilesError("vault_locked", "Vault is locked.", 423)
        if entry_copy.get("revoked") or entry_copy.get("epoch") != cur_epoch:
            reason = entry_copy.get("revoked_reason") or "mode_changed"
            raise FilesError("access_revoked", f"Attachment access expired ({reason}).", 403)
        if entry_copy.get("mode") != str(current_mode or "").strip().lower():
            raise FilesError("access_revoked", "Attachment access expired after mode change.", 403)
        if entry_copy.get("vault_required") and mounts_text is not None and not vault_is_open(mounts_text):
            raise FilesError("vault_locked", "Vault is locked.", 423)
        root_path: Path = entry_copy["root_path"]
        if not root_path.is_dir() or root_path.is_symlink():
            raise FilesError("not_found", "Attachment folder is unavailable.", 404)
        target = resolve_inside(root_path, entry_copy["rel_path"])
        if target.is_symlink() or not target.is_file():
            raise FilesError("not_found", "Attachment file is missing.", 404)
        mime, ext = attachment_type_info(target)
        size = int(target.stat().st_size)
        if size > MAX_BYTES:
            raise FilesError("too_large", "Attachment exceeds the 32 MB limit.", 413)
        entry_copy["size"] = size
        entry_copy["mime_type"] = mime
        entry_copy["ext"] = ext
        return target, self._format_meta(entry_copy)


def _extract_candidate_refs(text: str) -> list[tuple[str | None, str]]:
    """Extract ``(explicit_root_hint, relative_path)`` candidates from A0 text."""
    out: list[tuple[str | None, str]] = []
    if not text:
        return out
    for m in re.finditer(r"/api/files/read\?([^\s\"')>]+)", text):
        qs = parse_qs(m.group(1))
        root_hint = (qs.get("root") or [""])[0].strip() or None
        rel = unquote((qs.get("path") or [""])[0]).strip().lstrip("/")
        if rel:
            out.append((root_hint, rel))
    for m in re.finditer(r"download_work_dir_file\?([^\s\"')>]+)", text):
        qs = parse_qs(m.group(1))
        rel = unquote((qs.get("path") or [""])[0]).strip().lstrip("/")
        if rel:
            out.append(("a0work", rel))
    for m in re.finditer(r"img:///a0/(?:usr/)?(?:workdir|work_dir)/([^\s\"')>]+)", text):
        rel = unquote(m.group(1)).strip().lstrip("/")
        if rel:
            out.append(("a0work", rel))
    for m in _FILE_TOKEN_RE.finditer(text):
        tok = m.group(0).strip()
        if tok.startswith("/a0/usr/workdir/"):
            out.append(("a0work", tok[len("/a0/usr/workdir/"):]))
        elif tok.startswith("/a0/workdir/"):
            out.append(("a0work", tok[len("/a0/workdir/"):]))
        elif tok.startswith("/a0/work_dir/"):
            out.append(("a0work", tok[len("/a0/work_dir/"):]))
        elif tok.startswith("vault/Documents/"):
            out.append(("vault_docs", tok[len("vault/Documents/"):]))
        elif tok.startswith("Documents/"):
            out.append(("vault_docs", tok[len("Documents/"):]))
        else:
            out.append((None, tok.lstrip("/")))
    return out


def _resolve_candidate_attachment(
    root_hint: str | None,
    rel_path: str,
    roots: list[tuple[str, Path, bool]],
    *,
    mode: str,
    registry: AttachmentRegistry,
    context_id: str = "",
) -> dict | None:
    suffix = Path(rel_path).suffix.lower()
    if suffix not in ATTACHMENT_ALLOWLIST:
        return None
    for root_kind, root_path, vault_req in roots:
        if root_hint == "vault_docs" and root_kind not in ("vault_docs", "vault"):
            continue
        if root_hint == "vault" and root_kind not in ("vault", "vault_docs"):
            continue
        if root_hint == "a0work" and root_kind not in ("a0work", "ephemeral_a0work"):
            continue
        candidates = [rel_path]
        if root_kind in ("a0work", "ephemeral_a0work") and "/" not in rel_path:
            candidates.append(f"documents/{rel_path}")
        if root_kind == "vault" and not rel_path.startswith("Documents/"):
            candidates.append(f"Documents/{rel_path}")
        for cand in candidates:
            try:
                return registry.register(
                    root_kind=root_kind,
                    root_path=root_path,
                    rel_path=cand,
                    mode=mode,
                    vault_required=vault_req,
                    context_id=context_id,
                )
            except FilesError:
                continue
    return None


def extract_and_register_a0_attachments(
    payload: dict,
    *,
    mode: str,
    vault_open: bool,
    registry: AttachmentRegistry,
    roots_override: list[tuple[str, Path, bool]] | None = None,
    mounts_text: str | None = None,
    ephemeral_work: Path | None = None,
    vault_mnt: Path | None = None,
) -> tuple[dict, list[dict]]:
    """Scan an A0 poll/response payload and attach structured attachment metadata."""
    if not isinstance(payload, dict):
        return payload, []
    roots = (
        list(roots_override)
        if roots_override is not None
        else a0_attachment_roots(
            mode=mode,
            vault_open=vault_open,
            mounts_text=mounts_text,
            ephemeral_work=ephemeral_work,
            vault_mnt=vault_mnt,
        )
    )
    if not roots:
        return payload, []
    ctx = str(payload.get("context") or payload.get("chat_id") or "")
    collected: list[dict] = []
    seen_ids: set[str] = set()

    def _collect_from_text(text: str) -> list[dict]:
        found: list[dict] = []
        local_seen: set[str] = set()
        for hint, rel in _extract_candidate_refs(text):
            meta = _resolve_candidate_attachment(
                hint, rel, roots, mode=mode, registry=registry, context_id=ctx
            )
            if meta is None:
                continue
            fid = meta["file_id"]
            if fid not in local_seen:
                local_seen.add(fid)
                found.append(meta)
            if fid not in seen_ids:
                seen_ids.add(fid)
                collected.append(meta)
        return found

    if isinstance(payload.get("logs"), list):
        for item in payload["logs"]:
            if not isinstance(item, dict):
                continue
            parts = [str(item.get("heading") or ""), str(item.get("content") or "")]
            if isinstance(item.get("kvps"), dict):
                parts.append(json.dumps(item["kvps"], default=str))
            item_atts = _collect_from_text("\n".join(parts))
            if item_atts:
                item["attachments"] = item_atts

    if isinstance(payload.get("steps"), list):
        for step in payload["steps"]:
            if not isinstance(step, dict):
                continue
            text = f"{step.get('heading') or ''}\n{step.get('content') or ''}"
            step_atts = _collect_from_text(text)
            if step_atts:
                step["attachments"] = step_atts

    for top_key in ("final", "response", "text", "content"):
        val = payload.get(top_key)
        if isinstance(val, str) and val:
            _collect_from_text(val)

    if collected:
        payload["attachments"] = list(collected)
    return payload, collected
