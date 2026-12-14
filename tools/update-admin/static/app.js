/* StickLLM Update Admin — simple ship UI. Never displays seed bytes. */

const state = {
  ready: null,
  pending: null, // prepare result awaiting Yes
  inspectTimer: null,
};

async function api(path, opts) {
  const r = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, opts || {}));
  const text = await r.text();
  let data;
  try { data = JSON.parse(text); } catch (_) { data = { ok: false, error: text || r.statusText }; }
  if (!r.ok && data && !data.error) data.error = r.statusText || ("HTTP " + r.status);
  return data;
}

function el(id) { return document.getElementById(id); }

function setBanner(id, text, kind) {
  const node = el(id);
  node.textContent = text;
  node.classList.remove("ok", "bad", "muted");
  node.classList.add(kind || "muted");
}

function setBox(id, text, kind) {
  const node = el(id);
  node.textContent = text;
  node.classList.remove("ok", "bad");
  if (kind === "ok") node.classList.add("ok");
  if (kind === "bad") node.classList.add("bad");
}

function bytesLabel(n) {
  if (!n || n <= 0) return "";
  const gb = n / (1024 ** 3);
  if (gb >= 0.1) return gb.toFixed(2) + " GB";
  const mb = n / (1024 ** 2);
  return mb.toFixed(1) + " MB";
}

function channel() {
  return (el("channel").value || "stable").trim();
}

function paintFileBanner(file) {
  if (file && file.ok) {
    setBanner(
      "file-banner",
      file.name + "  ·  " + bytesLabel(file.bytes) + (file.slot_version ? "  ·  slot " + file.slot_version : ""),
      "ok"
    );
  } else {
    setBanner("file-banner", (file && (file.message || file.error)) || "No OS update file found", "bad");
  }
}

async function inspectOverridePath() {
  const path = el("existing-tar").value.trim();
  if (!path) {
    // Fall back to auto-detect from last /api/ready.
    if (state.ready && state.ready.file) paintFileBanner(state.ready.file);
    else setBanner("file-banner", "No OS update file path set (auto or Advanced override).", "bad");
    return;
  }
  setBanner("file-banner", "Checking override path…", "muted");
  const data = await api("/api/inspect-tar?path=" + encodeURIComponent(path));
  paintFileBanner(data);
}

// Step 2 banner: live, read-only check of the bake folder (file names only). Each check replaces
// the previous message; an older response that arrives late is dropped.
async function checkBakeFolder() {
  const seq = (state.bakeSeq = (state.bakeSeq || 0) + 1);
  const dir = el("bake-dir").value.trim();
  if (!dir && el("existing-tar").value.trim()) {
    return inspectOverridePath(); // lab only: old .tar from Advanced
  }
  if (!dir) {
    setBanner("file-banner", "Enter the bake folder (with StickLLM-v<ver>.img and StickLLM-v<ver>-ab-source.iso).", "bad");
    return;
  }
  setBanner("file-banner", "Checking the bake folder…", "muted");
  const data = await api(
    "/api/check-bake?dir=" + encodeURIComponent(dir) + "&version=" + encodeURIComponent(el("version").value.trim())
  );
  if (seq !== state.bakeSeq) return;
  setBanner("file-banner", data.message || data.error || "Could not check the bake folder.", data.ok ? "ok" : "bad");
}

function scheduleBakeCheck() {
  if (state.bakeTimer) clearTimeout(state.bakeTimer);
  state.bakeTimer = setTimeout(() => {
    checkBakeFolder().catch(() => setBanner("file-banner", "Could not check the bake folder.", "bad"));
  }, 250);
}

function scheduleInspectOverride() {
  if (state.inspectTimer) clearTimeout(state.inspectTimer);
  state.inspectTimer = setTimeout(() => {
    inspectOverridePath().catch(() => {
      setBanner("file-banner", "Could not check that update file path.", "bad");
    });
  }, 250);
}

function applyReady(data) {
  state.ready = data;
  const key = data.key || {};
  state.keyPath = key.needs_confirm ? key.path : null;
  el("btn-confirm-key").hidden = !key.needs_confirm;
  el("key-path").textContent = key.path ? "Key file: " + key.path : "";
  if (key.ok) {
    setBanner("key-banner", "Key confirmed: " + key.key_id + "  ·  " + key.fingerprint, "ok");
  } else if (key.needs_confirm) {
    setBanner("key-banner", "Key file found. Nothing has been read yet. Check the path below, then click Use this key file.", "bad");
  } else {
    setBanner("key-banner", key.message || "Insert your USB key", "bad");
  }

  if (data.bake_dir && !el("bake-dir").value) {
    el("bake-dir").value = data.bake_dir;
  }
  const file = data.file || {};
  // Only auto-fill Advanced override when empty — never clobber a path Nink typed.
  if (!el("existing-tar").value && file.ok && file.path) {
    el("existing-tar").value = file.path;
  }
  const pub = (data.published && data.published[channel()]) || {};
  if (pub.ok && pub.version) {
    el("published-line").textContent = "Currently published (" + channel() + "): " + pub.version;
  } else if (pub.http === 404) {
    el("published-line").textContent = "Currently published (" + channel() + "): none yet";
  } else {
    el("published-line").textContent =
      "Currently published (" + channel() + "): unknown — " + (pub.error || "could not read host");
  }

  if (data.suggested_version && !el("version").value) {
    el("version").value = data.suggested_version;
  }
  validateVersionLocal();
  scheduleBakeCheck();
}

