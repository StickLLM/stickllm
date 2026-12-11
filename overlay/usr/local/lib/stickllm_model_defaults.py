"""Per-model load defaults for the model config card (v0.8.25 item 27).

Rows live in /opt/stickllm/model-defaults.toml and are chosen by model name, GPU backend
and VRAM. Returned settings use the card's own field names and still go through the
card's validation (clean_load_settings) before they are saved.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

DEFAULTS_PATH = Path("/opt/stickllm/model-defaults.toml")


def load_table(path: Path | str = DEFAULTS_PATH) -> dict[str, Any]:
    try:
        import tomllib
    except ImportError:  # Python < 3.11
        return {}
    try:
        with open(path, "rb") as f:
            doc = tomllib.load(f)
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _matches(entry: dict, name: str, backend: str, vram_mib: int) -> bool:
    pat = str(entry.get("match") or "").strip().lower()
    if not pat or pat not in name.lower():
        return False
    want_backend = str(entry.get("backend") or "").strip().lower()
    if want_backend and want_backend != backend:
        return False
    vmax = entry.get("vram_max_mib")
    if vmax is not None and not (0 < vram_mib <= int(vmax)):
        return False
    vmin = entry.get("vram_min_mib")
    if vmin is not None and vram_mib < int(vmin):
        return False
    return True


def pick_defaults(name: str, *, backend: str, vram_mib: int, is_moe: bool,
                  table: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Return {name, settings, measured, kind} for this model on this GPU, or None."""
    doc = load_table() if table is None else table
    backend = str(backend or "").strip().lower()
    vram_mib = int(vram_mib or 0)
    for row in doc.get("row") or []:
        if isinstance(row, dict) and _matches(row, name, backend, vram_mib):
            settings = dict(row.get("settings") or {})
            if not is_moe:
                for k in ("moe_cache", "moe_cache_mib", "moe_cache_cpu_share"):
                    settings.pop(k, None)
            return {"name": str(row.get("name") or "Model defaults"), "settings": settings,
                    "measured": str(row.get("measured") or ""), "kind": "row"}
    if not is_moe:
        return None
    for sc in doc.get("scale") or []:
        if not isinstance(sc, dict) or not _matches({"match": sc.get("match")}, name, backend, vram_mib):
            continue
        reserve = int(sc.get("reserve_mib") or 800)
        ref_vram = int(sc.get("ref_vram_mib") or 0)
        ref_cache = int(sc.get("ref_cache_mib") or 0)
        if vram_mib < int(sc.get("min_vram_mib") or 0) or ref_vram <= reserve or ref_cache <= 0:
            return {"name": "Model defaults", "settings": {"ngl_mode": "auto", "moe_cache": False},
                    "measured": "", "kind": "fit"}
        mib = int(round(ref_cache * (vram_mib - reserve) / (ref_vram - reserve) / 50.0)) * 50
        settings = dict(sc.get("settings") or {})
        settings["moe_cache_mib"] = max(256, mib)
        return {"name": str(sc.get("name") or "Model defaults"), "settings": settings,
                "measured": "", "kind": "scale"}
    return None
