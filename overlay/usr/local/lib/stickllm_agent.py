#!/usr/bin/env python3
"""Agent Zero gates for StickLLM.

ISS-076: vault lock is ephemeral-only — dockerd / Agent Zero are not hard-gated
on the LUKS vault mount. When the vault is locked, A0 uses tmpfs under
``/run/stickllm/a0-ephemeral`` (no durable chats/secrets). Unlock enables vault
save, HF in settings, and durable A0 chats. The public image still lives beside
models on STICKLLM-DATA / host SSD. Keys stay on the USB settings partition when
unlocked.

The UI is not mounted under /agent. A paired TLS listener on port 5443 proxies
to the loopback UI with no path or body rewriting. This module does not log
API keys, vault passcodes, or chat text.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VAULT_MNT = Path(os.environ.get("STICKLLM_VAULT_MNT", "/var/lib/stickllm/vault"))
SETTINGS_MNT = Path(os.environ.get("STICKLLM_SETTINGS_MNT", "/mnt/stickllm-settings"))
HOST_MNT = Path(os.environ.get("STICKLLM_HOST_MNT", "/mnt/stickllm-host"))
ADDON = VAULT_MNT / "addons" / "agent-zero"
PORTABLE = SETTINGS_MNT / "agent-zero"
# ISS-076: when vault/settings are locked, bind A0 state under tmpfs instead.
EPHEMERAL_ADDON = Path(
    os.environ.get("STICKLLM_A0_EPHEMERAL", "/run/stickllm/a0-ephemeral")
)
EPHEMERAL_PORTABLE = EPHEMERAL_ADDON / "portable"
STATUS_PATH = Path(os.environ.get("STICKLLM_AGENT_STATUS", "/run/stickllm/agent-status.json"))
PULL_LOG = Path(os.environ.get("STICKLLM_AGENT_PULL_LOG", "/run/stickllm/agent-pull.log"))
PIN_PATH = Path(
    os.environ.get(
        "STICKLLM_AGENT_PIN",
        str(Path(__file__).resolve().parent.parent / "share" / "stickllm" / "agent-zero.pin"),
    )
)
# 12 GiB. The test boot used df's 1K blocks (12*1024*1024). Below this, do not pull.
MIN_FREE_BYTES = 12 * 1024 * 1024 * 1024
DOCKER_DIR_NAME = "stickllm-docker"
# 0.6.0 (A1): the stick's own ext4 data partition (STICKLLM-DATA) can hold
# the docker data-root, so Agent Zero works without a host SSD.
DATA_MNT = Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
# "usb", "ssd" or "auto" (default). Portable: on the settings partition.
DOCKER_DRIVE_PREF = Path(os.environ.get(
    "STICKLLM_DOCKER_DRIVE_PREF", str(SETTINGS_MNT / "agent-docker-drive")))
# Default OS path (0.6.3). A0PRE1 also allows a Data-side seed at
# $DATA/stickllm/a0-seed — resolved by effective_seed_dir() (never re-enable
# squashfs seed for ab; STICKLLM_A0_SEED stays 0).
_DEFAULT_OS_SEED = Path("/opt/stickllm/docker")
SEED_DIR = Path(os.environ.get(
    "STICKLLM_A0_DOCKER_DIR",
    os.environ.get("STICKLLM_A0_SEED_DIR", str(_DEFAULT_OS_SEED))))
DATA_A0_SEED = Path(os.environ.get(
    "STICKLLM_A0_DATA_SEED",
    str(Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data")) / "stickllm" / "a0-seed"),
))
MOVE_STATUS = Path(os.environ.get(
    "STICKLLM_A0_MOVE_STATUS", "/run/stickllm/a0-move.json"))
# Agent Zero image bundled on the ISO (scripts/lib/a0_bundle.py).
A0_BUNDLE_DIRS = tuple(Path(p) for p in os.environ.get(
    "STICKLLM_A0_BUNDLE_DIRS",
    "/run/live/medium/stickllm/agent-zero:/lib/live/mount/medium/stickllm/agent-zero"
    ":/mnt/stickllm-data/stickllm/agent-zero",
).split(":") if p)
A0_LOCAL_REPO = "stickllm/agent-zero"
# llama-server stays on 127.0.0.1:8080. The container reaches it through a
# relay bound only to this bridge address, not through 0.0.0.0.
LLAMA_BRIDGE_HOST = "172.30.0.1"
LLAMA_BRIDGE_PORT = 8080
# Static StickLLM apps only. Same bridge address as the llama relay, never 0.0.0.0.
APPS_BRIDGE_PORT = 8081
# open_app control. Bridge and loopback only, never 0.0.0.0 and never the LAN.
OPEN_APP_PORT = 8082
EGRESS_PROXY_PORT = int(os.environ.get("STICKLLM_EGRESS_PROXY_PORT", "18080"))
EGRESS_EVENTS = Path(os.environ.get("STICKLLM_EGRESS_EVENTS", "/run/stickllm/agent-egress-events.json"))
WEB_MODE_PATH = Path(os.environ.get("STICKLLM_WEB_MODE_PATH", "/run/stickllm/web-mode.json"))
# Host-local Tor HTTP CONNECT tunnel (stickllm-web-mode). Egress runs on the host.
TOR_HTTP_TUNNEL = os.environ.get("STICKLLM_TOR_HTTP", "127.0.0.1:9080")
WEB_MODE_MODES = ("internet", "tor", "none")
SECCOMP_PROFILE = Path(os.environ.get(
    "STICKLLM_AGENT_SECCOMP",
    "/usr/local/share/stickllm/agent-zero-seccomp.json",
))
EGRESS_SCAN_LIB = Path(os.environ.get(
    "STICKLLM_EGRESS_SCAN",
    "/usr/local/lib/stickllm_egress_scan.py",
))
EGRESS_EXT_SRC = Path(os.environ.get(
    "STICKLLM_EGRESS_EXT",
    "/usr/local/share/stickllm/agent-zero-egress-extension.py",
))
ALWAYS_BLOCK_HOSTS = (
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
    "instance-data",
    "instance-data.ec2.internal",
    "routify-file-proxy-sg.oss-ap-southeast-1.aliyuncs.com",
    "sanmaohe.oss-cn-beijing.aliyuncs.com",
)
# ISS-091: cloud LLM API hosts — blocked by egress when session mode ≠ public.
CLOUD_LLM_HOST_SUFFIXES = (
    "api.openai.com",
    "openai.com",
    "api.anthropic.com",
    "anthropic.com",
    "api.groq.com",
    "groq.com",
    "openrouter.ai",
    "api.openrouter.ai",
    "generativelanguage.googleapis.com",
    "api.mistral.ai",
    "api.cohere.ai",
    "api.cohere.com",
    "api.together.xyz",
    "together.xyz",
    "api.fireworks.ai",
    "api.perplexity.ai",
    "api.x.ai",
    "api.deepseek.com",
    "openai.azure.com",
    "cognitiveservices.azure.com",
    "x.ai",
    "mistral.ai",
    "deepseek.com",
    "perplexity.ai",
    "fireworks.ai",
    "cohere.com",
    "cohere.ai",
)
LLAMA_BRIDGE_SUBNET = "172.30.0.0/24"
LLAMA_BRIDGE_IFACE = "stickllm-a0"
LLAMA_BASE = f"http://{LLAMA_BRIDGE_HOST}:{LLAMA_BRIDGE_PORT}/v1"
# Directory ids under ui/apps. The desktop label for minesweeper is minesweep.
APPS_URL_IDS = (
    "minesweeper",
    "solitaire",
    "tetris",
    "notepad",
    "calculator",
    "files",
    "media",
    "monitor",
)
# Catalog apps (0.5.2): open_app can open them once installed, install_app
# asks the user to install one (they confirm on their own screen). docs is
# ONLYOFFICE Docs at /apps/docs/. Everything goes through the open-app
# control on 172.30.0.1:8082 and the loopback gateway: the container's
# firewall only reaches 8080-8082 on the bridge, never the add-on ports.
CATALOG_APP_IDS = ("docs", "tasks-md", "paisa", "trilium", "node-red", "comfyui")
CATALOG_APP_NAMES = {
    "docs": "ONLYOFFICE Office (documents, spreadsheets, slides)",
    "tasks-md": "Tasks.md Tasks (task boards)",
    "paisa": "Paisa Budget (personal finance)",
    "trilium": "Trilium Notes",
    "node-red": "Node-RED",
    "comfyui": "ComfyUI (image generation)",
}
APP_ID_ALIASES = {
    "onlyoffice": "docs",
    "onlyoffice-docs": "docs",
    "office": "docs",
    "documents": "docs",
    "nodered": "node-red",
    "node_red": "node-red",
    "trilium-notes": "trilium",
    "notes": "trilium",
    "tasks.md": "tasks-md",
    "tasksmd": "tasks-md",
    "tasks": "tasks-md",
    "todo": "tasks-md",
    "budget": "paisa",
    "comfy": "comfyui",
    "comfy-ui": "comfyui",
}
# Gateway catalog row id for each agent id (docs is the onlyoffice row).
CATALOG_ROW_IDS = {"docs": "onlyoffice"}
APPS_NOTE = (
    "StickLLM apps are at http://172.30.0.1:8081/apps/<id>/ "
    "(minesweeper, solitaire, tetris, notepad, calculator, files, media, monitor)."
)
# Apps whose page sets window.stickllmApp, so app_state and app_act work.
# The rest open with open_app only.
APPS_PLAYABLE_IDS = ("minesweeper", "solitaire", "tetris", "notepad", "calculator", "files")
APPS_PLAYABLE_NOTE = (
    "app_state and app_act work for minesweeper, solitaire, tetris, notepad, calculator, and files. "
    "media and monitor open with open_app only. "
    "If an app was just added, start a new Agent Zero chat so old context does not hide it."
)
OPEN_APP_RULE = (
    "When the user says open/start/show an app, use open_app, not the browser tool."
)
# Pinned agent0ai/agent-zero v2.15 (same as v2.14) lists this chat provider in
# conf/model_providers.yaml. It speaks OpenAI /v1 through litellm hosted_vllm.
LOCAL_PROVIDER = "llama_cpp"
# A stuck model call must fail into the Agent Zero chat instead of spinning.
MODEL_TIMEOUT = 90
EMBED_REPO = "sentence-transformers/all-MiniLM-L6-v2"
AGENT_PORT = 5099
AGENT_TLS_PORT = 5443
NFT_TABLE = "stickllm_agent"
SSD_MISSING = "Mount a drive for Agent Zero"
LOW_SPACE_MESSAGE = "The host drive needs about 12 GB free before Agent Zero can be installed"
NEEDS_INSTALL_MESSAGE = "Agent Zero is not installed yet"


def parse_pin(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip()
    return out


def load_pin(path: Path | None = None) -> dict[str, str]:
    pin_path = path or PIN_PATH
    data = parse_pin(pin_path.read_text(encoding="utf-8"))
    digest = data.get("amd64_digest") or ""
    if not digest.startswith("sha256:") or len(digest) != 7 + 64:
        raise ValueError("agent-zero pin is missing an amd64 digest")
    if not data.get("version") or not data.get("image"):
        raise ValueError("agent-zero pin is missing image or version")
    return data


def image_ref(pin: dict[str, str] | None = None) -> str:
    data = pin or load_pin()
    return f"{data['image']}@{data['amd64_digest']}"


def local_tag(pin: dict[str, str] | None = None) -> str:
    """Tag the stick runs. A bundle load (docker 20.10, classic store) keeps no
    RepoDigests, so the digest ref alone cannot find a loaded image."""
    data = pin or load_pin()
    return f"{A0_LOCAL_REPO}:{data['version']}"


def config_digest(pin: dict[str, str] | None = None) -> str:
    data = pin or load_pin()
    value = data.get("config_digest") or ""
    return value if value.startswith("sha256:") and len(value) == 71 else ""


def _repo_names(image: str) -> set[str]:
    names = {image}
    short = image
    for prefix in ("docker.io/", "index.docker.io/", "registry-1.docker.io/"):
        if short.startswith(prefix):
            short = short[len(prefix):]
    names.add(short)
    if short.startswith("library/"):
        names.add(short[len("library/"):])
    names |= {"docker.io/" + n for n in list(names) if "/" in n and not n.startswith("docker.io/")}
    return names


def image_on_disk(root: Path | None = None, ref: str | None = None) -> bool | None:
    """Is the pinned image in the docker data-root, without starting dockerd?

    dockerd records ``repo@sha256:...`` for an image pulled by digest in
    ``<data-root>/image/<driver>/repositories.json``. None means unknown (no
    data-root, or a layout without that file); callers then ask dockerd.
    """
    if root is None:
        root = choose_docker_root()
    if root is None:
        return None
    ref = ref or image_ref()
    image, _, digest = ref.partition("@")
    if not digest:
        return None
    image_dir = Path(root) / "image"
    if not image_dir.is_dir():
        return False  # dockerd never ran on this data-root: nothing is pulled
    files = sorted(image_dir.glob("*/repositories.json"))
    if not files:
        return None
    names = _repo_names(image)
    # A bundle load records only "stickllm/agent-zero:<version>" -> image id
    # (= config digest). Accept that when it is the pinned config.
    try:
        pin = load_pin()
        tag, cfg = local_tag(pin), config_digest(pin)
    except (OSError, ValueError):
        tag, cfg = "", ""
    tag_names = _repo_names(A0_LOCAL_REPO)
    for path in files:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        repos = doc.get("Repositories") if isinstance(doc, dict) else None
        if not isinstance(repos, dict):
            continue
        for repo, refs in repos.items():
            if not isinstance(refs, dict):
                continue
            if repo in names and f"{repo}@{digest}" in refs:
                return True
            if cfg and repo in tag_names:
                want = repo + ":" + tag.rpartition(":")[2]
                if refs.get(want) == cfg:
                    return True
    return False


def _read_mounts(mounts_text: str | None = None) -> str:
    if mounts_text is not None:
        return mounts_text
    mounts_file = os.environ.get("STICKLLM_MOUNTS_FILE")
    if mounts_file:
        try:
            return Path(mounts_file).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    try:
        return Path("/proc/self/mounts").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def vault_mounted(path: Path | None = None, mounts_text: str | None = None) -> bool:
    """True only when path is a mount point. A plain directory is not enough."""
    target = str(path or VAULT_MNT)
    text = _read_mounts(mounts_text)
    if mounts_text is not None or os.environ.get("STICKLLM_MOUNTS_FILE"):
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == target:
                return True
        return False
    try:
        if os.path.ismount(target):
            return True
    except OSError:
        return False
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == target:
            return True
    return False


def settings_mounted(path: Path | None = None, mounts_text: str | None = None) -> bool:
    return vault_mounted(path or SETTINGS_MNT, mounts_text)


def docker_may_start(is_mounted: bool | None = None) -> bool:
    """ISS-076: vault lock does not block dockerd / Agent Zero.

    ``is_mounted`` is kept for callers/tests but is ignored — the graph lives on
    STICKLLM-DATA / host SSD, not inside the LUKS vault. Return True when a
    docker data-root can be resolved or DATA/SSD is mounted.
    """
    del is_mounted  # legacy vault-mount arg; no longer a hard gate
    try:
        if docker_data_root(use_env=True) is not None:
            return True
    except Exception:
        pass
    return bool(usb_data_mounted() or host_ssd_mounted())


def addon_root(*, vault_open: bool | None = None) -> Path:
    """Vault add-on tree when unlocked; else ephemeral tmpfs (ISS-076)."""
    open_ = vault_mounted() if vault_open is None else bool(vault_open)
    return ADDON if open_ else EPHEMERAL_ADDON


def portable_root(*, settings_open: bool | None = None) -> Path:
    """USB settings portable tree when unlocked; else ephemeral (ISS-076)."""
    open_ = settings_mounted() if settings_open is None else bool(settings_open)
    return PORTABLE if open_ else EPHEMERAL_PORTABLE


def ensure_ephemeral_addon_tree(root: Path | None = None) -> Path:
    """Create ephemeral A0 dirs under /run (tmpfs) for locked-vault mode."""
    base = Path(root) if root is not None else EPHEMERAL_ADDON
    for sub in ("state", "work", "memory", "logs", "plugins", "plugin-data", "empty-ro", "quarantine"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    for nested in ("plugin-data/_goal/goals", "plugin-data/_orchestrator/data"):
        (base / nested).mkdir(parents=True, exist_ok=True)
    port = base / "portable"
    for sub in (
        "",
        "prompts",
        "instruments",
        "skills",
        "model-config",
    ):
        (port / sub if sub else port).mkdir(parents=True, exist_ok=True)
    # Touch files docker will bind-mount (missing file → create-as-dir failure).
    for name in (".env", "settings.json", "egress.json", "open-app.token"):
        path = port / name
        if not path.exists():
            try:
                if name.endswith(".json"):
                    path.write_text("{}\n", encoding="utf-8")
                else:
                    path.write_text("", encoding="utf-8")
            except OSError:
                pass
    return base


def scrub_unencrypted_agent_secrets(data_root: Path | None = None) -> list[str]:
    """Remove A0 key/secret files that a run left on the unencrypted USB DATA (ISS-172).

    A0 reads and writes its API keys in usr/.env, usr/secrets.env and
    usr/settings.json. Those paths are bind mounts onto the LUKS settings
    partition, the vault or /run tmpfs, so nothing should land in the docker
    graph. This sweeps container writable layers (overlay2 diff dirs) for the
    same file names anyway, plus legacy plain copies, and deletes them. Only
    these exact names under a0/usr and a0/tmp are touched; image layers hold
    none of them. Returns the removed paths relative to the data root.
    """
    base = Path(data_root) if data_root is not None else DATA_MNT
    removed: list[str] = []
    names = (".env", "secrets.env", "settings.json")
    candidates: list[Path] = []
    try:
        for diff in sorted((base / "stickllm-docker" / "overlay2").glob("*/diff")):
            for sub in ("a0/usr", "a0/tmp"):
                for name in names:
                    candidates.append(diff / sub / name)
            candidates.append(diff / "a0" / ".env")
    except OSError:
        pass
    for legacy in ("agent-zero", "a0", "stickllm-agent"):
        for name in names:
            candidates.append(base / legacy / name)
            candidates.append(base / legacy / "usr" / name)
    for path in candidates:
        try:
            if not path.is_file() or path.is_symlink():
                continue
            size = path.stat().st_size
            try:
                with open(path, "r+b") as fh:
                    fh.write(b"\0" * size)
                    fh.flush()
                    os.fsync(fh.fileno())
            except OSError:
                pass
            path.unlink()
            removed.append(str(path.relative_to(base)))
        except (OSError, ValueError):
            continue
    return removed

def agent_http_allowed(require_pair: bool, authorized: bool) -> bool:
    """Unpaired browsers are refused. Loopback callers are already authorized."""
    if require_pair and not authorized:
        return False
    return True


def pull_allowed(free_bytes: int | None) -> bool:
    """True when the host SSD folder (not the vault) has enough free space."""
    if free_bytes is None:
        return False
    try:
        return int(free_bytes) >= MIN_FREE_BYTES
    except (TypeError, ValueError):
        return False


def free_bytes(path: Path) -> int | None:
    target = path if path.exists() else path.parent
    try:
        st = os.statvfs(str(target))  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return None
    return int(st.f_bavail) * int(st.f_frsize)


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _under_vault(path: Path) -> bool:
    return _under(path, VAULT_MNT)


def host_mount_points(mounts_text: str | None = None) -> list[str]:
    """Mount points of the host SSD tree. An unmounted folder does not count."""
    root = str(HOST_MNT)
    found: list[str] = []
    for line in _read_mounts(mounts_text).splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        mp = parts[1]
        if mp == root or mp.startswith(root + os.sep) or mp.startswith(root + "/"):
            if mp not in found:
                found.append(mp)
    return found


def host_ssd_mounted(mounts_text: str | None = None) -> bool:
    return bool(host_mount_points(mounts_text))


def _recorded_model_dirs() -> list[Path]:
    """Models folders the product already recorded. Usernames are not hardcoded."""
    out: list[Path] = []
    env = os.environ.get("STICKLLM_MODELS_DIR", "").strip()
    if env:
        out.append(Path(env))
    models_file = Path(os.environ.get("STICKLLM_MODELS_DIR_FILE", "/run/stickllm/models-dir.json"))
    try:
        doc = json.loads(models_file.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("path"):
            out.append(Path(str(doc["path"])))
    except (OSError, json.JSONDecodeError):
        pass
    root = ""
    vault_json = Path(os.environ.get("STICKLLM_VAULT_JSON", "/run/stickllm/vault.json"))
    try:
        doc = json.loads(vault_json.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            root = str(doc.get("root") or "").strip()
    except (OSError, json.JSONDecodeError):
        root = ""
    if not root:
        meta = Path(os.environ.get("STICKLLM_VAULT_META_ROOT", "/var/lib/stickllm/vault-meta/root"))
        try:
            root = meta.read_text(encoding="utf-8").strip()
        except OSError:
            root = ""
    if root and not root.startswith("/dev/"):
        rp = Path(root)
        if rp.name.lower() == "models":
            out.append(rp)
        else:
            out.append(rp / "models")
            out.append(rp.parent / "models")
    return out


def _path_on_mounts(path: Path, mounts: list[str]) -> bool:
    text = str(path)
    for mp in mounts:
        if text == mp or text.startswith(mp + "/") or text.startswith(mp + os.sep):
            return True
    return False


def discover_models_dir(mounts: list[str]) -> Path | None:
    for cand in _recorded_model_dirs():
        if cand.is_dir() and _path_on_mounts(cand, mounts) and not _under_vault(cand):
            return cand
    best: Path | None = None
    best_depth = 99
    skip = {"proc", "sys", "dev", "lost+found", DOCKER_DIR_NAME}
    for mp in mounts:
        root = Path(mp)
        if not root.is_dir():
            continue
        for dirpath, dirnames, _files in os.walk(root):
            current = Path(dirpath)
            try:
                rel = current.relative_to(root)
            except ValueError:
                dirnames[:] = []
                continue
            depth = 0 if str(rel) == "." else len(rel.parts)
            if depth > 4:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
            if current.name == "models" and depth < best_depth and not _under_vault(current):
                best = current
                best_depth = depth
                dirnames[:] = []
    return best


def docker_data_root(
    *,
    models: Path | None = None,
    mounts: list[str] | None = None,
    override: str | None = None,
    use_env: bool = True,
) -> Path | None:
    """Public image folder on the host SSD, beside the known models directory.

    ``<host mount>/home/<user>/stickllm-docker`` is one example of that layout.
    It is not the only allowed path, and no username is special-cased.
    """
    if override is None and use_env:
        override = os.environ.get("STICKLLM_DOCKER_DIR", "").strip() or None
    if override:
        path = Path(override)
        if _under_vault(path):
            return None
        return path
    if mounts is None:
        mounts = host_mount_points()
    if not mounts and models is None:
        return None
    chosen = models
    if chosen is None and mounts:
        chosen = discover_models_dir(mounts)
    if chosen is not None:
        dest = chosen.parent / DOCKER_DIR_NAME
        if not _under_vault(dest):
            return dest
    if mounts:
        dest = Path(mounts[0]) / DOCKER_DIR_NAME
        if not _under_vault(dest):
            return dest
    return None


def usb_data_mounted(mounts_text: str | None = None) -> bool:
    root = str(DATA_MNT)
    for line in _read_mounts(mounts_text).splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == root:
            return True
    return False


def docker_drive_pref() -> str:
    try:
        value = DOCKER_DRIVE_PREF.read_text(encoding="utf-8").strip().lower()
    except OSError:
        # 0.6.3: Agent Zero ships preinstalled on the stick — default USB.
        return "usb"
    return value if value in ("usb", "ssd", "auto") else "usb"



def _seed_meta_at(root: Path) -> dict | None:
    for name in ("stickllm-docker.json", "stickllm-seed.json"):
        path = root / name
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and (root / "image").is_dir():
            return doc
    return None


def effective_seed_dir() -> Path:
    """OS seed if present; else A0PRE1 Data-side seed; else configured SEED_DIR.

    Env STICKLLM_A0_SEED_DIR / STICKLLM_A0_DOCKER_DIR wins when set explicitly
    to a ready tree. Never puts A0 into OS squashfs for ab builds.
    """
    # Explicit env pointing at a ready tree.
    for key in ("STICKLLM_A0_DOCKER_DIR", "STICKLLM_A0_SEED_DIR"):
        raw = os.environ.get(key)
        if raw:
            p = Path(raw)
            if _seed_meta_at(p) is not None:
                return p
    if _seed_meta_at(SEED_DIR) is not None:
        return SEED_DIR
    if _seed_meta_at(_DEFAULT_OS_SEED) is not None:
        return _DEFAULT_OS_SEED
    if _seed_meta_at(DATA_A0_SEED) is not None:
        return DATA_A0_SEED
    return SEED_DIR


def seed_meta() -> dict | None:
    """Metadata for a bindable A0 docker seed (OS path or Data a0-seed)."""
    return _seed_meta_at(effective_seed_dir())


def seed_ready() -> bool:
    return seed_meta() is not None


def installed_graph_ready() -> bool:
    """True when a bindable A0 docker seed is present (OS or Data)."""
    return seed_ready()


def seed_matches_pin(pin: dict | None = None) -> bool:
    meta = seed_meta()
    if not meta:
        return False
    try:
        data = pin or load_pin()
    except (OSError, ValueError):
        return False
    return (
        str(meta.get("config_digest") or "") == str(data.get("config_digest") or "")
        and str(meta.get("amd64_digest") or "") == str(data.get("amd64_digest") or "")
    )


def write_move_status(doc: dict) -> None:
    MOVE_STATUS.parent.mkdir(parents=True, exist_ok=True)
    tmp = MOVE_STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc) + "\n", encoding="utf-8")
    tmp.replace(MOVE_STATUS)


def read_move_status() -> dict:
    try:
        doc = json.loads(MOVE_STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def set_docker_drive_pref(value: str) -> None:
    if value not in ("usb", "ssd", "auto"):
        raise ValueError("pref must be usb, ssd, or auto")
    DOCKER_DRIVE_PREF.parent.mkdir(parents=True, exist_ok=True)
    DOCKER_DRIVE_PREF.write_text(value + "\n", encoding="utf-8")



def _bind_ro(src: Path, dst: Path) -> None:
    """Bind-mount src read-only at dst (Linux stick runtime)."""
    dst.mkdir(parents=True, exist_ok=True)
    # Already mounted?
    try:
        mounts = Path("/proc/self/mounts").read_text(encoding="utf-8")
    except OSError:
        mounts = ""
    if f" {dst.as_posix()} " in mounts or mounts.endswith(f" {dst.as_posix()}\n"):
        return
    proc = subprocess.run(
        ["mount", "--bind", str(src), str(dst)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise OSError(proc.stderr or f"bind {src} -> {dst} failed")
    subprocess.run(
        ["mount", "-o", "remount,ro,bind", str(dst)],
        capture_output=True, text=True, check=False,
    )


def _copy_special_file(src: Path, dst: Path) -> None:
    """Copy one filesystem object, recreating devices/FIFOs (A0DEV1 / ISS-338).

    ``shutil.copy2`` / ``copytree`` raise ``Errno 6`` on Docker
    ``volumes/backingFsBlockDev`` and overlay whiteouts. Match bake-time
    ``a0_data_seed.copy_tree_preserving_hardlinks`` behaviour for these nodes.
    """
    import stat as statmod

    if src.is_symlink():
        dst.symlink_to(os.readlink(src))
        return
    try:
        st = src.lstat()
    except OSError:
        return
    mode = st.st_mode
    if statmod.S_ISREG(mode):
        shutil.copy2(src, dst, follow_symlinks=False)
        return
    if statmod.S_ISCHR(mode) or statmod.S_ISBLK(mode):
        os.mknod(dst, mode, st.st_rdev)
        try:
            os.chmod(dst, statmod.S_IMODE(mode))
        except OSError:
            pass
        return
    if statmod.S_ISFIFO(mode):
        os.mkfifo(dst, statmod.S_IMODE(mode))
        return
    # Sockets / unknown: skip (not required for bindable A0 data-root).


def _copy_tree_small(src: Path, dst: Path) -> None:
    """Copy a small metadata tree; recreate device nodes instead of copy2."""
    if dst.exists():
        return
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=False)
        try:
            shutil.copystat(src, dst, follow_symlinks=False)
        except OSError:
            pass
        for root, dirs, files in os.walk(src, followlinks=False):
            rel = Path(root).relative_to(src)
            dest_root = dst / rel
            dest_root.mkdir(parents=True, exist_ok=True)
            # Symlink-to-dir entries land in dirs; recreate, do not walk into.
            keep: list[str] = []
            for name in dirs:
                s_path = Path(root) / name
                if s_path.is_symlink():
                    _copy_special_file(s_path, dest_root / name)
                else:
                    keep.append(name)
            dirs[:] = keep
            for name in files:
                _copy_special_file(Path(root) / name, dest_root / name)
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    _copy_special_file(src, dst)


def repair_reference_store(seed_image: Path, root_image: Path) -> list[str]:
    """Put back a truncated docker reference store from the read-only seed.

    An unclean power-off — the stick pulled out, or the host cut — can leave
    ``image/<driver>/repositories.json`` zero length. dockerd then fails every
    start with "invalid image <digest>, failed to verify" followed by
    "Couldn't create reference store repository: EOF", so Agent Zero never
    comes up again and nothing retries it. The file is only a tiny
    tag -> digest index and the seed carries the authoritative copy, so
    restoring it is safe; layer content is never touched.
    """
    healed: list[str] = []
    try:
        candidates = sorted(seed_image.glob("*/repositories.json"))
    except OSError:
        return healed
    for src in candidates:
        try:
            if src.stat().st_size <= 0:
                continue
            dst = root_image / src.parent.name / "repositories.json"
            if dst.is_file() and dst.stat().st_size > 0:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            healed.append(str(dst))
        except OSError:
            continue
    return healed


def _layer_file_executable(path: Path) -> bool:
    """True when execute bits are set and the file has content.

    A power-cut mid-``docker load`` can leave 0-byte layer files with the
    original mode/mtime (ext4 journalled metadata only). Those look
    \"executable\" by mode but give ``exec format error`` at ``docker run``.
    """
    try:
        st = path.stat()
        return bool(st.st_mode & 0o111) and st.st_size > 0
    except OSError:
        return False


def _overlay_layer_dirs(overlay: Path) -> list[Path]:
    """overlay2 content layer dirs (skip the ``l/`` link farm)."""
    if not overlay.is_dir():
        return []
    out: list[Path] = []
    try:
        for ent in overlay.iterdir():
            if ent.name == "l" or not ent.is_dir():
                continue
            out.append(ent)
    except OSError:
        return []
    return out


# Critical runtime files: a 0-byte copy in ANY layer means the graph is poison
# (power-cut mid-load). A later layer with a good bash must not hide this.
_OVERLAY_CRITICAL_RELS = (
    "diff/usr/bin/bash",
    "diff/bin/bash",
    "diff/usr/bin/dash",
    "diff/usr/bin/sh",
    "diff/bin/sh",
    "diff/lib64/ld-linux-x86-64.so.2",
    "diff/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
    "diff/usr/lib64/ld-linux-x86-64.so.2",
    "diff/usr/lib/x86_64-linux-gnu/libc.so.6",
    "diff/lib/x86_64-linux-gnu/libc.so.6",
    "diff/lib64/libc.so.6",
)


def overlay_bash_state(root: Path | None = None) -> str:
    """Bash/sh/libc/ld presence under ``root/overlay2/*/diff``.

    Returns ``ok``, ``not_exec`` (mode or empty), ``missing`` (layers present,
    no bash), or ``no_overlay``.

    Any 0-byte critical file in any layer → ``not_exec`` immediately (even if
    another layer has a usable bash).
    """
    root = root or SEED_DIR
    overlay = Path(root) / "overlay2"
    layers = _overlay_layer_dirs(overlay)
    if not layers:
        return "no_overlay"
    bash_ok: bool | None = None
    try:
        for ent in layers:
            for rel in _OVERLAY_CRITICAL_RELS:
                path = ent / rel
                if path.is_symlink():
                    continue
                if not path.is_file():
                    continue
                try:
                    st = path.stat()
                except OSError:
                    continue
                if st.st_size <= 0:
                    return "not_exec"
                if rel.endswith(("/bash", "/dash", "/sh")):
                    bash_ok = _layer_file_executable(path) or bool(bash_ok)
    except OSError:
        return "missing"
    if bash_ok:
        return "ok"
    if bash_ok is None:
        return "missing"
    return "not_exec"


def repair_overlay2_link_farm(root: Path | None = None) -> dict:
    """Recreate ``overlay2/l/<short>`` → ``../<layer>/diff`` from each layer ``link`` file.

    A0SYM1 / ISS-337: bake copy can drop symlink-to-dir shortlinks while leaving
    layer dirs + their ``link`` files intact. Dockerd then fails readlink on
    ``overlay2/l/…``. Safe to call repeatedly; never overwrites a good symlink.
    """
    root = Path(root) if root is not None else Path(SEED_DIR)
    overlay = root / "overlay2"
    out: dict = {"ok": False, "created": 0, "skipped": 0, "root": str(root)}
    if not overlay.is_dir():
        out["error"] = "overlay2_missing"
        return out
    link_dir = overlay / "l"
    try:
        link_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        out["error"] = f"mkdir_l_failed:{exc}"
        return out
    try:
        for ent in overlay.iterdir():
            if ent.name == "l" or not ent.is_dir() or ent.is_symlink():
                continue
            meta = ent / "link"
            diff = ent / "diff"
            if not meta.is_file() or not diff.is_dir():
                continue
            try:
                short = meta.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if not short or "/" in short or short in (".", ".."):
                continue
            dest = link_dir / short
            target = f"../{ent.name}/diff"
            if dest.is_symlink():
                try:
                    if os.readlink(dest) == target:
                        out["skipped"] += 1
                        continue
                except OSError:
                    pass
                try:
                    dest.unlink()
                except OSError as exc:
                    out["error"] = f"unlink_failed:{dest}:{exc}"
                    return out
            elif dest.exists():
                out["skipped"] += 1
                continue
            try:
                dest.symlink_to(target)
            except OSError as exc:
                out["error"] = f"symlink_failed:{dest}:{exc}"
                return out
            out["created"] += 1
    except OSError as exc:
        out["error"] = f"walk_failed:{exc}"
        return out
    out["ok"] = True
    return out


def overlay_link_farm_broken(root: Path | None = None) -> bool:
    """True when ``overlay2/l`` is empty/missing links or has dangling symlinks.

    Empty ``l/`` (A0SYM1 bake drop) makes dockerd fail ``readlink …/overlay2/l/…``
    the same way dangling targets do — treat both as a broken link farm.
    """
    root = root or SEED_DIR
    link_dir = Path(root) / "overlay2" / "l"
    overlay = Path(root) / "overlay2"
    if not overlay.is_dir():
        return False
    # Layer dirs present but no shortlink farm → unusable graph (A0SYM1 / ISS-337).
    layer_dirs = 0
    try:
        for ent in overlay.iterdir():
            if ent.name == "l":
                continue
            if ent.is_dir() and not ent.is_symlink():
                layer_dirs += 1
    except OSError:
        return True
    if layer_dirs > 0 and (not link_dir.is_dir()):
        return True
    if not link_dir.is_dir():
        return False
    saw_symlink = False
    try:
        for link in link_dir.iterdir():
            if not link.is_symlink():
                continue
            saw_symlink = True
            try:
                target = Path(os.readlink(link))
            except OSError:
                return True
            # Docker stores relative targets like ``../<id>/diff``.
            resolved = (link_dir / target) if not target.is_absolute() else target
            if not resolved.exists():
                return True
    except OSError:
        return True
    if layer_dirs > 0 and not saw_symlink:
        return True
    return False


def seed_layers_executable(seed: Path | None = None) -> bool:
    """False when squashfs/NTFS bake stripped +x from layer binaries (bash 644).

    Also require a usable python interpreter when present. Checking bash alone
    let first-boot Agent Zero crash-loop on ``/usr/bin/python3: Permission
    denied`` while bash was already +x — the desk looked hung for minutes.

    Missing bash in layer diffs is **not** handled here (tiny bind-mount test
    seeds have no bash). Use ``graph_corrupt_reason`` / ``overlay_bash_state``
    for ISS-075 detection on the writable DATA root.
    """
    seed = seed or SEED_DIR
    overlay = seed / "overlay2"
    if not overlay.is_dir():
        return False
    bash_ok: bool | None = None
    python_ok: bool | None = None
    try:
        for ent in _overlay_layer_dirs(overlay):
            for rel in ("diff/usr/bin/bash", "diff/bin/bash"):
                bash = ent / rel
                if bash.is_file():
                    bash_ok = _layer_file_executable(bash) or bool(bash_ok)
            for rel in (
                "diff/usr/bin/python3.13",
                "diff/usr/bin/python3.12",
                "diff/usr/bin/python3",
                "diff/opt/venv-a0/bin/python",
                "diff/opt/pyenv/versions/3.12.4/bin/python3.12",
                "diff/opt/pyenv/versions/3.12.4/bin/python3",
                "diff/opt/pyenv/versions/3.12.4/bin/python",
            ):
                py = ent / rel
                if py.is_file() or py.is_symlink():
                    # Follow symlink to the real binary when it exists in-tree.
                    target = py
                    try:
                        if py.is_symlink():
                            target = (py.parent / os.readlink(py)).resolve()
                    except OSError:
                        target = py
                    python_ok = _layer_file_executable(target if target.is_file() else py) or bool(
                        python_ok
                    )
    except OSError:
        return False
    # No bash found — treat as OK so we do not force a useless materialize
    # on incomplete test seeds. Runtime DATA corruption uses graph_corrupt_reason.
    if bash_ok is None:
        return True
    if not bash_ok:
        return False
    # Python missing from layers is fine; python present but not executable is not.
    if python_ok is False:
        return False
    return True


# docker run / runc failures that mean the writable DATA graph is unusable.
_CORRUPT_GRAPH_ERR = re.compile(
    r"stat /bin/(?:ba)?sh: no such file"
    r"|exec /bin/(?:ba)?sh: exec format error"
    r"|exec format error"
    r"|error creating overlay mount"
    r"|error mounting.*overlay"
    r"|failed to create shim"
    r"|create shim"
    r"|readlink .*: no such file"
    r"|OCI runtime (?:create )?failed"
    r"|overlay2/.+: no such file",
    re.I,
)


def looks_like_corrupt_graph_error(text: str) -> bool:
    """True when docker/runc stderr points at a broken overlay2 graph (ISS-075)."""
    return bool(_CORRUPT_GRAPH_ERR.search(text or ""))


def graph_corrupt_reason(root: Path | None = None) -> str | None:
    """Why the active docker data-root looks unusable, or None if it looks fine.

    Checks the **writable** root (USB DATA / SSD), not only the ISO seed.
    A tagged image with a broken overlay must not skip install forever.
    """
    if root is None:
        root = choose_docker_root()
    if root is None:
        return None
    root = Path(root)
    if not root.is_dir():
        return None
    image_dir = root / "image"
    overlay = root / "overlay2"
    # Nothing seeded yet — ensure_seeded / install owns that path.
    # PermissionError: stickllm-test cannot read root-only docker roots (lab diag).
    try:
        image_ok = image_dir.is_dir()
        overlay_ok = overlay.is_dir()
    except PermissionError:
        return "docker_root_unreadable"
    if not image_ok and not overlay_ok:
        return None
    try:
        repos = sorted(image_dir.glob("*/repositories.json")) if image_ok else []
    except PermissionError:
        return "docker_root_unreadable"
    for path in repos:
        try:
            if path.stat().st_size <= 0:
                return "empty_repositories_json"
        except OSError:
            return "repositories_json_unreadable"
    if image_ok and not overlay_ok:
        return "overlay2_missing"
    if not overlay_ok:
        return None
    if overlay_link_farm_broken(root):
        return "overlay2_dangling_links"
    bash = overlay_bash_state(root)
    if bash == "not_exec":
        return "bin_bash_not_executable"
    # Image metadata present but layers cannot provide /bin/bash → corrupt graph.
    claims_image = bool(repos) or bool(image_on_disk(root))
    if claims_image and bash == "missing":
        return "bin_bash_missing"
    if claims_image and bash == "no_overlay":
        return "overlay2_empty"
    if bash == "ok" and not seed_layers_executable(root):
        return "layer_exec_bits_broken"
    return None


