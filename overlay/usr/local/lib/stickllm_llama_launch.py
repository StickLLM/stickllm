"""llama-server argv builder, load-failure retry ladder, and offload mode labels.

Dual path (no network):
  * Binary whose ``--help`` lists ``--fit`` → omit fixed ``-ngl``, pass ``--fit on``
    (llama.cpp offloads what fits in VRAM; rest stays in RAM).
  * Binary without ``--fit`` → planner ``-ngl`` / ``--n-cpu-moe`` (StickLLM plan_gpu_fit).

Stock 0.8.17 ISO on lab stick 10.0.0.165 ships ``/opt/stickllm/bin/llama-server*``
(not an Experimental update): CUDA reports build 12617 / 44c20b1 and **does** list
``--fit``; Vulkan/CPU wrappers report odd ``build 1`` tags but also list ``--fit``.
Do not trust the version tag alone for Vulkan — probe ``--help``.
No network calls.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Tag heuristic only (Vulkan wrappers may report build 1). Prefer probe_binary_supports_fit.
FIT_MIN_BUILD = 12617
# Recovery floor only (product Activate floor stays 32K). Halve -c down to this.
LOAD_CTX_RETRY_FLOOR = 8192
MODE_FULL = "full GPU"
MODE_PARTIAL = "partial GPU"
MODE_CPU = "CPU"
_FIT_HELP_RE = re.compile(r"(?m)^\s*-fit,?\s+--fit\b|^\s*--fit\s")
_FIT_PROBE_CACHE: dict[str, bool] = {}


def parse_llama_build(tag: str | int | None) -> int:
    """'b12617' / '12617' / 12617 -> 12617; unknown -> 0."""
    if tag is None:
        return 0
    if isinstance(tag, int):
        return max(0, tag)
    s = str(tag).strip().lower()
    if s.startswith("b"):
        s = s[1:]
    digits = "".join(ch for ch in s if ch.isdigit())
    try:
        return int(digits) if digits else 0
    except ValueError:
        return 0


def supports_fit(tag: str | int | None) -> bool:
    """Tag-only heuristic. Prefer ``probe_binary_supports_fit`` / ``help_lists_fit``."""
    return parse_llama_build(tag) >= FIT_MIN_BUILD


def help_lists_fit(help_text: str) -> bool:
    """True when llama-server -h / --help documents ``--fit``."""
    return bool(_FIT_HELP_RE.search(help_text or ""))


def probe_binary_supports_fit(
    binary: str | Path,
    *,
    env: dict[str, str] | None = None,
    timeout: float = 12.0,
) -> bool:
    """Run ``binary -h`` and look for ``--fit``. Cached by absolute path + mtime."""
    path = Path(binary)
    try:
        key = f"{path.resolve()}|{path.stat().st_mtime_ns}"
    except OSError:
        key = str(path)
    if key in _FIT_PROBE_CACHE:
        return _FIT_PROBE_CACHE[key]
    if not path.is_file():
        _FIT_PROBE_CACHE[key] = False
        return False
    try:
        proc = subprocess.run(
            [str(path), "-h"],
            capture_output=True,
            text=True,
            timeout=max(3.0, float(timeout)),
            env=env,
            check=False,
        )
        text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    except (OSError, subprocess.SubprocessError):
        text = ""
    ok = help_lists_fit(text)
    _FIT_PROBE_CACHE[key] = ok
    return ok


def resolve_use_fit(
    *,
    prefer_fit: bool = True,
    fit_supported: bool | None = None,
    llama_tag: str | int | None = None,
    force_cpu: bool = False,
) -> bool:
    """Whether argv should use ``--fit on`` (True) or planner ``-ngl`` (False)."""
    if force_cpu or not prefer_fit:
        return False
    if fit_supported is not None:
        return bool(fit_supported)
    return supports_fit(llama_tag)


_SPLIT_RE = re.compile(r"^(?P<stem>.+)-(?P<idx>\d{5})-of-(?P<total>\d{5})\.gguf$", re.I)
_NGRAM_NAME_RE = re.compile(r"(^|[^a-z0-9])(ngram|ple)([^a-z0-9]|$)", re.I)
# GGUF metadata hints that a file is a side-table / shard, not a main model.
_PLE_META_MARKERS = (
    "ngram",
    "ple",
    "side table",
    "sidetable",
    "shard table",
    "prefix lookup",
)


def model_family_prefix(name: str) -> str:
    """Shared family stem for matching a main GGUF to its n-gram table.

    ``Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf`` → ``qwen4-35b-a3b``.
    """
    base = Path(str(name or "")).name
    low = base.lower()
    if low.endswith(".gguf"):
        low = low[:-5]
    low = re.sub(r"-\d{5}-of-\d{5}$", "", low)
    # Drop trailing quant / dtype tokens (repeat for -GSQ-RCO-IQ3_S style).
    for _ in range(6):
        nxt = re.sub(
            r"-(gsq|rco|iq\d+[a-z0-9_]*|q\d+_?[a-z0-9_]*|bf16|f16|f32|fp16|fp32|gguf)$",
            "",
            low,
        )
        if nxt == low:
            break
        low = nxt
    # Keep up to three leading family tokens when long (Qwen4-35B-A3B-…).
    parts = [p for p in low.split("-") if p]
    if len(parts) >= 3:
        return "-".join(parts[:3])
    return low


def is_ngram_ple_table(
    path_or_name: str | Path = "",
    meta: dict | None = None,
) -> bool:
    """True when a GGUF is an n-gram / PLE side-table, not a loadable main model."""
    raw = str(path_or_name or "")
    name = Path(raw.replace("\\", "/")).name
    low = name.lower()
    if "ngram" in low or _NGRAM_NAME_RE.search(low):
        return True
    # Path segment …/ngram/foo.gguf
    parts = [p for p in raw.replace("\\", "/").split("/") if p]
    if any(p.lower() == "ngram" for p in parts[:-1]):
        return True
    if isinstance(meta, dict):
        # Main weight GGUFs (e.g. Qwen4 IQ3_S) often carry ``*.ple.*`` /
        # ``*.ngram_*`` hyperparameters for the companion table. Those keys
        # must not mark the main file as a side-table.
        gtype = str(meta.get("general.type") or "").strip().lower()
        if gtype in ("model", "full", "weights"):
            return False
        blob = " ".join(
            str(meta.get(k) or "")
            for k in (
                "general.name",
                "general.basename",
                "general.description",
                "general.type",
                "tokenizer.ggml.model",
            )
        ).lower()
        if any(m in blob for m in _PLE_META_MARKERS):
            return True
        # Side-tables sometimes omit "ngram" from the filename but label
        # themselves via type/description or dedicated keys — only when this
        # file is not already typed as a main model (handled above).
        for k, v in meta.items():
            ks = str(k).lower()
            if ks.startswith("general."):
                continue
            if "ple" in ks or "ngram" in ks or "shard" in ks:
                if str(v).strip():
                    return True
    return False


def find_ngram_ple(model_path: str | Path) -> str:
    """Return path to an n-gram / PLE GGUF next to the model, or "".

    Looks in ``<model_dir>/ngram/*.gguf`` first, then ``<model_dir>/*ngram*.gguf``.
    Prefers a table whose name shares the model-family prefix (Qwen4-35B-A3B…).
    Used for Qwen4-style weights that need ``--ple`` (and optional draft-MTP).
    """
    try:
        model = Path(model_path).resolve()
    except OSError:
        model = Path(model_path)
    parent = model.parent
    family = model_family_prefix(model.name)
    candidates: list[Path] = []
    ngram_dir = parent / "ngram"
    if ngram_dir.is_dir():
        try:
            candidates.extend(sorted(ngram_dir.glob("*.gguf")))
        except OSError:
            pass
    try:
        candidates.extend(sorted(parent.glob("*ngram*.gguf")))
        candidates.extend(sorted(parent.glob("*ple*.gguf")))
    except OSError:
        pass
    scored: list[tuple[int, str]] = []
    seen: set[str] = set()
    for cand in candidates:
        try:
            if not cand.is_file() or cand.resolve() == model.resolve():
                continue
            if cand.stat().st_size < 1_000_000:
                continue
        except OSError:
            continue
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        low = cand.name.lower()
        in_ngram_dir = False
        try:
            in_ngram_dir = ngram_dir.is_dir() and ngram_dir.resolve() in cand.resolve().parents
        except OSError:
            in_ngram_dir = "ngram" in [p.lower() for p in cand.parts]
        if not ("ngram" in low or "ple" in low or in_ngram_dir or is_ngram_ple_table(cand)):
            continue
        score = 0
        if family and family in model_family_prefix(cand.name):
            score += 100
        if family and family in low:
            score += 50
        if in_ngram_dir:
            score += 10
        if "ngram" in low:
            score += 5
        scored.append((score, key))
    if not scored:
        return ""
    scored.sort(key=lambda t: (-t[0], t[1]))
    return scored[0][1]


def gguf_split_status(model_path: str | Path) -> dict[str, Any]:
    """Describe a ``-00001-of-00002`` split set and whether a PLE table covers a gap.

    A Qwen4 IQ3_S named ``…-00001-of-00002`` with no ``-00002`` but a matching
    n-gram table loads with ``--ple`` — do not report a missing split.
    """
    try:
        path = Path(model_path).resolve()
    except OSError:
        path = Path(model_path)
    name = path.name
    m = _SPLIT_RE.match(name)
    if not m:
        return {
            "split": False,
            "complete": True,
            "missing": [],
            "present": [str(path)] if path.is_file() else [],
            "ple": "",
            "ple_covers_missing": False,
            "ok": path.is_file(),
        }
    total = int(m.group("total"))
    stem = m.group("stem")
    present: list[str] = []
    missing: list[str] = []
    for i in range(1, total + 1):
        p = path.parent / f"{stem}-{i:05d}-of-{total:05d}.gguf"
        if p.is_file():
            present.append(str(p))
        else:
            missing.append(p.name)
    ple = find_ngram_ple(path)
    # Missing later shards are OK when a PLE/n-gram table is present (Qwen4 GSQ).
    ple_covers = bool(ple) and bool(missing) and path.is_file()
    complete = not missing
    return {
        "split": True,
        "complete": complete,
        "missing": missing,
        "present": present,
        "ple": ple,
        "ple_covers_missing": ple_covers,
        "ok": complete or ple_covers,
    }


def ngram_draft_mtp_args(ple_path: str) -> list[str]:
    """Extra argv when a PLE / n-gram table is present (Qwen4 desktop recipe)."""
    if not ple_path:
        return []
    return [
        "--ple",
        str(ple_path),
        "--spec-type",
        "draft-mtp",
        "--spec-draft-n-max",
        "3",
    ]


# Settings > Advanced override / model config card: allowlisted flags only
# (no --host / free-text paths except picker-validated --mmproj / --ple).
OVERRIDE_FLAG_SPECS: dict[str, int] = {
    "-ngl": 1,
    "--n-gpu-layers": 1,
    "-c": 1,
    "--ctx-size": 1,
    "-t": 1,
    "--threads": 1,
    "-ctk": 1,
    "--cache-type-k": 1,
    "-ctv": 1,
    "--cache-type-v": 1,
    "--ple": 1,
    "--mmproj": 1,
    "--no-mmproj-offload": 0,
    "--spec-type": 1,
    "--spec-draft-n-max": 1,
    "--flash-attn": 1,
    "--fit": 1,
    "--fit-ctx": 1,
    "--n-cpu-moe": 1,
    "--tensor-split": 1,
    "--parallel": 1,
    "--presence-penalty": 1,
    "--temp": 1,
    "--temperature": 1,
    "--top-k": 1,
    "--top-p": 1,
    "--min-p": 1,
    "--reasoning-budget": 1,
    "--chat-template-kwargs": 1,
    # v0.8.25 item 27: MoE expert cache (RX570-VULKAN-PERF 13.3).
    "-cmoe": 0,
    "--cpu-moe": 0,
    "--moe-cache-mib": 1,
    "--moe-cache-cpu-share": 1,
}
# Flags whose values may be absolute paths (still blocked for --host / shell metachar).
_OVERRIDE_PATH_FLAGS = frozenset({"--ple", "--mmproj"})


def _int_in(lo: int, hi: int):
    def ok(v: str) -> bool:
        try:
            return lo <= int(v) <= hi
        except ValueError:
            return False
    return ok


def _float_in(lo: float, hi: float):
    def ok(v: str) -> bool:
        try:
            return lo <= float(v) <= hi
        except ValueError:
            return False
    return ok


# Numeric flags checked by value (others only get the generic unsafe-value checks).
_OVERRIDE_VALUE_CHECKS = {
    "--moe-cache-mib": (_int_in(0, 262144), "a whole number of MiB (0-262144)"),
    "--moe-cache-cpu-share": (_float_in(0.0, 1.0), "a number from 0 to 1"),
    "--spec-draft-n-max": (_int_in(1, 16), "a whole number 1-16"),
}


def parse_allowlisted_override(text: str) -> dict[str, Any]:
    """Parse an Advanced override box into argv tokens.

    Only allowlisted flags are accepted. Values that look like paths are kept
    for ``--ple``; everything else must be a simple token (no ``--host``).
    Returns ``{ok, argv, error, dropped}``.
    """
    raw = str(text or "").strip()
    if not raw:
        return {"ok": True, "argv": [], "error": "", "dropped": []}
    # Split on whitespace; keep quoted segments together.
    tokens: list[str] = []
    buf = ""
    quote = ""
    for ch in raw.replace("\n", " ").replace("\r", " "):
        if quote:
            if ch == quote:
                quote = ""
            else:
                buf += ch
            continue
        if ch in ("'", '"'):
            quote = ch
            continue
        if ch.isspace():
            if buf:
                tokens.append(buf)
                buf = ""
            continue
        buf += ch
    if buf:
        tokens.append(buf)
    if quote:
        return {"ok": False, "argv": [], "error": "unclosed quote in override", "dropped": []}

    out: list[str] = []
    dropped: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok.startswith("-"):
            dropped.append(tok)
            i += 1
            continue
        # Normalize long/short forms already in the map.
        key = tok
        need = OVERRIDE_FLAG_SPECS.get(key)
        if need is None:
            dropped.append(tok)
            i += 1
            continue
        # Block dangerous values even on allowlisted flags (e.g. --ple /tmp; rm).
        vals: list[str] = []
        for _ in range(need):
            i += 1
            if i >= len(tokens) or tokens[i].startswith("-"):
                return {
                    "ok": False,
                    "argv": [],
                    "error": f"{key} needs a value",
                    "dropped": dropped,
                }
            val = tokens[i]
            if key in _OVERRIDE_PATH_FLAGS and (
                ".." in Path(val).parts or val.startswith("-") or not val
            ):
                return {
                    "ok": False,
                    "argv": [],
                    "error": f"bad value for {key}",
                    "dropped": dropped,
                }
            # --mmproj paths must come from the model-card picker (validated earlier);
            # still reject shell metacharacters and obvious free-text hosts.
            if any(bad in val for bad in (";", "|", "&", "`", "$(", "\n", "://")):
                return {
                    "ok": False,
                    "argv": [],
                    "error": f"unsafe value for {key}",
                    "dropped": dropped,
                }
            if key in ("--host", "--port") or val in ("0.0.0.0", "::"):
                return {
                    "ok": False,
                    "argv": [],
                    "error": f"blocked value for {key}",
                    "dropped": dropped,
                }
            check = _OVERRIDE_VALUE_CHECKS.get(key)
            if check and not check[0](val):
                return {
                    "ok": False,
                    "argv": [],
                    "error": f"{key} must be {check[1]}",
                    "dropped": dropped,
                }
            vals.append(val)
        out.extend([key, *vals])
        i += 1
    if dropped and not out:
        return {
            "ok": False,
            "argv": [],
            "error": "only allowlisted flags are accepted "
            "(-ngl, -c, -t, -ctk/-ctv, --ple, spec decoding, --fit)",
            "dropped": dropped,
        }
    return {"ok": True, "argv": out, "error": "", "dropped": dropped}


def offload_mode_label(
    *,
    fit: str | None = None,
    n_gpu_layers: int | None = None,
    n_layer: int | None = None,
    n_cpu_moe: int | None = None,
    force_cpu: bool = False,
) -> str:
    """Plain-words mode for the kiosk status chip / popover. No jargon."""
    if force_cpu or str(fit or "").lower() == "cpu" or int(n_gpu_layers or 0) <= 0:
        return MODE_CPU
    f = str(fit or "").lower()
    ngl = int(n_gpu_layers or 0)
    n_layer_i = int(n_layer or 0)
    moe = int(n_cpu_moe or 0)
    if f == "full" or (f == "moe" and moe <= 0):
        return MODE_FULL
    if f in ("partial", "moe"):
        return MODE_PARTIAL
    if n_layer_i > 0 and ngl >= n_layer_i + 1 and moe <= 0:
        return MODE_FULL
    if ngl > 0:
        return MODE_PARTIAL
    return MODE_CPU


def initial_load_attempt(
    *,
    ctx: int,
    kv_type: str = "q8_0",
    plan_ngl: int = 0,
    plan_fit: str = "",
    n_cpu_moe: int = 0,
    n_layer: int = 0,
) -> dict[str, Any]:
    """First launch attempt: planner settings, no recovery overrides."""
    return {
        "attempt": 1,
        "stage": "base",
        "ctx": max(256, int(ctx or LOAD_CTX_RETRY_FLOOR)),
        "kv_type": str(kv_type or "q8_0").strip().lower() or "q8_0",
        "ngl": int(plan_ngl or 0),
        "plan_ngl": int(plan_ngl or 0),
        "plan_fit": str(plan_fit or ""),
        "n_cpu_moe": int(n_cpu_moe or 0),
        "n_layer": int(n_layer or 0),
        "force_cpu": False,
        "reason": "initial planner offload",
        "fail_reason": "",
    }


def next_load_attempt(state: dict[str, Any], *, fail_reason: str = "") -> dict[str, Any] | None:
    """Retry ladder after a failed load.

    Order: halve ``-c`` down to 8192 → force q8_0 KV → CPU-only (``-ngl 0``).
    Returns None when the ladder is exhausted.
    """
    cur = dict(state or {})
    reason = str(fail_reason or cur.get("fail_reason") or "load failed").strip()[:220]
    ctx = max(256, int(cur.get("ctx") or LOAD_CTX_RETRY_FLOOR))
    kv = str(cur.get("kv_type") or "f16").strip().lower() or "f16"
    attempt = int(cur.get("attempt") or 1) + 1

    if ctx > LOAD_CTX_RETRY_FLOOR:
        new_ctx = max(LOAD_CTX_RETRY_FLOOR, (ctx // 2 // 1024) * 1024)
        if new_ctx >= ctx:
            new_ctx = LOAD_CTX_RETRY_FLOOR
        out = dict(cur)
        out.update(
            {
                "attempt": attempt,
                "stage": "ctx",
                "ctx": new_ctx,
                "fail_reason": reason,
                "reason": f"halved context {ctx} → {new_ctx} after: {reason}",
            }
        )
        return out

    if kv != "q8_0":
        out = dict(cur)
        out.update(
            {
                "attempt": attempt,
                "stage": "kv",
                "kv_type": "q8_0",
                "fail_reason": reason,
                "reason": f"switched KV {kv} → q8_0 after: {reason}",
            }
        )
        return out

    if not cur.get("force_cpu") and int(cur.get("ngl") or cur.get("plan_ngl") or 0) != 0:
        out = dict(cur)
        out.update(
            {
                "attempt": attempt,
                "stage": "cpu",
                "ngl": 0,
                "n_cpu_moe": 0,
                "force_cpu": True,
                "plan_fit": "cpu",
                "fail_reason": reason,
                "reason": f"CPU-only (-ngl 0) after: {reason}",
            }
        )
        return out

    return None


def build_llama_argv(
    *,
    binary: str,
    model: str,
    host: str = "127.0.0.1",
    port: int = 8080,
    ctx: int = 32768,
    n_gpu_layers: int | None = None,
    threads: int = 4,
    kv_type: str = "q8_0",
    n_cpu_moe: int = 0,
    tensor_split: str = "",
    device: str = "",
    mmproj: str = "",
    parallel: int = 1,
    no_mmap: bool = False,
    mlock: bool = False,
    override_tensor: str = "",
    cache_type_k: str = "",
    cache_type_v: str = "",
    flash_attn: bool | None = None,
    llama_tag: str | int | None = "b12617",
    prefer_fit: bool = True,
    fit_supported: bool | None = None,
    ple: str = "",
    draft_mtp: bool | None = None,
    extra: list[str] | None = None,
) -> list[str]:
    """Build a llama-server argv.

    * ``fit_supported=True`` (or tag heuristic when None): omit ``--n-gpu-layers``,
      pass ``--fit on`` + ``--fit-ctx``.
    * ``fit_supported=False``: planner ``--n-gpu-layers`` / ``--n-cpu-moe``.
    * ``ple``: path to n-gram / PLE GGUF → ``--ple`` (+ draft-MTP unless disabled).
    """
    argv = [
        str(binary),
        "--model",
        str(model),
        "--host",
        str(host),
        "--port",
        str(int(port)),
        "--ctx-size",
        str(max(256, int(ctx))),
        "--threads",
        str(max(1, int(threads))),
    ]
    force_cpu = n_gpu_layers is not None and int(n_gpu_layers) <= 0
    use_fit = resolve_use_fit(
        prefer_fit=prefer_fit,
        fit_supported=fit_supported,
        llama_tag=llama_tag,
        force_cpu=force_cpu,
    )
    if use_fit:
        # Do not pass --n-gpu-layers / --n-cpu-moe / --tensor-split: any of those
        # disables llama_params_fit. Leave allocation to --fit on.
        argv.extend(["--fit", "on"])
        # Keep context from shrinking below our retry floor when fit trims ctx.
        argv.extend(["--fit-ctx", str(LOAD_CTX_RETRY_FLOOR)])
    else:
        ngl = 0 if force_cpu else int(n_gpu_layers if n_gpu_layers is not None else 0)
        argv.extend(["--n-gpu-layers", str(ngl)])
        if int(n_cpu_moe or 0) > 0 and not force_cpu:
            argv.extend(["--n-cpu-moe", str(int(n_cpu_moe))])
    if tensor_split and not force_cpu and not use_fit:
        argv.extend(["--tensor-split", str(tensor_split)])
    if device and not force_cpu:
        argv.extend(["--device", str(device)])
    if mmproj:
        argv.extend(["--mmproj", str(mmproj)])
        # ISS-269: vision encoder on CPU when STICKLLM_NO_MMPROJ_OFFLOAD=1.
        if str(os.environ.get("STICKLLM_NO_MMPROJ_OFFLOAD") or "").strip() in ("1", "true", "yes"):
            argv.append("--no-mmproj-offload")

    ple_path = str(ple or "").strip()
    if not ple_path:
        ple_path = find_ngram_ple(model)
    if ple_path and Path(ple_path).is_file():
        if draft_mtp is False:
            argv.extend(["--ple", ple_path])
        else:
            argv.extend(ngram_draft_mtp_args(ple_path))

    ctk = str(cache_type_k or "").strip()
    ctv = str(cache_type_v or "").strip()
    kv = str(kv_type or "f16").strip().lower() or "f16"
    if ctk or ctv:
        if ctk:
            argv.extend(["--cache-type-k", ctk])
        if ctv:
            argv.extend(["--cache-type-v", ctv])
        use_fa = flash_attn
        if use_fa is None and ctv and ctv not in ("f16", "f32", "bf16"):
            use_fa = True
        if use_fa:
            argv.extend(["--flash-attn", "on"])
    elif kv in ("q8_0", "q4_0"):
        argv.extend(["--cache-type-k", kv, "--cache-type-v", kv, "--flash-attn", "on"])

    par = int(parallel or 1)
    argv.extend(["--parallel", str(max(1, par))])
    if no_mmap:
        argv.append("--no-mmap")
    if mlock:
        argv.append("--mlock")
    if override_tensor:
        argv.extend(["--override-tensor", str(override_tensor)])
    if extra:
        argv.extend(str(x) for x in extra)
    argv.extend(["--jinja", "--metrics"])
    return argv


def mode_from_attempt(attempt: dict[str, Any]) -> str:
    return offload_mode_label(
        fit=str(attempt.get("plan_fit") or ""),
        n_gpu_layers=int(attempt.get("ngl") or 0),
        n_layer=int(attempt.get("n_layer") or 0),
        n_cpu_moe=int(attempt.get("n_cpu_moe") or 0),
        force_cpu=bool(attempt.get("force_cpu")),
    )


def _log(msg: str) -> None:
    print(f"stickllm-llama-start: {msg}", file=sys.stderr, flush=True)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data) + "\n", encoding="utf-8")
        os.chmod(path, 0o644)
    except OSError:
        pass


def _write_runtime(run: Path, *, backend: str, threads: int, host: str, port: int, model: str, mode: str, attempt: dict[str, Any]) -> None:
    text = (
        f"backend={backend}\n"
        f"threads={threads}\n"
        f"host={host}\n"
        f"port={port}\n"
        f"model={model}\n"
        f"mode={mode}\n"
        f"offload_mode={mode}\n"
        f"ctx={int(attempt.get('ctx') or 0)}\n"
        f"kv_type={attempt.get('kv_type') or ''}\n"
        f"n_gpu_layers={int(attempt.get('ngl') or 0)}\n"
    )
    for dest in (run / "llama-runtime.env", Path("/tmp/stickllm-llama-runtime.env")):
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
            os.chmod(dest, 0o644)
            break
        except OSError:
            continue
    try:
        (run / "llama-mode.txt").write_text(mode + "\n", encoding="utf-8")
        os.chmod(run / "llama-mode.txt", 0o644)
    except OSError:
        pass


def _fail_reason_from_output(text: str, rc: int) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    keys = (
        "out of memory",
        "failed to allocate",
        "unable to allocate",
        "ggml_vk",
        "cuda",
        "error",
        "fatal",
        "segfault",
        "killed",
    )
    picked = [ln for ln in lines if any(k in ln.lower() for k in keys)]
    if picked:
        return picked[-1][:220]
    return f"llama-server exited (code {rc})"


def run_llama_with_retry(
    *,
    binary: str,
    model: str,
    backend: str,
    host: str,
    port: int,
    threads: int,
    base_attempt: dict[str, Any],
    run_dir: str | Path = "/run/stickllm",
    env: dict[str, str] | None = None,
    llama_tag: str | int | None = "b12617",
    device: str = "",
    tensor_split: str = "",
    mmproj: str = "",
    parallel: int = 1,
    no_mmap: bool = False,
    mlock: bool = False,
    override_tensor: str = "",
    cache_type_k: str = "",
    cache_type_v: str = "",
    child_env: dict[str, str] | None = None,
    extra: list[str] | None = None,
) -> int:
    """Spawn llama-server; on load failure walk the retry ladder inside one service start."""
    run = Path(run_dir)
    attempt = dict(base_attempt)
    child: subprocess.Popen[str] | None = None
    probe_env = dict(os.environ)
    if env:
        probe_env.update(env)
    if child_env:
        probe_env.update(child_env)
    override_extra: list[str] = list(extra or [])
    env_union = child_env or env or os.environ
    if not override_extra:
        raw_ov = env_union.get("STICKLLM_LLAMA_OVERRIDE") or ""
        if raw_ov.strip():
            parsed = parse_allowlisted_override(raw_ov)
            if parsed.get("ok") and parsed.get("argv"):
                override_extra = list(parsed["argv"])
            elif raw_ov.strip():
                _log(f"ignoring bad Advanced override: {parsed.get('error') or 'rejected'}")
                try:
                    (run / "llama-override-dropped.json").write_text(
                        json.dumps(
                            {
                                "reason": "invalid_override",
                                "error": parsed.get("error") or "",
                                "raw": raw_ov[:500],
                            }
                        )
                        + "\n",
                        encoding="utf-8",
                    )
                except OSError:
                    pass
    # ISS-269: model config card args append last (win over global Advanced override).
    raw_card = str(env_union.get("STICKLLM_MODEL_CARD_ARGS") or "").strip()
    if raw_card and str(env_union.get("STICKLLM_MODEL_CARD_FALLBACK") or "").strip() not in (
        "1",
        "true",
        "yes",
    ):
        parsed_card = parse_allowlisted_override(raw_card)
        if parsed_card.get("ok") and parsed_card.get("argv"):
            override_extra = list(override_extra) + list(parsed_card["argv"])
        elif raw_card:
            _log(f"ignoring bad model-card args: {parsed_card.get('error') or 'rejected'}")
    fit_off = str(env_union.get("STICKLLM_FIT_OFF") or "").strip() in ("1", "true", "yes")
    fit_supported = False if fit_off else probe_binary_supports_fit(binary, env=probe_env)
    _log(
        f"binary {binary}: --fit {'yes' if fit_supported else 'no'} "
        f"(tag heuristic {llama_tag!r} -> {supports_fit(llama_tag)}); "
        f"{'using --fit on' if fit_supported else 'using planner -ngl'}"
    )
    try:
        (run / "llama-fit-support.txt").write_text(
            ("yes" if fit_supported else "no") + f" tag={llama_tag}\n",
            encoding="utf-8",
        )
        os.chmod(run / "llama-fit-support.txt", 0o644)
    except OSError:
        pass

    def _stop_child(signum: int, _frame: Any) -> None:
        nonlocal child
        if child and child.poll() is None:
            try:
                child.send_signal(signum)
            except OSError:
                try:
                    child.kill()
                except OSError:
                    pass
        raise SystemExit(128 + (signum if signum > 0 else 0))

    signal.signal(signal.SIGTERM, _stop_child)
    signal.signal(signal.SIGINT, _stop_child)

    while True:
        mode = mode_from_attempt(attempt)
        force_cpu = bool(attempt.get("force_cpu"))
        bin_path = binary
        if force_cpu:
            cpu_bin = (child_env or env or os.environ).get("STICKLLM_LLAMA_CPU") or "/opt/stickllm/bin/llama-server-cpu"
            if Path(cpu_bin).is_file():
                bin_path = cpu_bin
        argv = build_llama_argv(
            binary=bin_path,
            model=model,
            host=host,
            port=port,
            ctx=int(attempt["ctx"]),
            n_gpu_layers=0 if force_cpu else int(attempt.get("ngl") or 0),
            threads=threads,
            kv_type=str(attempt.get("kv_type") or "q8_0"),
            n_cpu_moe=0 if force_cpu else int(attempt.get("n_cpu_moe") or 0),
            tensor_split="" if force_cpu else tensor_split,
            device="" if force_cpu else device,
            mmproj="" if force_cpu else mmproj,
            parallel=parallel,
            no_mmap=no_mmap,
            mlock=mlock,
            override_tensor="" if force_cpu else override_tensor,
            cache_type_k=cache_type_k,
            cache_type_v=cache_type_v,
            llama_tag=llama_tag,
            prefer_fit=not force_cpu,
            fit_supported=False if force_cpu else fit_supported,
            # --ple is re-resolved inside build_llama_argv every stage.
            extra=list(override_extra) if override_extra else None,
        )
        _write_json(
            run / "llama-load-attempt.json",
            {
                **attempt,
                "mode": mode,
                "model": model,
                "fit_supported": fit_supported,
                "used_fit": "--fit" in argv,
                # Keep --model <path> so lab logs show the real weights file.
                "argv_preview": list(argv),
            },
        )
        _write_runtime(
            run,
            backend="cpu" if force_cpu else backend,
            threads=threads,
            host=host,
            port=port,
            model=model,
            mode=mode,
            attempt=attempt,
        )
        fit_flag = "fit-on" if ("--fit" in argv) else f"-ngl {argv[argv.index('--n-gpu-layers') + 1] if '--n-gpu-layers' in argv else '?'}"
        _log(
            f"load attempt {attempt.get('attempt')} ({attempt.get('stage')}): "
            f"backend={'cpu' if force_cpu else backend} {fit_flag} ctx={attempt.get('ctx')} "
            f"kv={attempt.get('kv_type')} mode={mode} — {attempt.get('reason')}"
        )

        popen_env = dict(os.environ)
        if env:
            popen_env.update(env)
        if child_env:
            popen_env.update(child_env)
        if force_cpu:
            cpu_lib = popen_env.get("STICKLLM_LIB_CPU") or "/opt/stickllm/lib-cpu"
            if Path(cpu_lib).is_dir():
                popen_env["LD_LIBRARY_PATH"] = f"{cpu_lib}:{popen_env.get('LD_LIBRARY_PATH', '')}"
                popen_env["GGML_BACKEND_DIR"] = cpu_lib
            popen_env.pop("LD_PRELOAD", None)

        # Inherit stderr so lines stay in the kiosk journal (stickllm-llama.service).
        try:
            child = subprocess.Popen(
                argv,
                env=popen_env,
                stdin=subprocess.DEVNULL,
                stdout=None,
                stderr=None,
            )
        except OSError as e:
            _log(f"failed to spawn llama-server: {e}")
            nxt = next_load_attempt(attempt, fail_reason=str(e)[:220])
            if nxt is None:
                return 1
            attempt = nxt
            continue

        # Wait for a quick load failure or a listening server. Large GGUFs may
        # take longer than the grace window; we then wait on the child forever.
        grace = float(os.environ.get("STICKLLM_LOAD_GRACE_SEC") or "90")
        deadline = time.time() + max(15.0, grace)
        rc: int | None = None
        while time.time() < deadline:
            rc = child.poll()
            if rc is not None:
                break
            if _port_ready(host, int(port)):
                _log(f"load attempt {attempt.get('attempt')} OK — mode={mode}")
                _write_json(run / "llama-load-ok.json", {**attempt, "mode": mode, "ok": True})
                return child.wait()
            time.sleep(0.5)
        else:
            _log(f"load attempt {attempt.get('attempt')} still starting — waiting on pid {child.pid}")
            return child.wait()

        assert rc is not None
        why = _fail_reason_from_output("", rc)
        fail_snip = ""
        try:
            fail_snip = (run / "llama-fail.txt").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            fail_snip = ""
        if fail_snip:
            why = fail_snip.splitlines()[-1][:220]
        _log(f"load attempt {attempt.get('attempt')} failed: {why}")
        nxt = next_load_attempt(attempt, fail_reason=why)
        if nxt is None:
            _log("retry ladder exhausted")
            # ISS-269: one auto fallback when a model config card caused the fail.
            # Keep the saved card; surface the reason — do not delete prefs.
            card_on = str(
                (child_env or env or os.environ).get("STICKLLM_MODEL_CARD") or ""
            ).strip() in ("1", "true", "yes")
            card_retried = str(
                (child_env or env or os.environ).get("STICKLLM_MODEL_CARD_FALLBACK") or ""
            ).strip() in ("1", "true", "yes")
            if card_on and not card_retried:
                try:
                    (run / "model-card-failed.json").write_text(
                        json.dumps(
                            {
                                "reason": "load_failed",
                                "fail": why,
                                "id": (child_env or env or os.environ).get("STICKLLM_MODEL_ID")
                                or "",
                            }
                        )
                        + "\n",
                        encoding="utf-8",
                    )
                    os.chmod(run / "model-card-failed.json", 0o644)
                except OSError:
                    pass
                _log("model card load failed — falling back to planner auto once")
                # Strip card-forced bits; keep mmproj path but allow GPU offload / fit.
                if child_env is not None:
                    child_env = dict(child_env)
                    child_env["STICKLLM_MODEL_CARD_FALLBACK"] = "1"
                    child_env.pop("STICKLLM_LLAMA_OVERRIDE", None)
                    child_env.pop("STICKLLM_MODEL_CARD_ARGS", None)
                override_extra = []
                attempt = dict(base_attempt)
                # Ensure next spawn does not force --fit off / card sampling.
                os.environ["STICKLLM_MODEL_CARD_FALLBACK"] = "1"
                os.environ.pop("STICKLLM_NO_MMPROJ_OFFLOAD", None)
                os.environ.pop("STICKLLM_FIT_OFF", None)
                continue
            # Auto-drop Advanced override so the next Load uses defaults.
            if override_extra:
                try:
                    (run / "llama-override-dropped.json").write_text(
                        json.dumps(
                            {
                                "reason": "load_failed",
                                "fail": why,
                                "argv": override_extra,
                            }
                        )
                        + "\n",
                        encoding="utf-8",
                    )
                    os.chmod(run / "llama-override-dropped.json", 0o644)
                except OSError:
                    pass
            return int(rc)
        attempt = nxt


def _port_ready(host: str, port: int) -> bool:
    try:
        import socket

        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def main_from_env() -> int:
    """Entry used by stickllm-llama-start after backend selection."""
    e = os.environ
    run = e.get("STICKLLM_RUN") or "/run/stickllm"
    attempt = initial_load_attempt(
        ctx=int(e.get("STICKLLM_LAUNCH_CTX") or e.get("STICKLLM_CTX_SIZE") or 32768),
        kv_type=e.get("STICKLLM_LAUNCH_KV") or e.get("STICKLLM_KV_TYPE") or "q8_0",
        plan_ngl=int(e.get("STICKLLM_LAUNCH_NGL") or e.get("STICKLLM_PLAN_NGL") or 0),
        plan_fit=e.get("STICKLLM_LAUNCH_FIT") or e.get("STICKLLM_PLAN_FIT") or "",
        n_cpu_moe=int(e.get("STICKLLM_LAUNCH_N_CPU_MOE") or e.get("STICKLLM_PLAN_N_CPU_MOE") or 0),
        n_layer=int(e.get("STICKLLM_LAUNCH_N_LAYER") or e.get("STICKLLM_PLAN_N_LAYER") or 0),
    )
    return run_llama_with_retry(
        binary=e.get("STICKLLM_LAUNCH_BIN") or e.get("STICKLLM_LLAMA_CUDA") or "/opt/stickllm/bin/llama-server",
        model=e["STICKLLM_MODEL"],
        backend=e.get("STICKLLM_LAUNCH_BACKEND") or e.get("STICKLLM_BACKEND") or "cpu",
        host=e.get("STICKLLM_LLAMA_HOST") or "127.0.0.1",
        port=int(e.get("STICKLLM_LLAMA_PORT") or 8080),
        threads=int(e.get("STICKLLM_LAUNCH_THREADS") or 4),
        base_attempt=attempt,
        run_dir=run,
        llama_tag=e.get("STICKLLM_LLAMA_TAG") or "b12617",
        device=e.get("STICKLLM_LAUNCH_DEVICE") or "",
        tensor_split=e.get("STICKLLM_LAUNCH_TENSOR_SPLIT") or "",
        mmproj=e.get("STICKLLM_MMPROJ") or "",
        parallel=int(e.get("STICKLLM_PARALLEL") or 1),
        no_mmap=e.get("STICKLLM_NO_MMAP") == "1",
        mlock=e.get("STICKLLM_MLOCK") == "1",
        override_tensor=e.get("STICKLLM_LAUNCH_OVERRIDE_TENSOR") or "",
        cache_type_k=e.get("STICKLLM_CTK") or "",
        cache_type_v=e.get("STICKLLM_CTV") or "",
        child_env={
            k: e[k]
            for k in (
                "LD_LIBRARY_PATH",
                "GGML_BACKEND_DIR",
                "LD_PRELOAD",
                "CUDA_VISIBLE_DEVICES",
                "CUDA_DEVICE_ORDER",
                "STICKLLM_LLAMA_CPU",
                "STICKLLM_LIB_CPU",
                "STICKLLM_LLAMA_OVERRIDE",
                "STICKLLM_MODEL_CARD",
                "STICKLLM_MODEL_CARD_ARGS",
                "STICKLLM_MODEL_CARD_FALLBACK",
                "STICKLLM_MODEL_ID",
                "STICKLLM_FIT_OFF",
                "STICKLLM_NO_MMPROJ_OFFLOAD",
            )
            if k in e and e[k]
        },
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main_from_env())
    except KeyError as exc:
        print(f"stickllm-llama-start: missing env {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
