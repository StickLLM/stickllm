"""Central API key / token store (Settings > API keys).

One 0600 JSON file inside encrypted storage holds every hosted-provider key and
tool token (Hugging Face, GitHub, search, ...). Everything that needs a secret
(downloads, Strata, NInfer, Agent Zero) reads it from here.

Primary location: the LUKS USB settings partition (``<settings>/secrets``).
A copy is mirrored into the unlocked vault (``<vault>/settings/secrets``) so a
re-flashed stick can restore it. Nothing here ever lives on the plaintext USB
data partition, and no function in this module logs or returns a secret unless
the caller explicitly asks for that one value (``get``).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

STORE_NAME = "api-keys.json"
LEGACY_HF_NAME = "hf-token"
MAX_SECRET_LEN = 400
MIN_SECRET_LEN = 8

# kind "llm"  -> hosted model provider; only ever exported while in Public mode.
# kind "token" -> tool / download token; not a cloud model.
PROVIDERS: dict[str, dict] = {
    "openai": {"label": "OpenAI", "kind": "llm", "env": ("OPENAI_API_KEY", "API_KEY_OPENAI"), "hint": "sk-…"},
    "anthropic": {"label": "Claude (Anthropic)", "kind": "llm", "env": ("ANTHROPIC_API_KEY", "API_KEY_ANTHROPIC"), "hint": "sk-ant-…"},
    "google": {
        "label": "Gemini (Google)",
        "kind": "llm",
        "env": ("GOOGLE_API_KEY", "GEMINI_API_KEY", "API_KEY_GOOGLE", "API_KEY_GEMINI"),
        "hint": "AIza…",
    },
    "xai": {"label": "Grok (xAI)", "kind": "llm", "env": ("XAI_API_KEY", "API_KEY_XAI"), "hint": "xai-…"},
    "openrouter": {"label": "OpenRouter", "kind": "llm", "env": ("OPENROUTER_API_KEY", "API_KEY_OPENROUTER"), "hint": "sk-or-…"},
    "groq": {"label": "Groq", "kind": "llm", "env": ("GROQ_API_KEY", "API_KEY_GROQ"), "hint": "gsk_…"},
    "mistral": {"label": "Mistral", "kind": "llm", "env": ("MISTRAL_API_KEY", "API_KEY_MISTRAL"), "hint": ""},
    "deepseek": {"label": "DeepSeek", "kind": "llm", "env": ("DEEPSEEK_API_KEY", "API_KEY_DEEPSEEK"), "hint": "sk-…"},
    "together_ai": {"label": "Together AI", "kind": "llm", "env": ("TOGETHER_API_KEY", "TOGETHERAI_API_KEY", "API_KEY_TOGETHER_AI"), "hint": ""},
    "fireworks": {"label": "Fireworks AI", "kind": "llm", "env": ("FIREWORKS_API_KEY", "API_KEY_FIREWORKS"), "hint": "fw_…"},
    "perplexity": {"label": "Perplexity", "kind": "llm", "env": ("PERPLEXITY_API_KEY", "API_KEY_PERPLEXITY"), "hint": "pplx-…"},
    "cohere": {"label": "Cohere", "kind": "llm", "env": ("COHERE_API_KEY", "API_KEY_COHERE"), "hint": ""},
    "huggingface": {
        "label": "Hugging Face token",
        "kind": "token",
        "env": ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "STICKLLM_HF_TOKEN"),
        "hint": "hf_…",
        "prefix": "hf_",
        "a0": False,
    },
    "github": {"label": "GitHub token", "kind": "token", "env": ("GITHUB_TOKEN", "GH_TOKEN"), "hint": "ghp_… / github_pat_…", "a0": True},
    "brave_search": {"label": "Brave Search", "kind": "token", "env": ("BRAVE_API_KEY",), "hint": "", "a0": True},
    "tavily": {"label": "Tavily Search", "kind": "token", "env": ("TAVILY_API_KEY",), "hint": "tvly-…", "a0": True},
}
HF_ID = "huggingface"

_ID_RE = re.compile(r"^[a-z0-9_]{2,40}$")


def catalog() -> list[dict]:
    """Providers for the UI (no secrets)."""
    return [
        {"id": pid, "label": p["label"], "kind": p["kind"], "hint": p.get("hint", "")}
        for pid, p in PROVIDERS.items()
    ]


def clean_secret(raw: object) -> str:
    """Stripped secret or '' when it is not a plausible single-token secret."""
    s = str(raw or "").strip()
    if not s or len(s) > MAX_SECRET_LEN or any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in s):
        return ""
    return s


def validate(pid: str, value: str) -> tuple[bool, str]:
    if pid not in PROVIDERS:
        return False, "unknown_provider"
    v = clean_secret(value)
    if not v:
        return False, "Keys cannot contain spaces and must be under 400 characters."
    if len(v) < MIN_SECRET_LEN:
        return False, "That key looks too short."
    prefix = PROVIDERS[pid].get("prefix")
    if prefix and not v.startswith(prefix):
        return False, f"Token should start with {prefix}"
    return True, ""


def mask(value: str) -> str:
    """Bullets plus the last 4 characters (only shown after the passphrase gate)."""
    v = str(value or "")
    if not v:
        return ""
    tail = v[-4:] if len(v) >= 12 else ""
    return "\u2022" * 8 + tail


def _write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(doc, indent=2) + "\n")
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def _read_doc(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _keys_of(doc: dict) -> dict[str, str]:
    raw = doc.get("keys") if isinstance(doc.get("keys"), dict) else {}
    out: dict[str, str] = {}
    for pid, val in raw.items():
        if pid in PROVIDERS and isinstance(val, str) and clean_secret(val):
            out[pid] = val
    return out


class KeyStore:
    """``primary`` = LUKS settings secrets dir; ``mirror`` = vault settings dir.

    Either may be None (that storage is locked). With neither, the store is
    locked: reads return nothing and writes fail with ``locked``.
    """

    def __init__(self, primary: Path | None, mirror: Path | None = None, legacy_dirs: tuple[Path, ...] = ()):
        self.primary = Path(primary) if primary is not None else None
        self.mirror = Path(mirror) if mirror is not None else None
        self.legacy_dirs = tuple(Path(p) for p in legacy_dirs if p is not None)

    @property
    def available(self) -> bool:
        return self.primary is not None or self.mirror is not None

    def _paths(self) -> list[Path]:
        return [p / STORE_NAME for p in (self.primary, self.mirror) if p is not None]

    def _load(self) -> tuple[dict[str, str], int]:
        best: dict[str, str] = {}
        best_ts = 0
        for path in self._paths():
            doc = _read_doc(path)
            if not doc:
                continue
            keys = _keys_of(doc)
            ts = int(doc.get("updated") or 0)
            if ts >= best_ts:
                best, best_ts = keys, ts
        return best, best_ts

    def _migrate_legacy(self, keys: dict[str, str]) -> bool:
        """Fold the old standalone hf-token file into the central store."""
        changed = False
        dirs = [d for d in (self.primary, self.mirror, *self.legacy_dirs) if d is not None]
        for d in dirs:
            f = d / LEGACY_HF_NAME
            try:
                legacy = clean_secret(f.read_text(encoding="utf-8"))
            except OSError:
                continue
            if legacy and not keys.get(HF_ID):
                keys[HF_ID] = legacy
                changed = True
            try:
                f.unlink()
            except OSError:
                pass
        return changed

    def keys(self) -> dict[str, str]:
        """All saved secrets. Callers must never log or send this to a phone."""
        if not self.available:
            return {}
        keys, _ts = self._load()
        if self._migrate_legacy(keys):
            self._save(keys)
        elif keys and self.primary is not None and not (self.primary / STORE_NAME).is_file():
            self._save(keys)
        return dict(keys)

    def _save(self, keys: dict[str, str]) -> None:
        doc = {"version": 1, "updated": int(time.time()), "keys": {k: v for k, v in sorted(keys.items())}}
        wrote = False
        for path in self._paths():
            try:
                _write_json(path, doc)
                wrote = True
            except OSError:
                continue
        if not wrote:
            raise OSError("keystore_write_failed")

    def get(self, pid: str) -> str:
        return self.keys().get(pid, "")

    def set(self, pid: str, value: str) -> dict:
        if not self.available:
            return {"ok": False, "error": "locked", "message": "Unlock the vault to save keys."}
        if pid not in PROVIDERS:
            return {"ok": False, "error": "unknown_provider"}
        keys = self.keys()
        if not str(value or "").strip():
            keys.pop(pid, None)
            action = "cleared"
        else:
            ok, why = validate(pid, value)
            if not ok:
                return {"ok": False, "error": "invalid_key", "message": why}
            keys[pid] = clean_secret(value)
            action = "saved"
        try:
            self._save(keys)
        except OSError:
            return {"ok": False, "error": "write_failed"}
        return {"ok": True, "id": pid, "action": action, "set": pid in keys}

    def status(self) -> list[dict]:
        """Per-provider state with masked values (only call behind the passphrase gate)."""
        keys = self.keys()
        rows = []
        for pid, p in PROVIDERS.items():
            rows.append(
                {
                    "id": pid,
                    "label": p["label"],
                    "kind": p["kind"],
                    "hint": p.get("hint", ""),
                    "set": pid in keys,
                    "masked": mask(keys.get(pid, "")),
                }
            )
        return rows

    def is_set(self, pid: str) -> bool:
        return bool(self.get(pid))


def store_for(settings_secrets: Path | None, vault_settings: Path | None) -> KeyStore:
    mirror = (vault_settings / "secrets") if vault_settings is not None else None
    legacy = (vault_settings,) if vault_settings is not None else ()
    return KeyStore(settings_secrets, mirror, legacy)


def hf_env(store: KeyStore) -> dict[str, str]:
    """Env names Hugging Face / NInfer / curl wrappers honour (empty if no token)."""
    tok = store.get(HF_ID)
    if not tok:
        return {}
    return {name: tok for name in PROVIDERS[HF_ID]["env"]}


def env_for_agent(keys: dict[str, str], mode: str) -> dict[str, str]:
    """Env vars to push into Agent Zero's .env.

    Hosted-model keys only in Public; tool tokens (GitHub, search) otherwise.
    The Hugging Face token is never pushed into A0 (downloads use it directly).
    """
    out: dict[str, str] = {}
    public = str(mode or "").strip().lower() == "public"
    for pid, val in keys.items():
        p = PROVIDERS.get(pid)
        if not p or not val:
            continue
        if p["kind"] == "llm":
            if not public:
                continue
        elif not p.get("a0"):
            continue
        for name in p["env"]:
            out[name] = val
    return out


def all_agent_env_names() -> list[str]:
    names: list[str] = []
    for p in PROVIDERS.values():
        if p["kind"] == "llm" or p.get("a0"):
            names.extend(p["env"])
    return names
