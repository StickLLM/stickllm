"""Tests for:
1. Models app refresh on download completion (success or failure) + control GGUF index invalidation.
2. System monitor responsiveness during model downloads (non-blocking cached_snapshot,
   bounded-timeout statvfs, single-flight polling and transient-error tolerance in monitor.js).
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import threading
import time
import types
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"
GATEWAY = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-gateway"
SYSTEM = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_system.py"
DL_SCRIPT = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-download-model"
APP_JS = ROOT / "ui" / "app.js"
OVERLAY_APP_JS = ROOT / "overlay" / "opt" / "stickllm" / "ui" / "app.js"
MONITOR_JS = ROOT / "ui" / "apps" / "monitor" / "monitor.js"


def _load_py(path: Path, name: str):
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. Models download completion refresh (control + UI)
# ---------------------------------------------------------------------------

def test_control_gguf_index_invalidates_on_terminal_download_and_refresh(tmp_path, monkeypatch):
    ctrl = _load_py(CONTROL, "stickllm_control_dl_refresh")
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    run_dir = tmp_path / "run"
    run_dir.mkdir()

    monkeypatch.setattr(ctrl, "RUN", run_dir)
    monkeypatch.setattr(ctrl, "_gguf_search_roots", lambda: [models_dir])
    ctrl.gguf_index_invalidate()
    ctrl._last_dl_terminal_sig = None

    # Populate 20s GGUF index cache while download is still in progress (.partial only).
    (models_dir / "new-model.gguf.partial").write_bytes(b"partial")
    idx_before = ctrl.gguf_index()
    assert idx_before[models_dir] == []

    # Simulate stickllm-download-model renaming .partial -> .gguf.
    (models_dir / "new-model.gguf.partial").rename(models_dir / "new-model.gguf")

    # Still within 20s TTL before invalidation:
    assert ctrl.gguf_index()[models_dir] == []

    # Observing a new terminal download state ("done") invalidates the cache once.
    prog_done = {"state": "done", "id": "hf:org__m:new-model.gguf", "updated": 1001}
    assert ctrl._invalidate_on_new_terminal_download(prog_done) is True
    assert [p.name for p in ctrl.gguf_index()[models_dir]] == ["new-model.gguf"]
    # Repeated poll with the same signature does not thrash the cache.
    assert ctrl._invalidate_on_new_terminal_download(prog_done) is False

    # A newly observed "failed" download also invalidates once.
    prog_fail = {"state": "failed", "id": "hf:org__m:other.gguf", "updated": 1002}
    assert ctrl._invalidate_on_new_terminal_download(prog_fail) is True
    assert ctrl._invalidate_on_new_terminal_download(prog_fail) is False


def test_control_drop_finished_invalidates_gguf_index(tmp_path, monkeypatch):
    ctrl = _load_py(CONTROL, "stickllm_control_drop_inv")
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr(ctrl, "RUN", run_dir)
    monkeypatch.setattr(ctrl, "_gguf_search_roots", lambda: [models_dir])
    monkeypatch.setattr(ctrl, "maybe_stage_after_download", lambda _p: None)

    ctrl.gguf_index_invalidate()
    assert ctrl.gguf_index()[models_dir] == []

    final_gguf = models_dir / "finished-model.gguf"
    final_gguf.write_bytes(b"gguf-bytes")
    (run_dir / "download-progress.json").write_text(
        json.dumps({"state": "done", "id": "m1", "file": "finished-model.gguf"}),
        encoding="utf-8",
    )

    kept = ctrl._drop_finished([{"id": "m1", "file": "finished-model.gguf", "dest": str(models_dir), "state": "active"}])
    assert kept == []
    # Cache was invalidated by _drop_finished, so gguf_index immediately sees the file.
    assert [p.name for p in ctrl.gguf_index()[models_dir]] == ["finished-model.gguf"]


def test_control_download_progress_preserves_moving_state(tmp_path, monkeypatch):
    ctrl = _load_py(CONTROL, "stickllm_control_moving")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr(ctrl, "RUN", run_dir)
    monkeypatch.setattr(ctrl, "download_running", lambda: True)
    monkeypatch.setattr(ctrl, "model_dirs", lambda: [])
    (run_dir / "download-progress.json").write_text(
        json.dumps({"state": "moving", "id": "m1", "name": "Test", "percent": 100, "note": "persisting to USB"}),
        encoding="utf-8",
    )
    prog = ctrl.download_progress()
    assert prog["state"] == "moving"
    assert prog["id"] == "m1"


def test_app_js_download_refresh_and_parity():
    assert APP_JS.read_bytes() == OVERLAY_APP_JS.read_bytes(), "ui/app.js and overlay/opt/stickllm/ui/app.js must stay identical"
    src = APP_JS.read_text(encoding="utf-8")
    assert '"moving"' in src
    assert "function catalogMatchForHit" in src
    assert 'control("status", fresh ? { refresh: true } : {})' in src
    assert "refreshModelsNow({ fresh: true })" in src
    assert "setTimeout(pollStep, 1500)" in src

    # Behavioral check in Node for catalogMatchForHit, downloadStillGoing, and startDlPoll finish on both success & failure.
    script = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');

function extractFn(name) {
  const re = new RegExp(`(?:async\\s+)?function\\s+${name}\\s*\\(`);
  const m = re.exec(src);
  if (!m) throw new Error('missing fn ' + name);
  let i = m.index;
  let depth = 0, started = false;
  for (; i < src.length; i++) {
    if (src[i] === '{') { depth++; started = true; }
    else if (src[i] === '}') { depth--; if (started && depth === 0) return src.slice(m.index, i + 1); }
  }
  throw new Error('unterminated fn ' + name);
}

const helpers = [
  'const DL_ACTIVE_STATES = ["downloading", "verifying", "starting", "moving", "persisting"];',
  'let dlQueue = [];',
  'let lastCatalog = [];',
  'let hfHits = [];',
  'let state = { mtab: "browse", mf: { q: "bonsai" }, activeEngine: "llama.cpp" };',
  'let dlPollTimer = null, dlPollToken = 0, pendingMmprojModelId = "";',
  extractFn('modelFileBase'),
  extractFn('catalogMatchForHit'),
  extractFn('downloadStillGoing'),
  extractFn('refreshCatalogAfterDownload'),
  extractFn('startDlPoll'),
  extractFn('stopDlPoll'),
].join('\n');

let freshCalls = 0, renderCalls = 0, toasts = [];
let statusResponses = [];
let pendingTimers = [];
const ctx = {
  Set, Array, String, Number, Boolean, Math, Promise,
  setTimeout: (fn, ms) => { const id = pendingTimers.length + 1; pendingTimers.push({ id, fn, cleared: false }); return id; },
  clearTimeout: (id) => { const t = pendingTimers.find((x) => x.id === id); if (t) t.cleared = true; },
  control: async (action, params) => {
    if (action === 'status' && params && params.refresh) freshCalls++;
    return statusResponses.shift() || { download: { state: 'idle' }, download_queue: [], catalog: lastCatalogRef.v };
  },
  applyDownloadView: () => {},
  renderModelsList: () => { renderCalls++; },
  refreshModelsNow: async (opts) => {
    if (opts && opts.fresh) freshCalls++;
    ctx.lastCatalog = lastCatalogRef.v;
    renderCalls++;
  },
  findModel: (id) => ctx.lastCatalog.find((x) => x.id === id) || ctx.catalogMatchForHit({ id, file: id.slice(id.lastIndexOf(':') + 1) }),
  toast: (msg) => { toasts.push(msg); },
  offerLoadVisionModel: () => {},
};
const lastCatalogRef = { v: [] };
vm.createContext(ctx);
vm.runInContext(helpers + '; this.getLastCatalog = () => lastCatalog; this.setLastCatalog = (v) => { lastCatalog = v; }; this.setDlQueue = (v) => { dlQueue = v; };', ctx);

// 1. catalogMatchForHit matches HF search hit to local-<stem> catalog row by basename.
ctx.setLastCatalog([{ id: 'local-bonsai-q2-0', installed: true, hf_files: ['Ternary-Bonsai-2.5-27B-Q2_0.gguf'] }]);
const matched = ctx.catalogMatchForHit({ id: 'hf:prism__bonsai:Ternary-Bonsai-2.5-27B-Q2_0.gguf', file: 'sub/Ternary-Bonsai-2.5-27B-Q2_0.gguf' });
if (!matched || matched.id !== 'local-bonsai-q2-0') throw new Error('catalogMatchForHit failed');

// 2. downloadStillGoing stays true during "moving".
if (!ctx.downloadStillGoing({ download: { state: 'moving', id: 'm1' }, download_queue: [] })) {
  throw new Error('downloadStillGoing returned false for moving');
}

(async () => {
  // 3. Success completion forces fresh refresh + re-render.
  freshCalls = 0; renderCalls = 0; toasts = []; pendingTimers = [];
  lastCatalogRef.v = [{ id: 'm1', name: 'Model One', installed: true }];
  ctx.setLastCatalog([{ id: 'm1', name: 'Model One', installed: false }]);
  statusResponses = [
    { download: { state: 'downloading', id: 'm1', name: 'Model One' }, download_queue: [{ id: 'm1', state: 'active' }], catalog: [{ id: 'm1', name: 'Model One', installed: false }] },
    { download: { state: 'done', id: 'm1', name: 'Model One' }, download_queue: [], catalog: [{ id: 'm1', name: 'Model One', installed: true }] },
  ];
  ctx.startDlPoll();
  await pendingTimers[0].fn();
  await pendingTimers[1].fn();
  if (freshCalls < 1) throw new Error('expected fresh refresh on success, got ' + freshCalls);
  if (renderCalls < 2) throw new Error('expected re-render on success');

  // 4. Failure completion also forces fresh refresh + re-render without hanging.
  freshCalls = 0; renderCalls = 0; toasts = []; pendingTimers = [];
  lastCatalogRef.v = [{ id: 'm2', name: 'Model Two', installed: false }];
  ctx.setLastCatalog([{ id: 'm2', name: 'Model Two', installed: false }]);
  statusResponses = [
    { download: { state: 'downloading', id: 'm2', name: 'Model Two' }, download_queue: [{ id: 'm2', state: 'active' }], catalog: [{ id: 'm2', name: 'Model Two', installed: false }] },
    { download: { state: 'failed', id: 'm2', name: 'Model Two', note: 'hash mismatch' }, download_queue: [{ id: 'm2', name: 'Model Two', state: 'failed', error: 'hash mismatch' }], catalog: [{ id: 'm2', name: 'Model Two', installed: false }] },
  ];
  ctx.startDlPoll();
  await pendingTimers[0].fn();
  await pendingTimers[1].fn();
  if (freshCalls !== 1) throw new Error('expected 1 immediate fresh refresh on failure, got ' + freshCalls);
  if (!toasts.some((t) => /failed/i.test(t))) throw new Error('expected failure toast, got ' + JSON.stringify(toasts));

  console.log('OK');
})().catch((err) => { console.error(err); process.exit(1); });
"""
    p = subprocess.run(["node", "-e", script, str(APP_JS)], capture_output=True, text=True, check=False)
    assert p.returncode == 0, f"node test failed:\nstdout={p.stdout}\nstderr={p.stderr}"
    assert "OK" in p.stdout