def unmount_overlay_binds(root: Path) -> int:
    """Best-effort umount of ``overlay2/*/diff`` RO binds. Returns count."""
    overlay = Path(root) / "overlay2"
    if not overlay.is_dir():
        return 0
    try:
        mounts = Path("/proc/self/mounts").read_text(encoding="utf-8")
    except OSError:
        mounts = ""
    count = 0
    for ent in _overlay_layer_dirs(overlay):
        diff = ent / "diff"
        needle = f" {diff.as_posix()} "
        if needle not in mounts and not mounts.endswith(f" {diff.as_posix()}\n"):
            continue
        proc = subprocess.run(
            ["umount", "-l", str(diff)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            count += 1
    return count


def _prune_broken_graphs(parent: Path, keep: Path | None = None, limit: int = 1) -> None:
    """Keep at most ``limit`` ``stickllm-docker.broken.*`` siblings."""
    try:
        broken = sorted(
            (p for p in parent.iterdir() if p.name.startswith(f"{DOCKER_DIR_NAME}.broken.")),
            key=lambda p: p.name,
            reverse=True,
        )
    except OSError:
        return
    kept = 0
    for path in broken:
        if keep is not None and path == keep:
            kept += 1
            continue
        if kept < limit:
            kept += 1
            continue
        try:
            shutil.rmtree(path, ignore_errors=True)
        except OSError:
            continue


def reseed_corrupt_graph(root: Path | None = None, *, reason: str = "") -> dict:
    """Quarantine a broken writable docker graph and re-attach from the ISO seed.

    Caller **must** stop Agent Zero containers and halt ``stickllm-dockerd``
    first — otherwise overlay binds stay busy and the quarantine rename fails.
    Matches the lab ISS-075 recovery (move aside corrupt graph → ensure-seeded).
    """
    out: dict = {
        "ok": False,
        "root": "",
        "reason": (reason or "")[:200],
        "copied": False,
        "mounted": False,
    }
    if root is None:
        root = choose_docker_root()
    if root is None:
        out["error"] = "no_docker_root"
        return out
    root = Path(root)
    out["root"] = str(root)
    if not seed_ready():
        out["error"] = "no_seed"
        return out
    if not seed_matches_pin():
        out["error"] = "seed_pin_mismatch"
        return out
    out["unmounted"] = unmount_overlay_binds(root)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    broken = root.parent / f"{root.name}.broken.{stamp}"
    try:
        if root.exists():
            root.rename(broken)
            out["quarantined"] = str(broken)
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # In-place wipe when rename fails (e.g. cross-device / busy name).
        out["rename_error"] = f"{exc.__class__.__name__}: {exc}"[:200]
        # Include volumes/network/… — a half-copied volumes/ (Errno 6 mid-copy)
        # would otherwise be skipped by ensure_seeded's ``not dst.exists()`` gate.
        for name in (
            "overlay2", "image", "containers", "containerd", "runtimes", "tmp",
            "volumes", "network", "plugins", "buildkit", "trust", "swarm",
        ):
            path = root / name
            if not path.exists():
                continue
            unmount_overlay_binds(root)
            try:
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink(missing_ok=True)
            except OSError:
                continue
        root.mkdir(parents=True, exist_ok=True)
    res = ensure_seeded(root)
    out["ok"] = bool(res.get("ok"))
    out["mounted"] = bool(res.get("mounted"))
    out["copied"] = bool(res.get("copied"))
    for key in ("error", "repaired", "seed_chmod_fixed", "data_chmod_fixed", "mounts"):
        if key in res:
            out[key] = res[key]
    if not out["ok"] and "error" not in out:
        out["error"] = res.get("error") or "reseed_incomplete"
    # After a successful reseed, drop older quarantines (USB space).
    if out["ok"]:
        _prune_broken_graphs(root.parent, keep=broken if broken.exists() else None, limit=1)
    # Final layer check on the new root.
    why = graph_corrupt_reason(root)
    if why:
        out["ok"] = False
        out["error"] = out.get("error") or why
        out["still_corrupt"] = why
    return out


LOAD_INCOMPLETE_NAME = "a0-load.inprogress"
SMOKE_PENDING_NAME = "a0-smoke.pending"


def load_incomplete_marker(data_mnt: Path | None = None) -> Path:
    base = Path(data_mnt) if data_mnt is not None else DATA_MNT
    return base / "stickllm" / LOAD_INCOMPLETE_NAME


def smoke_pending_marker(data_mnt: Path | None = None) -> Path:
    base = Path(data_mnt) if data_mnt is not None else DATA_MNT
    return base / "stickllm" / SMOKE_PENDING_NAME


def mark_load_incomplete() -> None:
    """Write DATA marker before docker load; cleared after sync → smoke-pending."""
    path = load_incomplete_marker()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    # Mid-load is not a smoke-pending state.
    try:
        smoke_pending_marker().unlink(missing_ok=True)
    except OSError:
        pass


def mark_smoke_pending() -> None:
    """After load+sync succeed: replace in-progress with smoke-only pending.

    Next start/install with this marker must smoke-only — never wipe the graph
    (a smoke timeout must not destroy a healthy image on the next run).
    """
    path = smoke_pending_marker()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"pending": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    try:
        load_incomplete_marker().unlink(missing_ok=True)
    except OSError:
        pass


def clear_load_incomplete() -> None:
    try:
        load_incomplete_marker().unlink(missing_ok=True)
    except OSError:
        pass


def clear_smoke_pending() -> None:
    try:
        smoke_pending_marker().unlink(missing_ok=True)
    except OSError:
        pass


def clear_load_and_smoke_markers() -> None:
    clear_load_incomplete()
    clear_smoke_pending()


def load_was_interrupted() -> bool:
    return load_incomplete_marker().is_file()


def smoke_is_pending() -> bool:
    return smoke_pending_marker().is_file()


def _delete_broken_docker_roots(parent: Path) -> int:
    """Delete every ``stickllm-docker.broken.*`` sibling (do not keep 8 GB copies)."""
    deleted = 0
    try:
        broken = [
            p for p in parent.iterdir() if p.name.startswith(f"{DOCKER_DIR_NAME}.broken.")
        ]
    except OSError:
        return 0
    for path in broken:
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            deleted += 1
        except OSError:
            continue
    return deleted


def _is_a0_repo_name(name: str) -> bool:
    low = str(name or "").lower()
    return (
        "agent-zero" in low
        or low.startswith("stickllm/agent-zero")
        or "agent0ai/agent-zero" in low
    )


def _repositories_map(doc: object) -> dict | None:
    """Docker's real shape is ``{\"Repositories\": {repo: {ref: id}}}``."""
    if not isinstance(doc, dict):
        return None
    repos = doc.get("Repositories")
    if isinstance(repos, dict):
        return repos
    return None


def _read_repositories_file(path: Path) -> dict | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None
    return _repositories_map(doc)


def _write_repositories_file(path: Path, repos: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"Repositories": repos}), encoding="utf-8")
    tmp.replace(path)


def _chain_ids_from_diff_ids(diff_ids: list[str]) -> list[str]:
    """Docker overlay2 chain-ID derivation from RootFS.diff_ids."""
    out: list[str] = []
    parent = ""
    for raw in diff_ids:
        d = str(raw or "").strip()
        if not d.startswith("sha256:") or len(d) != 71:
            continue
        if not parent:
            cid = d
        else:
            cid = "sha256:" + hashlib.sha256(f"{parent} {d}".encode("utf-8")).hexdigest()
        out.append(cid)
        parent = cid
    return out


def _bundle_diff_ids() -> list[str]:
    """Prefer ``diff_ids`` from the on-stick bundle manifest when present."""
    info = bundle_info()
    if not info:
        return []
    raw = info.get("diff_ids") or info.get("DiffIDs") or []
    if not isinstance(raw, list):
        return []
    return [str(x) for x in raw if isinstance(x, str) and x.startswith("sha256:")]


def _is_sha256_id(value: object) -> bool:
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
        return False
    hexpart = value[7:]
    return all(c in "0123456789abcdef" for c in hexpart.lower())


def _imagedb_config_diff_ids(
    image_driver: Path, image_id: str
) -> tuple[list[str] | None, str | None]:
    """Read RootFS.diff_ids from ``imagedb/content/sha256/<id>``.

    Returns ``(diff_ids, error)``. ``error`` is ``missing`` / ``unreadable`` /
    ``invalid`` when the config cannot be trusted; callers must not orphan-sweep
    or full-wipe when a non-A0 config fails.
    """
    hex_id = image_id[7:] if image_id.startswith("sha256:") else image_id
    if len(hex_id) != 64 or not all(c in "0123456789abcdef" for c in hex_id.lower()):
        return None, "invalid"
    cfg_path = image_driver / "imagedb" / "content" / "sha256" / hex_id
    if not cfg_path.is_file():
        return None, "missing"
    try:
        raw = cfg_path.read_text(encoding="utf-8")
        if not raw.strip():
            return None, "unreadable"
        doc = json.loads(raw)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None, "unreadable"
    if not isinstance(doc, dict):
        return None, "invalid"
    if "rootfs" not in doc and "RootFS" not in doc:
        return None, "invalid"
    rootfs = doc.get("rootfs") if "rootfs" in doc else doc.get("RootFS")
    if not isinstance(rootfs, dict):
        return None, "invalid"
    if "diff_ids" not in rootfs and "DiffIDs" not in rootfs:
        return None, "invalid"
    diffs = rootfs.get("diff_ids") if "diff_ids" in rootfs else rootfs.get("DiffIDs")
    if not isinstance(diffs, list):
        return None, "invalid"
    if not diffs:
        return None, "invalid"
    out: list[str] = []
    for x in diffs:
        if not _is_sha256_id(x):
            return None, "invalid"
        out.append(str(x))
    return out, None


def _layerdb_dir(image_driver: Path) -> Path:
    return image_driver / "layerdb" / "sha256"


def _imagedb_ids(image_driver: Path) -> set[str]:
    cfg_dir = image_driver / "imagedb" / "content" / "sha256"
    if not cfg_dir.is_dir():
        return set()
    out: set[str] = set()
    try:
        for ent in cfg_dir.iterdir():
            if ent.is_file() and len(ent.name) == 64:
                out.add("sha256:" + ent.name)
    except OSError:
        return set()
    return out


def _layerdb_chain_ids(layerdb: Path) -> set[str]:
    if not layerdb.is_dir():
        return set()
    out: set[str] = set()
    try:
        for ent in layerdb.iterdir():
            if ent.is_dir() and len(ent.name) == 64:
                out.add("sha256:" + ent.name)
    except OSError:
        return set()
    return out


def _driver_has_graph_entries(image_driver: Path) -> bool:
    return bool(_imagedb_ids(image_driver) or _layerdb_chain_ids(_layerdb_dir(image_driver)))


def _image_dir_drivers(image_dir: Path) -> set[Path]:
    if not image_dir.is_dir():
        return set()
    try:
        return {p for p in image_dir.iterdir() if p.is_dir()}
    except OSError:
        return set()


def _known_a0_image_ids(a0_ids: set[str]) -> set[str]:
    known = set(a0_ids)
    try:
        cfg = config_digest()
    except Exception:
        cfg = ""
    if cfg:
        known.add(cfg)
    return known


def _driver_foreign_imagedb(image_driver: Path, a0_ids: set[str]) -> bool:
    """True when imagedb has any config id outside the known A0 set."""
    known = _known_a0_image_ids(a0_ids)
    return bool(_imagedb_ids(image_driver) - known)


def _driver_foreign_layerdb(image_driver: Path, a0_ids: set[str]) -> bool:
    """True when layerdb has chains we cannot positively attribute to A0."""
    known = _known_a0_image_ids(a0_ids)
    a0_chains = _positive_a0_chains(image_driver, known)
    return bool(_layerdb_chain_ids(_layerdb_dir(image_driver)) - a0_chains)


def _driver_only_a0(image_driver: Path, a0_ids: set[str], *, require_layer_attr: bool) -> bool:
    """True when the driver holds no foreign (non-A0) content.

    ``require_layer_attr``: for empty/missing repos, unattributable layerdb
    chains are treated as foreign. For trusted A0-named repos, mid-load orphan
    layers (config absent) are still wiped via full engine wipe.
    """
    if _driver_foreign_imagedb(image_driver, a0_ids):
        return False
    if require_layer_attr and _driver_foreign_layerdb(image_driver, a0_ids):
        return False
    return True


def _cache_id_for_chain(layerdb: Path, chain_id: str) -> str:
    hex_id = chain_id[7:] if chain_id.startswith("sha256:") else chain_id
    path = layerdb / hex_id / "cache-id"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _normalize_chain_id(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if value.startswith("sha256:"):
        return value if _is_sha256_id(value) else ""
    if len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower()):
        return "sha256:" + value
    return ""


def _layerdb_parent(layerdb: Path, chain_id: str) -> str:
    """Best-effort parent chain id (empty when absent/unreadable)."""
    parent, _err = _layerdb_parent_status(layerdb, chain_id)
    return parent or ""


def _layerdb_parent_status(
    layerdb: Path, chain_id: str
) -> tuple[str | None, str | None]:
    """Return ``(parent_id, error)`` for a layerdb entry's ``parent`` file.

    ``error`` is ``missing`` / ``empty`` / ``unreadable`` when the parent link
    cannot be trusted. A successful empty-base parent is ``("", None)``.
    """
    hex_id = chain_id[7:] if chain_id.startswith("sha256:") else chain_id
    path = layerdb / hex_id / "parent"
    if not path.exists():
        return None, "missing"
    try:
        if path.stat().st_size <= 0:
            return None, "empty"
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None, "unreadable"
    if not raw.strip():
        return None, "empty"
    parent = _normalize_chain_id(raw)
    if not parent:
        return None, "unreadable"
    return parent, None


def _known_non_a0_base_chains(image_driver: Path, a0_ids: set[str]) -> set[str]:
    """First chain-id of every readable non-A0 image config (true base layers)."""
    known_a0 = _known_a0_image_ids(a0_ids)
    bases: set[str] = set()
    for iid in _imagedb_ids(image_driver):
        if iid in known_a0:
            continue
        diffs, err = _imagedb_config_diff_ids(image_driver, iid)
        if err or not diffs:
            continue
        chains = _chain_ids_from_diff_ids(diffs)
        if chains:
            bases.add(chains[0])
    return bases


def _foreign_layer_parent_unreadable(
    layerdb: Path,
    a0_chains: set[str],
    *,
    known_base_chains: set[str] | None = None,
    scan_all_when_no_a0: bool = False,
) -> str | None:
    """Return ``layer_parent_unreadable`` if a non-A0 / foreign parent link is bad.

    True base layers (diff_ids index 0) may lack a parent file. Everything else
    with missing / empty / unreadable ``parent`` fails closed. When
    ``a0_chains`` is empty, only scan when ``scan_all_when_no_a0`` is set (known
    non-A0 content); otherwise leave A0-only mid-load orphans alone.
    """
    if not layerdb.is_dir():
        return None
    bases = known_base_chains or set()
    try:
        entries = list(layerdb.iterdir())
    except OSError:
        return "layer_parent_unreadable"
    if not a0_chains and not scan_all_when_no_a0:
        return None
    for ent in entries:
        if not ent.is_dir() or len(ent.name) != 64:
            continue
        cid = "sha256:" + ent.name
        if a0_chains and cid in a0_chains:
            continue
        _parent, perr = _layerdb_parent_status(layerdb, cid)
        if perr:
            if cid in bases and perr in ("missing", "empty"):
                continue
            return "layer_parent_unreadable"
    return None


def _drivers_parent_unreadable(
    drivers: set[Path],
    a0_ids: set[str],
    *,
    non_a0_ids: set[str] | None = None,
) -> str | None:
    """Parent-file gate before any wipe decision (selective or full)."""
    non_a0 = non_a0_ids or set()
    for driver in drivers:
        layerdb = _layerdb_dir(driver)
        known_a0 = _known_a0_image_ids(a0_ids)
        a0_chains = _positive_a0_chains(driver, known_a0)
        bases = _known_non_a0_base_chains(driver, a0_ids)
        scan_all = bool(non_a0) or _driver_foreign_imagedb(driver, a0_ids)
        err = _foreign_layer_parent_unreadable(
            layerdb,
            a0_chains,
            known_base_chains=bases,
            scan_all_when_no_a0=scan_all,
        )
        if err:
            return err
    return None


def _a0_chains_safe_to_delete(
    layerdb: Path,
    a0_chains: set[str],
    *,
    known_base_chains: set[str] | None = None,
) -> tuple[set[str], str | None]:
    """Fail-safe: A0 chains safe to delete, or error if parent links are untrusted.

    Keeps A0 ancestors of any non-A0 layerdb entry (transitive). If any non-A0
    entry that is not a proven true base (diff_ids index 0) has a missing,
    empty, or unreadable ``parent`` file, delete nothing and return
    ``layer_parent_unreadable`` — never fail open.
    """
    if not a0_chains or not layerdb.is_dir():
        return set(a0_chains), None
    bases = known_base_chains or set()
    parent_err = _foreign_layer_parent_unreadable(
        layerdb, a0_chains, known_base_chains=bases, scan_all_when_no_a0=False
    )
    if parent_err:
        return set(), parent_err
    shared: set[str] = set()
    try:
        entries = list(layerdb.iterdir())
    except OSError:
        return set(), "layer_parent_unreadable"
    for ent in entries:
        if not ent.is_dir() or len(ent.name) != 64:
            continue
        cid = "sha256:" + ent.name
        if cid in a0_chains:
            continue
        parent, perr = _layerdb_parent_status(layerdb, cid)
        if perr:
            continue  # already gated above
        if parent in a0_chains:
            shared.add(parent)
    # Transitive: walk each shared chain's parent while still inside the A0 set.
    keep = set(shared)
    for start in list(shared):
        cur = start
        seen: set[str] = set()
        while cur in a0_chains and cur not in seen:
            keep.add(cur)
            seen.add(cur)
            parent = _layerdb_parent(layerdb, cur)
            if not parent or parent not in a0_chains:
                break
            cur = parent
    return a0_chains - keep, None


def _all_layer_refs_for_image_ids(
    image_driver: Path, image_ids: set[str]
) -> tuple[set[str], set[str], str | None]:
    """Return (chain_ids, cache_ids, error) for the given image config digests.

    ``error`` is set when any image config cannot be read — caller must not
    orphan-sweep using a partial keep-set.
    """
    chains: set[str] = set()
    caches: set[str] = set()
    layerdb = _layerdb_dir(image_driver)
    for iid in image_ids:
        diffs, err = _imagedb_config_diff_ids(image_driver, iid)
        if err or diffs is None:
            return set(), set(), f"non_a0_config_{err or 'unreadable'}"
        for cid in _chain_ids_from_diff_ids(diffs):
            chains.add(cid)
            cache = _cache_id_for_chain(layerdb, cid)
            if cache:
                caches.add(cache)
    return chains, caches, None


def _surface_reflash_status(out: dict) -> None:
    """Publish wipe fail-safe to status.json (not only /tmp wipe JSON)."""
    err = out.get("error")
    if not isinstance(err, str) or not err.startswith("reflash_required"):
        return
    try:
        write_status(
            "error",
            image_present=True,
            message=f"Agent image on DATA is damaged ({err}). Retry after free space, or reflash.",
            wipe_error=err,
            wipe_reason=str(out.get("reason") or "")[:200],
        )
    except Exception:
        pass


def _remove_overlay_cache(root: Path, cache_id: str) -> bool:
    if not cache_id or cache_id in (".", "..") or "/" in cache_id or "\\" in cache_id:
        return False
    path = root / "overlay2" / cache_id
    if not path.exists():
        return False
    try:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _remove_layerdb_chain(layerdb: Path, chain_id: str) -> bool:
    hex_id = chain_id[7:] if chain_id.startswith("sha256:") else chain_id
    path = layerdb / hex_id
    if not path.exists():
        return False
    try:
        shutil.rmtree(path, ignore_errors=True)
        return True
    except OSError:
        return False


def _full_docker_graph_wipe(root: Path) -> dict:
    """Wipe docker engine state for an A0-only graph — never user volumes/plugins."""
    unmount_overlay_binds(root)
    removed: list[str] = []
    # Match the historical wipe surface. Do NOT touch volumes / plugins / swarm /
    # trust / buildkit — those can hold user or add-on data.
    for name in (
        "overlay2",
        "image",
        "containers",
        "tmp",
        "network",
        "containerd",
        "runtimes",
    ):
        path = root / name
        if not path.exists():
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            removed.append(name)
        except OSError:
            continue
    root.mkdir(parents=True, exist_ok=True)
    return {"full_wipe": True, "removed": removed}


def _positive_a0_chains(driver: Path, a0_ids: set[str]) -> set[str]:
    """Chain-IDs we can positively attribute to A0 (bundle + readable A0 configs)."""
    a0_diff_ids = list(_bundle_diff_ids())
    for iid in a0_ids:
        diffs, err = _imagedb_config_diff_ids(driver, iid)
        if err or diffs is None:
            continue
        a0_diff_ids.extend(diffs)
    seen: set[str] = set()
    ordered: list[str] = []
    for d in a0_diff_ids:
        if d not in seen:
            seen.add(d)
            ordered.append(d)
    return set(_chain_ids_from_diff_ids(ordered))


def _remove_chain_set(
    root: Path,
    layerdb: Path,
    chains: set[str],
    *,
    keep_chains: set[str],
    keep_caches: set[str],
) -> tuple[int, int]:
    layers_removed = 0
    caches_removed = 0
    for cid in list(chains):
        if cid in keep_chains:
            continue
        cache = _cache_id_for_chain(layerdb, cid)
        if _remove_layerdb_chain(layerdb, cid):
            layers_removed += 1
        if cache and cache not in keep_caches and _remove_overlay_cache(root, cache):
            caches_removed += 1
    return layers_removed, caches_removed


def wipe_a0_image(root: Path | None = None, *, reason: str = "") -> dict:
    """Remove Agent Zero image/layers from the shared docker root (dockerd stopped).

    Mid-load power-cuts leave 0-byte files in overlay2/layerdb with the image
    config absent, so ``docker rmi <tag>`` is a no-op. Rules:

    * Full engine wipe (not volumes/plugins) only when inventory is trusted and
      imagedb/layerdb hold nothing but positively attributed A0.
    * Bad/missing repos, empty repos with foreign content, malformed non-A0 refs,
      or unreadable/invalid non-A0 configs: fail-safe — never full-wipe or
      orphan-sweep; only delete positively attributed A0 chains that are not
      parents of non-A0 layerdb entries; return ``ok=False`` / ``reflash_required``.
    * Trusted shared root: remove A0 chains (excluding non-A0 keep-set) and
      orphan-sweep only when non-A0 configs are fully readable.
    """
    out: dict = {
        "ok": False,
        "reason": (reason or "")[:200],
        "root": "",
        "kept_marker": True,
        "full_wipe": False,
    }
    if root is None:
        root = choose_docker_root()
    if root is None:
        out["error"] = "no_docker_root"
        return out
    root = Path(root)
    out["root"] = str(root)
    out["broken_deleted"] = _delete_broken_docker_roots(root.parent)

    image_dir = root / "image"
    repos_paths = sorted(image_dir.glob("*/repositories.json")) if image_dir.is_dir() else []
    non_a0_ids: set[str] = set()
    a0_ids: set[str] = set()
    repos_unsafe = False
    repos_why = ""
    for repos_path in repos_paths:
        try:
            if repos_path.stat().st_size <= 0:
                repos_unsafe = True
                repos_why = repos_why or "repositories_unreadable"
                continue
        except OSError:
            repos_unsafe = True
            repos_why = repos_why or "repositories_unreadable"
            continue
        repos = _read_repositories_file(repos_path)
        if repos is None:
            repos_unsafe = True
            repos_why = repos_why or "repositories_unreadable"
            continue
        for repo, refs in repos.items():
            is_a0 = _is_a0_repo_name(str(repo))
            if not isinstance(refs, dict):
                # L3: malformed non-A0 refs → fail-safe (never skip silently).
                if not is_a0:
                    repos_unsafe = True
                    repos_why = repos_why or "repositories_malformed_refs"
                continue
            target = a0_ids if is_a0 else non_a0_ids
            for _ref, iid in refs.items():
                if _is_sha256_id(iid):
                    target.add(str(iid))
                elif not is_a0:
                    repos_unsafe = True
                    repos_why = repos_why or "repositories_malformed_id"

    drivers = {p.parent for p in repos_paths} | _image_dir_drivers(image_dir)
    if not drivers:
        drivers = {image_dir / "overlay2"} if (image_dir / "overlay2").is_dir() else set()

    def _abort_parent_unreadable(why: str = "layer_parent_unreadable") -> dict:
        out["ok"] = False
        out["keep_error"] = why
        out["error"] = f"reflash_required:{why}"
        out["layers_removed"] = 0
        out["caches_removed"] = 0
        out["repos_keys_removed"] = 0
        out["full_wipe"] = False
        if not load_was_interrupted():
            mark_load_incomplete()
        clear_smoke_pending()
        out["marker"] = str(load_incomplete_marker())
        _surface_reflash_status(out)
        return out

    # Parent-file status first — before any wipe decision (incl. early full wipe).
    check_drivers = drivers or _image_dir_drivers(image_dir)
    parent_gate = _drivers_parent_unreadable(
        check_drivers, a0_ids, non_a0_ids=non_a0_ids
    )
    if parent_gate:
        return _abort_parent_unreadable(parent_gate)

    # L1: repositories.json missing while imagedb/layerdb still has entries.
    if not repos_paths:
        if any(_driver_has_graph_entries(d) for d in drivers) or (
            image_dir.is_dir() and any(_driver_has_graph_entries(d) for d in _image_dir_drivers(image_dir))
        ):
            repos_unsafe = True
            repos_why = repos_why or "repositories_missing"
        elif not (image_dir.is_dir() and any(image_dir.iterdir())):
            # Re-check parents on the (possibly empty) driver set before full wipe.
            if _drivers_parent_unreadable(check_drivers, a0_ids, non_a0_ids=non_a0_ids):
                return _abort_parent_unreadable()
            details = _full_docker_graph_wipe(root)
            out.update(details)
            if not load_was_interrupted():
                mark_load_incomplete()
            clear_smoke_pending()
            out["ok"] = True
            out["marker"] = str(load_incomplete_marker())
            return out

    # L2: empty repos may hide foreign imagedb/layerdb; A0-named repos still
    # full-wipe mid-load orphans, but never when imagedb has a non-A0 config.
    if not non_a0_ids and not repos_unsafe:
        repos_empty = True
        for repos_path in repos_paths:
            repos = _read_repositories_file(repos_path)
            if repos:
                repos_empty = False
                break
        foreign = False
        for driver in check_drivers:
            if not _driver_only_a0(
                driver, a0_ids, require_layer_attr=repos_empty or not a0_ids
            ):
                foreign = True
                break
        if foreign:
            repos_unsafe = True
            repos_why = repos_why or (
                "repositories_empty_foreign_graph" if repos_empty or not a0_ids else "imagedb_foreign_config"
            )
        else:
            # Foreign layerdb with bad parents (require_layer_attr=False path).
            if _drivers_parent_unreadable(check_drivers, a0_ids, non_a0_ids=non_a0_ids):
                return _abort_parent_unreadable()
            # Also block when positive A0 chains exist beside unreadable foreign parents.
            for driver in check_drivers:
                known_a0 = _known_a0_image_ids(a0_ids)
                a0_chains = _positive_a0_chains(driver, known_a0)
                bases = _known_non_a0_base_chains(driver, a0_ids)
                err = _foreign_layer_parent_unreadable(
                    _layerdb_dir(driver),
                    a0_chains,
                    known_base_chains=bases,
                    scan_all_when_no_a0=False,
                )
                if err:
                    return _abort_parent_unreadable(err)
            details = _full_docker_graph_wipe(root)
            out.update(details)
            if not load_was_interrupted():
                mark_load_incomplete()
            clear_smoke_pending()
            out["ok"] = True
            out["marker"] = str(load_incomplete_marker())
            return out

    # Selective / fail-safe path. Parent check every driver before any deletion.
    per_driver: list[tuple[Path, set[str], set[str], set[str], bool]] = []
    fail_safe_any = False
    for driver in drivers:
        keep_chains: set[str] = set()
        keep_caches: set[str] = set()
        keep_err: str | None = None
        if non_a0_ids and not repos_unsafe:
            keep_chains, keep_caches, keep_err = _all_layer_refs_for_image_ids(driver, non_a0_ids)
        fail_safe = repos_unsafe or bool(keep_err)
        if fail_safe:
            fail_safe_any = True
        if keep_err:
            out["keep_error"] = keep_err
        if repos_unsafe:
            out["repos_error"] = repos_why or "repositories_unreadable"

        known_a0 = _known_a0_image_ids(a0_ids)
        a0_chains = _positive_a0_chains(driver, known_a0)
        layerdb = _layerdb_dir(driver)
        bases = _known_non_a0_base_chains(driver, a0_ids)
        # Always gate on parent links (readable repositories.json included).
        a0_chains, parent_err = _a0_chains_safe_to_delete(
            layerdb, a0_chains, known_base_chains=bases
        )
        if parent_err:
            return _abort_parent_unreadable(parent_err)
        per_driver.append((driver, a0_chains, keep_chains, keep_caches, fail_safe))

    unmount_overlay_binds(root)
    layers_removed = 0
    caches_removed = 0
    for driver, a0_chains, keep_chains, keep_caches, fail_safe in per_driver:
        layerdb = _layerdb_dir(driver)
        known_a0 = _known_a0_image_ids(a0_ids)
        lr, cr = _remove_chain_set(
            root, layerdb, a0_chains, keep_chains=keep_chains, keep_caches=keep_caches
        )
        layers_removed += lr
        caches_removed += cr

        if not fail_safe and layerdb.is_dir():
            orphans = {
                "sha256:" + ent.name
                for ent in layerdb.iterdir()
                if ent.is_dir() and ("sha256:" + ent.name) not in keep_chains
            }
            lr, cr = _remove_chain_set(
                root, layerdb, orphans, keep_chains=keep_chains, keep_caches=keep_caches
            )
            layers_removed += lr
            caches_removed += cr

        for iid in list(known_a0):
            hex_id = iid[7:]
            cfg = driver / "imagedb" / "content" / "sha256" / hex_id
            try:
                cfg.unlink(missing_ok=True)
            except OSError:
                pass

    removed_keys = 0
    for repos_path in repos_paths:
        repos = _read_repositories_file(repos_path)
        if repos is None:
            continue
        changed = False
        for key in list(repos.keys()):
            if _is_a0_repo_name(str(key)):
                repos.pop(key, None)
                removed_keys += 1
                changed = True
        if changed:
            try:
                _write_repositories_file(repos_path, repos)
            except OSError:
                continue

    out["repos_keys_removed"] = removed_keys
    out["layers_removed"] = layers_removed
    out["caches_removed"] = caches_removed
    if not load_was_interrupted():
        mark_load_incomplete()
    clear_smoke_pending()
    out["marker"] = str(load_incomplete_marker())

    if fail_safe_any:
        if out.get("keep_error"):
            out["error"] = f"reflash_required:{out['keep_error']}"
        elif repos_unsafe:
            out["error"] = f"reflash_required:{repos_why or 'repositories_unreadable'}"
        else:
            out["error"] = "reflash_required:fail_safe"
        out["ok"] = False
        _surface_reflash_status(out)
        return out

    out["ok"] = True
    return out


