"""PLE / n-gram companion tables for flagged models (catalog-driven).

Mirrors mmproj: known models get a needs_ple flag + downloadable companion.
Unflagged models keep opportunistic find_ngram_ple behavior (no badge, no refuse).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# Built-in fallbacks when catalog.toml has no [[ple]] rows yet (same known cases).
_BUILTIN_PLE: list[dict[str, Any]] = [
    {
        "id": "qwen4-35b-a3b-ngram-bf16",
        "family": "qwen4-35b-a3b",
        "match": ["gsq-rco", "gsq", "iq3_s", "iq3_xxs", "iq2_s", "q2_k_xl"],
        "engine": "llama.cpp",
        "ple_repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
        "ple_file": "ngram/Qwen4-35B-A3B-ngram-BF16.gguf",
        "ple_bytes": 40_960_917_504,
        "approx_size_gb": 38.2,
        "notes": "N-gram / PLE table for Qwen4 GSQ-RCO GGUFs (llama.cpp --ple).",
    },
    {
        "id": "qwen4-35b-a3b-strata-ple-q8",
        "family": "qwen4-35b-a3b",
        "match": ["compact.strata", "compact", "qwen4-35b-a3b-strata", "strata"],
        "engine": "strata",
        "ple_repo": "strata-engine/Qwen4-35B-A3B-Strata",
        "ple_file": "Qwen4-35B-A3B-PLE-Q8_0.gguf",
        "ple_bytes": 21_700_000_000,
        "approx_size_gb": 20.2,
        "notes": "PLE companion for Strata Compact Qwen4-35B-A3B (--gguf-dir).",
    },
]


def _family_key(name: str) -> str:
    base = Path(str(name or "")).name.lower()
    if base.endswith(".gguf"):
        base = base[:-5]
    if base.endswith(".strata"):
        base = base[:-7]
    base = re.sub(r"-\d{5}-of-\d{5}$", "", base)
    for _ in range(6):
        nxt = re.sub(
            r"-(gsq|rco|iq\d+[a-z0-9_]*|q\d+_?[a-z0-9_]*|bf16|f16|f32|fp16|fp32|gguf|strata|compact)$",
            "",
            base,
        )
        if nxt == base:
            break
        base = nxt
    parts = [p for p in base.split("-") if p]
    if len(parts) >= 3:
        return "-".join(parts[:3])
    return base


def parse_ple_catalog(catalog_text: str = "", *, catalog_path: str | Path = "") -> list[dict[str, Any]]:
    """Parse ``[[ple]]`` blocks from catalog.toml (or return builtins)."""
    text = catalog_text or ""
    if not text and catalog_path:
        try:
            text = Path(catalog_path).read_text(encoding="utf-8")
        except OSError:
            text = ""
    rows: list[dict[str, Any]] = []
    if text and "[[ple]]" in text:
        for b in re.split(r"\n\[\[ple\]\]\n", text)[1:]:

            def g(key: str, default: str = "") -> str:
                m = re.search(rf"^{key}\s*=\s*(.+)$", b, re.M)
                if not m:
                    return default
                return m.group(1).strip().strip('"')

            def glist(key: str) -> list[str]:
                lm = re.search(rf"^{key}\s*=\s*\[(.*?)\]", b, re.M | re.S)
                return re.findall(r'"([^"]*)"', lm.group(1)) if lm else []

            pid = g("id")
            if not pid:
                continue
            try:
                nbytes = int(g("ple_bytes", "0") or 0)
            except ValueError:
                nbytes = 0
            try:
                size_gb = float(g("approx_size_gb", "0") or 0)
            except ValueError:
                size_gb = 0.0
            if nbytes <= 0 and size_gb > 0:
                nbytes = int(size_gb * (1024**3))
            rows.append(
                {
                    "id": pid,
                    "family": g("family").lower(),
                    "match": [x.lower() for x in glist("match")],
                    "engine": g("engine", "any").lower() or "any",
                    "ple_repo": g("ple_repo"),
                    "ple_file": g("ple_file"),
                    "ple_bytes": nbytes,
                    "approx_size_gb": size_gb or (round(nbytes / (1024**3), 1) if nbytes else 0),
                    "notes": g("notes"),
                }
            )
    return rows or [dict(x) for x in _BUILTIN_PLE]


def _blob(m: dict[str, Any]) -> str:
    parts = [
        str(m.get("id") or ""),
        str(m.get("name") or ""),
        str(m.get("path") or m.get("local_path") or ""),
        str(m.get("family") or m.get("strata_family") or ""),
        str(m.get("model") or m.get("strata_model") or ""),
        str(m.get("format") or ""),
        str(m.get("engine") or ""),
        str(m.get("source") or ""),
        " ".join(str(x) for x in (m.get("hf_files") or [])),
    ]
    return " ".join(parts).lower()


def _engine_of(m: dict[str, Any]) -> str:
    eng = str(m.get("engine") or "").strip().lower()
    fmt = str(m.get("format") or "").strip().lower()
    src = str(m.get("source") or "").strip().lower()
    if eng == "strata" or fmt == "strata" or src == "strata":
        return "strata"
    if eng in ("ninfer-all", "ninfer") or fmt == "ninfer" or src == "ninfer":
        return "ninfer"
    return "llama.cpp"


def match_ple_companion(
    m: dict[str, Any],
    companions: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Return the catalog PLE row for this model, or None when unflagged."""
    comps = companions if companions is not None else parse_ple_catalog()
    blob = _blob(m)
    path_name = Path(str(m.get("path") or m.get("local_path") or "")).name
    fam = _family_key(str(m.get("name") or m.get("id") or path_name))
    eng = _engine_of(m)

    # Explicit catalog fields only when they already look like a real companion
    # (repo + file), and still pass family/engine sanity — never trust a leaked
    # needs_ple alone (parse_catalog used to pull [[ple]] into the last model).
    file_name = str(m.get("ple_file") or "").strip()
    repo = str(m.get("ple_repo") or "").strip()
    explicit = bool(m.get("needs_ple")) and bool(file_name) and bool(repo) and "/" in repo
    if explicit:
        # Re-validate against companion list / family so qwen3.5 ≠ qwen4-35b.
        ok_family = False
        for c in comps:
            c_fam = str(c.get("family") or "").lower()
            if c_fam and (c_fam == fam or c_fam in fam or c_fam in blob or fam.startswith(c_fam)):
                if str(c.get("ple_file") or "") == file_name or str(c.get("ple_repo") or "") == repo:
                    ok_family = True
                    break
        if ok_family or any(
            t and t in blob
            for c in comps
            for t in (c.get("match") or [])
            if str(c.get("ple_file") or "") == file_name and len(str(t)) >= 6
        ):
            try:
                nbytes = int(m.get("ple_bytes") or 0)
            except (TypeError, ValueError):
                nbytes = 0
            try:
                size_gb = float(m.get("ple_approx_size_gb") or 0)
            except (TypeError, ValueError):
                size_gb = 0.0
            if nbytes <= 0 and size_gb > 0:
                nbytes = int(size_gb * (1024**3))
            if size_gb <= 0 and nbytes > 0:
                size_gb = round(nbytes / (1024**3), 1)
            return {
                "id": str(m.get("ple_id") or m.get("id") or "") + ":ple",
                "family": str(m.get("ple_family") or fam),
                "match": [],
                "engine": eng,
                "ple_repo": repo,
                "ple_file": file_name,
                "ple_bytes": nbytes,
                "approx_size_gb": size_gb,
                "notes": str(m.get("ple_notes") or ""),
            }

    best: tuple[int, dict[str, Any]] | None = None
    for c in comps:
        c_eng = str(c.get("engine") or "any").lower()
        if c_eng not in ("any", "", eng):
            # Allow strata Compact match even when engine not yet set on local .strata.
            if not (c_eng == "strata" and (".strata" in blob or "compact.strata" in blob)):
                if not (c_eng == "llama.cpp" and eng == "llama.cpp"):
                    continue
        c_fam = str(c.get("family") or "").lower()
        score = 0
        family_hit = bool(c_fam and (c_fam == fam or c_fam in fam or fam.startswith(c_fam) or c_fam in blob))
        if family_hit:
            score += 50
        token_hits = 0
        for tok in c.get("match") or []:
            t = str(tok).lower()
            if t and t in blob:
                token_hits += 1
                score += 25 if len(t) >= 6 else 8
        # Require family + at least one match token (or a very specific long token alone).
        strong = any(
            str(t).lower() in blob for t in (c.get("match") or []) if len(str(t)) >= 10
        )
        if not family_hit and not strong:
            continue
        if family_hit and token_hits < 1 and not strong:
            continue
        if best is None or score > best[0]:
            best = (score, c)
    return dict(best[1]) if best else None