# ---------------------------------------------------------------------------
# 2. System monitor responsiveness during downloads
# ---------------------------------------------------------------------------

def test_disk_usage_cached_times_out_cleanly_on_stalled_statvfs(monkeypatch):
    sysmod = _load_py(SYSTEM, "stickllm_system_statvfs_timeout")
    U = namedtuple("U", "total used free")
    gate = threading.Event()
    calls = {"n": 0}

    # Prime the cache with a fast reading.
    monkeypatch.setattr(sysmod.shutil, "disk_usage", lambda _p: U(1000, 400, 600))
    first = sysmod._disk_usage_cached("/mnt/usb", timeout=0.5, ttl=0.05)
    assert first.free == 600

    # Wait for TTL to expire, then stall statvfs (simulating USB writeback).
    time.sleep(0.06)

    def stalled_usage(_p):
        calls["n"] += 1
        gate.wait(timeout=3.0)
        return U(1000, 500, 500)

    monkeypatch.setattr(sysmod.shutil, "disk_usage", stalled_usage)
    t0 = time.monotonic()
    # Must return the cached value within timeout (~0.15s), never hang 3s!
    got = sysmod._disk_usage_cached("/mnt/usb", timeout=0.15, ttl=0.01)
    elapsed = time.monotonic() - t0
    assert got.free == 600
    assert elapsed < 0.8

    # Second concurrent call while probe is still in-flight must return cached value immediately
    # without spawning a duplicate statvfs probe.
    t1 = time.monotonic()
    got2 = sysmod._disk_usage_cached("/mnt/usb", timeout=0.15, ttl=0.01)
    assert got2.free == 600
    assert (time.monotonic() - t1) < 0.1
    assert calls["n"] == 1

    # Cold stalled mount (no prior cache) raises TimeoutError quickly instead of hanging.
    t2 = time.monotonic()
    try:
        sysmod._disk_usage_cached("/mnt/cold-usb", timeout=0.1, ttl=10.0)
        raised = False
    except TimeoutError:
        raised = True
    assert raised is True
    assert (time.monotonic() - t2) < 0.6
    gate.set()


