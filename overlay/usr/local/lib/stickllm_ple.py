"""PLE / n-gram companion tables for flagged models (catalog-driven).

Mirrors mmproj: known models get a needs_ple flag + downloadable companion.
Unflagged models keep opportunistic find_ngram_ple behavior (no badge, no refuse).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# stickllm-download-model only accepts these dest prefixes (ISS-070/089).
_ALLOWED_DEST_PREFIXES = (
    "/mnt/",
    "/var/lib/stickllm/",
    "/tmp/stickllm/model-stage",
    "/dev/shm/stickllm-model-stage",
    "/run/stickllm/model-stage",
)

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
        "mtp_repo": "strata-engine/Qwen4-35B-A3B-Strata",
        "mtp_file": "Qwen4-35B-A3B-MTP.strata",
        "mtp_bytes": 375_226_368,
        "approx_mtp_size_gb": 0.35,
        "notes": "PLE + MTP draft layer for Strata Compact (--gguf-dir + Drafting→MTP).",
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
            try:
                mtp_bytes = int(g("mtp_bytes", "0") or 0)
            except ValueError:
                mtp_bytes = 0
            try:
                mtp_gb = float(g("approx_mtp_size_gb", "0") or 0)
            except ValueError:
                mtp_gb = 0.0
            if mtp_bytes <= 0 and mtp_gb > 0:
                mtp_bytes = int(mtp_gb * (1024**3))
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
                    "mtp_repo": g("mtp_repo"),
                    "mtp_file": g("mtp_file"),
                    "mtp_bytes": mtp_bytes,
                    "approx_mtp_size_gb": mtp_gb
                    or (round(mtp_bytes / (1024**3), 2) if mtp_bytes else 0),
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


def path_allowed_for_download(path: str | Path) -> bool:
    """True when stickllm-download-model will accept this dest."""
    try:
        text = str(Path(path)).replace("\\", "/")
    except Exception:
        text = str(path or "").replace("\\", "/")
    if not text:
        return False
    for prefix in _ALLOWED_DEST_PREFIXES:
        if text == prefix.rstrip("/") or text.startswith(prefix):
            return True
    return False


def _arg_value(args: list[Any] | None, flag: str) -> str:
    if not args:
        return ""
    for i, raw in enumerate(args):
        if str(raw) == flag and i + 1 < len(args):
            return str(args[i + 1] or "").strip()
    return ""


def resolve_ple_anchor(model_path: str | Path) -> dict[str, str]:
    """Map a UI/catalog path to real weights + preferred PLE land dir.

    Strata custom rows expose ``configPath`` under ``/root/.local/share/strata/install``
    (a JSON launch config). PLE must land beside the ``.strata`` / GGUF weights on the
    data location (``/mnt/...``), never next to that root JSON.
    """
    raw = str(model_path or "").strip()
    out = {
        "config_path": "",
        "weights_path": "",
        "weights_dir": "",
        "ple_hint": "",
        "dest_dir": "",
    }
    if not raw:
        return out
    try:
        path = Path(raw).resolve()
    except OSError:
        path = Path(raw)
    suffix = path.suffix.lower()
    if suffix in (".strata", ".gguf", ".ninfer"):
        out["weights_path"] = str(path)
        out["weights_dir"] = str(path.parent)
        if path_allowed_for_download(path.parent):
            out["dest_dir"] = str(path.parent)
        return out

    if suffix == ".json" and path.is_file():
        out["config_path"] = str(path)
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            doc = {}
        if isinstance(doc, dict):
            weights = (
                str(doc.get("custom_source") or "").strip()
                or _arg_value(doc.get("args_written"), "--model")
                or _arg_value(doc.get("args"), "--model")
            )
            ple_hint = _arg_value(doc.get("args_written"), "--ple-gguf") or _arg_value(
                doc.get("args"), "--ple-gguf"
            )
            if weights:
                try:
                    wp = Path(weights).resolve()
                except OSError:
                    wp = Path(weights)
                out["weights_path"] = str(wp)
                out["weights_dir"] = str(wp.parent)
                if path_allowed_for_download(wp.parent):
                    out["dest_dir"] = str(wp.parent)
            if ple_hint:
                try:
                    pp = Path(ple_hint).resolve()
                except OSError:
                    pp = Path(ple_hint)
                out["ple_hint"] = str(pp)
                if not out["dest_dir"] and path_allowed_for_download(pp.parent):
                    out["dest_dir"] = str(pp.parent)
                    out["weights_dir"] = out["weights_dir"] or str(pp.parent)
        return out

    # Directory or unknown file: only usable as dest when already allowed.
    parent = path if path.is_dir() else path.parent
    out["weights_dir"] = str(parent) if str(parent) not in (".", "") else ""
    if out["weights_dir"] and path_allowed_for_download(out["weights_dir"]):
        out["dest_dir"] = out["weights_dir"]
    return out


def find_ple_on_disk(model_path: str | Path, companion: dict[str, Any] | None = None) -> str:
    """Return path to an installed PLE/ngram next to the model, or ''."""
    anchor = resolve_ple_anchor(model_path)
    try:
        model = Path(model_path).resolve()
    except OSError:
        model = Path(model_path)

    want_name = Path(str((companion or {}).get("ple_file") or "")).name.lower()
    # Explicit --ple-gguf from Strata launch JSON wins when present and large enough.
    hint = str(anchor.get("ple_hint") or "").strip()
    if hint:
        try:
            hp = Path(hint)
            if hp.is_file() and hp.stat().st_size >= 1_000_000:
                if not want_name or hp.name.lower() == want_name:
                    return str(hp)
        except OSError:
            pass

    parents: list[Path] = []
    for key in ("weights_dir", "dest_dir"):
        raw = str(anchor.get(key) or "").strip()
        if raw:
            parents.append(Path(raw))
    if model.is_file():
        parents.append(model.parent)
    elif str(model_path):
        parents.append(model.parent)

    # Prefer llama helper when available (family match + ngram/).
    try:
        from stickllm_llama_launch import find_ngram_ple as _find

        probe = Path(anchor["weights_path"]) if anchor.get("weights_path") else model
        if not probe.is_file():
            probe = (parents[0] / "dummy.gguf") if parents else (model.parent / "dummy.gguf")
        found = _find(probe if probe.suffix.lower() == ".gguf" else parents[0] / "dummy.gguf")
        if found and Path(found).is_file():
            if (
                not want_name
                or Path(found).name.lower() == want_name
                or "ngram" in Path(found).name.lower()
                or "ple" in Path(found).name.lower()
            ):
                return found
    except Exception:
        pass

    seen: set[str] = set()
    cands: list[Path] = []
    try:
        for parent in parents:
            key = str(parent)
            if not key or key in seen:
                continue
            seen.add(key)
            ngram_dir = parent / "ngram"
            if ngram_dir.is_dir():
                cands.extend(sorted(ngram_dir.glob("*.gguf")))
            cands.extend(sorted(parent.glob("*ngram*.gguf")))
            cands.extend(sorted(parent.glob("*ple*.gguf")))
            if want_name and companion is not None:
                direct = parent / Path(str(companion.get("ple_file"))).name
                if direct.is_file():
                    cands.insert(0, direct)
    except OSError:
        return ""

    weights_name = Path(anchor.get("weights_path") or model).name
    for cand in cands:
        try:
            if not cand.is_file():
                continue
            if model.is_file() and cand.resolve() == model.resolve():
                continue
            if cand.stat().st_size < 1_000_000:
                continue
        except OSError:
            continue
        low = cand.name.lower()
        if want_name and low == want_name:
            return str(cand)
        if "ngram" in low or re.search(r"(^|[^a-z0-9])ple([^a-z0-9]|$)", low):
            if not want_name or want_name in low or _family_key(cand.name) == _family_key(weights_name):
                return str(cand)
    return ""


# Strata MTP draft layer is ~0.35–0.4 GB; refuse tiny stubs / partials.
_MTP_MIN_BYTES = 50_000_000


def find_mtp_on_disk(model_path: str | Path) -> str:
    """Return path to a Strata MTP.strata draft layer beside the model weights, or ''."""
    anchor = resolve_ple_anchor(model_path)
    parents: list[Path] = []
    for key in ("weights_dir", "dest_dir"):
        raw = str(anchor.get(key) or "").strip()
        if raw:
            parents.append(Path(raw))
    try:
        model = Path(model_path).resolve()
    except OSError:
        model = Path(model_path)
    if model.is_file():
        parents.append(model.parent)
    elif str(model_path):
        parents.append(model.parent)

    seen: set[str] = set()
    for parent in parents:
        key = str(parent)
        if not key or key in seen:
            continue
        seen.add(key)
        try:
            if not parent.is_dir():
                continue
            # Prefer canonical Qwen4 name, then any *MTP*.strata.
            preferred = sorted(parent.glob("*MTP*.strata")) + sorted(parent.glob("*mtp*.strata"))
            for cand in preferred:
                try:
                    if cand.is_file() and cand.stat().st_size >= _MTP_MIN_BYTES:
                        return str(cand)
                except OSError:
                    continue
        except OSError:
            continue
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


def companion_has_mtp(companion: dict[str, Any] | None) -> bool:
    """True when this catalog PLE row also ships a separate Strata MTP.strata draft layer.

    llama.cpp GSQ ngram uses the same PLE file for draft-MTP — no separate companion.
    """
    c = companion or {}
    return bool(str(c.get("mtp_file") or "").strip()) and int(c.get("mtp_bytes") or 0) > 0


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
        m.setdefault("needs_mtp", False)
        m.setdefault("mtp_ready", False)
        m.setdefault("mtp", "")
        return m
    ready_path = find_ple_on_disk(path, comp) if path else ""
    ready = bool(ready_path) and ple_ready(path, comp) if path else False
    size_gb = float(comp.get("approx_size_gb") or 0) or round(int(comp.get("ple_bytes") or 0) / (1024**3), 1)
    mtp_path = find_mtp_on_disk(path) if path and companion_has_mtp(comp) else ""
    mtp_ready = bool(mtp_path)
    mtp_bytes = int(comp.get("mtp_bytes") or 0) if companion_has_mtp(comp) else 0
    mtp_gb = float(comp.get("approx_mtp_size_gb") or 0) or (
        round(mtp_bytes / (1024**3), 2) if mtp_bytes else 0
    )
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
            "needs_mtp": companion_has_mtp(comp),
            "mtp_repo": str(comp.get("mtp_repo") or comp.get("ple_repo") or "") if companion_has_mtp(comp) else "",
            "mtp_file": str(comp.get("mtp_file") or "") if companion_has_mtp(comp) else "",
            "mtp_bytes": mtp_bytes,
            "mtp_approx_size_gb": mtp_gb if companion_has_mtp(comp) else 0,
            "mtp": mtp_path,
            "mtp_ready": mtp_ready,
        }
    )
    return m