def find_ple_on_disk(model_path: str | Path, companion: dict[str, Any] | None = None) -> str:
    """Return path to an installed PLE/ngram next to the model, or ''."""
    try:
        model = Path(model_path).resolve()
    except OSError:
        model = Path(model_path)
    if not model.is_file():
        # Still search parent if path points at a missing expected file.
        parent = model.parent if str(model_path) else Path()
    else:
        parent = model.parent

    want_name = Path(str((companion or {}).get("ple_file") or "")).name.lower()
    # Prefer llama helper when available (family match + ngram/).
    try:
        from stickllm_llama_launch import find_ngram_ple as _find

        found = _find(model if model.is_file() else parent / "dummy.gguf")
        if found and Path(found).is_file():
            if not want_name or Path(found).name.lower() == want_name or "ngram" in Path(found).name.lower() or "ple" in Path(found).name.lower():
                return found
    except Exception:
        pass

    cands: list[Path] = []
    try:
        ngram_dir = parent / "ngram"
        if ngram_dir.is_dir():
            cands.extend(sorted(ngram_dir.glob("*.gguf")))
        cands.extend(sorted(parent.glob("*ngram*.gguf")))
        cands.extend(sorted(parent.glob("*ple*.gguf")))
        if want_name:
            direct = parent / Path(str(companion.get("ple_file"))).name
            if direct.is_file():
                cands.insert(0, direct)
    except OSError:
        return ""

    for cand in cands:
        try:
            if not cand.is_file() or cand.resolve() == model.resolve():
                continue
            if cand.stat().st_size < 1_000_000:
                continue
        except OSError:
            continue
        low = cand.name.lower()
        if want_name and low == want_name:
            return str(cand)
        if "ngram" in low or re.search(r"(^|[^a-z0-9])ple([^a-z0-9]|$)", low):
            if not want_name or want_name in low or _family_key(cand.name) == _family_key(model.name):
                return str(cand)
    return ""