def test_cached_snapshot_never_blocks_during_slow_probe(monkeypatch):
    sysmod = _load_py(SYSTEM, "stickllm_system_cached_snap")
    gate = threading.Event()
    calls = {"n": 0}

    def slow_snapshot():
        calls["n"] += 1
        gate.wait(timeout=3.0)
        return {"ok": True, "status_line": f"ready #{calls['n']}", "cpu": {"available": True}}

    monkeypatch.setattr(sysmod, "snapshot", slow_snapshot)
    monkeypatch.setattr(
        sysmod,
        "_fast_fallback_snapshot",
        lambda: {"ok": True, "status_line": "fallback", "stale": True},
    )

    # Cold start with slow probe: returns fast fallback within max_wait (~0.15s).
    t0 = time.monotonic()
    s0 = sysmod.cached_snapshot(max_wait=0.15, refresh_interval=0.05)
    assert s0["status_line"] == "fallback"
    assert (time.monotonic() - t0) < 0.6

    # Release the background probe; next call gets the real snapshot immediately.
    gate.set()
    time.sleep(0.08)
    s1 = sysmod.cached_snapshot(max_wait=0.15, refresh_interval=5.0)
    assert s1["status_line"] == "ready #1"

    # Now make the next refresh stall again; warm cache MUST return quickly
    # without waiting on the 3s probe and only spawn ONE background refresh thread.
    gate.clear()
    time.sleep(0.06)
    t1 = time.monotonic()
    s2 = sysmod.cached_snapshot(max_wait=0.15, refresh_interval=0.01, refresh_wait=0.02)
    s3 = sysmod.cached_snapshot(max_wait=0.15, refresh_interval=0.01, refresh_wait=0.02)
    assert s2["status_line"] == "ready #1"
    assert s3["status_line"] == "ready #1"
    assert (time.monotonic() - t1) < 0.1
    assert calls["n"] == 2
    gate.set()


