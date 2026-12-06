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


def find_ngram_ple(model_path: str | Path) -> str:
    """Return path to an n-gram / PLE GGUF next to the model, or "".

    Looks in ``<model_dir>/ngram/*.gguf`` first, then ``<model_dir>/*ngram*.gguf``.
    Used for Qwen4-style weights that need ``--ple`` (and optional draft-MTP).
    """
    try:
        model = Path(model_path).resolve()
    except OSError:
        model = Path(model_path)
    parent = model.parent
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
        if "ngram" in low or "ple" in low or ngram_dir in cand.parents:
            return key
    return ""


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
    fit_supported = probe_binary_supports_fit(binary, env=probe_env)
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
        )
        _write_json(
            run / "llama-load-attempt.json",
            {
                **attempt,
                "mode": mode,
                "fit_supported": fit_supported,
                "used_fit": "--fit" in argv,
                "argv_preview": [a for a in argv if a != model],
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
