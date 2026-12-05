/* StickLLM Update Admin — localhost UI. Never displays seed bytes. */

async function api(path, opts) {
  const r = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, opts || {}));
  const text = await r.text();
  let data;
  try { data = JSON.parse(text); } catch (_) { data = { ok: false, error: text || r.statusText }; }
  if (!r.ok && data && !data.error) data.error = r.statusText;
  return data;
}

function el(id) { return document.getElementById(id); }

function show(id, obj, ok) {
  const node = el(id);
  if (typeof obj === "string") {
    node.textContent = obj;
  } else {
    node.textContent = JSON.stringify(obj, null, 2);
  }
  node.classList.remove("ok", "bad");
  if (ok === true) node.classList.add("ok");
  if (ok === false) node.classList.add("bad");
}

function fpShort(fp) {
  if (!fp) return "";
  return String(fp).slice(0, 19) + "…";
}

async function refreshStatus() {
  const [status, seed, cfg] = await Promise.all([
    api("/api/status"),
    api("/api/seed-status"),
    api("/api/config"),
  ]);
  const lines = [];
  lines.push("repo: " + (cfg.repo || "?"));
  if (cfg.default_token_exists) {
    lines.push("R2 token file: present (value never shown)");
  } else {
    lines.push("R2 token file: missing — publish needs it; sign still works offline");
  }
  if (seed && seed.present && seed.ok !== false) {
    lines.push("remembered key: " + seed.key_id + "  fp=" + fpShort(seed.fingerprint));
    lines.push("seed path: " + seed.path);
    el("seed-path").value = seed.path || el("seed-path").value;
  } else if (seed && seed.path) {
    lines.push("remembered path (USB missing?): " + (seed.path || cfg.seed_path || ""));
    lines.push("error: " + (seed.error || seed.message || "unavailable"));
    if (cfg.seed_path) el("seed-path").value = cfg.seed_path;
  } else {
    lines.push("remembered key: (none) — " + ((seed && seed.message) || "insert USB and remember path"));
    if (cfg.seed_path) el("seed-path").value = cfg.seed_path;
  }
  if (status.lab) {
    if (status.lab.ok) {
      lines.push("lab channel: v" + status.lab.version + (status.lab.notes ? " — " + status.lab.notes : ""));
    } else {
      lines.push("lab channel: " + (status.lab.error || "unreachable"));
    }
  }
  if (status.stable) {
    if (status.stable.ok) {
      lines.push("stable channel: v" + status.stable.version + (status.stable.notes ? " — " + status.stable.notes : ""));
    } else {
      lines.push("stable channel: " + (status.stable.error || "unreachable"));
    }
  }
  if (status.stick) {
    const s = status.stick;
    if (s.reachable) {
      lines.push("lab stick: reachable @ " + s.host + (s.version ? " (v" + s.version + ")" : ""));
      if (s.pubkey) {
        lines.push("stick trusts key_id=" + s.pubkey.key_id + " fp=" + fpShort(s.pubkey.fingerprint));
      } else if (s.pubkey_error) {
        lines.push("stick pubkey: " + s.pubkey_error);
      } else {
        lines.push("stick pubkey: (not fetched — use SSH or open stick Files)");
      }
    } else {
      lines.push("lab stick: " + (s.error || "unreachable") + " @ " + (s.host || "?"));
    }
  }
  show("status", lines.join("\n"));
}

async function scanDrives() {
  const data = await api("/api/drives");
  const box = el("drives");
  box.innerHTML = "";
  if (!data.ok) {
    box.textContent = data.error || "scan failed";
    return;
  }
  if (!data.drives || !data.drives.length) {
    box.innerHTML = "<p class='muted'>No removable drives found.</p>";
    return;
  }
  let any = false;
  for (const d of data.drives) {
    const seeds = d.seed_files || [];
    const div = document.createElement("div");
    div.className = "drive";
    const title = document.createElement("div");
    title.textContent = (d.root || "?") + (seeds.length ? "" : "  (no seed file found)");
    div.appendChild(title);
    for (const path of seeds) {
      any = true;
      const meta = (d.seed_meta && d.seed_meta[path]) || {};
      const row = document.createElement("div");
      row.textContent = path + (meta.key_id ? "  →  " + meta.key_id + "  fp=" + fpShort(meta.fingerprint) : "");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "Use this key";
      btn.onclick = () => {
        el("seed-path").value = path;
        rememberSeed();
      };
      row.appendChild(document.createElement("br"));
      row.appendChild(btn);
      div.appendChild(row);
    }
    box.appendChild(div);
  }
  if (!any) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No update-signing-seed.bin / seed.bin (32 bytes) on removable drives. Paste the path below.";
    box.appendChild(p);
  }
}