def test_llama_live_b12617_bonsai_tok_s_updates_during_generation_and_idle(monkeypatch):
    """llama.cpp b12617 resets /metrics buckets on every scrape and only flushes
    predicted_tokens_seconds on slot reset. Verify live tok/s updates from /slots
    during active generation, reports completed rate, shows idle (not 0) afterwards,
    and tracks b12617 n_prompt_tokens context usage."""
    sysmod = _load_py(SYSTEM, "stickllm_system_bonsai_toks")
    import urllib.request

    state = {"metrics": "", "slots": [], "props": {"default_generation_settings": {"n_ctx": 262144}}, "start": "1700000001"}

    class Resp:
        def __init__(self, text, headers=None):
            self._raw = text.encode("utf-8")
            self.headers = headers or {}

        def read(self):
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def fake_open(url, timeout=None):
        u = str(url)
        if u.endswith("/metrics"):
            return Resp(state["metrics"], {"Process-Start-Time-Unix": state["start"]})
        if u.endswith("/slots"):
            return Resp(json.dumps(state["slots"]))
        if u.endswith("/props"):
            return Resp(json.dumps(state["props"]))
        raise OSError("unexpected url " + u)

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)

    # Poll 0: freshly loaded Bonsai after 1-token warmup -> predicted_tokens_seconds is 0.
    state["metrics"] = "\n".join([
        "llamacpp:prompt_tokens_total 8",
        "llamacpp:prompt_seconds_total 0.05",
        "llamacpp:tokens_predicted_total 1",
        "llamacpp:tokens_predicted_seconds_total 0",
        "llamacpp:n_decode_total 1",
        "llamacpp:prompt_tokens_seconds 0",
        "llamacpp:predicted_tokens_seconds 0",
        "llamacpp:requests_processing 0",
    ]) + "\n"
    state["slots"] = [{
        "id": 0, "n_ctx": 262144, "is_processing": False, "id_task": 0,
        "n_prompt_tokens": 9, "n_prompt_tokens_processed": 8,
        "next_token": [{"n_decoded": 0, "n_remain": -1}],
    }]
    r0 = sysmod.llama_live(8080, now=100.0)
    assert r0["available"] is True
    assert r0["busy"] is False
    assert r0["phase"] == "idle"
    assert r0["slots_busy"] == 0 and r0["slots_total"] == 1
    assert "gen_tok_s" not in r0, f"idle after warmup must not report 0 tok/s: {r0}"
    assert "last_gen_tok_s" not in r0
    assert r0["n_ctx"] == 262144 and r0["ctx_used"] == 9

    # Poll 0.5: mid-prefill (is_processing True, n_decoded == 0) -> phase is "prefill".
    state["metrics"] = "\n".join([
        "llamacpp:prompt_tokens_total 256",
        "llamacpp:prompt_seconds_total 0.35",
        "llamacpp:tokens_predicted_total 1",
        "llamacpp:tokens_predicted_seconds_total 0",
        "llamacpp:n_decode_total 10",
        "llamacpp:prompt_tokens_seconds 730.0",
        "llamacpp:predicted_tokens_seconds 0",
        "llamacpp:requests_processing 1",
    ]) + "\n"
    state["slots"] = [{
        "id": 0, "n_ctx": 262144, "is_processing": True, "id_task": 7,
        "n_prompt_tokens": 512, "n_prompt_tokens_processed": 256, "n_prompt_tokens_cache": 128,
        "next_token": [{"n_decoded": 0, "n_remain": 1000}],
    }]
    r_pre = sysmod.llama_live(8080, now=101.0)
    assert r_pre["busy"] is True
    assert r_pre["phase"] == "prefill"
    assert r_pre["prompt_processed"] == 256 and r_pre["prompt_cached"] == 128
    assert r_pre["prompt_tok_s"] == 730.0
    assert "gen_tok_s" not in r_pre

    # Poll 1: Bonsai starts answering (prefill done, 38 tokens decoded; b12617 still reports predicted_tokens_seconds 0).
    state["metrics"] = "\n".join([
        "llamacpp:prompt_tokens_total 520",
        "llamacpp:prompt_seconds_total 0.67",
        "llamacpp:tokens_predicted_total 1",
        "llamacpp:tokens_predicted_seconds_total 0",
        "llamacpp:n_decode_total 40",
        "llamacpp:prompt_tokens_seconds 820.0",
        "llamacpp:predicted_tokens_seconds 0",
        "llamacpp:requests_processing 1",
    ]) + "\n"
    state["slots"] = [{
        "id": 0, "n_ctx": 262144, "is_processing": True, "id_task": 7,
        "n_prompt_tokens": 550, "n_prompt_tokens_processed": 512,
        "next_token": [{"n_decoded": 38, "n_remain": 962}],
    }]
    r1 = sysmod.llama_live(8080, now=102.0)
    assert r1["busy"] is True
    assert r1["phase"] == "generating"
    assert r1["gen_tokens"] == 38
    assert r1["prompt_tok_s"] == 820.0
    assert "gen_tok_s" not in r1  # first active decode sample after prefill anchors baseline; never emits 0
    assert r1["ctx_used"] == 550

    # Poll 2 (+2.0s): still generating; b12617 /metrics reports 0 for both gauges,
    # but /slots n_decoded moved 38 -> 184 (+146 in 2s = 73.0 tok/s).
    state["metrics"] = "\n".join([
        "llamacpp:prompt_tokens_total 520",
        "llamacpp:prompt_seconds_total 0.67",
        "llamacpp:tokens_predicted_total 1",
        "llamacpp:tokens_predicted_seconds_total 0",
        "llamacpp:n_decode_total 186",
        "llamacpp:prompt_tokens_seconds 0",
        "llamacpp:predicted_tokens_seconds 0",
        "llamacpp:requests_processing 1",
    ]) + "\n"
    state["slots"][0]["n_prompt_tokens"] = 696
    state["slots"][0]["next_token"][0]["n_decoded"] = 184
    r2 = sysmod.llama_live(8080, now=104.0)
    assert r2["busy"] is True
    assert r2["phase"] == "generating"
    assert r2["gen_tokens"] == 184
    assert r2["gen_tok_s"] == 73.0
    assert r2["last_gen_tok_s"] == 73.0
    assert r2["ctx_used"] == 696
    st_live = sysmod.status_line(
        {"available": True, "name": "Ternary-Bonsai-2.5-27B-Q2_0.gguf", "llama_up": True, "service": "active"},
        {"gpus": []},
        r2,
    )
    assert "generating · 73.0 tok/s" in st_live

    # Poll 3 (+2.0s): still generating; n_decoded 184 -> 326 (+142 in 2s = 71.0 tok/s).
    state["slots"][0]["n_prompt_tokens"] = 838
    state["slots"][0]["next_token"][0]["n_decoded"] = 326
    r3 = sysmod.llama_live(8080, now=106.0)
    assert r3["busy"] is True
    assert r3["gen_tok_s"] == 71.0
    assert r3["last_gen_tok_s"] == 71.0

    # Poll 4 (+2.0s): generation ended; callback_on_reset flushed predicted_tokens_seconds = 72.4.
    state["metrics"] = "\n".join([
        "llamacpp:prompt_tokens_total 520",
        "llamacpp:prompt_seconds_total 0.67",
        "llamacpp:tokens_predicted_total 381",
        "llamacpp:tokens_predicted_seconds_total 5.25",
        "llamacpp:n_decode_total 382",
        "llamacpp:prompt_tokens_seconds 0",
        "llamacpp:predicted_tokens_seconds 72.4",
        "llamacpp:requests_processing 0",
    ]) + "\n"
    state["slots"] = [{
        "id": 0, "n_ctx": 262144, "is_processing": False, "id_task": 7,
        "n_prompt_tokens": 892, "n_prompt_tokens_processed": 512,
        "next_token": [{"n_decoded": 0, "n_remain": -1}],
    }]
    r4 = sysmod.llama_live(8080, now=108.0)
    assert r4["busy"] is False
    assert r4["gen_tok_s"] == 72.4
    assert r4["last_gen_tok_s"] == 72.4

    # Poll 5 (+2.0s): truly idle; b12617 reset predict_bucket to 0 on Poll 4's scrape.
    state["metrics"] = state["metrics"].replace("predicted_tokens_seconds 72.4", "predicted_tokens_seconds 0")
    r5 = sysmod.llama_live(8080, now=110.0)
    assert r5["busy"] is False
    assert "gen_tok_s" not in r5, f"truly idle must not report 0 tok/s: {r5}"
    assert "prompt_tok_s" not in r5
    assert r5["last_gen_tok_s"] == 72.4

    # Poll 6: llama-server restarts with a new Process-Start-Time-Unix -> stale last_gen_tok_s cleared.
    state["start"] = "1700000999"
    state["metrics"] = "\n".join([
        "llamacpp:tokens_predicted_total 1",
        "llamacpp:tokens_predicted_seconds_total 0",
        "llamacpp:n_decode_total 1",
        "llamacpp:predicted_tokens_seconds 0",
        "llamacpp:requests_processing 0",
    ]) + "\n"
    r6 = sysmod.llama_live(8080, now=112.0)
    assert "gen_tok_s" not in r6
    assert "last_gen_tok_s" not in r6