def ple_ready(model_path: str | Path, companion: dict[str, Any] | None) -> bool:
    path = find_ple_on_disk(model_path, companion)
    if not path:
        return False
    try:
        size = Path(path).stat().st_size
    except OSError:
        return False
    need = int((companion or {}).get("ple_bytes") or 0)
    if need > 0:
        return size >= int(need * 0.98)
    return size >= 1_000_000


def missing_ple_message(companion: dict[str, Any] | None) -> str:
    c = companion or {}
    try:
        gb = float(c.get("approx_size_gb") or 0)
    except (TypeError, ValueError):
        gb = 0.0
    if gb <= 0:
        try:
            gb = int(c.get("ple_bytes") or 0) / (1024**3)
        except (TypeError, ValueError):
            gb = 0.0
    size = f"~{gb:.0f} GB " if gb >= 1 else ""
    name = Path(str(c.get("ple_file") or "PLE")).name
    return (
        f"This model needs its {size}PLE file ({name}) for speculative decoding. "
        "Tap the PLE badge next to the model to download it first."
    )


def enrich_model_ple_fields(
    m: dict[str, Any],
    *,
    companions: list[dict[str, Any]] | None = None,
    model_path: str = "",
) -> dict[str, Any]:
    """Attach needs_ple / ple_* / ple_ready onto a models-page row."""
    path = str(model_path or m.get("path") or m.get("local_path") or "").strip()
    comp = match_ple_companion(m, companions)
    if not comp:
        m.setdefault("needs_ple", False)
        m.setdefault("ple_ready", False)
        m.setdefault("ple", "")
        return m
    ready_path = find_ple_on_disk(path, comp) if path else ""
    ready = bool(ready_path) and ple_ready(path, comp) if path else False
    size_gb = float(comp.get("approx_size_gb") or 0) or round(int(comp.get("ple_bytes") or 0) / (1024**3), 1)
    m.update(
        {
            "needs_ple": True,
            "ple_id": str(comp.get("id") or ""),
            "ple_family": str(comp.get("family") or ""),
            "ple_repo": str(comp.get("ple_repo") or ""),
            "ple_file": str(comp.get("ple_file") or ""),
            "ple_bytes": int(comp.get("ple_bytes") or 0),
            "ple_approx_size_gb": size_gb,
            "ple_notes": str(comp.get("notes") or ""),
            "ple": ready_path,
            "ple_ready": ready,
            "ple_missing_message": missing_ple_message(comp) if not ready else "",
        }
    )
    return m