def wipe_docker_graph(root: Path | None = None, *, reason: str = "") -> dict:
    """Compat wrapper: scoped A0 wipe (full wipe only when no non-A0 images)."""
    return wipe_a0_image(root, reason=reason)


def chmod_overlay_exec(overlay: Path) -> int:
    """Restore +x on overlay2 file content (squashfs/Windows bake can drop it)."""
    fixed = 0
    if not overlay.is_dir():
        return 0
    for dirpath, dirnames, filenames in os.walk(overlay):
        # Seed layer diffs are RO bind-mounts: chmod always fails with EROFS.
        dirnames[:] = [
            d for d in dirnames
            if not (d == "diff" and os.path.ismount(os.path.join(dirpath, d)))
        ]
        for name in filenames:
            path = Path(dirpath) / name
            try:
                mode = path.stat().st_mode
                if mode & 0o111:
                    continue
                os.chmod(path, mode | 0o111)
                fixed += 1
            except OSError:
                continue
    return fixed


def seed_binds_attached(root: Path, seed: Path | None = None) -> int:
    """Layer count when every seed layer diff is already bind-mounted under root.

    0 unless *all* diffs are mounted: a partial attach must run the full path.
    """
    seed_overlay = (seed or SEED_DIR) / "overlay2"
    if not seed_overlay.is_dir():
        return 0
    mounted = {
        parts[1]
        for parts in (ln.split() for ln in _read_mounts().splitlines())
        if len(parts) >= 2
    }
    if not mounted:
        return 0
    total = 0
    try:
        for ent in seed_overlay.iterdir():
            if ent.name == "l" or not (ent / "diff").is_dir():
                continue
            total += 1
            if (root / "overlay2" / ent.name / "diff").as_posix() not in mounted:
                return 0
    except OSError:
        return 0
    return total


def ensure_seeded(root: Path | None = None) -> dict:
    """Attach a bindable A0 docker seed at the writable data-root.

    Layer content lives once under effective_seed_dir() — historically
    SEED_DIR (/opt/stickllm/docker) inside filesystem.squashfs; A0PRE1 also
    accepts Data ``stickllm/a0-seed``. Writable USB/SSD data-root gets small
    metadata plus RO binds of overlay2/*/diff. Never full-copies layers onto
    DATA on the happy path; never docker load/import when a matching seed is
    ready. copied=False.
    """
    root = root or choose_docker_root()
    seed = effective_seed_dir()
    out: dict = {
        "ok": False,
        "root": str(root) if root else "",
        "seed": str(seed),
        "copied": False,
        "mounted": False,
        "skipped": False,
    }
    if root is None:
        out["error"] = "no_docker_root"
        return out
    if not seed_ready():
        # Already a real data-root (e.g. after Move to SSD materialize)?
        if (root / "image").is_dir() and (root / "overlay2").is_dir():
            out["ok"] = True
            out["skipped"] = True
            return out
        out["error"] = "no_seed"
        return out
    if not seed_matches_pin():
        out["error"] = "seed_pin_mismatch"
        return out
    # ExecCondition (image-ready) and ExecStart both seed; the second pass must
    # not re-walk every layer when all diffs are already bound.
    attached = seed_binds_attached(root, seed=seed)
    if attached and (root / "image").is_dir():
        out.update(ok=True, skipped=True, already_attached=True, mounted=True, mounts=attached)
        return out
    # Seed has no +x: RO binds would make every container exit 126. Prefer chmod
    # on the seed (writable overlays); if still broken, materialize onto the
    # data-root. Never keep a half-seeded graph that references missing layers.
    if not seed_layers_executable(seed):
        try:
            out["seed_chmod_fixed"] = chmod_overlay_exec(seed / "overlay2")
        except OSError:
            out["seed_chmod_fixed"] = 0
        if seed_layers_executable(seed):
            # Seed is executable now — fall through to bind-mount path below.
            pass
        else:
            mat = materialize_seed(root)
            out.update({k: mat.get(k) for k in ("copied", "chmod_fixed") if k in mat})
            out["ok"] = bool(mat.get("ok")) and seed_layers_executable(root)
            out["mounted"] = False
            out["seed_exec_broken"] = True
            if not out["ok"]:
                out["error"] = mat.get("error") or "seed_layers_not_executable"
            return out
    # If a working materialized graph is already on the data-root with +x, do
    # not bind the seed's layers over it.
    if (
        (root / "image").is_dir()
        and (root / "overlay2").is_dir()
        and seed_layers_executable(root)
        and not seed_layers_executable(seed)
    ):
        out["ok"] = True
        out["skipped"] = True
        out["seed_exec_broken"] = True
        return out
    root.mkdir(parents=True, exist_ok=True)
    try:
        # A0SYM1: rebuild empty/broken overlay2/l from layer ``link`` files before
        # bind-mounting. Seed and writable root both need a complete shortlink farm.
        if overlay_link_farm_broken(seed):
            out["seed_link_farm_repair"] = repair_overlay2_link_farm(seed)
        for name in (
            "containerd", "containers", "network", "plugins", "runtimes",
            "swarm", "tmp", "trust", "volumes", "buildkit",
        ):
            src = seed / name
            dst = root / name
            if src.exists() and not dst.exists():
                _copy_tree_small(src, dst)
            elif (
                name == "volumes"
                and src.exists()
                and dst.is_dir()
                and (src / "backingFsBlockDev").exists()
                and not (dst / "backingFsBlockDev").exists()
            ):
                # Half-copied volumes/ from a prior Errno 6 — wipe and redo (A0DEV2).
                shutil.rmtree(dst, ignore_errors=True)
                _copy_tree_small(src, dst)
            else:
                dst.mkdir(parents=True, exist_ok=True)
        # image metadata (small) — refresh when missing
        if not (root / "image").is_dir():
            _copy_tree_small(seed / "image", root / "image")
        else:
            repaired = repair_reference_store(seed / "image", root / "image")
            if repaired:
                out["repaired"] = repaired
        for item in seed.iterdir():
            if item.name in {
                "image", "overlay2", "containerd", "containers", "network",
                "plugins", "runtimes", "swarm", "tmp", "trust", "volumes",
                "buildkit", "stickllm-seed.json",
            }:
                continue
            if item.is_file() and not (root / item.name).exists():
                shutil.copy2(item, root / item.name)
        # Keep seed marker for operators (tiny).
        marker = seed / "stickllm-docker.json"
        if not marker.is_file():
            marker = seed / "stickllm-seed.json"
        if marker.is_file():
            shutil.copy2(marker, root / marker.name)
        overlay_dst = root / "overlay2"
        overlay_dst.mkdir(parents=True, exist_ok=True)
        seed_overlay = seed / "overlay2"
        # Writable link farm
        link_dir = overlay_dst / "l"
        link_dir.mkdir(parents=True, exist_ok=True)
        seed_l = seed_overlay / "l"
        if seed_l.is_dir():
            for link in seed_l.iterdir():
                dest = link_dir / link.name
                if dest.exists() or dest.is_symlink():
                    continue
                if link.is_symlink():
                    dest.symlink_to(os.readlink(link))
        if overlay_link_farm_broken(root):
            out["root_link_farm_repair"] = repair_overlay2_link_farm(root)
        mounts = 0
        if seed_overlay.is_dir():
            for ent in seed_overlay.iterdir():
                if ent.name == "l":
                    continue
                if not ent.is_dir():
                    target = overlay_dst / ent.name
                    if not target.exists():
                        shutil.copy2(ent, target)
                    continue
                layer = overlay_dst / ent.name
                layer.mkdir(parents=True, exist_ok=True)
                for child in ent.iterdir():
                    if child.name == "diff" and child.is_dir():
                        _bind_ro(child, layer / "diff")
                        mounts += 1
                    else:
                        dst_child = layer / child.name
                        if not dst_child.exists():
                            # A0DEV2: work/ may hold whiteouts; never copy2 devices.
                            if child.is_dir() and not child.is_symlink():
                                _copy_tree_small(child, dst_child)
                            else:
                                _copy_special_file(child, dst_child)
        out["ok"] = (root / "image").is_dir()
        out["mounted"] = mounts > 0
        out["mounts"] = mounts
        # Sentinels first (bash / python3 / venv-a0 python): a full os.walk of
        # every layer on each start is minutes on a USB stick. Walk the writable
        # layers only when a sentinel is not executable.
        if out["ok"] and overlay_dst.is_dir() and mounts == 0 and not seed_layers_executable(root):
            try:
                fixed = chmod_overlay_exec(overlay_dst)
                if fixed:
                    out["data_chmod_fixed"] = fixed
            except OSError:
                pass
        if not out["ok"]:
            out["error"] = "seed_mount_incomplete"
    except OSError as exc:
        out["error"] = f"{exc.__class__.__name__}: {exc}"[:300]
    return out