def test_llama_live_no_slots_fallback_uses_n_decode_delta(monkeypatch):
    """If /slots is unavailable while busy on b12617, derive live gen_tok_s from n_decode_total."""
    sysmod = _load_py(SYSTEM, "stickllm_system_noslots_toks")
    import urllib.request

    step = {"decode": 10}

    class Resp:
        def __init__(self, text):
            self._raw = text.encode("utf-8")
            self.headers = {"Process-Start-Time-Unix": "1700000002"}

        def read(self):
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def fake_open(url, timeout=None):
        if str(url).endswith("/metrics"):
            return Resp(
                "llamacpp:prompt_tokens_total 500\n"
                f"llamacpp:n_decode_total {step['decode']}\n"
                "llamacpp:predicted_tokens_seconds 0\n"
                "llamacpp:requests_processing 1\n"
            )
        raise OSError("slots disabled")

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    r1 = sysmod.llama_live(8080, now=50.0)
    assert r1["busy"] is True and "gen_tok_s" not in r1
    step["decode"] = 150
    r2 = sysmod.llama_live(8080, now=52.0)
    assert r2["busy"] is True
    assert r2["gen_tok_s"] == 70.0


def test_cached_snapshot_updates_live_tok_s_without_freezing(monkeypatch):
    """cached_snapshot must advance tok/s across polls and never stay frozen at the first value."""
    sysmod = _load_py(SYSTEM, "stickllm_system_toks_refresh")
    samples = iter([
        {"ok": True, "llama": {"available": True, "busy": True, "gen_tok_s": 73.0}},
        {"ok": True, "llama": {"available": True, "busy": True, "gen_tok_s": 71.5}},
        {"ok": True, "llama": {"available": True, "busy": False, "last_gen_tok_s": 71.5}},
    ])
    monkeypatch.setattr(sysmod, "snapshot", lambda: next(samples))

    s1 = sysmod.cached_snapshot(max_wait=0.5, refresh_interval=0.02, refresh_wait=0.25)
    assert s1["llama"]["gen_tok_s"] == 73.0
    time.sleep(0.03)
    s2 = sysmod.cached_snapshot(max_wait=0.5, refresh_interval=0.02, refresh_wait=0.25)
    assert s2["llama"]["gen_tok_s"] == 71.5
    time.sleep(0.03)
    s3 = sysmod.cached_snapshot(max_wait=0.5, refresh_interval=0.02, refresh_wait=0.25)
    assert "gen_tok_s" not in s3["llama"]
    assert s3["llama"]["last_gen_tok_s"] == 71.5