function validateVersionLocal() {
  const hint = el("version-hint");
  const v = el("version").value.trim();
  const pub = (state.ready && state.ready.published && state.ready.published[channel()]) || {};
  if (!v) {
    hint.textContent = "Enter the new version, for example 0.8.19.";
    return false;
  }
  if (!/^\d+\.\d+\.\d+$/.test(v)) {
    hint.textContent = "Version must look like 0.8.19 (three numbers).";
    return false;
  }
  if (pub.ok && pub.version) {
    const a = pub.version.split(".").map(Number);
    const b = v.split(".").map(Number);
    let higher = false;
    for (let i = 0; i < 3; i++) {
      if (b[i] > a[i]) { higher = true; break; }
      if (b[i] < a[i]) break;
    }
    if (!higher) {
      hint.textContent =
        "That is not higher than what is already published (" + pub.version + "). Pick a bigger number.";
      return false;
    }
  }
  hint.textContent = "";
  return true;
}

async function refreshReady() {
  setBanner("key-banner", "Looking for your USB key…", "muted");
  setBanner("file-banner", "Looking for an OS update file…", "muted");
  let data;
  try {
    data = await api("/api/ready");
  } catch (err) {
    setBanner(
      "key-banner",
      "Could not reach Update Admin. Close every Update Admin window, then double-click Update-Admin.bat again.",
      "bad"
    );
    return;
  }
  if (!data.ok) {
    const raw = String(data.error || "");
    if (/404|Not Found/i.test(raw) || raw.includes("Error response")) {
      setBanner(
        "key-banner",
        "This is an OLD Update Admin still running. Close every Update Admin window, then double-click Update-Admin.bat again. Open http://127.0.0.1:8765/",
        "bad"
      );
      setBanner("file-banner", "Waiting for a fresh server…", "bad");
      return;
    }
    setBanner("key-banner", data.error || "Could not load status", "bad");
    return;
  }
  applyReady(data);
}

async function shipPrepare() {
  setBox("ship-result", "Checking the bake (hashes ISO + IMG, several minutes), signing, verifying, dry-running…");
  el("btn-ship").disabled = true;
  try {
    if (!validateVersionLocal()) {
      setBox("ship-result", el("version-hint").textContent, "bad");
      return;
    }
    const body = {
      phase: "prepare",
      version: el("version").value.trim(),
      channel: channel(),
      notes: el("notes").value.trim(),
      bake_dir: el("bake-dir").value.trim() || null,
      existing_tar: el("existing-tar").value.trim() || null,
      min_from: el("min-from").value.trim() || null,
      out_dir: el("out-dir").value.trim() || null,
    };
    const data = await api("/api/ship", { method: "POST", body: JSON.stringify(body) });
    if (!data.ok) {
      setBox("ship-result", plainError(data), "bad");
      return;
    }
    state.pending = data;
    const gb = bytesLabel(data.plan.tar_bytes);
    const ch = data.plan.channel;
    const warn =
      ch === "stable"
        ? "This goes to STABLE — the channel every shipped stick checks.\n"
        : "This goes to LAB only (test channel).\n";
    const src =
      (data.source_name || data.tar_name || "(unknown)") +
      (data.source_slot_version ? "  ·  slot " + data.source_slot_version : "") +
      (data.source_path ? "\n" + data.source_path : "");
    el("confirm-text").textContent =
      warn +
      "Publishing version " + data.plan.version + " to " + ch + ", " + gb + ".\n" +
      "Key: " + data.key_id + "\n" +
      "Source: " + src + "\n" +
      "Min version to update from: " + data.min_from + "\n" +
      "Published as: " + data.tar_name + "\n\n" +
      ((data.checks && data.checks.length) ? "Checks after signing:\n" + data.checks.join("\n") + "\n\n" : "") +
      "Continue?";
    el("confirm-dialog").showModal();
  } finally {
    el("btn-ship").disabled = false;
  }
}

function plainError(data) {
  const e = (data && (data.error || data.message)) || "Something went wrong.";
  const checks = data && data.checks && data.checks.length ? "\n\n" + data.checks.join("\n") : "";
  const tip = data && data.hint ? "\n\nWhat to do: " + data.hint : "";
  return e + checks + tip;
}