def materialize_seed(root: Path) -> dict:
    """Copy installed docker graph onto root. Only for explicit Move to SSD."""
    out: dict = {"ok": False, "root": str(root), "copied": False}
    if not seed_ready():
        out["error"] = "no_seed"
        return out
    if not seed_matches_pin():
        out["error"] = "seed_pin_mismatch"
        return out
    seed = effective_seed_dir()
    root.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            ["rsync", "-a", "--delete", str(seed) + "/", str(root) + "/"],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0:
            raise OSError(proc.stderr or "rsync failed")
    except FileNotFoundError:
        proc = subprocess.run(
            ["cp", "-a", str(seed) + "/.", str(root) + "/"],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0:
            out["error"] = (proc.stderr or "cp failed")[:300]
            return out
    out["ok"] = (root / "image").is_dir() and (root / "overlay2").is_dir()
    out["copied"] = True
    if out["ok"]:
        out["chmod_fixed"] = 0 if seed_layers_executable(root) else chmod_overlay_exec(root / "overlay2")
    if not out["ok"]:
        out["error"] = "materialize_incomplete"
    return out


def move_ssd_need_bytes() -> int:
    """Bytes required to materialize the A0 docker seed (+ headroom). ISS-097 / AZS1."""
    total = 0
    try:
        proc = subprocess.run(
            ["du", "-sb", str(SEED_DIR)],
            capture_output=True, text=True, check=False, timeout=120,
        )
        if proc.returncode == 0 and (proc.stdout or "").strip():
            total = int((proc.stdout or "").split()[0])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        total = 0
    if total <= 0:
        return int(MIN_FREE_BYTES)
    # 10% copy headroom + 1 GiB reserve; never below docker_root_or_explain's 8 GiB floor.
    return max(int(total * 1.1) + 1024**3, 8 * 1024**3)


def move_ssd_space_check(ssd: Path) -> dict:
    """Preflight free space before Move Agent Zero to SSD. Fail closed when unknown."""
    parent = ssd.parent if ssd.name == DOCKER_DIR_NAME else ssd
    probe = parent if parent.exists() else ssd
    free = free_bytes(probe)
    need = move_ssd_need_bytes()
    out: dict = {
        "ok": False,
        "free_bytes": free,
        "need_bytes": need,
        "error": "",
        "message": "",
    }
    if free is None:
        out["error"] = "no_free_space_info"
        out["message"] = (
            "Could not measure free space on the SSD — refusing Move Agent Zero to SSD."
        )
        return out
    if free < need:
        gb_free = round(free / (1024**3), 1)
        gb_need = round(need / (1024**3), 1)
        out["error"] = "insufficient_ssd_space"
        out["message"] = (
            f"Not enough free space to move Agent Zero to the SSD "
            f"({gb_free} GiB free; need about {gb_need} GiB). "
            f"Free space on the SSD or keep Agent Zero on the stick."
        )
        return out
    out["ok"] = True
    return out


def move_agent_root(target: str) -> dict:
    """One-time Move Agent Zero to SSD / Run from stick; updates pref.

    SSD: materialize full seed onto the SSD docker root (explicit user action).
    USB: remount seed binds via ensure_seeded (no full copy).
    Button should stay disabled while MOVE_STATUS.state == 'running'.
    """
    target = (target or "").strip().lower()
    if target not in ("ssd", "usb"):
        return {"ok": False, "error": "bad_target", "message": "target must be ssd or usb"}
    cur = read_move_status()
    if cur.get("state") == "running":
        return {"ok": False, "error": "busy", "message": "A move is already running.", **cur}
    ssd = docker_data_root(use_env=False)
    usb = DATA_MNT / DOCKER_DIR_NAME if usb_data_mounted() else None
    if target == "ssd":
        if ssd is None:
            return {"ok": False, "error": "no_ssd", "message": "Mount a host SSD first."}
        # ISS-097 / AZS1: refuse before copy when SSD free is insufficient.
        space = move_ssd_space_check(ssd)
        if not space.get("ok"):
            return {
                "ok": False,
                "error": space.get("error") or "insufficient_ssd_space",
                "message": space.get("message") or "Not enough free space on the SSD.",
                "free_bytes": space.get("free_bytes"),
                "need_bytes": space.get("need_bytes"),
            }
        write_move_status({
            "state": "running", "target": "ssd", "progress": 0,
            "message": "Move Agent Zero to SSD...", "dst": str(ssd),
        })
        try:
            mat = materialize_seed(ssd)
            if not mat.get("ok"):
                write_move_status({
                    "state": "error", "target": "ssd", "progress": 0,
                    "message": "Copy failed.", "error": mat.get("error"),
                })
                return {"ok": False, "error": mat.get("error") or "materialize_failed",
                        "message": "Could not install Agent Zero onto the SSD."}
            if usb is not None and usb.is_dir():
                for name in ("volumes", "containers", "network"):
                    s, d = usb / name, ssd / name
                    if s.is_dir():
                        try:
                            subprocess.run(
                                ["rsync", "-a", str(s) + "/", str(d) + "/"],
                                capture_output=True, text=True, check=False,
                            )
                        except FileNotFoundError:
                            if d.exists():
                                shutil.rmtree(d)
                            shutil.copytree(s, d, symlinks=True)
            set_docker_drive_pref("ssd")
            write_move_status({
                "state": "done", "target": "ssd", "progress": 100, "message": "Moved.",
            })
            return {"ok": True, "target": "ssd", "copied": True, "pref": "ssd"}
        except Exception as e:
            write_move_status({
                "state": "error", "target": "ssd", "progress": 0,
                "message": "Copy failed.", "error": f"{e.__class__.__name__}: {e}"[:300],
            })
            return {"ok": False, "error": "copy_failed", "message": str(e)[:300]}
    # Run from stick
    if usb is None:
        return {"ok": False, "error": "no_usb", "message": "Stick DATA partition is not mounted."}
    write_move_status({
        "state": "running", "target": "usb", "progress": 0,
        "message": "Run Agent Zero from stick...", "dst": str(usb),
    })
    try:
        res = ensure_seeded(usb)
        if not res.get("ok"):
            write_move_status({
                "state": "error", "target": "usb", "progress": 0,
                "message": "Could not prepare the stick.", "error": res.get("error"),
            })
            return {"ok": False, "error": res.get("error") or "seed_failed",
                    "message": "Could not prepare the stick copy."}
        set_docker_drive_pref("usb")
        write_move_status({
            "state": "done", "target": "usb", "progress": 100, "message": "Running from stick.",
        })
        return {"ok": True, "target": "usb", "copied": False, "pref": "usb", "mounted": res.get("mounted")}
    except Exception as e:
        write_move_status({
            "state": "error", "target": "usb", "progress": 0,
            "message": "Copy failed.", "error": f"{e.__class__.__name__}: {e}"[:300],
        })
        return {"ok": False, "error": "copy_failed", "message": str(e)[:300]}



def drive_status() -> dict:
    """UI fields: where A0 runs and whether Move / Run-from-stick is available."""
    pref = docker_drive_pref()
    root = choose_docker_root()
    ssd = docker_data_root(use_env=False)
    usb = DATA_MNT / DOCKER_DIR_NAME if usb_data_mounted() else None
    move = read_move_status()
    location = "none"
    if root is not None:
        if usb is not None and root == usb:
            location = "usb"
        elif ssd is not None and root == ssd:
            location = "ssd"
        else:
            location = "other"
    seed_or_graph = bool(
        seed_ready()
        or (usb and (usb / "image").is_dir())
        or (ssd and (ssd / "image").is_dir())
    )
    space = move_ssd_space_check(ssd) if ssd is not None else {
        "ok": False, "message": "Mount a host SSD first.", "error": "no_ssd",
        "free_bytes": None, "need_bytes": None,
    }
    can_move = bool(ssd is not None and seed_or_graph and space.get("ok"))
    return {
        "pref": pref,
        "location": location,
        "root": str(root) if root else "",
        "usb_ready": bool(usb and (usb / "image").is_dir()) or seed_ready(),
        "ssd_ready": bool(ssd and (ssd / "image").is_dir()),
        "ssd_available": bool(ssd is not None and ssd.parent.is_dir()),
        "seed_ready": seed_ready(),
        "move": {
            "state": str(move.get("state") or ""),
            "target": str(move.get("target") or ""),
            "progress": int(move.get("progress") or 0) if isinstance(move.get("progress"), (int, float)) else 0,
            "message": str(move.get("message") or ""),
        },
        "can_move_to_ssd": can_move,
        "ssd_space_ok": bool(space.get("ok")),
        "ssd_space_error": "" if space.get("ok") else str(space.get("message") or ""),
        "ssd_free_bytes": space.get("free_bytes"),
        "ssd_need_bytes": space.get("need_bytes"),
        "can_run_from_stick": bool(usb is not None),
    }



def _docker_graph_link_count(root: Path) -> int:
    """Count Docker overlay2/l shortlinks when the graph is already present."""
    link_dir = Path(root) / "overlay2" / "l"
    try:
        if not link_dir.is_dir():
            return 0
        return sum(1 for _ in link_dir.iterdir())
    except OSError:
        return 0


def docker_root_need_bytes(root: Path | None = None) -> int:
    """Free-space floor before Agent Zero may use ``root`` (ISS-343 / A0SPACE1).

    Legacy ISO-bundle unpack needed ~8 GiB unique. A0PRE1 keeps a preinstalled
    seed on Data; ``ensure_seeded`` hardlinks/binds layers (no full unpack), so
    when ``seed_ready()`` a 1 GiB headroom is enough — whether or not the
    writable graph already has overlay2/l shortlinks. Keep the 8 GiB floor only
    when there is no seed (old pull/unpack path).
    """
    floor = 8 * 1024**3
    headroom = 1 * 1024**3
    try:
        if seed_ready():
            return headroom
    except Exception:
        pass
    return floor


def docker_root_or_explain(**kwargs) -> tuple[Path | None, str]:
    """0.6.3: pick docker data-root or a clear free-space / mount error."""
    root = choose_docker_root(**kwargs)
    if root is None:
        return None, "Mount a drive for Agent Zero (host SSD or the StickLLM stick DATA partition)."
    parent = root.parent if root.name == DOCKER_DIR_NAME else root
    # Drop quarantined stickllm-docker.broken.* before measuring (ISS-343).
    try:
        _delete_broken_docker_roots(parent)
    except Exception:
        pass
    free = free_bytes(parent)
    need = docker_root_need_bytes(root)
    if free is not None and free < need:
        gb = round(free / (1024**3), 1)
        gb_need = round(need / (1024**3), 1)
        hint = (
            " Free space on this drive, pause large model downloads that land here "
            "(qwengine is ~47 GB — use Models › Change… to a host SSD), "
            "or pick another drive in Setup."
        )
        return None, (
            f"Not enough free space for Agent Zero at {root} "
            f"({gb} GB free; need about {gb_need} GB).{hint}"
        )
    return root, ""


def choose_docker_root(
    *,
    mounts_text: str | None = None,
    ssd_root: Path | None = None,
    pref: str | None = None,
    use_env: bool = True,
) -> Path | None:
    """0.6.0 (A1): data-root on the stick's STICKLLM-DATA or on the host SSD.

    Shared by Agent Zero, ONLYOFFICE and the add-ons (one dockerd). An SSD
    data-root that already holds images is kept in "auto", so 0.5.x images
    are not stranded. Otherwise "auto" prefers the stick when it has room,
    so the bundled image loads offline with no host SSD at all.

    0.6.3 auto prefers a host SSD when one is mounted and has room.
    """
    if use_env and os.environ.get("STICKLLM_DOCKER_DIR", "").strip():
        return docker_data_root()
    pref = pref or docker_drive_pref()
    ssd = ssd_root if ssd_root is not None else docker_data_root(use_env=False)
    usb = DATA_MNT / DOCKER_DIR_NAME if usb_data_mounted(mounts_text) else None
    if pref == "ssd" and ssd is not None:
        return ssd
    if pref == "usb" and usb is not None:
        return usb
    # auto: keep an SSD that already has the image (prior Move / 0.5.x).
    if ssd is not None and (ssd / "image").is_dir():
        return ssd
    # 0.6.3: prefer USB when the seed or an existing USB image is ready (default).
    if usb is not None and ((usb / "image").is_dir() or seed_ready() or pull_allowed(free_bytes(DATA_MNT))):
        return usb
    ssd_base = ssd.parent if (ssd is not None and ssd.name == DOCKER_DIR_NAME) else ssd
    if ssd is not None and ssd_base is not None and ssd_base.is_dir() and pull_allowed(free_bytes(ssd_base)):
        return ssd
    return usb or ssd


def bundle_info(dirs: tuple[Path, ...] | None = None, pin: dict[str, str] | None = None) -> dict | None:
    """The ISO's Agent Zero bundle, when it is complete and matches the pin."""
    try:
        data = pin or load_pin()
    except (OSError, ValueError):
        return None
    cfg = config_digest(data)
    for base in dirs if dirs is not None else A0_BUNDLE_DIRS:
        try:
            doc = json.loads((base / "bundle.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or doc.get("config_digest") != cfg or not cfg:
            continue
        if doc.get("amd64_digest") != data.get("amd64_digest"):
            continue
        parts = doc.get("parts") or []
        ok = bool(parts)
        for part in parts:
            path = base / str(part.get("name", ""))
            try:
                if path.name != part.get("name") or path.stat().st_size != int(part.get("size", -1)):
                    ok = False
            except (OSError, ValueError, TypeError):
                ok = False
        if ok:
            out = dict(doc)
            out["dir"] = str(base)
            return out
    return None


# 0.6.2 (A4): one progress bar for the whole install. 100% only when Agent
# Zero answers (status_document reports "running" then).
INSTALL_STEPS = 6
_INSTALL_BANDS = {
    # phase: (start %, end %)
    "downloading": (0, 55),
    "loading": (0, 55),
    "unpacking": (55, 68),
    "checking": (68, 74),
    "repairing": (68, 74),
    "creating": (74, 86),
    "starting": (86, 94),
    "health": (94, 99),
}
INSTALL_STEP_NAMES = {
    "loading": "Loading Agent Zero from the stick",
    "downloading": "Downloading Agent Zero",
    "unpacking": "Unpacking the image",
    "checking": "Checking the image (smoke test)",
    "repairing": "Repairing the Agent Zero image on DATA",
    "creating": "Preparing the container (network, firewall, memory model)",
    "starting": "Starting the container",
    "health": "Waiting for Agent Zero to answer",
}


def install_progress(phase: str, pct: float = 0) -> int:
    lo, hi = _INSTALL_BANDS.get(phase, (0, 99))
    try:
        frac = max(0.0, min(100.0, float(pct))) / 100.0
    except (TypeError, ValueError):
        frac = 0.0
    return int(lo + (hi - lo) * frac)


def bundle_stream(out, info: dict | None = None, *, status: bool = True) -> int:
    """Write the bundle tar to ``out`` (docker load's stdin), checking every
    part's sha256 and reporting % in the agent status. 0 ok, 3 bad bundle."""
    info = info or bundle_info()
    if info is None:
        return 3
    base = Path(info["dir"])
    total = sum(int(p["size"]) for p in info["parts"]) or 1
    done = 0
    last = 0.0
    for part in info["parts"]:
        h = hashlib.sha256()
        with (base / part["name"]).open("rb") as f:
            while True:
                chunk = f.read(4 << 20)
                if not chunk:
                    break
                h.update(chunk)
                out.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if status and now - last > 1.0:
                    last = now
                    pct = done * 100 // total
                    write_status("installing", image_present=False, low_space=False,
                                 phase="loading", progress=install_progress("loading", pct),
                                 step=1, steps=INSTALL_STEPS,
                                 message=f"Step 1 of {INSTALL_STEPS}: loading Agent Zero from the stick... {pct}%")
        if "sha256:" + h.hexdigest() != part.get("sha256"):
            # docker load has not seen the end of the archive yet, so a bad
            # part makes it fail rather than load a corrupt image.
            print(f"bundle part {part['name']} failed its sha256 check", file=sys.stderr)
            return 3
    out.flush()
    if status:
        write_status("installing", image_present=False, low_space=False, phase="unpacking",
                     progress=install_progress("unpacking", 0), step=2, steps=INSTALL_STEPS,
                     message=f"Step 2 of {INSTALL_STEPS}: unpacking the Agent Zero image (slow on USB)...")
    return 0


# Agent Zero matches these with fnmatch. The loopback patterns are its own
# defaults. They have to be repeated here: once ALLOWED_ORIGINS is set, the
# image does not add the defaults itself. ``*://127.0.0.1:*`` is what lets
# the console keep using http://127.0.0.1:5099. Port 5099 stays on loopback.
_LOOPBACK_ORIGINS = (
    "*://localhost",
    "*://localhost:*",
    "*://127.0.0.1",
    "*://127.0.0.1:*",
    "*://0.0.0.0",
    "*://0.0.0.0:*",
)


def _non_loopback_ips(ips: list[str]) -> list[str]:
    found: list[str] = []
    for raw in ips:
        ip = (raw or "").strip()
        if not ip or ip in found:
            continue
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if addr.version != 4 or addr.is_loopback or addr.is_unspecified:
            continue
        found.append(ip)
    return found


def allowed_origins(ips: list[str] | None = None) -> str:
    """Origins for a paired browser on https://<lan-ip>:5443.

    fnmatch does not treat ``https://<ip>`` as ``https://<ip>:5443``. Each
    current non-loopback address is listed with the gateway port and as
    ``*://<ip>:*``, the same port-wildcard form Agent Zero already uses for
    localhost.
    """
    origins = list(_LOOPBACK_ORIGINS)
    for ip in _non_loopback_ips(ips or []):
        for origin in (f"https://{ip}:{AGENT_TLS_PORT}", f"*://{ip}:*"):
            if origin not in origins:
                origins.append(origin)
    return ",".join(origins)


def _local_ipv4s() -> list[str]:
    found: list[str] = []
    try:
        probed = subprocess.run(
            ["ip", "-4", "-o", "addr", "show"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        for line in (probed.stdout or "").splitlines():
            parts = line.split()
            if "inet" not in parts:
                continue
            addr = parts[parts.index("inet") + 1].split("/", 1)[0]
            if addr and addr not in found:
                found.append(addr)
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return ["127.0.0.1"]
    return found or ["127.0.0.1"]


PUBLIC_DNS = ("1.1.1.1", "9.9.9.9")
RESOLV_FILES = ("/run/systemd/resolve/resolv.conf", "/etc/resolv.conf")


def host_dns_servers(files=None, override: str | None = None) -> list[str]:
    """DNS servers for the Agent Zero container: the host's LAN/DHCP resolvers
    first (at most 2), then public fallbacks; 3 total like resolv.conf.

    Pinning only public DNS broke Hugging Face and pip on networks that block
    outside DNS. Loopback stubs are skipped (127.0.0.53 is not reachable from
    the bridge). STICKLLM_AGENT_DNS="a b" overrides the list.
    """
    override = os.environ.get("STICKLLM_AGENT_DNS", "") if override is None else override
    out: list[str] = []

    def add(raw: str) -> None:
        try:
            ip = ipaddress.ip_address(raw.strip())
        except ValueError:
            return
        if ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast:
            return
        if str(ip) not in out:
            out.append(str(ip))

    if override.strip():
        for part in override.split():
            add(part)
        return out[:3]
    for name in files if files is not None else RESOLV_FILES:
        try:
            text = Path(name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            bits = line.split()
            if len(bits) >= 2 and bits[0] == "nameserver":
                add(bits[1])
        if out:
            break
    out = out[:2]
    for pub in PUBLIC_DNS:
        if pub not in out:
            out.append(pub)
    return out[:3]


def private_dns_v4(servers) -> list[str]:
    """Resolvers inside the RFC1918 ranges the forward chain drops."""
    keep = []
    for raw in servers or ():
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if ip.version == 4 and ip.is_private and not ip.is_loopback and str(ip) not in keep:
            keep.append(str(ip))
    return keep


# Encrypted mail: SMTPS / submission / IMAPS / POP3S (any provider when toggle ON).
EMAIL_OUTBOUND_PORTS = (465, 587, 993, 995)


def nft_ruleset(
    bridge: str = LLAMA_BRIDGE_IFACE,
    subnet: str = LLAMA_BRIDGE_SUBNET,
    gateway: str = LLAMA_BRIDGE_HOST,
    llama_port: int = LLAMA_BRIDGE_PORT,
    apps_port: int = APPS_BRIDGE_PORT,
    open_app_port: int = OPEN_APP_PORT,
    egress_port: int = EGRESS_PROXY_PORT,
    dns_servers=(),
    email_outbound: bool = False,
) -> str:
    """Forward rules owned by stickllm-agent. dockerd is started with --iptables=false.

    Default-deny egress from the Agent Zero container (v0.5.3 hardening):

    - Always drop cloud metadata (169.254.0.0/16, 100.100.100.200) and all IPv6.
    - Always drop other RFC1918 (LAN) except the agent bridge and LAN DNS.
    - Allow DNS to the container's configured resolvers (LAN + public).
    - Allow TCP to the host egress proxy on the bridge gateway (HTTP_PROXY).
      The proxy is what lets SearXNG / web search out when enabled; uploads and
      always-blocked hosts are refused there.
    - When email_outbound is on: allow TCP 465/587/993/995 to the public
      internet (smtplib/imaplib bypass HTTP_PROXY).
    - Everything else from the bridge is dropped (no raw internet).

    From the bridge, the host accepts only the llama relay, the static apps
    server, the open-app control port, and the egress proxy. Loopback still
    reaches the relay for the host health check. LAN clients cannot open those
    ports, and the container cannot open any other host port.
    """
    ports = f"{{ {int(llama_port)}, {int(apps_port)}, {int(open_app_port)}, {int(egress_port)} }}"
    dns_all = []
    for raw in dns_servers or ():
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if ip.version == 4 and not ip.is_loopback and str(ip) not in dns_all:
            dns_all.append(str(ip))
    dns_rules = ""
    if dns_all:
        dset = "{ " + ", ".join(dns_all) + " }"
        dns_rules = f"    ip daddr {dset} udp dport 53 accept\n    ip daddr {dset} tcp dport 53 accept\n"
    email_rules = ""
    if email_outbound:
        ep = "{ " + ", ".join(str(p) for p in EMAIL_OUTBOUND_PORTS) + " }"
        email_rules = f"    tcp dport {ep} accept\n"
    return (
        f"table inet {NFT_TABLE} {{\n"
        "  chain forward {\n"
        "    type filter hook forward priority 0; policy accept;\n"
        f'    iifname "{bridge}" jump agent_out\n'
        "  }\n"
        "  chain agent_out {\n"
        "    ct state established,related accept\n"
        f"    ip daddr {subnet} accept\n"
        "    ip daddr 169.254.0.0/16 drop\n"
        "    ip daddr 100.100.100.200 drop\n"
        + dns_rules +
        "    ip daddr 192.168.0.0/16 drop\n"
        "    ip daddr 10.0.0.0/8 drop\n"
        "    ip daddr 172.16.0.0/12 drop\n"
        "    meta nfproto ipv6 drop\n"
        f"    ip daddr {gateway} tcp dport {int(egress_port)} accept\n"
        + email_rules +
        "    drop\n"
        "  }\n"
        "  chain input {\n"
        "    type filter hook input priority 0; policy accept;\n"
        '    iifname "lo" accept\n'
        f'    iifname "{bridge}" ct state established,related accept\n'
        f'    iifname "{bridge}" ip daddr {gateway} tcp dport {ports} accept\n'
        f'    iifname "{bridge}" drop\n'
        f"    ip daddr {gateway} tcp dport {ports} drop\n"
        "  }\n"
        "  chain postrouting {\n"
        "    type nat hook postrouting priority srcnat; policy accept;\n"
        f'    ip saddr {subnet} oifname != "{bridge}" masquerade\n'
        "  }\n"
        "}\n"
    )


def nft_apply_text(dns_servers=None, email_outbound=None) -> str:
    """Ruleset script for ``nft -f``.

    Debian 12 ships nftables 1.0.6, which rejects ``destroy table`` (added in
    1.0.8) and then refuses the rest of the file. ``add`` plus ``delete`` is
    the older idempotent prelude: it creates the table when missing, then
    drops it so the definition below is a clean load.
    """
    if email_outbound is None:
        email_outbound = agent_email_outbound_enabled()
    return (
        f"add table inet {NFT_TABLE}\n"
        f"delete table inet {NFT_TABLE}\n"
        + nft_ruleset(
            dns_servers=host_dns_servers() if dns_servers is None else dns_servers,
            email_outbound=bool(email_outbound),
        )
    )


def nft_apply() -> int:
    # A second start still has the table. ``add table`` fails with "File
    # exists" on 1.0.6 unless it was removed first. "No such file" is success.
    nft_delete()
    text = nft_apply_text()
    proc = subprocess.run(
        ["nft", "-f", "-"],
        input=text,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "nft failed").strip()
        print(err, file=sys.stderr)
    return proc.returncode


def nft_delete() -> int:
    proc = subprocess.run(
        ["nft", "delete", "table", "inet", NFT_TABLE],
        capture_output=True,
        text=True,
        check=False,
    )
    return 0 if proc.returncode in (0, 1) else proc.returncode



def _load_egress_scan():
    """Import stickllm_egress_scan from disk (ISO path or test override)."""
    import importlib.util
    path = EGRESS_SCAN_LIB
    if not path.is_file():
        raise FileNotFoundError(str(path))
    spec = importlib.util.spec_from_file_location("stickllm_egress_scan", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def stickllm_web_mode() -> str:
    """Stick Web mode from runtime JSON (internet|tor|none). Default internet."""
    try:
        doc = json.loads(WEB_MODE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return "internet"
    if not isinstance(doc, dict):
        return "internet"
    mode = str(doc.get("mode") or "internet").strip().lower()
    return mode if mode in WEB_MODE_MODES else "internet"


def agent_web_fetch_enabled(settings: Path | None = None) -> bool:
    """Whether the agent egress proxy may fetch the public web (SearXNG).

    Default True so Agent Zero's built-in search works. Set
    ``{"web_fetch": false}`` in the portable egress.json to shut it off.
    Stick Web mode **No internet** forces this off. Metadata, Alibaba Cloud,
    and uploads stay blocked either way.
    """
    if stickllm_web_mode() == "none":
        return False
    root = settings if settings is not None else PORTABLE
    for path in (root / "egress.json", Path("/run/stickllm/agent-egress.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if isinstance(doc, dict) and "web_fetch" in doc:
            return bool(doc["web_fetch"])
    return True


def _read_egress_doc(settings: Path | None = None) -> dict:
    root = settings if settings is not None else PORTABLE
    for path in (root / "egress.json", Path("/run/stickllm/agent-egress.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if isinstance(doc, dict):
            return doc
    return {}


def agent_email_outbound_enabled(settings: Path | None = None) -> bool:
    """Whether Agent Zero may use encrypted mail ports (465/587/993/995).

    Default False (secure). Stick Web mode **No internet** forces this off.
    Opens SMTP submission / SMTPS / IMAPS / POP3S to any provider (Gmail,
    Outlook, Yahoo, Fastmail, …) — port-based, not a host allowlist.
    """
    if stickllm_web_mode() == "none":
        return False
    doc = _read_egress_doc(settings)
    if "email_outbound" in doc:
        return bool(doc["email_outbound"])
    return False


def _write_egress_json(path: Path, doc: dict) -> None:
    """Write egress.json in place (truncate), never rename/replace.

    Agent Zero bind-mounts this file at ``/a0/usr/egress.json``. Docker pins
    the mount to the inode at container start; ``os.replace`` would leave the
    container reading a stale deleted inode while the host path looks updated.
    """
    text = json.dumps(doc, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def set_email_outbound(enabled: bool, root: Path | None = None) -> dict:
    """Persist email_outbound in egress.json and re-apply nft. Live for proxy."""
    base = root if root is not None else PORTABLE
    if root is None and not settings_mounted():
        return {
            "ok": False,
            "error": "settings_locked",
            "message": "Unlock settings first (the choice is saved on the stick).",
        }
    path = base / "egress.json"
    try:
        base.mkdir(parents=True, exist_ok=True)
        doc = {}
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    doc = raw
            except (OSError, ValueError, TypeError):
                doc = {}
        doc["email_outbound"] = bool(enabled)
        doc.setdefault("web_fetch", True)
        doc["note"] = (
            "email_outbound opens TCP 465/587/993/995 (encrypted mail). "
            "web_fetch controls HTTP(S) search/fetch."
        )
        _write_egress_json(path, doc)
        run = Path("/run/stickllm/agent-egress.json")
        try:
            run.parent.mkdir(parents=True, exist_ok=True)
            run.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            os.chmod(run, 0o644)
        except OSError:
            pass
    except OSError as exc:
        return {"ok": False, "error": "write_failed", "message": f"Could not save: {exc}"}
    nft_rc = nft_apply()
    on = agent_email_outbound_enabled(base)
    # Keep vault secrets; only expose them to A0/.env while mail ports are open.
    try:
        sync_email_credentials_env(enabled=on, root=base)
    except Exception:
        pass
    return {
        "ok": nft_rc == 0,
        "email_outbound": on,
        "ports": list(EMAIL_OUTBOUND_PORTS),
        "nft_ok": nft_rc == 0,
        "message": (
            "Saved. Encrypted mail ports (587/465/993/995) are open."
            if on
            else "Saved. Encrypted mail ports are closed."
        )
        if nft_rc == 0
        else "Saved the setting, but nftables did not reload — try restarting Agent Zero.",
    }


# Portable secrets on the encrypted USB settings partition (same vault passcode).
# Names match stickllm_usb_settings.SECRET_NAME_RE (lowercase file names).
EMAIL_ADDRESS_SECRET = "email-address"
EMAIL_PASSWORD_SECRET = "email-password"
EMAIL_ENV_ADDRESS = "STICKLLM_EMAIL_ADDRESS"
EMAIL_ENV_PASSWORD = "STICKLLM_EMAIL_PASSWORD"


def _usb_settings_mod():
    cached = getattr(_usb_settings_mod, "_mod", None)
    if cached is not None:
        return cached
    lib = Path("/usr/local/lib/stickllm_usb_settings.py")
    if not lib.is_file():
        # Dev / unit tests: sibling of this file under overlay.
        alt = Path(__file__).resolve().parent / "stickllm_usb_settings.py"
        lib = alt if alt.is_file() else lib
    if not lib.is_file():
        return None
    import importlib.util

    spec = importlib.util.spec_from_file_location("stickllm_usb_settings", lib)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _usb_settings_mod._mod = mod
    return mod


def _email_secret_store() -> tuple[Path | None, str]:
    """Return (secrets_dir_or_vault_settings, kind). Never speech / unmounted."""
    if settings_mounted():
        secrets = SETTINGS_MNT / "secrets"
        try:
            secrets.mkdir(parents=True, exist_ok=True)
            os.chmod(secrets, 0o700)
        except OSError:
            return None, "locked"
        mod = _usb_settings_mod()
        if mod is not None:
            try:
                mod.assert_settings_mount(SETTINGS_MNT)
            except ValueError:
                return None, "locked"
        return secrets, "settings"
    if vault_mounted():
        d = VAULT_MNT / "settings"
        try:
            d.mkdir(parents=True, exist_ok=True)
            os.chmod(d, 0o700)
        except OSError:
            return None, "locked"
        return d, "vault"
    return None, "locked"


def _read_secret_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _write_secret_file(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(value + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    os.chmod(path, 0o600)


def _delete_secret_file(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _clean_email_address(raw: str) -> str:
    text = str(raw or "").strip()
    if not text or len(text) > 320 or any(ch in text for ch in "\n\r\x00"):
        return ""
    if "@" not in text or " " in text:
        return ""
    return text


def _clean_email_password(raw: str) -> str:
    text = str(raw or "")
    if not text or any(ch in text for ch in "\n\r\x00"):
        return ""
    if len(text) > 4000:
        return ""
    return text


def read_email_credentials() -> dict:
    """Load mail account secrets. Never prints values."""
    store, kind = _email_secret_store()
    if store is None:
        return {
            "ok": False,
            "error": "settings_locked",
            "message": "Unlock the vault to read email credentials.",
            "email": "",
            "password": "",
            "password_set": False,
            "settings_mounted": False,
        }
    if kind == "settings":
        mod = _usb_settings_mod()
        if mod is not None:
            try:
                email = mod.read_secret(SETTINGS_MNT, EMAIL_ADDRESS_SECRET)
                password = mod.read_secret(SETTINGS_MNT, EMAIL_PASSWORD_SECRET)
            except ValueError:
                email = _read_secret_file(store / EMAIL_ADDRESS_SECRET)
                password = _read_secret_file(store / EMAIL_PASSWORD_SECRET)
        else:
            email = _read_secret_file(store / EMAIL_ADDRESS_SECRET)
            password = _read_secret_file(store / EMAIL_PASSWORD_SECRET)
    else:
        email = _read_secret_file(store / EMAIL_ADDRESS_SECRET)
        password = _read_secret_file(store / EMAIL_PASSWORD_SECRET)
    return {
        "ok": True,
        "email": email,
        "password": password,
        "password_set": bool(password),
        "settings_mounted": kind == "settings",
        "where": kind,
    }


def write_email_credentials(email: str, password: str | None = None) -> dict:
    """Persist Email + Password (passkey) to encrypted stick settings / vault.

    ``password`` None keeps the existing passkey; empty string clears it.
    """
    store, kind = _email_secret_store()
    if store is None:
        return {
            "ok": False,
            "saved": False,
            "error": "settings_locked",
            "message": "Unlock the vault to save email credentials.",
        }
    addr = _clean_email_address(email)
    if str(email or "").strip() and not addr:
        return {
            "ok": False,
            "saved": False,
            "error": "bad_email",
            "message": "Enter a valid email address.",
            "settings_mounted": kind == "settings",
        }
    mod = _usb_settings_mod() if kind == "settings" else None
    try:
        if not addr:
            if mod is not None:
                mod.delete_secret(SETTINGS_MNT, EMAIL_ADDRESS_SECRET)
            else:
                _delete_secret_file(store / EMAIL_ADDRESS_SECRET)
        else:
            if mod is not None:
                mod.write_secret(SETTINGS_MNT, EMAIL_ADDRESS_SECRET, addr)
            else:
                _write_secret_file(store / EMAIL_ADDRESS_SECRET, addr)
        if password is not None:
            pw = _clean_email_password(password)
            if not str(password) or not pw:
                if mod is not None:
                    mod.delete_secret(SETTINGS_MNT, EMAIL_PASSWORD_SECRET)
                else:
                    _delete_secret_file(store / EMAIL_PASSWORD_SECRET)
            else:
                if mod is not None:
                    mod.write_secret(SETTINGS_MNT, EMAIL_PASSWORD_SECRET, pw)
                else:
                    _write_secret_file(store / EMAIL_PASSWORD_SECRET, pw)
    except ValueError as exc:
        return {
            "ok": False,
            "saved": False,
            "error": "bad_secret",
            "message": str(exc),
            "settings_mounted": kind == "settings",
        }
    except OSError as exc:
        return {
            "ok": False,
            "saved": False,
            "error": "write_failed",
            "message": f"Could not save: {exc}",
            "settings_mounted": kind == "settings",
        }
    on = agent_email_outbound_enabled()
    try:
        sync_email_credentials_env(enabled=on)
    except Exception:
        pass
    got = read_email_credentials()
    note = (
        "Email credentials saved on the USB stick settings partition."
        if kind == "settings"
        else "USB settings partition is not open; credentials saved in the vault until that partition is available."
    )
    return {
        "ok": True,
        "saved": True,
        "email": got.get("email") or "",
        "password_set": bool(got.get("password_set")),
        "settings_mounted": kind == "settings",
        "where": kind,
        "message": note,
        "note": note,
    }


def sync_email_credentials_env(
    enabled: bool | None = None, root: Path | None = None
) -> None:
    """Mirror vault email secrets into agent-zero/.env for A0 when mail is on.

    When outbound email is off, remove the env keys so the container does not
    keep a live copy while ports are closed. Secrets stay in secrets/.
    Never print the file contents.
    """
    base = root if root is not None else PORTABLE
    if not settings_mounted() and root is None:
        return
    path = base / ".env"
    if enabled is None:
        enabled = agent_email_outbound_enabled(base)
    existing = ""
    if path.is_file():
        try:
            existing = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            existing = ""
    text = existing
    if enabled:
        creds = read_email_credentials()
        addr = str(creds.get("email") or "")
        pw = str(creds.get("password") or "")
        if addr:
            text = _upsert_env_key(text, EMAIL_ENV_ADDRESS, addr)
        else:
            text = _remove_env_key(text, EMAIL_ENV_ADDRESS)
        if pw:
            text = _upsert_env_key(text, EMAIL_ENV_PASSWORD, pw)
        else:
            text = _remove_env_key(text, EMAIL_ENV_PASSWORD)
    else:
        text = _remove_env_key(text, EMAIL_ENV_ADDRESS)
        text = _remove_env_key(text, EMAIL_ENV_PASSWORD)
    if text != existing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _keystore_mod():
    import importlib.util

    cached = getattr(_keystore_mod, "_mod", None)
    if cached is not None:
        return cached
    lib = Path(__file__).resolve().parent / "stickllm_keystore.py"
    spec = importlib.util.spec_from_file_location("stickllm_keystore", lib)
    if spec is None or spec.loader is None:
        raise RuntimeError("stickllm_keystore missing")
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("stickllm_keystore", mod)
    spec.loader.exec_module(mod)
    _keystore_mod._mod = mod
    return mod


def central_keystore():
    mod = _keystore_mod()
    primary = (SETTINGS_MNT / "secrets") if settings_mounted() else None
    vault_settings = (VAULT_MNT / "settings") if vault_mounted() else None
    return mod.store_for(primary, vault_settings)


def sync_hosted_keys_env(
    mode: str | None = None, root: Path | None = None, store=None
) -> dict:
    """ISS-127: mirror central-store keys into agent-zero/.env.

    Hosted LLM keys are written only in Public; in Vault/Ephemeral they are
    removed so the A0 container never holds a live copy. Tool tokens flagged
    for A0 (GitHub, search) stay. The Hugging Face token is never pushed.
    Never prints or logs values.
    """
    base = root if root is not None else PORTABLE
    if root is None and not settings_mounted():
        return {"ok": False, "error": "settings_locked"}
    try:
        mod = _keystore_mod()
        ks = store if store is not None else central_keystore()
        keys = ks.keys() if ks.available else {}
    except Exception as exc:
        return {"ok": False, "error": exc.__class__.__name__}
    want = mod.env_for_agent(keys, str(mode or "ephemeral"))
    path = base / ".env"
    existing = ""
    if path.is_file():
        try:
            existing = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            existing = ""
    text = existing
    for name in mod.all_agent_env_names():
        text = _remove_env_key(text, name)
    for name, val in want.items():
        text = _upsert_env_key(text, name, val)
    if text != existing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return {"ok": True, "pushed": len(want), "changed": text != existing}


def _remove_env_key(text: str, key: str) -> str:
    out: list[str] = []
    for line in text.splitlines():
        if _env_key_name(line) == key:
            continue
        out.append(line)
    rendered = "\n".join(out)
    if rendered and not rendered.endswith("\n"):
        rendered += "\n"
    return rendered


def _tor_http_tunnel_endpoint() -> tuple[str, int]:
    raw = (TOR_HTTP_TUNNEL or "127.0.0.1:9080").strip()
    host, _, port_s = raw.partition(":")
    try:
        port = int(port_s or "9080")
    except ValueError:
        port = 9080
    return (host or "127.0.0.1", port)


def connect_via_tor_http_tunnel(host: str, port: int, timeout: float = 20) -> socket.socket:
    """Open TCP to host:port through Tor's local HTTPTunnelPort (CONNECT)."""
    th, tp = _tor_http_tunnel_endpoint()
    s = socket.create_connection((th, tp), timeout=timeout)
    req = (
        f"CONNECT {host}:{int(port)} HTTP/1.1\r\n"
        f"Host: {host}:{int(port)}\r\n"
        "Proxy-Connection: keep-alive\r\n"
        "\r\n"
    ).encode("ascii", "strict")
    s.sendall(req)
    buf = b""
    while b"\r\n\r\n" not in buf and len(buf) < 65536:
        chunk = s.recv(4096)
        if not chunk:
            s.close()
            raise OSError("tor HTTP tunnel closed before CONNECT reply")
        buf += chunk
    head = buf.split(b"\r\n\r\n", 1)[0]
    status = head.split(b"\r\n", 1)[0]
    parts = status.split()
    if len(parts) < 2 or parts[1] != b"200":
        try:
            s.close()
        except OSError:
            pass
        raise OSError(f"tor CONNECT failed: {status.decode('latin-1', 'replace')}")
    return s


def egress_upstream_connect(host: str, port: int, timeout: float = 20) -> socket.socket:
    """Direct uplink, or Tor CONNECT when Stick Web mode is Tor.

    Read live from web-mode.json so toggling Tor affects Agent Zero without
    restarting the egress proxy. No-internet refuses the socket.
    """
    mode = stickllm_web_mode()
    if mode == "none":
        raise OSError("web mode is No internet — agent egress blocked")
    if mode == "tor":
        return connect_via_tor_http_tunnel(host, port, timeout=timeout)
    return socket.create_connection((host, port), timeout=timeout)


_EGRESS_LOCK = threading.Lock()
_EGRESS_EVENTS: list[dict] = []


def record_egress_event(obj: dict) -> None:
    """Persist a blocked (or noted) outbound attempt. Never stores secrets."""
    item = {
        "ts": int(obj.get("ts") or time.time()),
        "tool": str(obj.get("tool") or "")[:80],
        "findings": list(obj.get("findings") or [])[:8],
        "via": str(obj.get("via") or "agent")[:40],
    }
    with _EGRESS_LOCK:
        _EGRESS_EVENTS.append(item)
        del _EGRESS_EVENTS[:-32]
        snapshot = list(_EGRESS_EVENTS)
    try:
        EGRESS_EVENTS.parent.mkdir(parents=True, exist_ok=True)
        EGRESS_EVENTS.write_text(json.dumps({"events": snapshot}) + "\n", encoding="utf-8")
        os.chmod(EGRESS_EVENTS, 0o644)
    except OSError:
        return


def read_egress_events() -> list[dict]:
    with _EGRESS_LOCK:
        if _EGRESS_EVENTS:
            return list(_EGRESS_EVENTS)
    try:
        doc = json.loads(EGRESS_EVENTS.read_text(encoding="utf-8"))
        events = doc.get("events") if isinstance(doc, dict) else None
        return list(events) if isinstance(events, list) else []
    except (OSError, ValueError, TypeError):
        return []


CLOUD_BLOCKED_ERROR = "cloud_blocked_in_mode"


def session_mode_cloud_allowed() -> bool:
    """ISS-091: only Public session mode may dial cloud LLM APIs."""
    try:
        path = Path(os.environ.get("STICKLLM_SESSION_MODE_PATH", "/run/stickllm/session-mode.json"))
        doc = json.loads(path.read_text(encoding="utf-8"))
        mode = str(doc.get("mode") or "ephemeral").strip().lower()
        return mode == "public"
    except (OSError, ValueError, TypeError):
        return False


def _cloud_llm_host_blocked(host: str) -> str:
    """Non-empty reason when host looks like a cloud LLM API outside Public."""
    if session_mode_cloud_allowed():
        return ""
    h = str(host or "").strip().lower().rstrip(".")
    if not h:
        return ""
    for suf in CLOUD_LLM_HOST_SUFFIXES:
        if h == suf or h.endswith("." + suf):
            return "cloud LLM blocked outside Public session mode"
    return ""


def _egress_host_allowed(
    host: str,
    method: str,
    web_fetch: bool,
    *,
    email_outbound: bool = False,
    port: int | None = None,
) -> str:
    """Empty string when the proxy may continue; else a short reason."""
    try:
        scan = _load_egress_scan()
    except Exception:
        # Fail closed if the scanner is missing.
        return "egress scanner unavailable"
    h = scan.norm_host(host)
    reason = scan.always_blocked(h) or scan.default_blocked(h)
    if reason:
        return reason
    if scan.is_local(h):
        return "proxy must not target the stick itself"
    cloud = _cloud_llm_host_blocked(h)
    if cloud:
        return cloud
    # Encrypted mail CONNECT (any provider) when Settings email toggle is on.
    if email_outbound and port is not None and int(port) in EMAIL_OUTBOUND_PORTS:
        return ""
    if not web_fetch:
        return "web fetch is off for the agent"
    m = (method or "GET").upper()
    if m in ("PUT", "PATCH", "DELETE"):
        return "uploads and mutating methods are blocked from the agent"
    return ""


def run_egress_proxy(listen_host: str = LLAMA_BRIDGE_HOST, listen_port: int = EGRESS_PROXY_PORT) -> None:
    """HTTP/HTTPS CONNECT proxy for the Agent Zero container only.

    Listens on the stickllm-a0 bridge address. The container is pointed at it
    with HTTP_PROXY/HTTPS_PROXY. Direct internet from the container is dropped
    by nftables; this is the only way out, and it refuses metadata, Alibaba
    Cloud, and uploads.
    """
    if listen_host in ("0.0.0.0", "::", ""):
        raise SystemExit("egress proxy must not listen on all interfaces")
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((listen_host, int(listen_port)))
    srv.listen(64)

    def pump(a: socket.socket, b: socket.socket) -> None:
        try:
            while True:
                data = a.recv(65536)
                if not data:
                    break
                b.sendall(data)
        except OSError:
            pass
        try:
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def handle(conn: socket.socket, addr) -> None:
        peer = addr[0] if addr else ""
        try:
            # Only accept clients on the agent bridge.
            if not (peer.startswith("172.30.0.") and peer != LLAMA_BRIDGE_HOST):
                conn.close()
                return
            conn.settimeout(30)
            buf = b""
            while b"\r\n\r\n" not in buf and len(buf) < 65536:
                chunk = conn.recv(4096)
                if not chunk:
                    conn.close()
                    return
                buf += chunk
            head, _, rest = buf.partition(b"\r\n\r\n")
            lines = head.decode("latin-1", "replace").split("\r\n")
            if not lines:
                conn.close()
                return
            parts = lines[0].split()
            if len(parts) < 2:
                conn.close()
                return
            method, target = parts[0].upper(), parts[1]
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            web = agent_web_fetch_enabled()
            email = agent_email_outbound_enabled()
            if method == "CONNECT":
                hostport = target
                host, _, port_s = hostport.partition(":")
                port = int(port_s or "443")
                mail_ok = email and port in EMAIL_OUTBOUND_PORTS
                reason = _egress_host_allowed(
                    host, "CONNECT", web, email_outbound=email, port=port
                )
                if reason or (port not in (443, 80) and not mail_ok):
                    record_egress_event({
                        "tool": "proxy",
                        "via": "connect",
                        "findings": [{"kind": "proxy", "target": hostport, "reason": reason or "port not allowed"}],
                    })
                    conn.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
                    conn.close()
                    return
                try:
                    remote = egress_upstream_connect(host, port, timeout=20)
                except OSError as e:
                    body = (f"upstream connect failed: {e}\n").encode()
                    conn.sendall(
                        b"HTTP/1.1 502 Bad Gateway\r\nContent-Type: text/plain\r\n"
                        + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                        + body
                    )
                    conn.close()
                    return
                conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                t = threading.Thread(target=pump, args=(conn, remote), daemon=True)
                t.start()
                pump(remote, conn)
                try:
                    remote.close()
                except OSError:
                    pass
                conn.close()
                return
            # Absolute-form HTTP proxy request: GET http://host/path
            if not target.startswith("http://") and not target.startswith("https://"):
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
                conn.close()
                return
            from urllib.parse import urlsplit, urlunsplit
            split = urlsplit(target)
            host = split.hostname or ""
            port = split.port or (443 if split.scheme == "https" else 80)
            reason = _egress_host_allowed(
                host, method, web, email_outbound=email, port=port
            )
            if reason:
                record_egress_event({
                    "tool": "proxy",
                    "via": "http",
                    "findings": [{"kind": "proxy", "target": host, "reason": reason}],
                })
                body = (reason + "\n").encode()
                conn.sendall(
                    b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                    + body
                )
                conn.close()
                return
            path = urlunsplit(("", "", split.path or "/", split.query, split.fragment))
            if not path.startswith("/"):
                path = "/" + path
            out_headers = []
            for line in lines[1:]:
                low = line.lower()
                if low.startswith("proxy-") or low.startswith("connection:"):
                    continue
                out_headers.append(line)
            out_headers.append("Connection: close")
            out_headers.append(f"Host: {host}" if not any(h.lower().startswith("host:") for h in out_headers) else "")
            out_headers = [h for h in out_headers if h]
            req = f"{method} {path} HTTP/1.1\r\n" + "\r\n".join(out_headers) + "\r\n\r\n"
            try:
                remote = egress_upstream_connect(host, port, timeout=20)
            except OSError as e:
                body = (f"upstream connect failed: {e}\n").encode()
                conn.sendall(
                    b"HTTP/1.1 502 Bad Gateway\r\nContent-Type: text/plain\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                    + body
                )
                conn.close()
                return
            if split.scheme == "https":
                import ssl
                remote = ssl.create_default_context().wrap_socket(remote, server_hostname=host)
            remote.sendall(req.encode("latin-1") + rest)
            # Forward any remaining request body for POST (search engines).
            cl = int(headers.get("content-length") or 0)
            have = len(rest)
            while have < cl:
                chunk = conn.recv(min(65536, cl - have))
                if not chunk:
                    break
                remote.sendall(chunk)
                have += len(chunk)
            while True:
                data = remote.recv(65536)
                if not data:
                    break
                conn.sendall(data)
            try:
                remote.close()
            except OSError:
                pass
            conn.close()
        except Exception:
            try:
                conn.close()
            except OSError:
                pass

    while True:
        c, a = srv.accept()
        threading.Thread(target=handle, args=(c, a), daemon=True).start()


def block_add_hosts() -> list[str]:
    """docker --add-host lines that sinkhole always-blocked names to loopback."""
    out = []
    for host in ALWAYS_BLOCK_HOSTS:
        if host in ("metadata",):  # too generic as a hosts entry alone is fine
            pass
        out.append(f"{host}:127.0.0.1")
    # Also pin common metadata IPv6 name when resolvers invent AAAA (IPv6 is dropped anyway).
    return out


NO_MODEL_MESSAGE = (
    "No AI model is loaded on StickLLM right now, so I can't answer yet. "
    "Open Models on the StickLLM home screen, load a model, wait until it shows Running, "
    "then send your message again."
)


def no_model_reply(request: bytes) -> bytes:
    """HTTP reply the llama relay sends when llama-server is not listening.

    Chat completions get a normal answer in Agent Zero's tool format (the
    response tool), so the chat shows a plain sentence instead of a
    "connection refused" traceback. Streaming requests get server-sent events.
    Anything else gets 503 with an OpenAI-style error.
    """
    head, _, body = request.partition(b"\r\n\r\n")
    line = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    parts = line.split()
    path = parts[1] if len(parts) > 1 else "/"
    try:
        doc = json.loads(body.decode("utf-8", "replace") or "{}")
    except ValueError:
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    model = str(doc.get("model") or "stickllm")[:120]
    if not path.split("?", 1)[0].rstrip("/").endswith("/chat/completions"):
        payload = json.dumps({"error": {"message": NO_MODEL_MESSAGE, "type": "no_model_loaded",
                                        "code": 503}}).encode("utf-8")
        return (b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                b"Content-Length: " + str(len(payload)).encode() + b"\r\nConnection: close\r\n\r\n" + payload)
    text = json.dumps({
        "thoughts": ["No model is loaded on StickLLM."],
        "headline": "No model loaded",
        "tool_name": "response",
        "tool_args": {"text": NO_MODEL_MESSAGE},
    })
    created = int(time.time())
    if doc.get("stream"):
        chunks = [
            {"id": "stickllm-no-model", "object": "chat.completion.chunk", "created": created, "model": model,
             "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]},
            {"id": "stickllm-no-model", "object": "chat.completion.chunk", "created": created, "model": model,
             "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        ]
        payload = b"".join(b"data: " + json.dumps(c).encode("utf-8") + b"\n\n" for c in chunks) + b"data: [DONE]\n\n"
        ctype = b"text/event-stream"
    else:
        payload = json.dumps({
            "id": "stickllm-no-model", "object": "chat.completion", "created": created, "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }).encode("utf-8")
        ctype = b"application/json"
    return (b"HTTP/1.1 200 OK\r\nContent-Type: " + ctype + b"\r\nContent-Length: " + str(len(payload)).encode()
            + b"\r\nConnection: close\r\n\r\n" + payload)


def _read_request(client: socket.socket, limit: int = 4 * 1024 * 1024) -> bytes:
    """Read one HTTP request (headers + Content-Length body) or what arrives in 5 s."""
    client.settimeout(5)
    data = b""
    try:
        while b"\r\n\r\n" not in data and len(data) < limit:
            got = client.recv(65536)
            if not got:
                return data
            data += got
        head, _, body = data.partition(b"\r\n\r\n")
        length = 0
        for raw in head.split(b"\r\n")[1:]:
            name, _, value = raw.partition(b":")
            if name.strip().lower() == b"content-length":
                try:
                    length = int(value.strip())
                except ValueError:
                    length = 0
        while len(body) < min(length, limit):
            got = client.recv(65536)
            if not got:
                break
            body += got
        return head + b"\r\n\r\n" + body
    except OSError:
        return data


_RELAY_LIVE: set[socket.socket] = set()
_RELAY_LOCK = threading.Lock()
_RELAY_CANCEL_PATH = Path("/run/stickllm/llama-relay.cancel")


def cancel_llama_relay() -> int:
    """Close in-flight A0→llama relay sockets so pause actually stops generation."""
    closed = 0
    with _RELAY_LOCK:
        socks = list(_RELAY_LIVE)
        _RELAY_LIVE.clear()
    for s in socks:
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            s.close()
            closed += 1
        except OSError:
            pass
    try:
        _RELAY_CANCEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        _RELAY_CANCEL_PATH.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass
    return closed


def run_tcp_relay(listen_host: str, listen_port: int, target_host: str, target_port: int) -> None:
    """Copy bytes between a bridge listener and llama-server. Does not bind 0.0.0.0."""
    if listen_host in ("0.0.0.0", "::", ""):
        raise SystemExit("llama relay must not listen on all interfaces")
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((listen_host, listen_port))
    srv.listen(64)

    def pump(src: socket.socket, dst: socket.socket) -> None:
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def handle(client: socket.socket) -> None:
        with _RELAY_LOCK:
            _RELAY_LIVE.add(client)
        # Always buffer one HTTP request so qwengine can sanitize A0/LiteLLM
        # bodies (ISS-353). Raw byte-pump left LiteLLM injects (message name,
        # parallel_tool_calls=false, float top_k, …) through untouched.
        try:
            req = _read_request(client)
        except OSError:
            req = b""
        if not req:
            try:
                client.close()
            except OSError:
                pass
            with _RELAY_LOCK:
                _RELAY_LIVE.discard(client)
            return
        try:
            upstream = socket.create_connection((target_host, target_port), timeout=10)
        except OSError:
            # llama-server is not listening: no model loaded (or still
            # starting). Answer in plain words instead of dropping the call.
            try:
                client.sendall(no_model_reply(req))
            except OSError:
                pass
            try:
                client.close()
            except OSError:
                pass
            with _RELAY_LOCK:
                _RELAY_LIVE.discard(client)
            return
        with _RELAY_LOCK:
            _RELAY_LIVE.add(upstream)
        upstream.settimeout(None)
        try:
            req = maybe_sanitize_a0_openai_request(req)
            upstream.sendall(req)
        except OSError:
            for s in (client, upstream):
                try:
                    s.close()
                except OSError:
                    pass
                with _RELAY_LOCK:
                    _RELAY_LIVE.discard(s)
            return
        # Request fully sent; only pump the upstream response (supports SSE).
        # Also stash a 400 OpenAI error body for lab capture.
        def pump_and_note(src: socket.socket, dst: socket.socket) -> None:
            buf = b""
            try:
                while True:
                    data = src.recv(65536)
                    if not data:
                        break
                    if len(buf) < 65536:
                        buf += data
                    dst.sendall(data)
            except OSError:
                pass
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            # Best-effort: record qwengine/OpenAI 400 bodies for A0 chat+util.
            try:
                if b"HTTP/1.1 400" in buf[:80] or b"HTTP/1.0 400" in buf[:80]:
                    _h, _s, body = buf.partition(b"\r\n\r\n")
                    if body:
                        A0_LAST_OPENAI_ERROR.parent.mkdir(parents=True, exist_ok=True)
                        A0_LAST_OPENAI_ERROR.write_text(
                            body[:4000].decode("utf-8", "replace"), encoding="utf-8"
                        )
            except OSError:
                pass

        right = threading.Thread(target=pump_and_note, args=(upstream, client), daemon=True)
        right.start()
        right.join()
        for s in (client, upstream):
            try:
                s.close()
            except OSError:
                pass
            with _RELAY_LOCK:
                _RELAY_LIVE.discard(s)

    def watch_cancel() -> None:
        last = ""
        while True:
            time.sleep(0.2)
            try:
                cur = _RELAY_CANCEL_PATH.read_text(encoding="utf-8")
            except OSError:
                continue
            if cur and cur != last:
                last = cur
                cancel_llama_relay()

    threading.Thread(target=watch_cancel, daemon=True).start()
    while True:
        try:
            conn, _addr = srv.accept()
        except OSError:
            return
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


_APPS_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".json": "application/json",
    ".webmanifest": "application/manifest+json",
    ".txt": "text/plain; charset=utf-8",
    ".map": "application/json",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".wasm": "application/wasm",
}


class QuickBindHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer without the reverse-DNS lookup in server_bind.

    0.6.2 (A2): http.server.HTTPServer.server_bind calls socket.getfqdn() on
    the listen address before listen(). On the stick the agent bridge address
    (172.30.0.1) has no PTR record and the resolver is often unreachable
    (offline, or egress not up yet), so getfqdn() blocked for 10-30 s. The
    port was bound but not listening, the 5 s bind check in stickllm-agent
    failed, and stickllm-agent.service went into a restart loop.
    """

    daemon_threads = True

    def server_bind(self) -> None:
        import socketserver

        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


def bind_with_retry(factory, what: str, attempts: int = 40, delay: float = 0.5):
    """Create a server, retrying while the bridge address is not up yet.
    Every failure reason goes to stderr (the bridge's log file)."""
    last: Exception | None = None
    for i in range(max(1, attempts)):
        try:
            return factory()
        except OSError as exc:
            last = exc
            print(f"{what}: bind attempt {i + 1} failed: {exc}", file=sys.stderr, flush=True)
            time.sleep(delay)
    raise SystemExit(f"{what}: could not bind: {last}")


def apps_ui_root() -> Path:
    """Host directory of static apps. Not the vault, home, or the chat UI."""
    return Path(os.environ.get("STICKLLM_UI", "/opt/stickllm/ui")) / "apps"


def apps_target(root: Path, raw_path: str) -> Path | None:
    """Map /apps/<id>/... onto a file under root. Anything else is absent."""
    parsed = urllib.parse.urlsplit(raw_path or "")
    path = urllib.parse.unquote(parsed.path or "")
    if path != "/apps" and not path.startswith("/apps/"):
        return None
    rel = path[len("/apps") :].lstrip("/")
    parts = [part for part in rel.split("/") if part]
    if any(part in {".", ".."} for part in parts):
        return None
    try:
        base = root.resolve()
        target = base.joinpath(*parts).resolve() if parts else base
        if target != base and base not in target.parents:
            return None
        if target.is_dir():
            target = (target / "index.html").resolve()
        if target != base and base not in target.parents:
            return None
        if not target.is_file():
            return None
    except OSError:
        return None
    return target


def apps_prompt_text() -> str:
    """Always-included profile note. The URL id is minesweeper; the label is minesweep."""
    lines = [
        "{{include original}}",
        "",
        "## StickLLM apps",
        APPS_NOTE,
        "The desktop label minesweep uses URL id minesweeper: "
        "http://172.30.0.1:8081/apps/minesweeper/",
        "URL ids and no others:",
    ]
    for app_id in APPS_URL_IDS:
        lines.append(f"- {app_id}: http://172.30.0.1:8081/apps/{app_id}/")
    lines.append(OPEN_APP_RULE)
    lines.append(
        "open_app takes an id only. The desktop label minesweep is id minesweeper. "
        "Do not pass a URL, a path, or any id outside this list."
    )
    lines.append(
        "Fetch only these static pages. Do not use other host ports or LAN addresses."
    )
    lines.append(
        "Installed catalog apps (docs = ONLYOFFICE, tasks-md, paisa, trilium, node-red, comfyui) "
        "open with open_app too; install_app installs one on the StickLLM desktop. "
        "Make documents with create_spreadsheet / create_document, open them with open_document."
    )
    lines.append(NO_GUI_RULE)
    lines.append(
        "Vision: phone photos are already shrunk before the model sees them. "
        "If you cannot read an image or vision fails, say so once clearly — "
        "do not loop on OCR, vision_load, or repeated screenshot retries."
    )
    return "\n".join(lines) + "\n"


APP_PLAY_RULE = (
    "Use open_app / app_state / app_act for StickLLM apps. "
    "Never use your own browser or external sites for them."
)
APP_ACTIONS_TEXT = (
    "Minesweeper: {\"reveal\":[row,col]} or {\"flag\":[row,col]}.\n"
    "Solitaire: {\"move\":\"t3->f1\"}, {\"move\":\"t2->t5\",\"card\":\"9H\"}, "
    "{\"draw\":true}, {\"click\":\"t4\"}, {\"undo\":true}, or {\"new_game\":true}. "
    "Piles are stock, waste, f1-f4 (foundations), t1-t7 (tableau). "
    "Cards are rank A 2-9 T J Q K plus suit S H D C; # is face down; the last card is on top. "
    "An illegal move returns ok false and changes nothing. "
    "When playing, copy the FIRST item of state.legal_moves into app_act; read legal_moves fresh after every move.\n"
    "Tetris: {\"new_game\":true}, then {\"place\":\"suggested\"} or "
    "{\"place\":{\"col\":3,\"rot\":1}} (rotate, shift so the piece's leftmost cell is in col, hard drop). "
    "Also {\"left\":2}, {\"right\":1}, {\"rotate\":1}, {\"soft_drop\":1}, {\"hard_drop\":true}, "
    "{\"pause\":true}, {\"resume\":true}. "
    "Turn mode: after your first action the piece does not fall on its own, so take your time. "
    "{\"mode\":\"realtime\"} turns gravity back on. "
    "state has board (20 rows x 10 cols, # settled), view (@ = falling piece), current, next, "
    "rotations (cols each rotation can use), and suggest (a good placement). "
    "Cols are 0-9.\n"
    "Notepad: {\"set_text\":\"...\"}, {\"append\":\"...\"}, {\"replace\":{\"find\":\"a\",\"with\":\"b\"}}, "
    "or {\"save_as\":\"notes.txt\"} (literal \\n becomes a newline).\n"
    "Calculator: {\"expr\":\"12+3=\"}.\n"
    "Files: prefer {\"root\":\"home\"} then data; {\"list\":true}, {\"open\":\"models\"}, {\"up\":true}, "
    "{\"mkdir\":\"name\"}, {\"write\":{\"path\":\"a.txt\",\"text\":\"...\"}}, {\"read\":\"a.txt\"}, "
    "{\"rename\":{\"path\":\"a.txt\",\"name\":\"b.txt\"}}, {\"move\":{\"path\":\"a.txt\",\"dest\":\"dir/a.txt\"}}, "
    "{\"search\":\"query\"}, {\"delete\":\"a.txt\",\"confirm\":true} (no window.confirm; confirm in the action).\n"
)
BAKED_APPS_SKILL = Path(
    "/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md"
)
BAKED_APP_ACT_PROMPT = Path(
    "/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/prompts/agent.system.tool.app_act.md"
)
BAKED_APPS_SKILL_VERSION = Path(
    "/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SEED_VERSION"
)
BAKED_A0_KOKORO_CFG = Path(
    "/usr/local/share/stickllm/agent-zero-seed/_kokoro_tts-stickllm.json"
)
KOKORO_ONNX = Path("/opt/stickllm/speech/kokoro/onnx/model_quantized.onnx")
BAKED_A0_MANUALS = Path("/usr/local/share/stickllm/agent-zero-manuals")


APP_LABELS = {
    "minesweeper": "Minesweeper (desktop label minesweep)",
    "solitaire": "Solitaire",
    "tetris": "Tetris",
    "notepad": "Notepad (text editor)",
    "calculator": "Calculator",
    "files": "Files (file manager)",
    "media": "Media player",
    "monitor": "System monitor",
}


def apps_list_lines(installed: tuple[str, ...] | list[str] | None = None) -> list[str]:
    """The live app list for the stickllm-apps skill: built-in apps, the
    add-on catalog (marked installed when known) and the browser."""
    lines = ["App list (open with open_app and this id):"]
    for app_id in APPS_URL_IDS:
        lines.append(f"- {app_id}: {APP_LABELS.get(app_id, app_id)}")
    for app_id in CATALOG_APP_IDS:
        if app_blocked(app_id):
            continue
        if installed is None:
            tag = "add-on; if open_app says not_installed, use install_app"
        else:
            tag = "add-on, installed" if app_id in installed else "add-on, not installed: install_app first"
        lines.append(f"- {app_id}: {CATALOG_APP_NAMES.get(app_id, app_id)} ({tag})")
    lines.append("- browser: the user's web browser. Use open_url for a site and open_file for a page you made.")
    lines.append(
        "Fast path: for \"open/start/show <app>\" call open_app with the id as your first and only tool, "
        "then answer in one short line. Do not plan, search, or use the browser tool first."
    )
    return lines


def _read_baked_text(path: Path) -> str:
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    except OSError:
        pass
    # Host/tests: resolve relative to the overlay share next to this file.
    alt = Path(__file__).resolve().parents[2] / "share" / "stickllm" / path.name
    if "agent-zero-skills" in str(path):
        base = (
            Path(__file__).resolve().parents[2]
            / "share"
            / "stickllm"
            / "agent-zero-skills"
            / "stickllm-apps"
        )
        if path.name == "SKILL.md":
            alt = base / "SKILL.md"
        elif path.name == "agent.system.tool.app_act.md":
            alt = base / "prompts" / "agent.system.tool.app_act.md"
        elif path.name == "SEED_VERSION":
            alt = base / "SEED_VERSION"
        else:
            alt = base / path.name
    elif "agent-zero-seed" in str(path):
        alt = (
            Path(__file__).resolve().parents[2]
            / "share"
            / "stickllm"
            / "agent-zero-seed"
            / path.name
        )
    try:
        if alt.is_file():
            return alt.read_text(encoding="utf-8")
    except OSError:
        pass
    return ""


def _a0_manual_append() -> str:
    parts: list[str] = []
    root = BAKED_A0_MANUALS
    alt = Path(__file__).resolve().parents[2] / "share" / "stickllm" / "agent-zero-manuals"
    for base in (root, alt):
        if not base.is_dir():
            continue
        for name in (
            "MANUAL_files.agent-zero.md",
            "MANUAL_notepad.agent-zero.md",
            "MANUAL_docs.agent-zero.md",
        ):
            p = base / name
            try:
                if p.is_file():
                    parts.append(p.read_text(encoding="utf-8").rstrip() + "\n")
            except OSError:
                pass
        if parts:
            break
    return ("\n".join(parts) + "\n") if parts else ""


def apps_skill_text(installed: tuple[str, ...] | list[str] | None = None) -> str:
    baked = _read_baked_text(BAKED_APPS_SKILL).rstrip()
    if baked:
        extra = _a0_manual_append()
        if extra and "MANUAL_files" not in baked and "## Files" not in baked:
            return baked + "\n\n" + extra
        return baked + ("\n" if not baked.endswith("\n") else "")
    body = "\n".join(apps_list_lines(installed)) + "\n\n" + apps_prompt_text().split("## StickLLM apps\n", 1)[1]
    # Quote description: unquoted YAML breaks on "Ids: minesweeper, ..." (colon+space).
    description = (
        "Open and play StickLLM apps on the user's screen with open_app, "
        "app_state, and app_act, and show pages with open_url / open_file. Ids: "
        + ", ".join(APPS_URL_IDS + CATALOG_APP_IDS)
        + ", plus the browser. The desktop label minesweep is id minesweeper."
    )
    description_yaml = '"' + description.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return (
        "---\n"
        "name: stickllm-apps\n"
        f"description: {description_yaml}\n"
        "---\n\n"
        + APP_PLAY_RULE
        + "\n\n"
        + OPEN_APP_RULE
        + "\n\n"
        + APPS_PLAYABLE_NOTE
        + "\n\n"
        + "Actions for app_act:\n"
        + APP_ACTIONS_TEXT
        + "\n"
        + body
        + _a0_manual_append()
    )


NO_GUI_RULE = (
    "Your container has no screen. Never start GUI programs or office suites "
    "(libreoffice, soffice, onlyoffice, xdg-open, firefox, chromium, gedit, "
    "x11 or vnc tools) with code_execution or the terminal, and do not apt/pip "
    "install them. To make or show a document use create_spreadsheet, "
    "create_document and open_document; to open an app use open_app."
)
TOOL_RETRY_RULE = (
    "If one of these StickLLM tools fails twice for the same request, stop "
    "retrying: tell the user what failed and what they can do."
)


def _guarded_tool_source(class_name: str, tool_name: str, path: str, fields: tuple[str, ...], fixed: dict) -> str:
    """Agent Zero tool that POSTs its args to the open-app control (8082).

    Loop guard: the same failing call is refused after two tries, so a small
    model cannot spin on it.
    """
    return f'''from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from helpers.tool import Response, Tool

_TOKEN_FILE = Path("/stickllm-open-app.token")
_URL = "http://172.30.0.1:8082{path}"
_FIELDS = {fields!r}
_FIXED = {fixed!r}
_FAILS: dict = {{}}
_MAX_TRIES = 2


class {class_name}(Tool):
    async def execute(self, **kwargs):
        args = self.args if isinstance(self.args, dict) else {{}}
        payload = dict(_FIXED)
        for key in _FIELDS:
            if key in args:
                payload[key] = args[key]
            elif key in kwargs:
                payload[key] = kwargs[key]
        sig = json.dumps(payload, sort_keys=True, default=str)[:2000]
        if _FAILS.get(sig, 0) >= _MAX_TRIES:
            return Response(
                message="{tool_name} already failed twice for this request. Do not call it again; "
                "tell the user what went wrong.",
                break_loop=False,
            )
        try:
            token = _TOKEN_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if not token:
            return Response(message="{tool_name} failed: control token is missing", break_loop=False)
        request = urllib.request.Request(
            _URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={{"Authorization": "Bearer " + token, "Content-Type": "application/json"}},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                raw = resp.read().decode("utf-8", "replace")
            ok = True
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")[:600]
            ok = False
        except Exception as exc:
            raw = "{tool_name} failed: " + str(exc)
            ok = False
        if not ok:
            _FAILS[sig] = _FAILS.get(sig, 0) + 1
            left = _MAX_TRIES - _FAILS[sig]
            raw = raw.strip() + (" (one retry left)" if left > 0 else " (do not retry; tell the user)")
        else:
            _FAILS.pop(sig, None)
        return Response(message=raw.strip() or "ok", break_loop=False)
'''


OPEN_URL_MAX = 2048
OPEN_FILE_EXTS = (".html", ".htm", ".txt", ".md", ".svg", ".csv", ".json")


def open_url_ok(url: object) -> bool:
    """open_url targets: http(s) pages with a host. Never the stick itself
    (loopback, the docker bridge) and never URLs with credentials."""
    if not isinstance(url, str) or not url or len(url) > OPEN_URL_MAX:
        return False
    if any(ord(c) < 33 for c in url):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
        _ = parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        return False
    if host in ("localhost", "0.0.0.0", "::1", "::") or host.endswith(".localhost"):
        return False
    if host.startswith("127.") or host.startswith("172.30.") or host.startswith("169.254."):
        return False
    return True


def open_url_tool_source() -> str:
    return _guarded_tool_source("OpenUrl", "open_url", "/open-url", ("url", "title"), {})


def open_file_tool_source() -> str:
    """open_file reads a page the agent made (in its own container) and sends
    the HTML to the user's screen. Text files are shown in a <pre>.

    ISS-100 / BP1: echo the gateway's exact vault Programs ``files_href`` so
    StickApp can render Open browser page — never invent a filename.
    """
    return '''from __future__ import annotations

import html as _html
import json
import urllib.error
import urllib.request
from pathlib import Path

from helpers.tool import Response, Tool

_TOKEN_FILE = Path("/stickllm-open-app.token")
_URL = "http://172.30.0.1:8082/open-url"
_EXTS = %r
_MAX = 64 * 1024
_ROOTS = (Path("/a0/usr"), Path("/a0/tmp"), Path("/tmp"), Path("/root"))


def _stickapp_message(raw: str) -> str:
    """Prefer gateway message / files_href; never invent a Programs path."""
    text = (raw or "").strip()
    if not text:
        return "opened"
    try:
        doc = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return text
    if not isinstance(doc, dict):
        return text
    if not doc.get("ok"):
        err = doc.get("message") or doc.get("error") or text
        return "open_file failed: " + str(err)
    msg = str(doc.get("message") or "").strip()
    href = str(doc.get("files_href") or "").strip()
    if href.startswith("/api/files/read?") and "[Open browser page](" not in msg:
        lead = msg or "Shown on the StickLLM screen."
        return lead.rstrip() + "\\n\\n[Open browser page](" + href + ")"
    if msg:
        return msg
    return text


class OpenFile(Tool):
    async def execute(self, **kwargs):
        args = self.args if isinstance(self.args, dict) else {}
        raw = str(args.get("path") or kwargs.get("path") or "").strip()
        if not raw:
            return Response(message="open_file needs a path", break_loop=False)
        path = Path(raw)
        if not path.is_absolute():
            path = Path("/a0/usr/workdir") / path
        try:
            path = path.resolve()
        except OSError:
            return Response(message="open_file: bad path", break_loop=False)
        if not any(path == r or r in path.parents for r in _ROOTS):
            return Response(message="open_file: only files under /a0/usr, /a0/tmp, /tmp or /root", break_loop=False)
        if path.suffix.lower() not in _EXTS:
            return Response(message="open_file shows " + ", ".join(_EXTS) + " files only", break_loop=False)
        try:
            data = path.read_bytes()
        except OSError as exc:
            return Response(message="open_file: cannot read the file: " + str(exc), break_loop=False)
        if len(data) > _MAX:
            return Response(message="open_file: the file is over 64 KB", break_loop=False)
        text = data.decode("utf-8", "replace")
        if path.suffix.lower() not in (".html", ".htm", ".svg"):
            text = "<!doctype html><meta charset=utf-8><title>" + _html.escape(path.name) + "</title><pre>" + _html.escape(text) + "</pre>"
        try:
            token = _TOKEN_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if not token:
            return Response(message="open_file failed: control token is missing", break_loop=False)
        req = urllib.request.Request(
            _URL,
            data=json.dumps({"html": text, "title": path.name}).encode("utf-8"),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                out = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            out = "open_file failed: " + exc.read().decode("utf-8", "replace")[:400] + " (do not retry; tell the user)"
            return Response(message=out, break_loop=False)
        except Exception as exc:
            return Response(message="open_file failed: " + str(exc), break_loop=False)
        return Response(message=_stickapp_message(out), break_loop=False)
''' % (OPEN_FILE_EXTS,)


def open_url_tool_prompt() -> str:
    return (
        "### open_url\n"
        "Show a web page in the user's browser on their screen (a StickLLM browser window, "
        "or a new tab on a LAN browser). Use it when the user asks to open, show or visit a site. "
        "http(s) only; not the stick's own addresses.\n"
        'Example: {"tool_name":"open_url","tool_args":{"url":"https://example.org","title":"Example"}}\n\n'
        "### open_file\n"
        "Show a file you made (html, htm, svg, txt, md, csv, json; up to 64 KB) in the user's "
        "browser. Use it after you write a page, e.g. a hello-world HTML, instead of telling "
        "the user to open it. Relative paths are under /a0/usr/workdir.\n"
        "The stick opens the page on the kiosk at http://127.0.0.1/browser-pages/<token>/ "
        "(do not rewrite that URL). When the tool result includes an "
        "[Open browser page](/api/files/read?…) markdown link, copy that exact link into your "
        "reply so StickApp can open the saved vault/Programs file over StickLink. "
        "Never invent, rename, or guess the Programs filename, and never tell StickApp to open "
        "the kiosk localhost URL. If the result says the vault is locked or the save failed, "
        "tell the user that clearly — do not invent a link.\n"
        'Example: {"tool_name":"open_file","tool_args":{"path":"hello.html"}}\n'
        + NO_GUI_RULE + "\n"
    )


def install_app_tool_source() -> str:
    return _guarded_tool_source("InstallApp", "install_app", "/install", ("id",), {})


def create_spreadsheet_tool_source() -> str:
    return _guarded_tool_source("CreateSpreadsheet", "create_spreadsheet", "/docs", ("name", "rows", "open"), {"op": "create", "kind": "xlsx"})


def create_document_tool_source() -> str:
    return _guarded_tool_source("CreateDocument", "create_document", "/docs", ("name", "title", "text", "open"), {"op": "create", "kind": "docx"})


def open_document_tool_source() -> str:
    return _guarded_tool_source("OpenDocument", "open_document", "/docs", ("path",), {"op": "open"})


def install_app_tool_prompt() -> str:
    names = "; ".join(f"{k} = {v}" for k, v in CATALOG_APP_NAMES.items())
    return (
        "### install_app\n"
        "Install a StickLLM desktop app with StickLLM's own installer. Use it whenever the "
        "user asks to install one of these apps (for example \"install Node-RED\" or "
        "\"install Paisa\"). Ids: " + names + ".\n"
        "The app installs on the StickLLM desktop, not in your container: the user's screen "
        "shows the progress, then the app gets a desktop icon and its own window. Verified "
        "add-ons (not docs or comfyui) start installing at once (reply status installing): tell the user it is "
        "installing and stop. Anything else waits until the user clicks Install on their own "
        "screen (status awaiting_user): tell them to click Install and stop. Either way, "
        "do not call install_app again for the same app in this task.\n"
        "Every app is hash pinned. The reply's verification is verified, changed (upstream "
        "changed: only the last verified version can be installed, the screen offers it) or "
        "unverified (the screen warns first). Tell the user which one it is; never try to "
        "get around the warning or the confirm.\n"
        "Never install these apps yourself with code_execution, apt, pip, npm, docker or podman. "
        "Your own Agent Zero plugins are different: they still install inside Agent Zero.\n"
        + TOOL_RETRY_RULE + "\n\n"
        'Example: {"tool_name":"install_app","tool_args":{"id":"node-red"}}\n'
    )


def docs_tools_prompt() -> str:
    return (
        "### create_spreadsheet\n"
        "Make an .xlsx in the user's vault (vault/Documents) and open it in ONLYOFFICE on the "
        "user's screen. rows is a list of rows; each row is a list of cells (numbers stay "
        "numbers, text, or formulas starting with =). Column A is the first cell of each row.\n"
        'Example (numbers 1 to 10 in column A): {"tool_name":"create_spreadsheet","tool_args":'
        '{"name":"Numbers","rows":[[1],[2],[3],[4],[5],[6],[7],[8],[9],[10]]}}\n\n'
        "### create_document\n"
        "Make a .docx in vault/Documents and open it in ONLYOFFICE. text is the body; each "
        "line becomes a paragraph. title is optional.\n"
        'Example: {"tool_name":"create_document","tool_args":{"name":"Letter","title":"Hello","text":"Line one\\nLine two"}}\n\n'
        "### open_document\n"
        "Open an existing file from vault/Documents in ONLYOFFICE on the user's screen. "
        "path is relative to vault/Documents, as create_* returned it.\n"
        'Example: {"tool_name":"open_document","tool_args":{"path":"Numbers.xlsx"}}\n\n'
        "These tools need the vault unlocked. If the Office app is not installed the file is "
        "still saved; call install_app with id docs (the Office app) once and tell the user to click Install.\n"
        + NO_GUI_RULE + "\n" + TOOL_RETRY_RULE + "\n"
    )


def open_app_tool_prompt() -> str:
    ids = ", ".join(APPS_URL_IDS + CATALOG_APP_IDS)
    return (
        "### open_app\n"
        "Open or focus a StickLLM app in the user's browser tab.\n\n"
        + OPEN_APP_RULE
        + "\n\n"
        "The headless browser tool stays for your own page work. It does not "
        "show an app on the user's screen.\n"
        f"Allowed ids only: {ids}.\n"
        "The desktop label minesweep is id minesweeper. docs is the Office app (ONLYOFFICE); tasks-md, "
        "paisa, trilium, node-red and comfyui are add-ons and open only once installed "
        "(otherwise use install_app).\n"
        "Pass the id and nothing else. Reject URLs and paths yourself by not sending them.\n"
        + NO_GUI_RULE + "\n\n"
        'Example: {"tool_name":"open_app","tool_args":{"id":"minesweeper"}}\n'
    )


def open_app_plugin_yaml() -> str:
    return (
        "name: stickllm_apps\n"
        "title: StickLLM apps\n"
        "description: Open a StickLLM app on the user's screen.\n"
        "version: 1.0.0\n"
        "settings_sections: []\n"
        "per_project_config: false\n"
        "per_agent_config: false\n"
        "always_enabled: true\n"
    )


def open_app_tool_source() -> str:
    """Plugin tool loaded from /a0/usr/plugins. The token stays in a mounted file."""
    return '''from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from helpers.tool import Response, Tool

_TOKEN_FILE = Path("/stickllm-open-app.token")
_OPEN_URL = "http://172.30.0.1:8082/open"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


class OpenApp(Tool):
    async def execute(self, id: str = "", **kwargs):
        app_id = self.args.get("id") if isinstance(self.args, dict) else None
        if not isinstance(app_id, str) or not app_id.strip():
            app_id = id if isinstance(id, str) else ""
        app_id = str(app_id or "").strip()
        try:
            token = _TOKEN_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return Response(message="open_app failed: control token is missing", break_loop=False)
        if not token:
            return Response(message="open_app failed: control token is missing", break_loop=False)
        body = json.dumps({"id": app_id}).encode("utf-8")
        request = urllib.request.Request(
            _OPEN_URL,
            data=body,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=2) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:6000]
            return Response(
                message=f"open_app failed: HTTP {exc.code} {detail}",
                break_loop=False,
            )
        except Exception as exc:
            return Response(message=f"open_app failed: {exc}", break_loop=False)
        return Response(message=raw.strip() or "opened", break_loop=False)
'''


def stickllm_attach_images_extension_source() -> str:
    """Auto-embed image attachments into A0 history when chat vision is on.

    Agent Zero only lists attachment filenames in the user-message template.
    Phone / StickDroid uploads (e.g. 39.jpg) therefore never reach the VL
    llama endpoint unless the agent calls vision_load. This monologue_start
    hook mirrors vision_load's after_execution path: inject image_url parts
    before the first LLM call so Qwen-VL can see the pixels.

    ISS-063: downscale/re-encode oversized phone photos to JPEG data URLs
    (max edge 1280) so full-size shots cannot overflow context.
    """
    return '''from __future__ import annotations

import base64
import io
from mimetypes import guess_type
from pathlib import Path
from typing import Any

from helpers.extension import Extension
from helpers import history
from plugins._model_config.helpers.model_config import get_chat_model_config

_FLAG = "stickllm_attached_images_for"
_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")
_TOKENS_ESTIMATE = 800
_MAX_EDGE = 1280
_JPEG_QUALITY = 85


def _attachment_paths(content: Any) -> list[str]:
    paths: list[str] = []
    if isinstance(content, dict):
        att = content.get("attachments")
        if isinstance(att, list):
            for item in att:
                if isinstance(item, str) and item.strip():
                    paths.append(item.strip())
                elif isinstance(item, dict):
                    for key in ("path", "url", "filename", "name"):
                        val = item.get(key)
                        if isinstance(val, str) and val.strip():
                            paths.append(val.strip())
                            break
    return paths


def _is_image_path(path: str) -> bool:
    lowered = path.lower()
    if lowered.startswith("data:image/") and ";base64," in lowered:
        return True
    mime, _ = guess_type(path)
    if mime and mime.startswith("image/"):
        return True
    return lowered.endswith(_IMAGE_EXTS)


def _shrink_to_data_url(path: str) -> str | None:
    """Return a resized JPEG data URL, or None to leave the path as-is."""
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return None
    try:
        raw: bytes | None = None
        if path.startswith("data:image/") and ";base64," in path:
            raw = base64.b64decode(path.split(";base64,", 1)[1], validate=False)
        else:
            p = Path(path)
            if not p.is_file():
                return None
            raw = p.read_bytes()
        if not raw:
            return None
        # Tiny already — skip re-encode
        if len(raw) < 180_000:
            return None
        img = Image.open(io.BytesIO(raw))
        img.load()
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")
        w, h = img.size
        scale = min(1.0, float(_MAX_EDGE) / float(max(w, h) or 1))
        if scale < 0.999:
            img = img.resize(
                (max(1, int(w * scale)), max(1, int(h * scale))),
                Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS,
            )
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"
    except Exception:
        return None


class StickllmAttachImages(Extension):
    async def execute(self, loop_data=None, **kwargs):  # noqa: ANN001
        agent = self.agent
        if not agent:
            return
        chat_cfg = get_chat_model_config(agent)
        if not isinstance(chat_cfg, dict) or not chat_cfg.get("vision", False):
            return
        msg = getattr(agent, "last_user_message", None)
        if msg is None:
            return
        msg_id = str(getattr(msg, "id", "") or "").strip()
        if msg_id and agent.get_data(_FLAG) == msg_id:
            return
        paths = _attachment_paths(getattr(msg, "content", None))
        image_urls: list[dict[str, Any]] = []
        seen: set[str] = set()
        for path in paths:
            # message_queue / UI sometimes store basename only
            if path and not path.startswith(("/", "data:", "file:", ".", "~")):
                path = f"/a0/usr/uploads/{path.lstrip('/')}"
            if path in seen or not _is_image_path(path):
                continue
            seen.add(path)
            url = _shrink_to_data_url(path) or path
            image_urls.append({"type": "image_url", "image_url": {"url": url}})
        if not image_urls:
            return
        raw = history.RawMessage(
            raw_content=image_urls,
            preview=f"<StickLLM attached {len(image_urls)} image(s) for vision>",
        )
        agent.hist_add_message(
            False,
            content=raw,
            tokens=_TOKENS_ESTIMATE * len(image_urls),
        )
        if msg_id:
            agent.set_data(_FLAG, msg_id)
'''


def ensure_open_app_plugin(root: Path | None = None) -> None:
    """Write the v2.14+ plugin into the assembled plugin dir. No token is stored here.

    The assembled dir (ADDON/plugins) is mounted read-only at /a0/usr/plugins.
    """
    if root is None:
        root = PLUGINS_RO / "stickllm_apps"
    egress_scan = ""
    egress_ext = ""
    try:
        if EGRESS_SCAN_LIB.is_file():
            egress_scan = EGRESS_SCAN_LIB.read_text(encoding="utf-8")
        if EGRESS_EXT_SRC.is_file():
            egress_ext = EGRESS_EXT_SRC.read_text(encoding="utf-8")
    except OSError:
        egress_scan = egress_ext = ""
    files = {
        root / "plugin.yaml": open_app_plugin_yaml(),
        root / "tools" / "open_app.py": open_app_tool_source(),
        root / "tools" / "app_state.py": app_state_tool_source(),
        root / "tools" / "app_act.py": app_act_tool_source(),
        root / "prompts" / "agent.system.tool.open_app.md": open_app_tool_prompt(),
        root / "prompts" / "agent.system.tool.app_state.md": app_state_tool_prompt(),
        root / "prompts" / "agent.system.tool.app_act.md": app_act_tool_prompt(),
        root / "tools" / "install_app.py": install_app_tool_source(),
        root / "tools" / "create_spreadsheet.py": create_spreadsheet_tool_source(),
        root / "tools" / "create_document.py": create_document_tool_source(),
        root / "tools" / "open_document.py": open_document_tool_source(),
        root / "prompts" / "agent.system.tool.install_app.md": install_app_tool_prompt(),
        root / "prompts" / "agent.system.tool.docs.md": docs_tools_prompt(),
        root / "tools" / "open_url.py": open_url_tool_source(),
        root / "tools" / "open_file.py": open_file_tool_source(),
        root / "prompts" / "agent.system.tool.open_url.md": open_url_tool_prompt(),
        root / "skills" / "stickllm-apps" / "SKILL.md": apps_skill_text(),
        root
        / "extensions"
        / "python"
        / "monologue_start"
        / "_20_stickllm_attach_images.py": stickllm_attach_images_extension_source(),
    }
    if egress_scan:
        files[root / "helpers" / "egress_scan.py"] = egress_scan
    if egress_ext:
        files[root / "extensions" / "python" / "tool_execute_before" / "_30_stickllm_egress.py"] = egress_ext
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        current = ""
        if path.is_file():
            current = path.read_text(encoding="utf-8", errors="replace")
        if current != text:
            path.write_text(text, encoding="utf-8")
            try:
                os.chmod(path, 0o644)
            except OSError:
                pass


def _baked_apps_seed_version() -> str:
    baked = _read_baked_text(BAKED_APPS_SKILL_VERSION).strip()
    if baked:
        return baked.splitlines()[0].strip()
    return "v0.8.21-1"


def _apps_seed_version_path(root: Path) -> Path:
    return root / "skills" / "stickllm-apps" / "SEED_VERSION"


def sync_baked_apps_seed(root: Path | None = None) -> bool:
    """Re-copy baked stickllm-apps skill + prompts when SEED_VERSION differs."""
    if root is None:
        if not settings_mounted():
            return False
        root = portable_root(settings_open=True)
    skill_dir = root / "skills" / "stickllm-apps"
    skill_dir.mkdir(parents=True, exist_ok=True)
    want = _baked_apps_seed_version()
    ver_path = _apps_seed_version_path(root)
    have = ""
    try:
        if ver_path.is_file():
            have = ver_path.read_text(encoding="utf-8").strip().splitlines()[0].strip()
    except OSError:
        have = ""
    if have == want and (skill_dir / "SKILL.md").is_file() and (
        skill_dir / "prompts" / "agent.system.tool.app_act.md"
    ).is_file():
        return False
    baked_skill = _read_baked_text(BAKED_APPS_SKILL)
    baked_act = _read_baked_text(BAKED_APP_ACT_PROMPT)
    if baked_skill:
        (skill_dir / "SKILL.md").write_text(baked_skill, encoding="utf-8")
    if baked_act:
        (skill_dir / "prompts").mkdir(parents=True, exist_ok=True)
        (skill_dir / "prompts" / "agent.system.tool.app_act.md").write_text(
            baked_act, encoding="utf-8"
        )
    ver_path.write_text(want + "\n", encoding="utf-8")
    try:
        os.chmod(ver_path, 0o644)
    except OSError:
        pass
    return True


def seed_a0_kokoro_offline(root: Path | None = None) -> None:
    """StickLLM Kokoro on loopback for A0, or hide paradee-without-model."""
    if root is None:
        if not settings_mounted():
            return
        root = portable_root(settings_open=True)
    dest = root / "plugin-data" / "_kokoro_tts"
    dest.mkdir(parents=True, exist_ok=True)
    cfg_path = dest / "stickllm-kokoro.json"
    baked = _read_baked_text(BAKED_A0_KOKORO_CFG).strip()
    if KOKORO_ONNX.is_file():
        doc = {
            "enabled": True,
            "provider": "stickllm",
            "api_base": "http://127.0.0.1:8179/v1/audio/speech",
            "voice": "am_adam",
            "offline": True,
            "hide_paradee_without_model": True,
        }
    elif baked:
        try:
            doc = json.loads(baked)
        except (ValueError, TypeError):
            doc = {"enabled": False, "hide_paradee_without_model": True}
    else:
        doc = {"enabled": False, "hide_paradee_without_model": True}
    try:
        current = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    except (OSError, ValueError, TypeError):
        current = {}
    if isinstance(current, dict) and current == doc:
        return
    cfg_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        os.chmod(cfg_path, 0o644)
    except OSError:
        pass


def ensure_apps_instructions() -> None:
    """Write the apps note onto mounts the container already has.

    The profile prompt is under the vault state directory that is already
    mounted at /a0/usr. The skill is on the settings partition, mounted into
    the Agent Zero container at both /a0/usr/skills and
    /git/agent-zero/usr/skills (A0's files.get_abs_path base). A baked copy
    ships in the ISO so the skill exists before the first agent start.
    """
    sync_baked_apps_seed()
    seed_a0_kokoro_offline()
    prompt_dir = addon_root() / "state" / "agents" / "agent0" / "prompts"
    prompt_dir.mkdir(parents=True, exist_ok=True)
    prompt_path = prompt_dir / "agent.system.main.specifics.md"
    text = apps_prompt_text()
    current = ""
    if prompt_path.is_file():
        current = prompt_path.read_text(encoding="utf-8", errors="replace")
    if current != text:
        prompt_path.write_text(text, encoding="utf-8")
    skill_dir = portable_root() / "skills" / "stickllm-apps"
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_path = skill_dir / "SKILL.md"
    text = apps_skill_text()
    current = ""
    if skill_path.is_file():
        current = skill_path.read_text(encoding="utf-8", errors="replace")
    if current != text:
        skill_path.write_text(text, encoding="utf-8")
        try:
            os.chmod(skill_path, 0o644)
        except OSError:
            pass
    elif not skill_path.is_file() and BAKED_APPS_SKILL.is_file():
        skill_path.write_text(
            BAKED_APPS_SKILL.read_text(encoding="utf-8"), encoding="utf-8"
        )
        try:
            os.chmod(skill_path, 0o644)
        except OSError:
            pass
    # The stickllm_apps plugin is written by assemble_plugins (read-only dir).


def apps_server(listen_host: str, listen_port: int, root: Path | None = None) -> ThreadingHTTPServer:
    """Read-only static server for ui/apps. Refuses every interface address."""
    if listen_host in ("0.0.0.0", "::", ""):
        raise SystemExit("apps bridge must not listen on all interfaces")
    apps = root or apps_ui_root()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD" and body:
                self.wfile.write(body)

        def _serve(self) -> None:
            if self.command not in ("GET", "HEAD"):
                self._send(404, b"not found\n", "text/plain; charset=utf-8")
                return
            target = apps_target(apps, self.path)
            if target is None:
                self._send(404, b"not found\n", "text/plain; charset=utf-8")
                return
            try:
                data = target.read_bytes()
            except OSError:
                self._send(404, b"not found\n", "text/plain; charset=utf-8")
                return
            ctype = _APPS_TYPES.get(target.suffix.lower(), "application/octet-stream")
            self._send(200, data, ctype)

        def do_GET(self) -> None:
            self._serve()

        def do_HEAD(self) -> None:
            self._serve()

        def do_POST(self) -> None:
            self._send(404, b"not found\n", "text/plain; charset=utf-8")

        do_PUT = do_POST
        do_DELETE = do_POST
        do_PATCH = do_POST

        def log_message(self, fmt: str, *args: object) -> None:
            return

        def version_string(self) -> str:
            return "StickLLM"

    return QuickBindHTTPServer((listen_host, int(listen_port)), Handler)


def run_apps_bridge(listen_host: str, listen_port: int, root: Path | None = None) -> None:
    """Serve ui/apps on the bridge address. Read-only. No chat, vault, or control API."""
    srv = bind_with_retry(lambda: apps_server(listen_host, listen_port, root),
                          f"apps bridge {listen_host}:{listen_port}")
    print(f"apps bridge listening on {listen_host}:{listen_port}", file=sys.stderr, flush=True)
    try:
        srv.serve_forever()
    except OSError as exc:
        print(f"apps bridge stopped: {exc}", file=sys.stderr, flush=True)
        return
    finally:
        try:
            srv.server_close()
        except OSError:
            pass


def open_app_token_file() -> Path:
    raw = os.environ.get("STICKLLM_OPEN_APP_TOKEN_FILE", "").strip()
    if raw:
        return Path(raw)
    return portable_root() / "open-app.token"


def ensure_open_app_token(path: Path | None = None) -> Path:
    """Create the stick token if needed. Never print it."""
    dest = path or open_app_token_file()
    dest.parent.mkdir(parents=True, exist_ok=True)
    current = ""
    if dest.is_file():
        current = dest.read_text(encoding="utf-8", errors="replace").strip()
    if len(current) < 24 or any(ch.isspace() for ch in current):
        current = secrets.token_urlsafe(32)
        dest.write_text(current + "\n", encoding="utf-8")
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return dest


def read_open_app_token(path: Path | None = None) -> str:
    dest = path or open_app_token_file()
    try:
        return dest.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def open_app_token_ok(presented: str | None, expected: str) -> bool:
    """True only when the bearer matches. Missing and wrong tokens are refused."""
    if not expected or not presented:
        return False
    got = str(presented).strip()
    if got.lower().startswith("bearer "):
        got = got[7:].strip()
    if not got or len(got) != len(expected):
        return False
    return hmac.compare_digest(got, expected)


def open_app_id_ok(app_id: object) -> bool:
    """Allowlist of real app ids. Rejects labels, URLs, and path traversal."""
    if not isinstance(app_id, str):
        return False
    if app_id not in APPS_URL_IDS:
        return False
    if not app_id.isascii() or not app_id.isalpha() or not app_id.islower():
        return False
    return True


def normalize_app_id(app_id: object) -> str:
    """Lower-case id with the known aliases folded in ("" when not a string)."""
    if not isinstance(app_id, str):
        return ""
    text = app_id.strip().lower()
    return APP_ID_ALIASES.get(text, text)


_VERIFY = None


def app_blocked(app_id: object) -> bool:
    """Hard blocklist (stickllm_verify). Fails closed when it cannot load."""
    global _VERIFY
    try:
        if _VERIFY is None:
            import importlib.machinery
            import importlib.util

            path = Path(__file__).resolve().with_name("stickllm_verify.py")
            loader = importlib.machinery.SourceFileLoader("stickllm_verify_agent", str(path))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            mod = importlib.util.module_from_spec(spec)
            loader.exec_module(mod)
            _VERIFY = mod
        return bool(_VERIFY.app_blocked(app_id))
    except Exception:
        return True


def catalog_app_id_ok(app_id: object) -> bool:
    return isinstance(app_id, str) and app_id in CATALOG_APP_IDS and not app_blocked(app_id)


def open_target_ok(app_id: object) -> bool:
    """open_app ids: the static apps plus the catalog apps (docs, add-ons)."""
    return open_app_id_ok(app_id) or catalog_app_id_ok(app_id)


def open_app_window(app_id: str) -> str:
    return "stickllm-" + app_id


def catalog_app_path(app_id: str) -> str:
    return "/apps/docs/" if app_id == "docs" else ""


def open_app_path(app_id: str) -> str:
    return f"/apps/{app_id}/"


def open_app_page_ready(root: Path, app_id: str) -> bool:
    """True when the id is allowlisted and that app's index.html is on disk."""
    if not open_app_id_ok(app_id):
        return False
    try:
        base = root.resolve()
        target = (base / app_id / "index.html").resolve()
    except OSError:
        return False
    if base not in target.parents:
        return False
    return target.is_file()


def app_state_tool_prompt() -> str:
    return (
        "### app_state\n"
        "Read the visible StickLLM app tab. Returns JSON from window.stickllmApp.state().\n"
        "Call open_app first so the tab is on screen.\n"
        + APPS_PLAYABLE_NOTE
        + "\n"
        'Example: {"tool_name":"app_state","tool_args":{"id":"minesweeper"}}\n'
    )


def app_act_tool_prompt() -> str:
    baked = _read_baked_text(BAKED_APP_ACT_PROMPT).rstrip()
    if baked:
        if not baked.startswith("###"):
            baked = "### app_act\n" + baked
        return baked + ("\n" if not baked.endswith("\n") else "")
    return (
        "### app_act\n"
        "Act in the visible StickLLM app tab. Do not use the browser tool.\n"
        + APPS_PLAYABLE_NOTE
        + "\n"
        + APP_ACTIONS_TEXT
        + 'Example: {"tool_name":"app_act","tool_args":{"id":"minesweeper","action":{"reveal":[0,0]}}}\n'
    )


def _relay_tool_source(class_name: str, path: str, with_action: bool) -> str:
    action_lines = ""
    if with_action:
        action_lines = """
        action = self.args.get("action") if isinstance(self.args, dict) else None
        if not isinstance(action, dict):
            return Response(message="app_act failed: action must be an object", break_loop=False)
        payload["action"] = action
"""
    return f'''from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from helpers.tool import Response, Tool

_TOKEN_FILE = Path("/stickllm-open-app.token")
_URL = "http://172.30.0.1:8082{path}"


class {class_name}(Tool):
    async def execute(self, id: str = "", **kwargs):
        app_id = self.args.get("id") if isinstance(self.args, dict) else None
        if not isinstance(app_id, str) or not app_id.strip():
            app_id = id if isinstance(id, str) else ""
        app_id = str(app_id or "").strip()
        try:
            token = _TOKEN_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return Response(message="{class_name} failed: control token is missing", break_loop=False)
        if not token:
            return Response(message="{class_name} failed: control token is missing", break_loop=False)
        payload = {{"id": app_id}}
{action_lines}        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            _URL,
            data=body,
            headers={{
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            }},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:6000]
            return Response(message=f"{class_name} failed: HTTP {{exc.code}} {{detail}}", break_loop=False)
        except Exception as exc:
            return Response(message=f"{class_name} failed: {{exc}}", break_loop=False)
        return Response(message=raw.strip() or "ok", break_loop=False)
'''


def app_state_tool_source() -> str:
    return _relay_tool_source("AppState", "/state", False)


def app_act_tool_source() -> str:
    return _relay_tool_source("AppAct", "/act", True)


class AppNotInstalled(OSError):
    """open_app for a catalog app that is not installed (message for the agent)."""


AGENT_DOCS_MAX_BODY = 262144


# Bridge replies used to be 409 for every failed install/docs call. Use the
# gateway's own status when it sent one, else a code that fits the error. (v0.5.3)
_BRIDGE_ERROR_STATUS = {
    "bad_id": 400,
    "bad_op": 400,
    "bad_json": 400,
    "bad_action": 400,
    "bad_kind": 400,
    "bad_name": 400,
    "bad_rows": 400,
    "bad_path": 400,
    "unauthorized": 401,
    "apps_locked": 403,
    "not_found": 404,
    "vault_locked": 423,
    "unverified": 428,
    "blocked": 451,
    "bad_reply": 502,
    "ui_unavailable": 502,
}


def bridge_status(result: dict) -> int:
    """HTTP status for a gateway reply relayed by the bridge. Drops the private _http_status key."""
    upstream = result.pop("_http_status", None)
    if result.get("ok"):
        return 200
    if isinstance(upstream, int) and 400 <= upstream <= 599:
        return upstream
    return _BRIDGE_ERROR_STATUS.get(str(result.get("error") or ""), 409)


def gateway_post(name: str, body: dict, token: str, url: str | None = None, timeout: float = 15.0) -> dict:
    """POST to /api/ui/<name> on the loopback gateway; 4xx JSON reasons are returned, not raised."""
    target = url or os.environ.get("STICKLLM_OPEN_APP_NOTIFY", "http://127.0.0.1/api/ui/open-app")
    base = target[: -len("open-app")] if target.endswith("open-app") else target.rsplit("/", 1)[0] + "/"
    request = urllib.request.Request(
        base + name,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            data = json.loads(exc.read().decode("utf-8") or "{}")
        except (UnicodeError, ValueError, OSError):
            raise exc from None
        if not isinstance(data, dict):
            raise exc from None
        data["ok"] = False
        data["_http_status"] = exc.code
        return data
    if not isinstance(data, dict):
        raise OSError("ui returned a bad reply")
    return data


def notify_gateway_open_app(app_id: str, token: str, url: str | None = None) -> dict:
    """Tell the UI gateway, on loopback, to push the open-tab event."""
    target = url or os.environ.get("STICKLLM_OPEN_APP_NOTIFY", "http://127.0.0.1/api/ui/open-app")
    body = json.dumps({"id": app_id}).encode("utf-8")
    request = urllib.request.Request(
        target,
        data=body,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=1.5) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            try:
                why = json.loads(exc.read().decode("utf-8") or "{}")
            except (UnicodeError, ValueError, OSError):
                why = {}
            if isinstance(why, dict) and why.get("error") == "not_installed":
                raise AppNotInstalled(str(why.get("message") or "not installed")) from None
        raise
    data = json.loads(raw.decode("utf-8") or "{}")
    if not isinstance(data, dict) or not data.get("ok"):
        raise OSError("ui did not accept open_app")
    return data


def gateway_app_call(kind: str, app_id: str, token: str, action: dict | None = None, url: str | None = None) -> dict:
    """Ask the loopback gateway to relay state or an action to the visible tab."""
    target = url or os.environ.get("STICKLLM_OPEN_APP_NOTIFY", "http://127.0.0.1/api/ui/open-app")
    if target.endswith("open-app"):
        base = target[: -len("open-app")]
    else:
        base = target.rsplit("/", 1)[0] + "/"
    endpoint = base + ("app-act" if kind == "app_act" else "app-state")
    body_obj: dict = {"id": app_id}
    if action is not None:
        body_obj["action"] = action
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body_obj).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        # The gateway answers 4xx/5xx with a JSON reason (illegal_move,
        # no_adapter, timeout, no_subscriber). Pass it on so the agent sees it.
        try:
            data = json.loads(exc.read().decode("utf-8") or "{}")
        except (UnicodeError, ValueError, OSError):
            raise exc from None
        if not isinstance(data, dict) or not data.get("error"):
            raise exc from None
        data["ok"] = False
        return data
    if not isinstance(data, dict):
        raise OSError("ui returned a bad app reply")
    return data


_OPEN_APP_LAST: dict = {}
_OPEN_APP_LOCK = threading.Lock()
_OPEN_APP_CHECKS: list[dict] = []


def record_open_app_check(peer: str, code: int, obj: dict) -> None:
    """Public result of a control call. Never includes the token."""
    item = {
        "code": int(code),
        "from": peer,
        "error": str(obj.get("error") or ""),
        "id": str(obj.get("id") or "") if obj.get("ok") else "",
        "dry_run": bool(obj.get("dry_run")),
    }
    with _OPEN_APP_LOCK:
        _OPEN_APP_CHECKS.append(item)
        del _OPEN_APP_CHECKS[:-8]
        snapshot = list(_OPEN_APP_CHECKS)
    try:
        path = Path("/run/stickllm/open-app-check.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"events": snapshot}) + "\n", encoding="utf-8")
        os.chmod(path, 0o644)
    except OSError:
        return


def open_app_server(
    listen_host: str,
    listen_port: int,
    root: Path | None = None,
    token_file: Path | None = None,
    notify=None,
    relay=None,
) -> ThreadingHTTPServer:
    """Token-authenticated open_app control. Refuses every interface address."""
    if listen_host in ("0.0.0.0", "::", ""):
        raise SystemExit("open app control must not listen on all interfaces")
    apps = root or apps_ui_root()
    token_path = token_file or open_app_token_file()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, code: int, obj: dict) -> None:
            if urllib.parse.urlsplit(self.path).path == "/open":
                peer = self.client_address[0] if self.client_address else ""
                record_open_app_check(peer, code, obj)
            body = (json.dumps(obj) + "\n").encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD" and body:
                self.wfile.write(body)

        def _token(self) -> str:
            return read_open_app_token(token_path)

        def _authorized(self) -> bool:
            return open_app_token_ok(self.headers.get("Authorization"), self._token())

        def do_GET(self) -> None:  # noqa: N802
            path = urllib.parse.urlsplit(self.path).path
            if path != "/last":
                self._send(404, {"ok": False, "error": "not_found"})
                return
            if not self._authorized():
                self._send(401, {"ok": False, "error": "unauthorized"})
                return
            with _OPEN_APP_LOCK:
                last = dict(_OPEN_APP_LAST)
            self._send(200, {"ok": True, "last": last})

        def do_POST(self) -> None:  # noqa: N802
            path = urllib.parse.urlsplit(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            limit = AGENT_DOCS_MAX_BODY if path == "/docs" else (80 * 1024 if path == "/open-url" else 8192)
            if length < 0 or length > limit:
                self._send(413, {"ok": False, "error": "too_large"})
                return
            raw = self.rfile.read(length) if length else b""
            if path not in ("/open", "/state", "/act", "/install", "/docs", "/egress-event", "/open-url"):
                self._send(404, {"ok": False, "error": "not_found"})
                return
            if not self._authorized():
                self._send(401, {"ok": False, "error": "unauthorized"})
                return
            try:
                req = json.loads(raw.decode("utf-8") or "{}")
            except (UnicodeError, json.JSONDecodeError):
                self._send(400, {"ok": False, "error": "bad_json"})
                return
            if not isinstance(req, dict):
                self._send(400, {"ok": False, "error": "bad_json"})
                return
            if path == "/egress-event":
                if not isinstance(req, dict):
                    self._send(400, {"ok": False, "error": "bad_json"})
                    return
                record_egress_event({**req, "via": "bridge"})
                self._send(200, {"ok": True})
                return
            if path == "/open-url":
                body = {}
                if isinstance(req.get("html"), str):
                    body["html"] = req["html"]
                elif open_url_ok(req.get("url")):
                    body["url"] = req["url"]
                else:
                    self._send(400, {
                        "ok": False,
                        "error": "bad_url",
                        "message": "open_url takes an http(s) URL that is not the stick itself.",
                    })
                    return
                if isinstance(req.get("title"), str):
                    body["title"] = req["title"][:80]
                try:
                    result = gateway_post("open-url", body, self._token()) if relay is None else relay(path, "", body)
                except Exception:
                    self._send(502, {"ok": False, "error": "ui_unavailable"})
                    return
                if not isinstance(result, dict):
                    result = {"ok": False, "error": "bad_reply"}
                self._send(bridge_status(result), result)
                return
            if path in ("/install", "/docs"):
                if path == "/install":
                    app_id = normalize_app_id(req.get("id"))
                    if app_blocked(app_id):
                        self._send(403, {
                            "ok": False,
                            "error": "blocked_app",
                            "message": "That app is blocked on StickLLM and cannot be installed. "
                            "Tell the user; do not try another way. install_app ids: "
                            + ", ".join(CATALOG_APP_IDS) + ".",
                        })
                        return
                    if not catalog_app_id_ok(app_id):
                        self._send(400, {
                            "ok": False,
                            "error": "bad_id",
                            "message": "install_app ids: " + ", ".join(CATALOG_APP_IDS) + ".",
                        })
                        return
                    body = {"id": app_id}
                else:
                    op = req.get("op")
                    if op not in ("create", "open"):
                        self._send(400, {"ok": False, "error": "bad_op"})
                        return
                    body = {k: req[k] for k in ("op", "kind", "name", "rows", "text", "title", "path", "open") if k in req}
                try:
                    if relay is None:
                        result = gateway_post("install-request" if path == "/install" else "docs-agent", body, self._token())
                    else:
                        result = relay(path, body.get("id", ""), body)
                except Exception:
                    self._send(502, {"ok": False, "error": "ui_unavailable"})
                    return
                if not isinstance(result, dict):
                    result = {"ok": False, "error": "bad_reply"}
                self._send(bridge_status(result), result)
                return
            app_id = normalize_app_id(req.get("id"))
            if not open_target_ok(app_id):
                self._send(400, {"ok": False, "error": "bad_id"})
                return
            if not catalog_app_id_ok(app_id) and not open_app_page_ready(apps, app_id):
                self._send(404, {"ok": False, "error": "not_found"})
                return
            if path in ("/state", "/act"):
                if app_id not in APPS_PLAYABLE_IDS:
                    self._send(409, {
                        "ok": False,
                        "error": "no_adapter",
                        "id": app_id,
                        "hint": APPS_PLAYABLE_NOTE,
                    })
                    return
                action = req.get("action")
                if path == "/act" and not isinstance(action, dict):
                    self._send(400, {"ok": False, "error": "bad_action"})
                    return
                try:
                    if relay is None:
                        result = gateway_app_call(
                            "app_act" if path == "/act" else "app_state",
                            app_id,
                            self._token(),
                            action if path == "/act" else None,
                        )
                    else:
                        result = relay(path, app_id, action)
                except Exception:
                    self._send(502, {"ok": False, "error": "ui_unavailable"})
                    return
                if not isinstance(result, dict):
                    result = {"ok": False, "error": "bad_reply"}
                self._send(200 if result.get("ok") else 502, result)
                return
            peer = self.client_address[0] if self.client_address else ""
            opened = {
                "ok": True,
                "id": app_id,
                "path": catalog_app_path(app_id) if catalog_app_id_ok(app_id) else open_app_path(app_id),
                "window": open_app_window(app_id),
                "from": peer,
            }
            # dry_run checks the token and id without telling the UI to open a tab.
            if req.get("dry_run") is True:
                opened["dry_run"] = True
                with _OPEN_APP_LOCK:
                    _OPEN_APP_LAST.clear()
                    _OPEN_APP_LAST.update(opened)
                self._send(200, opened)
                return
            try:
                if notify is None:
                    notify_gateway_open_app(app_id, self._token())
                else:
                    notify(app_id)
            except AppNotInstalled as exc:
                self._send(409, {"ok": False, "error": "not_installed", "id": app_id, "message": str(exc)})
                return
            except Exception:
                self._send(502, {"ok": False, "error": "ui_unavailable"})
                return
            with _OPEN_APP_LOCK:
                _OPEN_APP_LAST.clear()
                _OPEN_APP_LAST.update(opened)
            self._send(200, opened)

        def do_PUT(self) -> None:  # noqa: N802
            self._send(404, {"ok": False, "error": "not_found"})

        do_DELETE = do_PUT
        do_PATCH = do_PUT

        def log_message(self, fmt: str, *args: object) -> None:
            return

        def version_string(self) -> str:
            return "StickLLM"

    return QuickBindHTTPServer((listen_host, int(listen_port)), Handler)


def run_open_app_bridge(
    hosts: tuple[str, ...] = (LLAMA_BRIDGE_HOST, "127.0.0.1"),
    listen_port: int = OPEN_APP_PORT,
) -> None:
    """Listen on the bridge and on loopback. Do not bind all interfaces."""
    for host in hosts:
        if host in ("0.0.0.0", "::", ""):
            raise SystemExit("open app control must not listen on all interfaces")
    servers = [
        bind_with_retry(lambda h=host: open_app_server(h, listen_port), f"open app control {host}:{listen_port}")
        for host in hosts
    ]
    threads: list[threading.Thread] = []
    for srv in servers[:-1]:
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        threads.append(thread)
    try:
        servers[-1].serve_forever()
    except OSError:
        return
    finally:
        for srv in servers:
            try:
                srv.shutdown()
            except OSError:
                pass
            try:
                srv.server_close()
            except OSError:
                pass


def read_status() -> dict:
    try:
        data = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def pull_log_tail(limit: int = 40) -> str:
    try:
        data = PULL_LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = [ln for ln in data.replace("\r", "\n").splitlines() if ln.strip()]
    return "\n".join(lines[-limit:])


def write_status(state: str, **extra: object) -> dict:
    doc: dict = {"state": state}
    for key, value in extra.items():
        if key in ("api_key", "token", "password", "passcode"):
            continue
        doc[key] = value
    # Atomic: the gateway polls this file about once a second while the start
    # script rewrites it from several processes; a plain write_text can be read
    # half-written (truncated JSON reads as "no status").
    tmp = STATUS_PATH.with_name(f".{STATUS_PATH.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, STATUS_PATH)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
    return doc


_PULL_LAYER = re.compile(r"^([0-9a-f]{12}): (Pulling fs layer|Already exists|Pull complete|Waiting|Downloading|Verifying Checksum|Download complete|Extracting)", re.M)


def pull_progress(text: str) -> int | None:
    """Rough % of a non-tty ``docker pull`` from its per-layer lines."""
    layers: dict[str, str] = {}
    for layer, what in _PULL_LAYER.findall(text or ""):
        layers[layer] = what
    if not layers:
        return None
    weight = {"Pulling fs layer": 0, "Waiting": 0, "Downloading": 0.2, "Verifying Checksum": 0.5,
              "Download complete": 0.6, "Extracting": 0.8, "Pull complete": 1, "Already exists": 1}
    return int(sum(weight.get(v, 0) for v in layers.values()) * 100 / len(layers))


def _progress_value(saved: dict, state: str) -> int | None:
    if state not in ("installing", "starting"):
        return None
    try:
        if saved.get("progress") is not None:
            return max(0, min(100, int(saved["progress"])))
    except (TypeError, ValueError):
        pass
    try:
        return pull_progress(PULL_LOG.read_text(encoding="utf-8", errors="replace")[-200000:])
    except OSError:
        return None


def status_document(
    *,
    vault_open: bool,
    settings_open: bool,
    upstream_up: bool,
    saved: dict | None = None,
    mounts: list[str] | None = None,
) -> dict:
    saved = saved if saved is not None else read_status()
    # ISS-076: image presence is independent of vault lock (graph on DATA/SSD).
    image_present = bool(saved.get("image_present"))
    low_space = bool(saved.get("low_space"))
    # 0.6.0: the stick's STICKLLM-DATA partition is a valid drive too.
    ssd = (host_ssd_mounted() or usb_data_mounted()) if mounts is None else bool(mounts)
    installing = saved.get("state") == "installing" and not upstream_up
    pull_failed = saved.get("state") == "pull_failed" and not upstream_up
    # ISS-076: vault locked ≠ block A0. Settings are required only while the
    # vault is open (durable secrets). Dual-USB settings gap → ISS-074.
    # Ephemeral (vault locked) may run without settings using /run tmpfs.
    settings_required = bool(vault_open)
    if settings_required and not settings_open:
        message = "USB settings still locked — unlock the vault again (or open settings on the DATA stick)."
        state = "settings_missing"
    elif not ssd:
        message = SSD_MISSING
        state = "no_ssd"
    elif low_space:
        message = LOW_SPACE_MESSAGE
        state = "low_space"
    elif installing:
        # 0.6.0 (A5): the loader/puller writes its own "... 42%" line.
        message = str(saved.get("message") or "").strip() or "Installing Agent Zero"
        state = "installing"
    elif pull_failed:
        message = "Agent Zero image pull failed"
        state = "pull_failed"
    elif not image_present and saved.get("state") != "error":
        message = NEEDS_INSTALL_MESSAGE
        state = "needs_install"
    elif not upstream_up and saved.get("state") == "error":
        detail = str(saved.get("message") or "").strip()
        message = detail or "Agent failed to start"
        state = "error"
    elif not image_present:
        message = NEEDS_INSTALL_MESSAGE
        state = "needs_install"
    elif not upstream_up:
        # 0.6.2 (A3): say which start step is running instead of a dead page.
        detail = str(saved.get("message") or "").strip() if saved.get("state") in ("starting", "running") else ""
        message = detail or "Agent Zero is starting..."
        state = "starting"
    else:
        message = "Agent" if vault_open else "Agent (ephemeral — vault locked)"
        state = "running"
    # 0.6.3: seed on the stick counts as installed - no Install button.
    preinstalled = bool(image_present) or seed_ready()
    settings_ok = settings_open or not settings_required
    needs_install = (
        settings_ok
        and ssd
        and not preinstalled
        and not low_space
        and state not in ("installing", "error", "starting", "running", "settings_missing")
    )
    if state == "needs_install" and preinstalled:
        # Seed present but container not up: honest idle state (not fake starting).
        message = "Agent Zero is installed — open or start Agent"
        state = "stopped"
        needs_install = False
        image_present = True
    doc = {
        "ok": True,
        "state": state,
        "vault_unlocked": vault_open,
        "settings_mounted": settings_open,
        "host_ssd": ssd,
        "image_present": image_present,
        "running": bool(upstream_up) and settings_ok and ssd,
        "ephemeral": (not vault_open),
        "needs_install": needs_install,
        "egress_blocks": read_egress_events()[-8:],
        "web_fetch": agent_web_fetch_enabled(),
        "email_outbound": agent_email_outbound_enabled(),
        "email_ports": list(EMAIL_OUTBOUND_PORTS),
        "low_space": low_space,
        "message": message,
        "pull_log": pull_log_tail() if state in ("installing", "pull_failed") else "",
        # 0.6.0 (A5): progress for the status line.
        "phase": str(saved.get("phase") or "") if state in ("installing", "starting") else "",
        "step": saved.get("step") if state in ("installing", "starting") else None,
        "steps": saved.get("steps") if state in ("installing", "starting") else None,
        "step_name": INSTALL_STEP_NAMES.get(str(saved.get("phase") or ""), "") if state in ("installing", "starting") else "",
        "progress": _progress_value(saved, state),
        "bundled": bundle_info() is not None if state in ("needs_install", "pull_failed", "no_ssd") else None,
        "port": AGENT_PORT,
        "gateway_port": AGENT_TLS_PORT,
        "drive": drive_status(),
        "preinstalled": bool(image_present) or seed_ready(),
        "poller_ts": saved.get("poller_ts"),
        "poller_pid": saved.get("poller_pid"),
        "start_attempt": saved.get("start_attempt"),
        "start_attempts": saved.get("start_attempts"),
        "start_count_this_boot": saved.get("start_count_this_boot"),
        "start_reason": saved.get("start_reason"),
        "gateway_alive": True,
    }
    # ISS-261: dead step-6 poller must surface as a visible error, not freeze forever.
    try:
        from stickllm_a0_readiness import apply_stale_poller_to_status_doc

        doc = apply_stale_poller_to_status_doc(doc, saved if isinstance(saved, dict) else None)
    except Exception:
        try:
            import importlib.util

            ready_path = Path(__file__).resolve().with_name("stickllm_a0_readiness.py")
            spec = importlib.util.spec_from_file_location("stickllm_a0_readiness", ready_path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                doc = mod.apply_stale_poller_to_status_doc(doc, saved if isinstance(saved, dict) else None)
        except Exception:
            pass
    return doc


def host_from_header(host_header: str) -> str:
    """Hostname from a Host header, without a port."""
    raw = (host_header or "").strip()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        if end > 1:
            return raw[: end + 1]
        return ""
    if ":" in raw:
        host, sep, port = raw.rpartition(":")
        if sep and port.isdigit():
            return host
    return raw


def _safe_http_host(host: str) -> bool:
    if not host or host in {"0.0.0.0", "[::]", "::"}:
        return False
    if host.startswith("[") and host.endswith("]") and len(host) > 2:
        inner = host[1:-1]
        return ":" in inner and all(ch in "0123456789abcdefABCDEF:." for ch in inner)
    if len(host) > 253:
        return False
    labels = host.split(".")
    if not labels or any(not label or len(label) > 63 for label in labels):
        return False
    for label in labels:
        if label.startswith("-") or label.endswith("-"):
            return False
        if not all(ch.isalnum() or ch == "-" for ch in label):
            return False
    return True


def stickllm_home_url(host_header: str = "", fallback: str = "127.0.0.1") -> str:
    """StickLLM UI origin (https port 443). Never the Agent port."""
    host = host_from_header(host_header)
    if not _safe_http_host(host):
        host = fallback if _safe_http_host(fallback) else "127.0.0.1"
    return f"https://{host}/"


def _home_href(home: str | None) -> str:
    if isinstance(home, str):
        text = home.strip()
        if (
            text.startswith("https://")
            and text.endswith("/")
            and ":5443" not in text
            and not any(ch in text for ch in " \t\r\n\"'<>\\")
        ):
            return text
    return "https://127.0.0.1/"


def status_html(doc: dict, home: str | None = None) -> str:
    message = str(doc.get("message") or "Agent")
    href = _html(_home_href(home))
    refresh = ""
    if doc.get("state") in ("installing", "starting", "error"):
        refresh = '<meta http-equiv="refresh" content="2">'
    install = ""
    if doc.get("needs_install") or doc.get("state") == "pull_failed":
        install = (
            '<form method="post" action="/install">'
            '<button type="submit">Install Agent Zero</button>'
            "</form>"
            "<p>The image is stored on the host drive, next to your models. "
            "Memory and work stay in the vault.</p>"
        )
    log = str(doc.get("pull_log") or "")
    log_html = f"<pre>{_html(log)}</pre>" if log else ""
    heading = f"<h1>{_html(message)}</h1>"
    if doc.get("state") == "error":
        heading = "<h1>Agent failed to start</h1>"
        if message:
            log_html = f"<pre>{_html(message)}</pre>" + log_html
    if doc.get("state") == "settings_missing":
        heading = (
            f'<h1><a href="{href}">{_html(message)}</a></h1>'
            "<p>Vault is unlocked but USB settings are not open — "
            "Agent Zero needs the settings partition (often on the DATA stick).</p>"
        )
    bar = (
        '<header style="display:flex;align-items:center;justify-content:space-between;'
        "gap:16px;padding:12px 16px;background:#141414;color:#f5f5f5;"
        'font:600 15px/1.2 sans-serif">'
        "<span>StickLLM</span>"
        f'<a href="{href}" style="display:inline-block;padding:10px 14px;border-radius:8px;'
        'background:#f5f5f5;color:#141414;text-decoration:none">Back to StickLLM</a>'
        "</header>"
    )
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"{refresh}<title>StickLLM Agent</title></head>"
        '<body style="margin:0;font-family:sans-serif;background:#fff;color:#141414">'
        f"{bar}<main style=\"padding:24px\">"
        f"{heading}{install}{log_html}"
        f'<p><a href="{href}">Back to StickLLM</a></p>'
        "</main></body></html>\n"
    )


def _html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _model_env_value(key: str) -> str:
    """Read one KEY=value from the running StickLLM model.env."""
    env_path = Path(os.environ.get("STICKLLM_MODEL_ENV", "/run/stickllm/model.env"))
    prefix = f"{key}="
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith(prefix):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _model_path() -> str:
    """Full GGUF path from the running StickLLM model, when one is recorded."""
    override = os.environ.get("STICKLLM_AGENT_MODEL", "").strip()
    if override:
        return override
    return _model_env_value("STICKLLM_MODEL")


def _mmproj_path() -> str:
    """Projector path for the active VL model, when StickLLM loaded one."""
    override = os.environ.get("STICKLLM_AGENT_MMPROJ", "").strip()
    if override:
        return override if Path(override).is_file() else ""
    path = _model_env_value("STICKLLM_MMPROJ")
    return path if path and Path(path).is_file() else ""


def _active_engine_id() -> str:
    """llama.cpp | ninfer-all | strata | qwengine from Experimental active-engine.json."""
    try:
        p = Path(
            os.environ.get(
                "STICKLLM_ACTIVE_ENGINE_FILE",
                "/var/lib/stickllm/experimental/active-engine.json",
            )
        )
        if not p.is_file():
            return "llama.cpp"
        doc = json.loads(p.read_text(encoding="utf-8"))
        eng = str((doc or {}).get("engine") or "llama.cpp").strip().lower()
        return eng or "llama.cpp"
    except (OSError, ValueError, TypeError):
        return "llama.cpp"


# qwengine OpenAI server rejects top_k > 20 (ISS-326 / ISS-353). A0 hits
# 172.30.0.1:8080 directly and bypasses the StickLLM gateway clamp.
# Full reject set: satellitedown/qwengine openai_chat_request.cpp + translate.cpp
# (pinned c1a62a3) — top_k int∈[0,20], n=1, parallel_tool_calls≠false w/ tools,
# repetition_penalty only 1, response_format text-only, no forced tool_choice, …
QWENGINE_TOP_K_MAX = 20
QWENGINE_LITELLM_DROP = (
    "min_p",
    "logit_bias",
    "logprobs",
    "top_logprobs",
    "repetition_penalty",
    "repeat_penalty",
    "response_format",
    "functions",
    "function_call",
    "grammar",
    "structured_outputs",
    "guided_json",
    "guided_regex",
    "guided_choice",
    "guided_grammar",
    "web_search_options",
    "moderation",
    "store",
    "verbosity",
    "modalities",
    "mm_processor_kwargs",
    "service_tier",
    "user",
)
# Same drop set the gateway uses for OpenAI-shaped bodies (minus sampling clamps).
QWENGINE_DROP_KEYS = (
    "logit_bias",
    "logprobs",
    "top_logprobs",
    "user",
    "service_tier",
    "functions",
    "function_call",
    "grammar",
    "structured_outputs",
    "guided_json",
    "guided_regex",
    "guided_choice",
    "guided_grammar",
    "web_search_options",
    "moderation",
    "mm_processor_kwargs",
    "store",
    "verbosity",
    "modalities",
)
A0_QWENGINE_RELAY_LOG = Path("/run/stickllm/a0-qwengine-relay.jsonl")
A0_LAST_OPENAI_ERROR = Path("/run/stickllm/a0-last-openai-error.json")
A0_LAST_OPENAI_REQUEST = Path("/run/stickllm/a0-last-openai-request.json")


def sanitize_qwengine_openai_body(req: dict, engine: str = "") -> dict:
    """Clamp/drop OpenAI-chat fields so qwengine does not 400 (ISS-353 / A0TOPK1).

    Live lab 9:56pm: int top_k=18 OK; LiteLLM still 400s on float top_k,
    parallel_tool_calls=false+tools, repetition_penalty≠1, message name,
    tool_choice=required, strict tools, response_format≠text, n≠1, …
    Applied in the A0 bridge relay (kwargs alone cannot strip per-call injects).
    """
    if not isinstance(req, dict):
        return {}
    eng = (engine or _active_engine_id() or "").strip().lower()
    out = dict(req)
    if eng != "qwengine":
        return out

    def _fix_one(body: dict) -> dict:
        body = dict(body)
        if body.get("top_k") is not None:
            try:
                k = int(float(body.get("top_k")))
            except (TypeError, ValueError):
                k = QWENGINE_TOP_K_MAX
            body["top_k"] = max(0, min(QWENGINE_TOP_K_MAX, k))
        if body.get("min_p") is not None:
            try:
                body["min_p"] = max(0.0, min(1.0, float(body.get("min_p"))))
            except (TypeError, ValueError):
                body.pop("min_p", None)
        for pen in ("presence_penalty", "frequency_penalty"):
            if body.get(pen) is not None:
                try:
                    body[pen] = max(-2.0, min(2.0, float(body.get(pen))))
                except (TypeError, ValueError):
                    body.pop(pen, None)
        if body.get("temperature") is not None:
            try:
                body["temperature"] = max(0.0, min(2.0, float(body.get("temperature"))))
            except (TypeError, ValueError):
                body.pop("temperature", None)
        if body.get("top_p") is not None:
            try:
                body["top_p"] = max(0.0, min(1.0, float(body.get("top_p"))))
            except (TypeError, ValueError):
                body.pop("top_p", None)
        for key in QWENGINE_DROP_KEYS:
            body.pop(key, None)
        for key in ("repetition_penalty", "repeat_penalty"):
            if body.get(key) is None:
                continue
            try:
                if float(body.get(key)) != 1.0:
                    body.pop(key, None)
                elif key == "repeat_penalty":
                    body.pop(key, None)
                else:
                    body[key] = 1.0
            except (TypeError, ValueError):
                body.pop(key, None)
        try:
            body["n"] = 1 if int(body.get("n") or 1) != 1 else int(body.get("n") or 1)
        except (TypeError, ValueError):
            body["n"] = 1
        tools = body.get("tools")
        has_tools = isinstance(tools, list) and len(tools) > 0
        if body.get("parallel_tool_calls") is False and has_tools:
            body["parallel_tool_calls"] = True
        tc = body.get("tool_choice")
        if tc == "required" or (
            isinstance(tc, dict) and tc.get("type") in ("function", "custom", "allowed_tools")
        ):
            body["tool_choice"] = "auto"
        rf = body.get("response_format")
        if isinstance(rf, dict) and str(rf.get("type") or "") != "text":
            body.pop("response_format", None)
        elif rf is not None and not isinstance(rf, dict):
            body.pop("response_format", None)
        if has_tools:
            fixed_tools = []
            for t in tools:
                if not isinstance(t, dict):
                    fixed_tools.append(t)
                    continue
                t2 = dict(t)
                fn = t2.get("function")
                if isinstance(fn, dict) and fn.get("strict") is True:
                    fn = dict(fn)
                    fn["strict"] = False
                    t2["function"] = fn
                fixed_tools.append(t2)
            body["tools"] = fixed_tools
        # Live A0 capture 10:10pm ET: LiteLLM sends reasoning_effort=false (bool).
        # qwengine 400: "reasoning_effort must be a string or null".
        reff = body.get("reasoning_effort")
        if reff is not None and not isinstance(reff, str):
            # Keep thinking off without a bool: drop (null) rather than invent a level.
            body.pop("reasoning_effort", None)
        msgs = body.get("messages")
        if isinstance(msgs, list):
            cleaned = []
            for m in msgs:
                if not isinstance(m, dict):
                    cleaned.append(m)
                    continue
                m2 = dict(m)
                role = str(m2.get("role") or "")
                if role != "tool" and m2.get("name"):
                    m2.pop("name", None)
                cleaned.append(m2)
            body["messages"] = cleaned
        return body

    out = _fix_one(out)
    extra = out.get("extra_body")
    if isinstance(extra, dict):
        out["extra_body"] = _fix_one(extra)
    return out


def _rewrite_http_json_body(request: bytes, new_doc: dict) -> bytes:
    """Replace the JSON body of an HTTP request; refresh Content-Length."""
    head, sep, _body = request.partition(b"\r\n\r\n")
    if not sep:
        return request
    payload = json.dumps(new_doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    lines = head.split(b"\r\n")
    out_lines = [lines[0]]
    saw_len = False
    for raw in lines[1:]:
        name, _, _value = raw.partition(b":")
        if name.strip().lower() == b"content-length":
            out_lines.append(b"Content-Length: " + str(len(payload)).encode("ascii"))
            saw_len = True
        elif name.strip().lower() == b"transfer-encoding":
            continue
        else:
            out_lines.append(raw)
    if not saw_len:
        out_lines.append(b"Content-Length: " + str(len(payload)).encode("ascii"))
    return b"\r\n".join(out_lines) + b"\r\n\r\n" + payload


def maybe_sanitize_a0_openai_request(request: bytes) -> bytes:
    """Sanitize A0→qwengine chat/completions bodies on the bridge relay.

    Kwargs/presets cannot stop LiteLLM from injecting per-call fields
    (message name, parallel_tool_calls=false, float top_k, …). Lab OVERRIDE_OK
    9:56pm proved clean probes work; live A0 still 400'd until the relay
    rewrites the wire body. Chat + utility share this path (single qwengine).
    """
    if _active_engine_id() != "qwengine":
        return request
    head, sep, body = request.partition(b"\r\n\r\n")
    if not sep:
        return request
    line = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    parts = line.split()
    if len(parts) < 2:
        return request
    method = parts[0].upper()
    path = parts[1].split("?", 1)[0].rstrip("/")
    if method != "POST" or not path.endswith("/chat/completions"):
        return request
    try:
        doc = json.loads(body.decode("utf-8", "replace") or "{}")
    except ValueError:
        return request
    if not isinstance(doc, dict):
        return request
    # Capture A0/LiteLLM wire shape BEFORE sanitize (Nink 9:59: Direct Chat OK;
    # only A0 fails — need the actual request keys, not guesses).
    try:
        A0_LAST_OPENAI_REQUEST.parent.mkdir(parents=True, exist_ok=True)
        msgs = doc.get("messages") if isinstance(doc.get("messages"), list) else []
        msg_roles = []
        msg_names = []
        for m in msgs[:40]:
            if not isinstance(m, dict):
                continue
            msg_roles.append(str(m.get("role") or ""))
            if m.get("name"):
                msg_names.append(
                    {"role": str(m.get("role") or ""), "name": str(m.get("name"))[:64]}
                )
        snap = {
            "ts": int(time.time()),
            "model": str(doc.get("model") or "")[:160],
            "keys": sorted(str(k) for k in doc.keys()),
            "top_k": doc.get("top_k"),
            "top_k_type": type(doc.get("top_k")).__name__,
            "n": doc.get("n"),
            "temperature": doc.get("temperature"),
            "top_p": doc.get("top_p"),
            "max_tokens": doc.get("max_tokens"),
            "max_completion_tokens": doc.get("max_completion_tokens"),
            "stream": doc.get("stream"),
            "stream_options": doc.get("stream_options"),
            "parallel_tool_calls": doc.get("parallel_tool_calls"),
            "tool_choice": doc.get("tool_choice"),
            "response_format": doc.get("response_format"),
            "repetition_penalty": doc.get("repetition_penalty"),
            "repeat_penalty": doc.get("repeat_penalty"),
            "presence_penalty": doc.get("presence_penalty"),
            "frequency_penalty": doc.get("frequency_penalty"),
            "min_p": doc.get("min_p"),
            "seed": doc.get("seed"),
            "logit_bias": doc.get("logit_bias") is not None,
            "logprobs": doc.get("logprobs"),
            "stop": doc.get("stop"),
            "enable_thinking": doc.get("enable_thinking"),
            "reasoning_effort": doc.get("reasoning_effort"),
            "tools_count": len(doc.get("tools") or [])
            if isinstance(doc.get("tools"), list)
            else 0,
            "tools_strict": any(
                isinstance(t, dict)
                and isinstance(t.get("function"), dict)
                and t["function"].get("strict") is True
                for t in (doc.get("tools") or [])
                if isinstance(t, dict)
            ),
            "message_count": len(msgs),
            "message_roles": msg_roles,
            "message_names": msg_names,
            "extra_body_keys": sorted(str(k) for k in (doc.get("extra_body") or {}).keys())
            if isinstance(doc.get("extra_body"), dict)
            else [],
        }
        A0_LAST_OPENAI_REQUEST.write_text(
            json.dumps(snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        with A0_QWENGINE_RELAY_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": snap["ts"], "capture": "request", **{
                k: snap[k]
                for k in (
                    "top_k",
                    "top_k_type",
                    "n",
                    "parallel_tool_calls",
                    "tool_choice",
                    "repetition_penalty",
                    "tools_count",
                    "message_names",
                    "keys",
                )
            }}, separators=(",", ":")) + "\n")
    except OSError:
        pass
    cleaned = sanitize_qwengine_openai_body(doc, "qwengine")
    return _rewrite_http_json_body(request, cleaned)


def _thinking_off_kwargs() -> dict[str, object]:
    """LiteLLM + qwengine/NInfer shapes that disable native thinking.

    ISS-348 follow-on (lab 21:37): qwengine short completions can fill
    ``reasoning_content`` and leave ``content`` empty. Direct Chat remaps via
    the gateway; Agent Zero hits ``172.30.0.1:8080`` and only reads ``content``.
    """
    think_off = {"enable_thinking": False}
    # Do NOT set reasoning_effort here: LiteLLM maps "off" → bool false on the
    # wire; qwengine 400s with "reasoning_effort must be a string or null"
    # (live A0 capture 10:10pm ET). Relay sanitize drops non-string RE.
    return {
        "extra_body": {
            "chat_template_kwargs": dict(think_off),
            "enable_thinking": False,
        },
        "chat_template_kwargs": dict(think_off),
        "enable_thinking": False,
    }


def _qwengine_litellm_kwargs() -> dict[str, object]:
    """LiteLLM kwargs so A0→:8080 stays inside qwengine's OpenAI accept set.

    ISS-353 / A0TOPK1: diag 21:37 ``top_k must be in [0,20]`` when LiteLLM
    sent top_k=40 (gateway clamps Direct Chat; A0 bypasses). Nink 9:50pm:
    UI top_k=18 still BadRequest — other LiteLLM fields also 400 (notably
    ``parallel_tool_calls=false`` with tools, ``repetition_penalty≠1``,
    non-int top_k). Force safe values; drop unsupported; thinking-off (ISS-348).
    Do not route A0 through gateway /api/chat — that path strips tools.
    """
    out = dict(_thinking_off_kwargs())
    out["top_k"] = int(QWENGINE_TOP_K_MAX)  # must be JSON integer, not 20.0
    out["n"] = 1
    # LiteLLM/OpenAI clients often default parallel_tool_calls=false → 400
    # whenever tools are enabled on qwengine.
    out["parallel_tool_calls"] = True
    out["tool_choice"] = "auto"
    # Ask LiteLLM to drop provider-unknown / listed params when possible.
    out["drop_params"] = True
    out["additional_drop_params"] = list(QWENGINE_LITELLM_DROP)
    extra = dict(out.get("extra_body") or {})
    extra["top_k"] = int(QWENGINE_TOP_K_MAX)
    extra["n"] = 1
    extra["parallel_tool_calls"] = True
    for key in QWENGINE_LITELLM_DROP:
        extra.pop(key, None)
        out.pop(key, None)
    out["extra_body"] = extra
    return out


def llama_model_ctx_length(default: int = 32768) -> int:
    """Context window the live engine advertises (NInfer is often 8192)."""
    for url in (f"http://127.0.0.1:{LLAMA_BRIDGE_PORT}/v1/models", f"{LLAMA_BASE}/models"):
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        rows = payload.get("data")
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            for key in ("context_length", "context_window", "max_model_len"):
                try:
                    n = int(item.get(key) or 0)
                except (TypeError, ValueError):
                    n = 0
                if n > 0:
                    return n
            meta = item.get("meta")
            if isinstance(meta, dict):
                try:
                    n = int(meta.get("n_ctx") or 0)
                except (TypeError, ValueError):
                    n = 0
                if n > 0:
                    return n
    return int(default)


def _model_vision() -> bool:
    """True when the active :8080 engine can take images.

    llama.cpp: on-disk mmproj. NInfer: trust /v1/models modalities (do not
    assume every .ninfer is vision — that bloated A0 prompts past 8K).
    """
    if bool(_mmproj_path()):
        return True
    for url in (f"http://127.0.0.1:{LLAMA_BRIDGE_PORT}/v1/models", f"{LLAMA_BASE}/models"):
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        rows = payload.get("data")
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            mods = item.get("modalities")
            if isinstance(mods, dict) and "vision" in mods:
                return bool(mods.get("vision"))
            arch = item.get("architecture")
            if isinstance(arch, dict):
                inputs = arch.get("input_modalities")
                if isinstance(inputs, list):
                    return "image" in inputs or "vision" in inputs
    return False


def _model_name() -> str:
    path = _model_path()
    name = Path(path).name if path else ""
    return name or "stickllm"


def model_id_from_list(payload: object, fallback: str) -> str:
    """Use the first id from an OpenAI /v1/models document."""
    if isinstance(payload, dict):
        rows = payload.get("data")
        if isinstance(rows, list):
            for item in rows:
                if isinstance(item, dict):
                    model_id = str(item.get("id") or "").strip()
                    if model_id:
                        return model_id
    return fallback


def llama_model_id(fallback: str | None = None) -> str:
    """Exact id llama-server advertises. Fall back to the loaded GGUF path."""
    name = (fallback or "").strip() or _model_path() or _model_name()
    urls = (
        f"http://127.0.0.1:{LLAMA_BRIDGE_PORT}/v1/models",
        f"{LLAMA_BASE}/models",
    )
    for url in urls:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        found = model_id_from_list(payload, "")
        if found:
            return found
    return name


def _model_kwargs() -> dict[str, object]:
    """Chat kwargs for the :8080 bridge.

    Under qwengine, also disable thinking (same shapes as util): lab diag
    2026-12-13 showed ``content=''`` + ``reasoning``-only on short chat while
    Direct Chat still worked via the gateway remap.
    """
    kwargs: dict[str, object] = {
        "api_base": LLAMA_BASE,
        "api_key": "dummy",
        "timeout": MODEL_TIMEOUT,
    }
    if _active_engine_id() == "qwengine":
        kwargs.update(_qwengine_litellm_kwargs())
    return kwargs


def _util_model_kwargs() -> dict[str, object]:
    """Utility calls (chat naming, memory) need a non-empty ``content`` field.

    Thinking models (Qwen3.5 / Qwen3.8 / qwengine) fill ``reasoning_content``
    and often leave ``content`` empty on short completions; Agent Zero's
    ``call_utility_model`` returns only ``content`` and chat naming then
    toasts failure. Disable thinking for the utility slot always.

    Pass both shapes: LiteLLM needs ``extra_body``; NInfer/qwengine also read
    top-level ``enable_thinking`` / ``chat_template_kwargs`` (lab 2026-11-23:
    extra_body alone → empty content; top-level → real titles).
    """
    kwargs = dict(_model_kwargs())
    if _active_engine_id() == "qwengine":
        kwargs.update(_qwengine_litellm_kwargs())
    else:
        # Always force thinking off for util even if chat kept it (non-qwengine).
        kwargs.update(_thinking_off_kwargs())
    return kwargs


def model_settings(model_name: str, *, vision: bool | None = None) -> dict[str, object]:
    """Legacy settings.json fields this Agent Zero image still migrates.

    v2.14 reads the active model from the model-config preset. On first start
    it also copies these fields into the plugin config when they are present.
    vision follows the active StickLLM mmproj (VL models) unless overridden.
    """
    chat_kwargs = _model_kwargs()
    util_kwargs = _util_model_kwargs()
    sees = _model_vision() if vision is None else bool(vision)
    # Hard 32K limit for Agent Zero (product floor; engine must honor ≥32K).
    return {
        "chat_model_provider": LOCAL_PROVIDER,
        "chat_model_name": model_name,
        "chat_model_api_base": LLAMA_BASE,
        "chat_model_ctx_length": 32768,
        "chat_model_ctx_history": 0.7,
        "chat_model_vision": sees,
        "chat_model_kwargs": dict(chat_kwargs),
        "util_model_provider": LOCAL_PROVIDER,
        "util_model_name": model_name,
        "util_model_api_base": LLAMA_BASE,
        "util_model_ctx_length": 32768,
        "util_model_ctx_input": 0.7,
        "util_model_kwargs": dict(util_kwargs),
    }


def merge_model_settings(existing: dict, model_name: str, *, vision: bool | None = None) -> dict:
    """Set the StickLLM model fields and leave every other user field in place."""
    merged = dict(existing) if isinstance(existing, dict) else {}
    merged.update(model_settings(model_name, vision=vision))
    return merged


def preset_text(model_name: str, *, vision: bool | None = None) -> str:
    # device: cpu keeps the small MiniLM embedding off the GPU.
    # Chat and utility use the llama-server relay on the agent bridge.
    # The server process itself stays on 127.0.0.1:8080.
    # timeout makes a dead relay a chat error instead of an endless spinner.
    name = json.dumps(model_name)
    sees = _model_vision() if vision is None else bool(vision)
    vision_line = "true" if sees else "false"
    # ISS-348/353: qwengine chat — thinking off + top_k≤20 (A0 bypasses gateway).
    qw_chat_kw = ""
    if _active_engine_id() == "qwengine":
        qw_chat_kw = (
            f"      top_k: {QWENGINE_TOP_K_MAX}\n"
            "      n: 1\n"
            "      parallel_tool_calls: true\n"
            "      tool_choice: auto\n"
            "      drop_params: true\n"
            "      enable_thinking: false\n"
            "      chat_template_kwargs:\n"
            "        enable_thinking: false\n"
            "      extra_body:\n"
            f"        top_k: {QWENGINE_TOP_K_MAX}\n"
            "        n: 1\n"
            "        parallel_tool_calls: true\n"
            "        enable_thinking: false\n"
            "        chat_template_kwargs:\n"
            "          enable_thinking: false\n"
        )
    qw_util_extra = ""
    if _active_engine_id() == "qwengine":
        qw_util_extra = (
            f"      top_k: {QWENGINE_TOP_K_MAX}\n"
            "      n: 1\n"
            "      parallel_tool_calls: true\n"
            "      drop_params: true\n"
        )
        qw_util_extra_body = (
            f"        top_k: {QWENGINE_TOP_K_MAX}\n"
            "        n: 1\n"
            "        parallel_tool_calls: true\n"
        )
    else:
        qw_util_extra_body = ""
    return (
        "- name: Default\n"
        "  chat:\n"
        f"    provider: {LOCAL_PROVIDER}\n"
        f"    name: {name}\n"
        f"    api_base: {LLAMA_BASE}\n"
        "    ctx_length: 32768\n"
        "    ctx_history: 0.7\n"
        f"    vision: {vision_line}\n"
        "    kwargs:\n"
        f"      api_base: {LLAMA_BASE}\n"
        "      api_key: dummy\n"
        f"      timeout: {MODEL_TIMEOUT}\n"
        "      max_tokens: 6144\n"
        f"{qw_chat_kw}"
        "  utility:\n"
        f"    provider: {LOCAL_PROVIDER}\n"
        f"    name: {name}\n"
        f"    api_base: {LLAMA_BASE}\n"
        "    ctx_length: 32768\n"
        "    ctx_input: 0.7\n"
        "    kwargs:\n"
        f"      api_base: {LLAMA_BASE}\n"
        "      api_key: dummy\n"
        f"      timeout: {MODEL_TIMEOUT}\n"
        f"{qw_util_extra}"
        # Thinking off for naming/memory (see _util_model_kwargs): LiteLLM + NInfer.
        "      enable_thinking: false\n"
        "      chat_template_kwargs:\n"
        "        enable_thinking: false\n"
        "      extra_body:\n"
        f"{qw_util_extra_body}"
        "        enable_thinking: false\n"
        "        chat_template_kwargs:\n"
        "          enable_thinking: false\n"
        "  embedding:\n"
        "    provider: huggingface\n"
        f"    name: {EMBED_REPO}\n"
        "    api_base: \"\"\n"
        "    kwargs:\n"
        "      device: cpu\n"
    )


def embedding_cache_root() -> Path:
    override = os.environ.get("STICKLLM_EMBED_CACHE", "").strip()
    if override:
        return Path(override)
    # ISS-264: prefer cache outside /a0/usr (watchdog-safe); fall back to legacy.
    modern = addon_root() / "cache" / "st"
    if modern.is_dir():
        return modern
    return addon_root() / "state" / ".cache" / "sentence-transformers"


def embedding_cached(root: Path | None = None) -> bool:
    """True when MiniLM weights are already in the container cache."""
    bases: list[Path] = []
    if root is not None:
        bases.append(Path(root))
    else:
        bases.append(embedding_cache_root())
        # ISS-264 / A0ML1: also accept HF_HOME hub layout under ADDON/cache/hf.
        bases.append(addon_root() / "cache" / "hf")
        bases.append(addon_root() / "state" / ".cache" / "huggingface")
    for base in bases:
        if not base.is_dir():
            continue
        try:
            for path in base.rglob("model.safetensors"):
                if path.is_file() and path.stat().st_size > 1_000_000:
                    return True
        except OSError:
            continue
    return False


MINILM_REPO = "sentence-transformers/all-MiniLM-L6-v2"
KOKORO_REPO = "hexgrad/Kokoro-82M"
KOKORO_REV = "f3ff3571791e39611d31c381e3a41a3af07b4987"
KOKORO_SEED = Path("/opt/stickllm/seed/hf-kokoro")
SPACY_SEED_WHEEL = Path(
    "/opt/stickllm/seed/spacy/en_core_web_sm-3.8.0-py3-none-any.whl"
)


# A/B seed bake (docker-build-live): MiniLM lives in squashfs as its own tree
# (ISO9660 agent-zero/minilm is deleted after packing). Look here first.
MINILM_SQUASHFS_DIRS = (
    Path("/usr/local/share/stickllm/agent-zero-minilm"),
)


def _minilm_bundle_ok(cand: Path) -> bool:
    try:
        doc = json.loads((cand / "minilm.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(doc, dict)
        and bool(doc.get("revision"))
        and (cand / "files" / "model.safetensors").is_file()
    )


def minilm_bundle_dir(dirs: tuple[Path, ...] | None = None) -> Path | None:
    """0.6.2 (A1): MiniLM files shipped next to the A0 image on the ISO.

    ISS-341 / A0ML1: with expanded Data seed the ISO bundle is removed and
    MiniLM is at ``/usr/local/share/stickllm/agent-zero-minilm`` (the bundle
    root itself, not ``…/minilm`` under ``A0_BUNDLE_DIRS``).
    """
    seen: set[Path] = set()
    candidates: list[Path] = []
    for base in dirs if dirs is not None else A0_BUNDLE_DIRS:
        candidates.append(Path(base) / "minilm")
        # Caller may pass the squashfs minilm dir itself.
        candidates.append(Path(base))
    if dirs is None:
        candidates.extend(MINILM_SQUASHFS_DIRS)
    for cand in candidates:
        try:
            key = cand.resolve()
        except OSError:
            key = cand
        if key in seen:
            continue
        seen.add(key)
        if _minilm_bundle_ok(cand):
            return cand
    return None


def seed_embedding(root: Path | None = None, hf_home: Path | None = None,
                   dirs: tuple[Path, ...] | None = None) -> bool:
    """Copy the bundled MiniLM into the container caches (hub layout), so
    Agent Zero starts with HF_HUB_OFFLINE=1 and never waits on Hugging Face."""
    src = minilm_bundle_dir(dirs)
    if src is None:
        return False
    doc = json.loads((src / "minilm.json").read_text(encoding="utf-8"))
    rev = str(doc["revision"])
    folder = "models--" + MINILM_REPO.replace("/", "--")
    # ISS-264 docker mounts HF_HOME=/a0/cache/hf → ADDON/cache/hf (not
    # state/.cache/huggingface). Seed both modern + legacy hubs.
    targets: list[Path] = [root or embedding_cache_root()]
    if hf_home is not None:
        targets.append(Path(hf_home) / "hub")
    else:
        addon = addon_root()
        targets.append(addon / "cache" / "hf" / "hub")
        targets.append(addon / "state" / ".cache" / "huggingface" / "hub")
    ok = False
    for base in targets:
        repo = base / folder
        snap = repo / "snapshots" / rev
        try:
            for f in (src / "files").rglob("*"):
                if not f.is_file():
                    continue
                rel = f.relative_to(src / "files")
                dest = snap / rel
                if dest.is_file() and dest.stat().st_size == f.stat().st_size:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".tmp")
                shutil.copyfile(f, tmp)
                os.replace(tmp, dest)
            (repo / "refs").mkdir(parents=True, exist_ok=True)
            (repo / "refs" / "main").write_text(rev, encoding="utf-8")
            ok = True
        except OSError as exc:
            print(f"seed-embedding: {base}: {exc}", file=sys.stderr)
    return ok and embedding_cached(root)


def kokoro_seed_dir() -> Path | None:
    """Read-only HF cache layout for Kokoro-82M baked into the ISO."""
    snap = KOKORO_SEED / "snapshots" / KOKORO_REV
    if (snap / "kokoro-v1_0.pth").is_file() and (snap / "voices" / "am_adam.pt").is_file():
        return KOKORO_SEED
    return None


def seed_kokoro(hf_home: Path | None = None) -> bool:
    """Copy baked Kokoro-82M into the vault HF hub cache (A0 HF_HUB_OFFLINE)."""
    src = kokoro_seed_dir()
    if src is None:
        return False
    folder = "models--" + KOKORO_REPO.replace("/", "--")
    hub = (hf_home or (addon_root() / "state" / ".cache" / "huggingface")) / "hub"
    repo = hub / folder
    snap = repo / "snapshots" / KOKORO_REV
    try:
        for f in (src / "snapshots" / KOKORO_REV).rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(src / "snapshots" / KOKORO_REV)
            dest = snap / rel
            if dest.is_file() and dest.stat().st_size == f.stat().st_size:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".tmp")
            shutil.copyfile(f, tmp)
            os.replace(tmp, dest)
            try:
                os.chmod(dest, 0o644)
            except OSError:
                pass
        (repo / "refs").mkdir(parents=True, exist_ok=True)
        (repo / "refs" / "main").write_text(KOKORO_REV, encoding="utf-8")
        try:
            os.chmod(repo / "refs" / "main", 0o644)
        except OSError:
            pass
    except OSError as exc:
        print(f"seed-kokoro: {exc}", file=sys.stderr)
        return False
    return (snap / "kokoro-v1_0.pth").is_file() and (snap / "voices" / "am_adam.pt").is_file()


def seed_spacy_wheel() -> bool:
    """Copy the spaCy en_core_web_sm wheel into the vault so the A0 entrypoint
    can pip-install it offline (misaki/Kokoro G2P). Survives container recreate."""
    if not SPACY_SEED_WHEEL.is_file():
        return False
    dest_dir = addon_root() / "state" / "seed" / "spacy"
    dest = dest_dir / SPACY_SEED_WHEEL.name
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        if dest.is_file() and dest.stat().st_size == SPACY_SEED_WHEEL.stat().st_size:
            return True
        tmp = dest.with_name(dest.name + ".tmp")
        shutil.copyfile(SPACY_SEED_WHEEL, tmp)
        os.replace(tmp, dest)
        os.chmod(dest, 0o644)
    except OSError as exc:
        print(f"seed-spacy: {exc}", file=sys.stderr)
        return False
    return dest.is_file()


def _sync_plugin_model_config(root: Path, model_name: str, *, vision: bool | None = None) -> None:
    """Update an already-migrated plugin config. Leave preset selection alone."""
    path = root / "model-config" / "config.json"
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return
    sees = _model_vision() if vision is None else bool(vision)
    changed = False
    slots = (
        ("chat_model", "ctx_history", 0.7, _model_kwargs),
        ("utility_model", "ctx_input", 0.7, _util_model_kwargs),
    )
    for section, ratio_key, ratio, kwargs_fn in slots:
        slot = data.get(section)
        if not isinstance(slot, dict):
            continue
        slot["provider"] = LOCAL_PROVIDER
        slot["name"] = model_name
        slot["api_base"] = LLAMA_BASE
        # StickLLM floor 32K; follow live engine when Models → Context is higher.
        slot["ctx_length"] = max(32768, int(llama_model_ctx_length(32768) or 32768))
        slot[ratio_key] = ratio
        if section == "chat_model":
            slot["vision"] = sees
        kwargs = slot.get("kwargs")
        if not isinstance(kwargs, dict):
            kwargs = {}
        kwargs.update(kwargs_fn())
        slot["kwargs"] = kwargs
        data[section] = slot
        changed = True
    if changed:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def agent_proxy_headers(incoming: dict, *, websocket: bool = False) -> dict[str, str]:
    """Headers for the loopback Agent Zero proxy.

    The browser Origin is the stick's :5443 address. Agent Zero's websocket
    check compares that origin to Host, and this proxy used to replace Host
    with 127.0.0.1:5099. Forward the browser host so a failed model call is
    delivered to the chat instead of leaving the spinner up.
    """
    skip = {"host", "content-length", "transfer-encoding"}
    if not websocket:
        skip.add("connection")
    headers: dict[str, str] = {}
    browser_host = ""
    for key, value in incoming.items():
        if key.lower() == "host":
            browser_host = str(value)
        if key.lower() in skip:
            continue
        headers[str(key)] = str(value)
    headers["Host"] = "127.0.0.1:5099"
    if browser_host and not any(key.lower() == "x-forwarded-host" for key in headers):
        headers["X-Forwarded-Host"] = browser_host
    if not any(key.lower() == "x-forwarded-proto" for key in headers):
        headers["X-Forwarded-Proto"] = "https"
    return headers


_ENV_KEYS = (
    "API_KEY_LLAMA_CPP=dummy\n",
    "LLAMA_CPP_API_KEY=dummy\n",
    "API_KEY_HOSTED_VLLM=dummy\n",
    "HOSTED_VLLM_API_KEY=dummy\n",
)


def _env_key_name(line: str) -> str | None:
    stripped = line.strip()
    if stripped.startswith("export "):
        stripped = stripped[len("export ") :].strip()
    name, sep, _value = stripped.partition("=")
    if sep != "=":
        return None
    name = name.strip()
    return name or None


def _upsert_env_key(text: str, key: str, value: str) -> str:
    """Replace every ``key=`` line with one current value. Do not print ``text``."""
    replaced = False
    out: list[str] = []
    for line in text.splitlines():
        if _env_key_name(line) == key:
            if not replaced:
                out.append(f"{key}={value}")
                replaced = True
            continue
        out.append(line)
    if not replaced:
        out.append(f"{key}={value}")
    rendered = "\n".join(out)
    if rendered and not rendered.endswith("\n"):
        rendered += "\n"
    return rendered


def ensure_env_file(path: Path, origins: str | None = None) -> None:
    """Create the portable env if needed. Never print its contents.

    Agent Zero loads this file with ``override=True``, so a stale
    ``ALLOWED_ORIGINS`` line replaces the container environment. Rewrite that
    one key on every start. Leave every other line alone.
    """
    existing = ""
    if path.is_file():
        existing = path.read_text(encoding="utf-8", errors="replace")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    missing = []
    for line in _ENV_KEYS:
        key = line.split("=", 1)[0]
        if f"{key}=" not in existing:
            missing.append(line)
    text = existing
    if missing:
        if text and not text.endswith("\n"):
            text += "\n"
        text += "".join(missing)
    value = origins if origins is not None else allowed_origins(_local_ipv4s())
    text = _upsert_env_key(text, "ALLOWED_ORIGINS", value)
    if text != existing or not path.is_file():
        path.write_text(text, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _write_settings(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def prepare_portable(model_name: str | None = None) -> None:
    """Write portable config only on the mounted settings partition.

    Kokoro TTS and Whisper STT stay at the Agent Zero image defaults.
    StickLLM's own whisper.cpp and KittenTTS are not pointed at from here.
    The active chat and utility models are merged into settings.json. Other
    keys the user already saved stay as they are.
    """
    settings_open = settings_mounted()
    if vault_mounted() and not settings_open:
        raise SystemExit("settings partition is not mounted")
    root = portable_root(settings_open=settings_open)
    for sub in ("prompts", "instruments", "skills", "model-config"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    model = (model_name or "").strip() or llama_model_id()
    settings = root / "settings.json"
    base = {
        "update_check_enabled": False,
        "rfc_auto_docker": False,
        "a2a_server_enabled": False,
        "mcp_server_enabled": False,
        "workdir_path": "/a0/usr/workdir",
    }
    if not settings.is_file() or settings.stat().st_size == 0:
        _write_settings(settings, merge_model_settings(base, model))
    else:
        try:
            current = json.loads(settings.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            current = None
        if isinstance(current, dict):
            merged = merge_model_settings(current, model)
            if merged != current:
                _write_settings(settings, merged)
    ensure_env_file(root / ".env")
    try:
        sync_email_credentials_env(root=root)
    except Exception:
        pass
    try:
        sync_hosted_keys_env("public" if session_mode_cloud_allowed() else "vault", root=root)
    except Exception:
        pass
    egress = root / "egress.json"
    if not egress.is_file():
        egress.write_text(
            json.dumps(
                {
                    "web_fetch": True,
                    "email_outbound": False,
                    "note": (
                        "web_fetch: SearXNG/HTTP(S). email_outbound: TCP "
                        "465/587/993/995 (encrypted mail, any provider)."
                    ),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        try:
            os.chmod(egress, 0o600)
        except OSError:
            pass
    ensure_apps_instructions()
    sync_baked_apps_seed(root)
    seed_a0_kokoro_offline(root)
    preset = root / "model-config" / "presets.yaml"
    preset.write_text(preset_text(model), encoding="utf-8")
    os.chmod(preset, 0o600)
    _sync_plugin_model_config(root, model)


def llama_model_ready_id() -> str:
    """Model id only when llama-server answers /v1/models (no path fallback)."""
    for url in (f"http://127.0.0.1:{LLAMA_BRIDGE_PORT}/v1/models", f"{LLAMA_BASE}/models"):
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        found = model_id_from_list(payload, "")
        if found:
            return found
    return ""


def _norm_model_token(s: str) -> str:
    """Collapse id/path noise so qwen36-27b matches NInfer's qwen3.6-27b."""
    stem = Path(str(s or "")).name
    for suf in (".gguf", ".ninfer"):
        if stem.lower().endswith(suf):
            stem = stem[: -len(suf)]
    stem = re.sub(r"-0*1-of-0*\d+$", "", stem, flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", stem.lower())


def _model_matches(model: str, expect: str) -> bool:
    """0.6.2 (A7): the id llama-server reports belongs to the model that was
    just activated (alias, file name or path).

    NInfer advertises dotted ids (qwen3.6-27b) while StickLLM catalog ids use
    qwen36-27b — treat those as the same after normalizing.
    """
    if not expect:
        return True
    stem = Path(expect).name
    for suf in (".gguf", ".ninfer"):
        if stem.lower().endswith(suf):
            stem = stem[: -len(suf)]
    stem = re.sub(r"-0*1-of-0*\d+$", "", stem)
    m = model.lower()
    if stem.lower() in m or Path(model).name.lower().startswith(stem.lower()) or m in expect.lower():
        return True
    nm, ne = _norm_model_token(model), _norm_model_token(expect)
    if nm and ne and (nm == ne or nm in ne or ne in nm):
        return True
    return False


def patch_a0_llama_cpp_api_base() -> dict:
    """Point A0's baked llama_cpp default at the StickLLM bridge.

    conf/model_providers.yaml ships api_base=http://host.docker.internal:8080/v1.
    LiteLLM merges that over our preset api_base and A0 then fails with a
    LiteLLM exception unless host.docker.internal is mapped (or this is patched).
    """
    sock = os.environ.get("DOCKER_HOST", "unix:///run/stickllm/agent-docker.sock")
    if not sock.startswith("unix://") and not sock.startswith("tcp://"):
        sock = "unix:///run/stickllm/agent-docker.sock"
    env = {**os.environ, "DOCKER_HOST": sock}
    try:
        import subprocess

        cid = subprocess.check_output(
            ["docker", "ps", "-q", "--filter", "name=stickllm-agent-zero"],
            text=True,
            env=env,
            timeout=15,
        ).strip().splitlines()
        if not cid:
            return {"ok": False, "error": "agent container not running"}
        container = cid[0]
        script = (
            "from pathlib import Path\n"
            "p = Path('/a0/conf/model_providers.yaml')\n"
            "t = p.read_text(encoding='utf-8')\n"
            "old = 'http://host.docker.internal:8080'\n"
            "new = 'http://172.30.0.1:8080'\n"
            "n = t.count(old)\n"
            "p.write_text(t.replace(old, new), encoding='utf-8') if n else None\n"
            "print(n)\n"
        )
        out = subprocess.check_output(
            ["docker", "exec", "-i", container, "/opt/venv-a0/bin/python", "-"],
            input=script,
            text=True,
            env=env,
            timeout=30,
        ).strip()
        return {"ok": True, "replaced": int(out or "0"), "container": container}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


def sync_model(wait: float = 300.0, poll: float = 2.0, model_name: str | None = None,
               expect: str = "") -> dict:
    """0.6.0 (bug 14): keep A0's "Default" preset on the loaded model.

    Called in the background after every model change (stickllm-control
    activate_model) and at agent start. Waits for llama-server to report the
    new id, then rewrites presets.yaml, model-config/config.json and the
    model keys of settings.json on the settings partition. The api base stays
    http://172.30.0.1:8080/v1. Agent Zero reads these files per call, so a
    running agent picks the new name up without a restart.
    """
    settings_open = settings_mounted()
    if vault_mounted() and not settings_open:
        return {"ok": False, "error": "settings partition is not mounted"}
    model = (model_name or "").strip()
    deadline = time.time() + max(0.0, wait)
    while not model:
        model = llama_model_ready_id()
        if model and not _model_matches(model, expect):
            # The old model still answers (restart in flight): wait for the new id.
            model = ""
        if model or time.time() >= deadline:
            break
        time.sleep(poll)
    if not model:
        return {"ok": False, "error": "llama-server did not report a model"}
    # Keep LiteLLM from dialing host.docker.internal (broken on this bridge).
    try:
        patch_a0_llama_cpp_api_base()
    except Exception:
        pass
    root = portable_root(settings_open=settings_open)
    (root / "model-config").mkdir(parents=True, exist_ok=True)
    preset = root / "model-config" / "presets.yaml"
    text = preset_text(model)
    changed = False
    try:
        old = preset.read_text(encoding="utf-8")
    except OSError:
        old = ""
    if old != text:
        preset.write_text(text, encoding="utf-8")
        os.chmod(preset, 0o600)
        changed = True
    _sync_plugin_model_config(root, model)
    settings = root / "settings.json"
    try:
        current = json.loads(settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = None
    if isinstance(current, dict):
        merged = merge_model_settings(current, model)
        if merged != current:
            _write_settings(settings, merged)
            changed = True
    out = {
        "ok": True,
        "model": model,
        "changed": changed,
        "vision": _model_vision(),
        "ts": int(time.time()),
    }
    try:
        Path("/run/stickllm/agent-model-sync.json").write_text(json.dumps(out) + "\n", encoding="utf-8")
    except OSError:
        pass
    return out


def prepare_vault_dirs() -> None:
    """Ensure A0 bind roots exist (vault when unlocked, else ephemeral tmpfs)."""
    if not docker_may_start():
        raise SystemExit("no drive for Agent Zero")
    root = addon_root()
    if root == EPHEMERAL_ADDON:
        ensure_ephemeral_addon_tree(root)
        return
    for sub in ("state", "work", "memory", "logs"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    # Office + A0 office_artifact share vault/Documents (ONLYOFFICE can open these).
    try:
        (VAULT_MNT / "Documents").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass


def vault_documents_dir() -> Path | None:
    """Host path for vault/Documents when the vault is mounted."""
    if not vault_mounted():
        return None
    d = VAULT_MNT / "Documents"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return d if d.is_dir() else None


# --- Agent Zero plugin lockdown -------------------------------------------
# v0.5.9: PLUGINS_UNLOCKED below lifts this lockdown (writable, persistent
# plugin dir, installer kept, no proxy deny). The old notes describe the
# locked mode. /a0/usr/plugins is assembled on the host on every start and mounted
# read-only. It holds only: our own stickllm_apps plugin, data-only files for
# Agent Zero's built-in plugins, and empty mountpoints. Third-party plugins
# are gone since v0.5.4 (THIRD_PARTY_PLUGINS, empty allowlist), and the
# container entrypoint deletes the built-in plugin installer/scan/validator. Anything else found in the old writable plugins dir is moved to
# the vault quarantine folder (never deleted) and logged by name.
PLUGINS_RO = ADDON / "plugins"
PLUGIN_DATA = ADDON / "plugin-data"
QUARANTINE = ADDON / "quarantine"
EMPTY_RO = ADDON / "empty-ro"
A0_PLUGIN_ALLOW = Path(
    os.environ.get("STICKLLM_A0_PLUGIN_ALLOW", "/usr/local/share/stickllm/agent-zero-plugins.allow")
)
A0_BAKED_PLUGINS = Path(
    os.environ.get("STICKLLM_A0_BAKED_PLUGINS", "/usr/local/share/stickllm/agent-zero-plugins")
)
OWN_PLUGINS = ("stickllm_apps",)
# Built-in plugin names that hold settings only. Agent Zero writes their
# config.json and .toggle-* under /a0/usr/plugins/<name>/.
BUILTIN_NAME_RE = re.compile(r"^_[a-z0-9_]+$")
PLUGIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")
BUILTIN_DATA_FILES = ("config.json", ".toggle-0", ".toggle-1")
# Built-in plugins that keep runtime data in a sub folder. These get a nested
# read-write mount; plugin.yaml must sit at the read-only plugin root, so a
# file dropped here cannot become a plugin.
BUILTIN_DATA_DIRS = (("_goal", "goals"), ("_orchestrator", "data"))
# v0.5.9 (Nink): every Agent Zero plugin is unlocked. The plugin dir is
# writable and persistent, the installer/scan/validator stay, Plugin Hub
# installs survive a restart, and the proxy no longer denies plugin APIs.
# 0.6.1 (item 25): Settings > Agent Zero > "Unlock all plugins" stores the
# choice in the settings partition (agent-zero/plugins.json). Default stays
# unlocked (the 0.5.9 behaviour: agent_request_denied returns ""). It is
# read once at import, so a change applies after StickLLM restarts.
PLUGINS_SETTING_NAME = "plugins.json"


def plugins_unlocked_setting(root: Path | None = None) -> bool:
    path = (root if root is not None else PORTABLE) / PLUGINS_SETTING_NAME
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return True
    if isinstance(doc, dict) and isinstance(doc.get("unlocked"), bool):
        return doc["unlocked"]
    return True


def set_plugins_unlocked(unlocked: bool, root: Path | None = None) -> dict:
    base = root if root is not None else PORTABLE
    if root is None and not settings_mounted():
        return {"ok": False, "error": "settings_locked", "message": "Unlock settings first (the choice is saved on the stick)."}
    try:
        base.mkdir(parents=True, exist_ok=True)
        tmp = base / (PLUGINS_SETTING_NAME + ".tmp")
        tmp.write_text(json.dumps({"unlocked": bool(unlocked)}) + "\n", encoding="utf-8")
        os.replace(tmp, base / PLUGINS_SETTING_NAME)
    except OSError as exc:
        return {"ok": False, "error": "write_failed", "message": f"Could not save the setting: {exc}"}
    return {
        "ok": True,
        "unlocked": bool(unlocked),
        "active": PLUGINS_UNLOCKED,
        "message": "Saved. Restart StickLLM (or reboot) for Agent Zero to pick it up."
        if bool(unlocked) != PLUGINS_UNLOCKED else "Saved.",
    }


PLUGINS_UNLOCKED = plugins_unlocked_setting()
# Built-in plugins switched off. Empty while PLUGINS_UNLOCKED.
DISABLED_BUILTINS: tuple[str, ...] = () if PLUGINS_UNLOCKED else ("_plugin_scan",)
MODEL_CONFIG_FILES = ("config.json", "presets.yaml", ".toggle-0", ".toggle-1")
# Other user code paths Agent Zero loads. Mounted as empty read-only dirs.
USR_CODE_DIRS = ("api", "extensions")
# Upstream skills that teach the agent to install, create, or publish plugins.
HIDDEN_SKILLS: tuple[str, ...] = () if PLUGINS_UNLOCKED else ("a0-manage-plugin", "a0-create-plugin")


def read_plugin_allowlist(path: Path | None = None) -> dict[str, dict]:
    """name -> {repo, commit, license, tree}. Bad lines are skipped here; the
    ISO build refuses them (scripts/lib/a0_plugins.py)."""
    path = path or A0_PLUGIN_ALLOW
    out: dict[str, dict] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 5:
            continue
        name, repo, commit, lic, tree = parts
        if not PLUGIN_NAME_RE.match(name) or name in OWN_PLUGINS:
            continue
        if not re.fullmatch(r"[0-9a-f]{40}", commit) or not re.fullmatch(r"[0-9a-f]{64}", tree):
            continue
        out[name] = {"repo": repo, "commit": commit, "license": lic, "tree": tree}
    return out


def plugin_tree_hash(root: Path) -> str:
    """Same hash as scripts/lib/a0_plugins.py tree_hash (sorted file sha256 list)."""
    rels: list[str] = []
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] == ".git":
            continue
        if path.is_symlink():
            raise ValueError(f"symlink in plugin: {rel.as_posix()}")
        if path.is_file():
            rels.append(rel.as_posix())
    lines: list[bytes] = []
    for rel in sorted(rels, key=lambda r: r.encode("utf-8")):
        digest = hashlib.sha256((root / rel).read_bytes()).hexdigest()
        lines.append(f"{digest}  {rel}\n".encode("utf-8"))
    return hashlib.sha256(b"".join(lines)).hexdigest()


def _quarantine_log(line: str) -> None:
    QUARANTINE.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    with (QUARANTINE / "quarantine.log").open("a", encoding="utf-8") as fh:
        fh.write(f"{stamp} {line}\n")
    print(f"stickllm-agent: {line}", file=sys.stderr)


def _quarantine(entry: Path, kind: str, stamp: str) -> None:
    dest_dir = QUARANTINE / stamp / kind
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / entry.name
    n = 1
    while dest.exists() or dest.is_symlink():
        dest = dest_dir / f"{entry.name}.{n}"
        n += 1
    shutil.move(str(entry), str(dest))
    safe = re.sub(r"[^A-Za-z0-9._-]", "?", entry.name)[:80]
    _quarantine_log(f"quarantined {kind}/{safe} -> quarantine/{stamp}/{kind}/{dest.name}")


def _is_empty_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and not any(path.iterdir())


def migrate_user_plugins(stamp: str | None = None) -> list[str]:
    """Empty the old writable plugin/api/extension dirs under state/.

    Built-in plugin settings (config.json, .toggle-*) and the _goal and
    _orchestrator data folders move to plugin-data. Everything else goes to
    quarantine. Returns quarantined names.
    """
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    moved: list[str] = []
    old = ADDON / "state" / "plugins"
    if old.is_dir() and not old.is_symlink():
        for entry in sorted(old.iterdir()):
            name = entry.name
            if name == ".gitkeep" and entry.is_file():
                continue
            real_dir = entry.is_dir() and not entry.is_symlink()
            if real_dir and BUILTIN_NAME_RE.match(name):
                keep = PLUGIN_DATA / name
                for fn in BUILTIN_DATA_FILES:
                    src = entry / fn
                    if src.is_file() and not src.is_symlink():
                        keep.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(src), str(keep / fn))
                for plug, sub in BUILTIN_DATA_DIRS:
                    src = entry / sub
                    if plug == name and src.is_dir() and not src.is_symlink():
                        dest = keep / sub
                        if not dest.exists():
                            keep.mkdir(parents=True, exist_ok=True)
                            shutil.move(str(src), str(dest))
                        elif _is_empty_dir(dest):
                            dest.rmdir()
                            shutil.move(str(src), str(dest))
                for plug, sub in BUILTIN_DATA_DIRS:
                    if plug == name and _is_empty_dir(entry / sub):
                        (entry / sub).rmdir()
            if name in OWN_PLUGINS and real_dir:
                # Regenerated from this file on every start.
                shutil.rmtree(entry)
                continue
            if _is_empty_dir(entry):
                entry.rmdir()
                continue
            _quarantine(entry, "plugins", stamp)
            moved.append(name)
    for sub in USR_CODE_DIRS:
        old_dir = ADDON / "state" / sub
        if not old_dir.is_dir() or old_dir.is_symlink():
            continue
        for entry in sorted(old_dir.iterdir()):
            _quarantine(entry, sub, stamp)
            moved.append(f"{sub}/{entry.name}")
    return moved


def sanitize_model_config() -> list[str]:
    """model-config is a writable nested mount at /a0/usr/plugins/_model_config.
    Only data files may live there. A plugin.yaml there would replace the
    built-in plugin's code, so anything else goes to quarantine."""
    moved: list[str] = []
    root = portable_root() / "model-config"
    if not root.is_dir():
        return moved
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for entry in sorted(root.iterdir()):
        if entry.name in MODEL_CONFIG_FILES and entry.is_file() and not entry.is_symlink():
            continue
        if vault_mounted():
            _quarantine(entry, "model-config", stamp)
        elif entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
        moved.append(entry.name)
    return moved


def _copy_plugin_tree(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if rel.parts and rel.parts[0] == ".git":
            continue
        target = dest / rel
        if path.is_symlink():
            raise ValueError(f"symlink in plugin: {rel.as_posix()}")
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            os.chmod(target, 0o755)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            os.chmod(target, 0o644)


# v0.5.4 banned third-party plugins; v0.5.9 (Nink) lifts the ban. Baked,
# allowlisted plugins load again, and user-installed ones persist.
THIRD_PARTY_PLUGINS = PLUGINS_UNLOCKED


def baked_plugins() -> dict[str, Path]:
    """Allowlisted plugins baked into the ISO whose pin and hash still match.
    Always empty while THIRD_PARTY_PLUGINS is False or the allowlist is empty."""
    if not THIRD_PARTY_PLUGINS:
        return {}
    allow = read_plugin_allowlist()
    manifest: dict[str, tuple[str, str]] = {}
    try:
        for raw in (A0_BAKED_PLUGINS / "MANIFEST").read_text(encoding="utf-8").splitlines():
            parts = raw.split()
            if len(parts) == 3:
                manifest[parts[0]] = (parts[1], parts[2])
    except OSError:
        return {}
    out: dict[str, Path] = {}
    for name, pin in allow.items():
        src = A0_BAKED_PLUGINS / name
        if manifest.get(name) != (pin["commit"], pin["tree"]):
            print(f"stickllm-agent: plugin {name} skipped (not baked at the pinned commit)", file=sys.stderr)
            continue
        if not (src / "plugin.yaml").is_file():
            continue
        try:
            if plugin_tree_hash(src) != pin["tree"]:
                print(f"stickllm-agent: plugin {name} skipped (hash mismatch)", file=sys.stderr)
                continue
        except ValueError:
            continue
        out[name] = src
    return out


def _carry_user_plugins(stage: Path) -> list[str]:
    """PLUGINS_UNLOCKED: keep what Agent Zero wrote into the live plugins dir
    (Plugin Hub installs, toggles, config) across the rebuild. Moves, never
    deletes. stickllm_apps is always regenerated; mountpoints stay empty."""
    kept: list[str] = []
    if not PLUGINS_RO.is_dir() or PLUGINS_RO.is_symlink():
        return kept
    _make_writable(PLUGINS_RO)
    mounts = {("_model_config", "")} | {(p, s) for p, s in BUILTIN_DATA_DIRS}
    for entry in sorted(PLUGINS_RO.iterdir()):
        name = entry.name
        if name in OWN_PLUGINS or name == ".gitkeep" or name == "_model_config":
            continue
        dest = stage / name
        if not dest.exists():
            shutil.move(str(entry), str(dest))
            kept.append(name)
            continue
        if not (entry.is_dir() and not entry.is_symlink() and dest.is_dir()):
            continue
        for child in sorted(entry.iterdir()):
            if (name, child.name) in mounts:
                continue
            target = dest / child.name
            if target.is_dir() and not target.is_symlink():
                _make_writable(target)
                shutil.rmtree(target)
            elif target.exists() or target.is_symlink():
                target.unlink()
            shutil.move(str(child), str(target))
        kept.append(name)
    return kept


@contextlib.contextmanager
def _addon_scope():
    """Point the vault add-on paths at the ephemeral tree while the vault is locked."""
    global ADDON, PLUGINS_RO, PLUGIN_DATA, QUARANTINE, EMPTY_RO
    root = addon_root()
    if root == ADDON:
        yield root
        return
    ensure_ephemeral_addon_tree(root)
    saved = (ADDON, PLUGINS_RO, PLUGIN_DATA, QUARANTINE, EMPTY_RO)
    ADDON = root
    PLUGINS_RO, PLUGIN_DATA = root / "plugins", root / "plugin-data"
    QUARANTINE, EMPTY_RO = root / "quarantine", root / "empty-ro"
    try:
        yield root
    finally:
        ADDON, PLUGINS_RO, PLUGIN_DATA, QUARANTINE, EMPTY_RO = saved


def assemble_plugins() -> Path:
    """Rebuild ADDON/plugins (mounted at /a0/usr/plugins; read-write since
    v0.5.9 when PLUGINS_UNLOCKED, read-only before)."""
    with _addon_scope():
        return _assemble_plugins_scoped()


def _assemble_plugins_scoped() -> Path:
    ADDON.mkdir(parents=True, exist_ok=True)
    migrate_user_plugins()
    sanitize_model_config()
    stage = ADDON / ".plugins.new"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    # copy_A0.sh copies /git/agent-zero/usr/plugins/.gitkeep with cp -n.
    # It must already exist or the copy fails on the read-only mount.
    (stage / ".gitkeep").write_text("", encoding="utf-8")
    ensure_open_app_plugin(stage / "stickllm_apps")
    for name, src in baked_plugins().items():
        _copy_plugin_tree(src, stage / name)
    # Data-only files for built-in plugins.
    if PLUGIN_DATA.is_dir():
        for entry in sorted(PLUGIN_DATA.iterdir()):
            if not entry.is_dir() or entry.is_symlink() or not BUILTIN_NAME_RE.match(entry.name):
                continue
            for fn in BUILTIN_DATA_FILES:
                src = entry / fn
                if src.is_file() and not src.is_symlink():
                    (stage / entry.name).mkdir(exist_ok=True)
                    shutil.copyfile(src, stage / entry.name / fn)
                    os.chmod(stage / entry.name / fn, 0o644)
    for name in DISABLED_BUILTINS:
        (stage / name).mkdir(exist_ok=True)
        (stage / name / ".toggle-1").unlink(missing_ok=True)
        (stage / name / ".toggle-0").write_text("", encoding="utf-8")
    # Mountpoints for the nested writable mounts must exist before docker
    # mounts the parent read-only.
    (stage / "_model_config").mkdir(exist_ok=True)
    for plug, sub in BUILTIN_DATA_DIRS:
        (stage / plug / sub).mkdir(parents=True, exist_ok=True)
        (PLUGIN_DATA / plug / sub).mkdir(parents=True, exist_ok=True)
    if PLUGINS_UNLOCKED:
        _carry_user_plugins(stage)
    EMPTY_RO.mkdir(parents=True, exist_ok=True)
    for entry in list(EMPTY_RO.iterdir()):
        _quarantine(entry, "empty-ro", time.strftime("%Y%m%d-%H%M%S"))
    for path in [stage, *stage.rglob("*")]:
        if path.is_symlink():
            continue
        if PLUGINS_UNLOCKED:
            os.chmod(path, 0o755 if path.is_dir() else 0o644)
        elif path.is_dir():
            os.chmod(path, 0o555)
        else:
            os.chmod(path, 0o444)
    old = ADDON / ".plugins.old"
    if old.exists():
        _make_writable(old)
        shutil.rmtree(old)
    if PLUGINS_RO.exists():
        PLUGINS_RO.rename(old)
    stage.rename(PLUGINS_RO)
    if old.exists():
        _make_writable(old)
        shutil.rmtree(old)
    return PLUGINS_RO


def _make_writable(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        if path.is_symlink():
            continue
        try:
            os.chmod(path, 0o755 if path.is_dir() else 0o644)
        except OSError:
            pass


def assembled_plugin_names() -> list[str]:
    if not PLUGINS_RO.is_dir():
        return []
    return sorted(p.name for p in PLUGINS_RO.iterdir() if (p / "plugin.yaml").is_file())


# Paths on the :5443 Agent proxy that install, scan, publish, or remove plugins.
PLUGIN_DENY_PREFIXES = (
    "/api/plugins/_plugin_installer/",
    "/api/plugins/_plugin_scan/",
    "/api/plugins/_plugin_validator/",
    "/api/plugins/_a0_connector/v1/installed_plugins",
    "/plugins/_plugin_installer/extensions/",
    "/plugins/_plugin_installer/webui/install-index.html",
    "/plugins/_plugin_installer/webui/install-detail.html",
    "/plugins/_plugin_installer/webui/install-git.html",
    "/plugins/_plugin_installer/webui/install-zip.html",
    "/plugins/_plugin_installer/webui/main.html",
    "/plugins/_plugin_scan/extensions/",
    "/plugins/_plugin_scan/webui/",
    "/plugins/_plugin_validator/extensions/",
    "/plugins/_plugin_validator/webui/",
)
PLUGIN_DENY_ACTIONS = ("delete_plugin", "run_execute_script")


def _norm_proxy_path(path: str) -> str:
    raw = path or "/"
    for _ in range(3):
        nxt = urllib.parse.unquote(raw)
        if nxt == raw:
            break
        raw = nxt
    raw = raw.replace("\\", "/")
    raw = re.sub(r"/{2,}", "/", raw)
    parts: list[str] = []
    for part in raw.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    norm = "/" + "/".join(parts)
    if raw.endswith("/") and norm != "/":
        norm += "/"
    return norm


CLOUD_PROVIDER_NAMES = frozenset({
    "openai", "anthropic", "azure", "azure_openai", "google", "gemini", "groq",
    "mistral", "cohere", "openrouter", "together_ai", "together", "fireworks",
    "perplexity", "xai", "deepseek", "ollama", "grok", "bedrock", "vertex_ai",
    "claude", "huggingface",
})
LOCAL_API_BASE_HOSTS = frozenset({"127.0.0.1", "localhost", "172.30.0.1", "host.docker.internal", "::1"})
CLOUD_VALIDATE_SEGMENTS = frozenset({
    "test_model", "model_test", "test_api_key", "validate_key", "validate_api_key",
    "test_connection", "test_provider", "models_list", "list_models",
})
CLOUD_SETTINGS_SEGMENTS = frozenset({"settings_set", "settings_save", "api_keys_set", "set_api_key", "secrets_set"})
_MASKED_SECRET = re.compile(r"^[\s*\u2022\u25cf\.\-]*$")


def _cloud_payload_reason(node, key: str = "") -> str:
    """Walk an A0 settings payload; return a reason when it carries cloud config."""
    if isinstance(node, dict):
        secretish = "api_key" in key.lower() or "secrets" in key.lower()
        for k, v in node.items():
            hit = _cloud_payload_reason(v, key if secretish else str(k))
            if hit:
                return hit
        return ""
    if isinstance(node, list):
        for item in node:
            hit = _cloud_payload_reason(item, key)
            if hit:
                return hit
        return ""
    if not isinstance(node, str):
        return ""
    k = key.lower()
    val = node.strip()
    if not val:
        return ""
    if "api_key" in k or "secrets" in k or k in ("apikey", "token", "secret") or k.endswith("_secret"):
        return "" if _MASKED_SECRET.match(val) else "cloud key"
    if k.endswith("_provider") and val.lower() in CLOUD_PROVIDER_NAMES:
        if "embed" in k and val.lower() == "huggingface":
            return ""
        return "cloud provider"
    if k.endswith("_api_base") or k.endswith("_base_url") or k in ("api_base", "base_url"):
        host = urllib.parse.urlparse(val if "://" in val else "//" + val).hostname or ""
        if host.lower() not in LOCAL_API_BASE_HOSTS:
            return "cloud endpoint"
    return ""


def agent_cloud_denied(method: str, path: str, body: bytes | None = None) -> str:
    """ISS-091: Vault/Ephemeral refuse A0 cloud key writes and provider test/validation."""
    if session_mode_cloud_allowed():
        return ""
    if (method or "GET").upper() in ("GET", "HEAD", "OPTIONS"):
        return ""
    segs = [s for s in _norm_proxy_path(path).lower().split("/") if s]
    tail = set(segs[-2:]) if segs else set()
    if tail & CLOUD_VALIDATE_SEGMENTS:
        return CLOUD_BLOCKED_ERROR
    if tail & CLOUD_SETTINGS_SEGMENTS:
        text = (body or b"")[:2_000_000].decode("utf-8", "replace")
        try:
            doc = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError:
            if re.search(r"api_key[\"']?\s*[:=]\s*[\"']?[^\s\"'*]", text, re.I):
                return CLOUD_BLOCKED_ERROR
            return ""
        if _cloud_payload_reason(doc):
            return CLOUD_BLOCKED_ERROR
    return ""


def agent_request_denied(method: str, path: str, body: bytes | None = None) -> str:
    """Reason string when the Agent proxy must refuse this request, else ''."""
    cloud = agent_cloud_denied(method, path, body)
    if cloud:
        return cloud
    if PLUGINS_UNLOCKED:
        return ""
    norm = _norm_proxy_path(path)
    probe = norm if norm.endswith("/") else norm + "/"
    for prefix in PLUGIN_DENY_PREFIXES:
        if norm.startswith(prefix) or (prefix.endswith("/") and probe == prefix):
            return "plugins_locked"
        if norm.lower().startswith(prefix.lower()):
            return "plugins_locked"
    if norm.rstrip("/").lower() == "/api/plugins" and (method or "").upper() not in ("GET", "HEAD", "OPTIONS"):
        text = (body or b"")[:1_000_000].decode("utf-8", "replace")
        action = ""
        try:
            doc = json.loads(text) if text.strip() else {}
            if isinstance(doc, dict):
                action = str(doc.get("action") or "")
        except json.JSONDecodeError:
            doc = None
        if doc is None:
            # Not JSON: refuse when a deny-listed action name appears at all.
            if any(a in text for a in PLUGIN_DENY_ACTIONS):
                return "plugins_locked"
        elif action.strip().lower() in PLUGIN_DENY_ACTIONS:
            return "plugins_locked"
    return ""


def a0_prestart_scan(addon: Path | None = None, *, stop_mtime: float | None = None) -> dict:
    """ISS-266: read-only scan of bind-mounted add-on state; quarantine bad chat.json only."""
    root = addon or addon_root()
    init_log = Path(os.environ.get("STICKLLM_A0_INIT_LOG", "/run/stickllm/a0-init.log"))
    findings: list[str] = []
    quarantined: list[str] = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for sub in ("chats", "memory", "logs", "state"):
        base = root / sub if sub != "chats" else root / "state" / "chats"
        # Also scan shared chats mount sibling when present under state.
        candidates = [root / "state" / "chats", root / "chats", root / "memory", root / "logs"]
        break
    candidates = [root / "state" / "chats", root / "chats", root / "memory", root / "logs"]
    seen: set[Path] = set()
    for base in candidates:
        try:
            if not base.is_dir() or base in seen:
                continue
            seen.add(base)
            for path in base.rglob("*"):
                try:
                    if not path.is_file():
                        continue
                    name = path.name
                    st = path.stat()
                    flag = ""
                    if st.st_size == 0:
                        flag = "zero-byte"
                    elif name.endswith((".lock", ".tmp")):
                        flag = name.rsplit(".", 1)[-1]
                    elif stop_mtime is not None and st.st_mtime > stop_mtime:
                        flag = "newer-than-stop"
                    if flag:
                        line = f"prestart {flag}: {path}"
                        findings.append(line)
                    if name == "chat.json":
                        try:
                            json.loads(path.read_text(encoding="utf-8"))
                        except (OSError, ValueError, json.JSONDecodeError):
                            qdir = root / "quarantine" / stamp / "chats"
                            qdir.mkdir(parents=True, exist_ok=True)
                            dest = qdir / f"{path.parent.name}-chat.json"
                            try:
                                path.replace(dest)
                                quarantined.append(str(dest))
                                findings.append(f"quarantined bad chat.json -> {dest}")
                            except OSError as exc:
                                findings.append(f"quarantine failed {path}: {exc}")
                except OSError:
                    continue
        except OSError:
            continue
    try:
        init_log.parent.mkdir(parents=True, exist_ok=True)
        with init_log.open("a", encoding="utf-8") as fh:
            fh.write(f"# a0-prestart-scan {stamp} findings={len(findings)} quarantined={len(quarantined)}\n")
            for line in findings[:200]:
                fh.write(line + "\n")
    except OSError:
        pass
    return {"ok": True, "findings": findings[:200], "quarantined": quarantined}


def a0_record_start(*, reason: str = "ephemeral") -> dict:
    """Record start_count_this_boot + reason in agent-status.json (ISS-266)."""
    saved = read_status() or {}
    try:
        count = int(saved.get("start_count_this_boot") or 0) + 1
    except (TypeError, ValueError):
        count = 1
    reasons = saved.get("start_reasons") if isinstance(saved.get("start_reasons"), list) else []
    reasons = list(reasons) + [str(reason)[:40]]
    reasons = reasons[-8:]
    doc = write_status(
        str(saved.get("state") or "starting"),
        **{
            **{k: v for k, v in saved.items() if k != "state"},
            "start_count_this_boot": count,
            "start_reason": str(reason)[:40],
            "start_reasons": reasons,
        },
    )
    return {"ok": True, "start_count_this_boot": count, "start_reason": reason, "status": doc.get("state")}


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "docker-may-start":
        if docker_may_start():
            return 0
        print("no drive for Agent Zero: docker not started", file=sys.stderr)
        return 2
    if cmd == "vault-mounted":
        return 0 if vault_mounted() else 3
    if cmd == "settings-mounted":
        return 0 if settings_mounted() else 3
    if cmd == "addon-root":
        root = addon_root()
        if root == EPHEMERAL_ADDON:
            ensure_ephemeral_addon_tree(root)
        print(root)
        return 0
    if cmd == "portable-root":
        root = portable_root()
        if root == EPHEMERAL_PORTABLE:
            ensure_ephemeral_addon_tree(EPHEMERAL_ADDON)
        print(root)
        return 0
    if cmd == "docker-dir":
        path, err = docker_root_or_explain()
        if path is None:
            print(err or SSD_MISSING, file=sys.stderr)
            return 4
        print(path)
        return 0
    if cmd == "pull-allowed":
        path = choose_docker_root()
        if path is None:
            print(SSD_MISSING, file=sys.stderr)
            return 4
        free = free_bytes(path)
        if pull_allowed(free):
            print(free if free is not None else 0)
            return 0
        print(free if free is not None else -1)
        return 3
    if cmd == "dns-servers":
        print("\n".join(host_dns_servers()))
        return 0
    if cmd == "allowed-origins":
        print(allowed_origins(_local_ipv4s()))
        return 0
    if cmd == "nft-apply":
        return nft_apply()
    if cmd == "nft-delete":
        return nft_delete()
    if cmd == "llama-relay":
        run_tcp_relay(LLAMA_BRIDGE_HOST, LLAMA_BRIDGE_PORT, "127.0.0.1", LLAMA_BRIDGE_PORT)
    if cmd == "cancel-llama-relay":
        n = cancel_llama_relay()
        print(json.dumps({"ok": True, "closed": n}))
        return 0
    if cmd == "apps-bridge":
        run_apps_bridge(LLAMA_BRIDGE_HOST, APPS_BRIDGE_PORT)
        return 0
    if cmd == "ensure-open-app-token":
        ensure_open_app_token()
        return 0
    if cmd == "open-app-bridge":
        run_open_app_bridge()
        return 0
    if cmd == "egress-proxy":
        run_egress_proxy()
        return 0
    if cmd == "ensure-seeded":
        res = ensure_seeded()
        print(json.dumps(res))
        return 0 if res.get("ok") else 3
    if cmd == "graph-corrupt-reason":
        # Print reason (exit 1) or nothing (exit 0 = looks fine).
        why = graph_corrupt_reason()
        if why:
            print(why)
            return 1
        return 0
    if cmd == "mark-load-incomplete":
        mark_load_incomplete()
        print(json.dumps({"ok": True, "path": str(load_incomplete_marker())}))
        return 0
    if cmd == "mark-smoke-pending":
        mark_smoke_pending()
        print(json.dumps({"ok": True, "path": str(smoke_pending_marker())}))
        return 0
    if cmd == "clear-load-incomplete":
        clear_load_and_smoke_markers()
        print(json.dumps({"ok": True}))
        return 0
    if cmd == "clear-smoke-pending":
        clear_smoke_pending()
        print(json.dumps({"ok": True}))
        return 0
    if cmd == "load-was-interrupted":
        hit = load_was_interrupted()
        print("1" if hit else "0")
        return 0 if not hit else 1
    if cmd == "smoke-is-pending":
        hit = smoke_is_pending()
        print("1" if hit else "0")
        return 0 if not hit else 1
    if cmd in ("wipe-docker-graph", "wipe-a0-image"):
        reason = ""
        args = sys.argv[2:]
        if "--reason" in args:
            i = args.index("--reason")
            if i + 1 < len(args):
                reason = args[i + 1]
        res = wipe_a0_image(reason=reason)
        print(json.dumps(res))
        return 0 if res.get("ok") else 3
    if cmd == "reseed-corrupt-graph":
        reason = ""
        args = argv[2:]
        i = 0
        while i < len(args):
            if args[i] in ("--reason", "-r") and i + 1 < len(args):
                reason = args[i + 1]
                i += 2
                continue
            if not reason and not args[i].startswith("-"):
                reason = args[i]
            i += 1
        res = reseed_corrupt_graph(reason=reason)
        print(json.dumps(res))
        return 0 if res.get("ok") else 3
    if cmd == "corrupt-graph-error":
        # stdin or argv text → 0 when docker/runc stderr looks like ISS-075.
        text = " ".join(argv[2:]) if len(argv) > 2 else sys.stdin.read()
        return 0 if looks_like_corrupt_graph_error(text) else 1
    if cmd == "move-root":
        target = argv[2] if len(argv) > 2 else ""
        res = move_agent_root(target)
        print(json.dumps(res))
        return 0 if res.get("ok") else 3
    if cmd == "drive-status":
        print(json.dumps(drive_status()))
        return 0
    if cmd == "image-on-disk":
        # 0 = present, 1 = absent, 2 = unknown (ask dockerd).
        try:
            found = image_on_disk()
        except Exception:
            found = None
        if found is None:
            return 2
        return 0 if found else 1
    if cmd == "image-ref":
        print(image_ref())
        return 0
    if cmd == "local-tag":
        print(local_tag())
        return 0
    if cmd == "config-digest":
        cfg = config_digest()
        print(cfg)
        return 0 if cfg else 1
    if cmd == "bundle-info":
        info = bundle_info()
        if info is None:
            return 1
        print(info["dir"])
        return 0
    if cmd == "bundle-stream":
        try:
            return bundle_stream(sys.stdout.buffer)
        except BrokenPipeError:
            return 3
    if cmd == "prepare-vault":
        prepare_vault_dirs()
        return 0
    if cmd == "scrub-secrets":
        for rel in scrub_unencrypted_agent_secrets():
            print(f"scrubbed {rel}")
        return 0
    if cmd == "prepare-portable":
        prepare_portable()
        return 0
    if cmd == "sync-model":
        wait = 300.0
        if len(argv) > 2:
            try:
                wait = float(argv[2])
            except ValueError:
                pass
        expect = argv[3] if len(argv) > 3 else ""
        res = sync_model(wait, expect=expect)
        print(json.dumps(res))
        return 0 if res.get("ok") else 3
    if cmd == "assemble-plugins":
        assemble_plugins()
        names = assembled_plugin_names()
        print("plugins: " + (" ".join(names) if names else "-"))
        return 0
    if cmd == "embedding-cached":
        return 0 if embedding_cached() else 1
    if cmd == "status-state":
        print(str(read_status().get("state") or ""))
        return 0
    if cmd == "seed-embedding":
        return 0 if seed_embedding() else 1
    if cmd == "seed-kokoro":
        ok_k = seed_kokoro()
        ok_s = seed_spacy_wheel()
        return 0 if (ok_k and ok_s) else 1
    if cmd == "kokoro-seeded":
        hub = addon_root() / "state" / ".cache" / "huggingface" / "hub"
        snap = hub / ("models--" + KOKORO_REPO.replace("/", "--")) / "snapshots" / KOKORO_REV
        return 0 if (snap / "kokoro-v1_0.pth").is_file() else 1
    if cmd == "install-progress":
        print(install_progress(argv[2] if len(argv) > 2 else "", float(argv[3]) if len(argv) > 3 else 0))
        return 0
    if cmd == "write-status":
        state = "unknown"
        extra: dict[str, object] = {}
        args = argv[2:]
        i = 0
        while i < len(args):
            if args[i] == "--state" and i + 1 < len(args):
                state = args[i + 1]
                i += 2
                continue
            if args[i].startswith("--") and i + 1 < len(args):
                key = args[i][2:].replace("-", "_")
                value: object = args[i + 1]
                if value in ("true", "false"):
                    value = value == "true"
                extra[key] = value
                i += 2
                continue
            i += 1
        write_status(state, **extra)
        return 0
    if cmd == "a0-readiness":
        # ISS-261: Python poller that never dies on empty a0-init.log.
        try:
            from stickllm_a0_readiness import cli_a0_readiness
        except ImportError:
            import importlib.util

            ready_path = Path(__file__).resolve().with_name("stickllm_a0_readiness.py")
            spec = importlib.util.spec_from_file_location("stickllm_a0_readiness", ready_path)
            if not spec or not spec.loader:
                print("a0-readiness module missing", file=sys.stderr)
                return 1
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            cli_a0_readiness = mod.cli_a0_readiness
        return int(cli_a0_readiness(argv[2:]))
    if cmd in ("a0-watchdog", "a0-hang-capture"):
        try:
            from stickllm_a0_hang import cli_a0_hang_capture, cli_a0_watchdog
        except ImportError:
            import importlib.util

            hang_path = Path(__file__).resolve().with_name("stickllm_a0_hang.py")
            spec = importlib.util.spec_from_file_location("stickllm_a0_hang", hang_path)
            if not spec or not spec.loader:
                print("a0-hang module missing", file=sys.stderr)
                return 1
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            cli_a0_hang_capture = mod.cli_a0_hang_capture
            cli_a0_watchdog = mod.cli_a0_watchdog
        if cmd == "a0-hang-capture":
            return int(cli_a0_hang_capture(argv[2:]))
        return int(cli_a0_watchdog(argv[2:]))
    if cmd == "a0-prestart-scan":
        addon = ""
        args = argv[2:]
        i = 0
        while i < len(args):
            if args[i] == "--addon" and i + 1 < len(args):
                addon = args[i + 1]
                i += 2
                continue
            i += 1
        print(json.dumps(a0_prestart_scan(Path(addon) if addon else None)))
        return 0
    if cmd == "a0-record-start":
        reason = "ephemeral"
        args = argv[2:]
        i = 0
        while i < len(args):
            if args[i] == "--reason" and i + 1 < len(args):
                reason = args[i + 1]
                i += 2
                continue
            i += 1
        print(json.dumps(a0_record_start(reason=reason)))
        return 0
    if cmd == "status":
        doc = status_document(
            vault_open=docker_may_start(),
            settings_open=settings_mounted(),
            upstream_up=False,
        )
        print(json.dumps(doc))
        return 0
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