def test_gateway_uses_cached_snapshot_and_download_uses_ionice():
    gw_src = GATEWAY.read_text(encoding="utf-8")
    assert 'getattr(mod, "cached_snapshot", None)' in gw_src
    assert "daemon_threads = True" in gw_src
    assert "request_queue_size = 64" in gw_src
    dl_src = DL_SCRIPT.read_text(encoding="utf-8")
    assert "ionice -c 2 -n 7" in dl_src


def test_monitor_js_single_flight_and_transient_error_tolerance():
    src = MONITOR_JS.read_text(encoding="utf-8")
    assert "setInterval(" not in src, "monitor.js must use single-flight chained setTimeout, not overlapping setInterval"
    assert "pollInFlight" in src

    # Behavioral check in Node: single-flight guard + transient timeout does not wipe rendered cards.
    script = r"""
const fs = require('fs');
const monitor = require(process.argv[1]);

const mkEl = (tag) => ({
  tag, className: '', textContent: '', title: '', children: [],
  setAttribute() {},
  appendChild(c) { this.children.push(c); return c; },
  replaceChildren(...items) { this.children = [...items]; },
});
const board = mkEl('div');
const statusLine = mkEl('div');
global.document = {
  getElementById: (id) => (id === 'board' ? board : id === 'statusLine' ? statusLine : null),
  createElement: mkEl,
  createElementNS: (_ns, tag) => mkEl(tag),
};

// Render a valid snapshot first.
const okDoc = {
  ok: true,
  status_line: 'idle · Qwen',
  cpu: { available: true, percent: 12, load: [0.2, 0.2, 0.2] },
  memory: { available: true, total: 16e9, used: 4e9, free: 12e9 },
  gpu: { available: false, message: 'none' },
  disk: { available: true, drives: [] },
  network: { available: true, interfaces: [] },
  model: { available: false },
};
monitor.render(monitor.parseMonitor(okDoc));
const initialCards = board.children.length;
if (initialCards < 4) throw new Error('expected rendered cards, got ' + initialCards);

(async () => {
  // Simulate 1 slow in-flight fetch: a concurrent tick() must be ignored (single-flight).
  let fetchCount = 0;
  let releaseFirst;
  global.fetch = () => {
    fetchCount++;
    return new Promise((_res, rej) => {
      releaseFirst = () => { const e = new Error('aborted'); e.name = 'AbortError'; rej(e); };
    });
  };
  const p1 = monitor.tick();
  const p2 = monitor.tick();
  if (fetchCount !== 1) throw new Error('expected single-flight fetchCount=1, got ' + fetchCount);
  releaseFirst();
  await Promise.all([p1, p2]);

  // 1st transient timeout must NOT wipe rendered cards; it appends a delayed note.
  if (board.children.length !== initialCards) throw new Error('board was wiped on 1st transient timeout');
  if (!/delayed/i.test(statusLine.textContent)) throw new Error('expected delayed note in statusLine: ' + statusLine.textContent);

  // 2nd transient timeout still keeps cards.
  global.fetch = async () => { const e = new Error('aborted'); e.name = 'AbortError'; throw e; };
  await monitor.tick();
  if (board.children.length !== initialCards) throw new Error('board was wiped on 2nd transient timeout');

  // 3rd consecutive timeout shows error card.
  await monitor.tick();
  if (board.children.length !== 1) throw new Error('expected error card after 3 consecutive timeouts, got ' + board.children.length);

  console.log('OK');
})().catch((err) => { console.error(err); process.exit(1); });
"""
    p = subprocess.run(["node", "-e", script, str(MONITOR_JS)], capture_output=True, text=True, check=False)
    assert p.returncode == 0, f"node monitor test failed:\nstdout={p.stdout}\nstderr={p.stderr}"
    assert "OK" in p.stdout