async function shipCommit() {
  if (!state.pending || !state.pending.bundle_dir) {
    setBox("ship-result", "Nothing ready to publish. Click Sign and publish again.", "bad");
    return;
  }
  setBox("ship-result", "Uploading (large files can take several minutes; retries are on)…");
  el("btn-ship").disabled = true;
  try {
    const data = await api("/api/ship", {
      method: "POST",
      body: JSON.stringify({
        phase: "commit",
        bundle_dir: state.pending.bundle_dir,
        pubkey_file: state.pending.pubkey_file,
        channel: state.pending.plan.channel,
        confirm_stable: "PUBLISH-STABLE",
      }),
    });
    if (!data.ok) {
      setBox("ship-result", plainError(data), "bad");
      return;
    }
    state.pending = null;
    setBox(
      "ship-result",
      "Published and verified\n" +
        "Channel: " + data.plan.channel + "\n" +
        "Version: " + data.plan.version + "\n" +
        (data.verify && data.verify.version ? "Host now shows: " + data.verify.version : ""),
      "ok"
    );
    refreshReady();
  } finally {
    el("btn-ship").disabled = false;
  }
}

async function confirmKey() {
  if (!state.keyPath) return;
  const data = await api("/api/confirm-seed-path", { method: "POST", body: JSON.stringify({ path: state.keyPath }) });
  if (!data.ok) {
    setBanner("key-banner", plainError(data), "bad");
    return;
  }
  refreshReady();
}

function syncBreakGlassFields() {
  const action = el("bg-action").value;
  el("bg-shell-ttl-wrap").hidden = action !== "root_shell_boxed";
  el("bg-install-path-wrap").hidden = action !== "install_allowlisted_file";
}

async function signBreakGlass() {
  setBox("bg-result", "Signing…", "muted");
  el("btn-break-glass").disabled = true;
  try {
    const body = {
      stick_id: el("bg-stick-id").value.trim(),
      version: el("bg-version").value.trim(),
      build_kind: el("bg-build-kind").value,
      action: el("bg-action").value,
      ttl_seconds: Number(el("bg-ttl").value || 900),
      out_path: el("bg-out").value.trim(),
    };
    if (body.action === "root_shell_boxed") {
      const shell = el("bg-shell-ttl").value;
      if (shell !== "") body.shell_ttl_seconds = Number(shell);
    }
    if (body.action === "install_allowlisted_file") {
      body.install_path = el("bg-install-path").value.trim();
    }
    const data = await api("/api/break-glass/sign", {
      method: "POST",
      body: JSON.stringify(body),
    });
    if (!data.ok) {
      setBox("bg-result", plainError(data), "bad");
      return;
    }
    const p = data.payload || {};
    setBox(
      "bg-result",
      "Grant written\n" +
        "Path: " + data.grant_path + "\n" +
        "Action: " + p.action + "\n" +
        "Stick: " + p.stick_id + "\n" +
        "Expires: " + (p.expires_at || "") + "\n" +
        "Logged (no secrets): " + (data.log_path || "") + "\n\n" +
        "Redeem steps:\n" + (data.steps || "") +
        (data.one_command ? "\n\nOne-command lab repair:\n" + data.one_command : ""),
      "ok"
    );
  } finally {
    el("btn-break-glass").disabled = false;
  }
}

async function runStickChannel() {
  setBox("sc-result", "Running…", "muted");
  el("btn-stick-channel").disabled = true;
  const pw = el("sc-password");
  try {
    const body = {
      stick_ip: el("sc-ip").value.trim(),
      version: el("sc-version").value.trim(),
      mode: el("sc-mode").value,
      method: el("sc-method").value,
      grant_path: el("sc-grant").value.trim(),
      password: pw.value,
    };
    const data = await api("/api/stick-channel", {
      method: "POST",
      body: JSON.stringify(body),
    });
    // Clear password field immediately after send (never keep in the DOM longer than needed).
    pw.value = "";
    if (!data.ok) {
      setBox("sc-result", plainError(data) + (data.output ? "\n\n" + data.output : ""), "bad");
      return;
    }
    setBox("sc-result", (data.output || "OK") + "\nexit=" + data.exit_code, "ok");
  } catch (err) {
    pw.value = "";
    setBox("sc-result", String(err), "bad");
  } finally {
    el("btn-stick-channel").disabled = false;
  }
}

el("btn-retry-key").onclick = refreshReady;
el("btn-confirm-key").onclick = confirmKey;
el("btn-ship").onclick = shipPrepare;
el("btn-break-glass").onclick = signBreakGlass;
el("bg-action").addEventListener("change", syncBreakGlassFields);
syncBreakGlassFields();
el("btn-stick-channel").onclick = runStickChannel;
el("version").addEventListener("input", validateVersionLocal);
el("channel").addEventListener("change", () => {
  if (state.ready) applyReady(state.ready);
  else refreshReady();
});
el("existing-tar").addEventListener("input", scheduleBakeCheck);
el("existing-tar").addEventListener("change", scheduleBakeCheck);
el("bake-dir").addEventListener("input", scheduleBakeCheck);
el("bake-dir").addEventListener("change", scheduleBakeCheck);
el("version").addEventListener("input", scheduleBakeCheck);

el("confirm-form").addEventListener("submit", (ev) => {
  const val = ev.submitter && ev.submitter.value;
  if (val === "yes") {
    // dialog closes via method=dialog; then commit
    setTimeout(shipCommit, 0);
  } else {
    state.pending = null;
    setBox("ship-result", "Cancelled. Nothing was uploaded.", "muted");
  }
});

refreshReady();