async function rememberSeed() {
  const path = el("seed-path").value.trim();
  const data = await api("/api/remember-seed-path", { method: "POST", body: JSON.stringify({ path }) });
  if (data.ok) {
    show("seed-info", {
      key_id: data.key_id,
      fingerprint: data.fingerprint,
      path: data.path,
      note: "Seed bytes are never returned to the browser.",
    }, true);
  } else {
    show("seed-info", data, false);
  }
  refreshStatus();
}

async function seedStatus() {
  const data = await api("/api/seed-status");
  show("seed-info", data, !!(data.ok && data.present));
}

async function doSign() {
  const body = {
    version: el("version").value.trim(),
    min_from: el("min-from").value.trim(),
    notes: el("notes").value.trim(),
    channel: el("sign-channel").value,
    existing_tar: el("existing-tar").value.trim() || null,
    slot_dir: el("slot-dir").value.trim() || null,
    out_dir: el("out-dir").value.trim() || null,
    seed_path: el("seed-path").value.trim() || null,
  };
  show("sign-result", "Signing… (offline OK; seed read from USB only)");
  el("btn-sign").disabled = true;
  try {
    const data = await api("/api/sign", { method: "POST", body: JSON.stringify(body) });
    show("sign-result", data, !!(data.ok && data.verify === "PASS"));
    if (data.ok && data.bundle_dir) {
      el("bundle-dir").value = data.bundle_dir;
      if (data.pubkey_file) el("pubkey-file").value = data.pubkey_file;
    }
  } finally {
    el("btn-sign").disabled = false;
  }
}

async function doPublish(dry) {
  const body = {
    bundle_dir: el("bundle-dir").value.trim(),
    pubkey_file: el("pubkey-file").value.trim() || null,
    channel: el("pub-channel").value,
    confirm_stable: el("confirm-stable").value.trim(),
    dry_run: !!dry,
  };
  show("pub-result", dry ? "Planning…" : "Publishing…");
  const btn = dry ? el("btn-dry") : el("btn-publish");
  btn.disabled = true;
  try {
    const data = await api("/api/publish", { method: "POST", body: JSON.stringify(body) });
    show("pub-result", data, !!data.ok);
    if (data.ok && !dry) refreshStatus();
  } finally {
    btn.disabled = false;
  }
}

async function fillDefaults() {
  const cfg = await api("/api/config");
  const d = (cfg && cfg.defaults) || {};
  if (d.existing_tar) el("existing-tar").value = d.existing_tar;
  if (d.out_dir) el("out-dir").value = d.out_dir;
  if (d.version) el("version").value = d.version;
  if (d.min_from) el("min-from").value = d.min_from;
  if (d.notes) el("notes").value = d.notes;
  el("sign-channel").value = "lab";
  el("slot-dir").value = "";
  const hint = el("path-hint");
  if (hint && d.note) hint.textContent = d.note + (d.existing_tar ? " Default tar: " + d.existing_tar : "");
  if (!d.existing_tar && d.fixture_tar) {
    el("existing-tar").value = d.fixture_tar;
    el("version").value = "0.0.0";
    show("sign-result", "No lab 0.8.17 tar; filled tiny fixture tar for UI smoke only.", false);
  }
}

el("btn-refresh-status").onclick = refreshStatus;
el("btn-scan").onclick = scanDrives;
el("btn-remember").onclick = rememberSeed;
el("btn-seed-status").onclick = seedStatus;
el("btn-sign").onclick = doSign;
el("btn-dry").onclick = () => doPublish(true);
el("btn-publish").onclick = () => doPublish(false);
el("btn-fill-defaults").onclick = fillDefaults;

refreshStatus();
fillDefaults();
