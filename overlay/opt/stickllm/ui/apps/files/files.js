/* External script: the gateway CSP is script-src 'self' and blocks inline scripts. */
(function () {
  "use strict";
  if (typeof document === "undefined") return;
  const $ = (s) => document.querySelector(s);
  function parentTheme() {
    try {
      if (window.parent !== window) return window.parent.document.documentElement.dataset.theme || "";
    } catch (e) { /* cross-origin parent: ignore */ }
    return "";
  }
  function syncTheme() {
    let t = parentTheme();
    if (t !== "light" && t !== "dark") {
      t = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    }
    document.documentElement.dataset.theme = t;
  }
  syncTheme();
  try {
    if (window.parent !== window && typeof MutationObserver === "function") {
      new MutationObserver(syncTheme).observe(window.parent.document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    }
  } catch (e) { /* ignore */ }
  let root = "";
  let rel = "";
  let storageRoot = false;
  function say(text) {
    const el = $("#msg");
    if (el) el.textContent = text || "";
  }
  function fmtSize(n) {
    const x = Number(n) || 0;
    if (x <= 0) return "";
    if (x < 1024) return x + " B";
    if (x < 1024 * 1024) return (x / 1024).toFixed(1) + " KB";
    if (x < 1024 * 1024 * 1024) return (x / (1024 * 1024)).toFixed(1) + " MB";
    return (x / (1024 * 1024 * 1024)).toFixed(2) + " GB";
  }
  async function api(url, opt) {
    const r = await fetch(url, Object.assign({ cache: "no-store" }, opt || {}));
    if (r.status === 401) throw new Error("Pair this browser from StickLLM first.");
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.message || j.error || "Request failed");
    return j;
  }
  async function loadRoots() {
    const doc = await api("/api/files/roots");
    const box = $("#roots");
    if (!box) return;
    box.innerHTML = "";
    (doc.roots || []).forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = item.available ? item.label : item.label + " (not available)";
      btn.disabled = !item.available;
      if (item.id === root) btn.className = "on";
      btn.title = item.path || item.label || "";
      btn.addEventListener("click", () => { root = item.id; rel = ""; refresh(); });
      box.appendChild(btn);
    });
    if (!root) {
      const prefer = (doc.roots || []).find((item) => item.id === "data" && item.available)
        || (doc.roots || []).find((item) => item.id === "ssd_drive" && item.available)
        || (doc.roots || []).find((item) => item.id === "a0work" && item.available)
        || (doc.roots || []).find((item) => item.available);
      if (prefer) root = prefer.id;
    }
  }
  async function refresh() {
    try {
      await loadRoots();
      if (!root) {
        const list = $("#list");
        if (list) list.innerHTML = "";
        say("No folders are available.");
        return;
      }
      const doc = await api("/api/files/list?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(rel));
      storageRoot = !!doc.storage;
      const crumb = $("#crumb");
      if (crumb) crumb.textContent = root + (doc.path ? " / " + doc.path : "");
      const list = $("#list");
      if (!list) return;
      list.innerHTML = "";
      if (!doc.exists) say("That folder is not on the drive yet. Upload or create a folder to make it.");
      else say(storageRoot
        ? "Storage drive: vault, StickLink identity, settings, Docker, and /opt items stay protected."
        : "");
      (doc.entries || []).forEach((entry) => {
        const li = document.createElement("li");
        const meta = document.createElement("div");
        meta.className = "meta";
        const open = document.createElement("button");
        open.type = "button";
        open.className = "open";
        open.textContent = (entry.dir ? "Folder  " : "File  ") + entry.name;
        open.addEventListener("click", () => openEntry(entry));
        meta.appendChild(open);
        const sizeTxt = entry.dir ? (entry.protected ? (entry.protected_reason || "protected") : "") : fmtSize(entry.size);
        if (sizeTxt) {
          const sz = document.createElement("span");
          sz.className = "size";
          sz.textContent = sizeTxt;
          meta.appendChild(sz);
        }
        const del = document.createElement("button");
        del.type = "button";
        del.className = "danger";
        del.textContent = "Delete";
        const canDelete = entry.deletable !== false && !entry.protected && !entry.outside && !entry.symlink;
        del.disabled = !canDelete;
        if (!canDelete) del.title = entry.protected_reason || "Not deletable";
        else del.addEventListener("click", () => remove(entry));
        li.append(meta, del);
        list.appendChild(li);
      });
    } catch (e) {
      say(e.message || "Could not read that folder.");
    }
  }
  function join(name) { return rel ? rel + "/" + name : name; }
  function isOfficeName(name) {
    return /\.(pptx?|docx?|xlsx?|od[tsp]|pdf)$/i.test(String(name || ""));
  }
  function absUrl(path) {
    try { return new URL(path, window.location.origin).href; }
    catch (e) { return path; }
  }
  function parentDesk() {
    try {
      const p = window.parent;
      if (!p || p === window) return null;
      return p.stickDesk || null;
    } catch (e) {
      return null;
    }
  }
  /**
   * ISS-214 / FW1: same window type as the Browser desktop icon —
   * stickDesk.openBrowser(url, title) with app=false (Chromium --new-window:
   * address bar + StickLLM taskbar toggle). Never WinBox preview, never --app,
   * never window.open/_blank.
   */
  function openEntry(entry) {
    if (entry.outside || entry.symlink) { say("That link points outside the allowed folders."); return; }
    if (entry.dir) { rel = join(entry.name); refresh(); return; }
    const path = join(entry.name);
    const desk = parentDesk();
    if (!desk || typeof desk.openBrowser !== "function") {
      say("Open Files from the stick desktop to view files in a Browser window.");
      return;
    }
    try {
      let href;
      if (isOfficeName(entry.name)) {
        const doc = root === "a0work" ? path : (root + "/" + path);
        href = absUrl("/apps/docs/?open=" + encodeURIComponent(doc));
      } else {
        href = absUrl("/api/files/read?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(path));
      }
      desk.openBrowser(href, entry.name);
    } catch (e) {
      say(e.message || "Could not open that file.");
    }
  }
  async function remove(entry) {
    const name = entry && entry.name ? entry.name : String(entry || "");
    const isDir = !!(entry && entry.dir);
    let confirmPhrase = "";
    if (storageRoot && isDir) {
      const typed = window.prompt(
        "Delete folder \"" + name + "\" and everything inside?\nType DELETE_STORAGE to confirm.",
        ""
      );
      if (typed !== "DELETE_STORAGE") {
        say(typed == null ? "" : "Cancelled — type DELETE_STORAGE to delete a folder with files.");
        return;
      }
      confirmPhrase = "DELETE_STORAGE";
    } else if (!window.confirm("Delete " + name + "?")) {
      return;
    }
    try {
      const body = { root: root, path: join(name) };
      if (confirmPhrase) body.confirm = confirmPhrase;
      await api("/api/files/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      refresh();
    } catch (e) { say(e.message || "Could not delete that."); }
  }
  function bind() {
    const up = $("#up");
    if (up) up.addEventListener("click", () => {
      if (!rel) return;
      rel = rel.split("/").slice(0, -1).join("/");
      refresh();
    });
    const mkdir = $("#mkdir");
    if (mkdir) mkdir.addEventListener("click", async () => {
      const name = prompt("Folder name");
      if (!name) return;
      try {
        await api("/api/files/mkdir", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ root: root, path: join(name) }),
        });
        refresh();
      } catch (e) { say(e.message); }
    });
    const upload = $("#upload");
    if (upload) upload.addEventListener("change", async (ev) => {
      const file = ev.target.files && ev.target.files[0];
      ev.target.value = "";
      if (!file || !root) return;
      try {
        const r = await fetch("/api/files/upload?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(join(file.name)), {
          method: "POST",
          cache: "no-store",
          body: file,
        });
        if (r.status === 401) throw new Error("Pair this browser from StickLLM first.");
        const j = await r.json().catch(() => ({}));
        if (!r.ok || j.ok === false) throw new Error(j.message || j.error || "Upload failed");
        refresh();
      } catch (e) { say(e.message); }
    });
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => { bind(); refresh(); });
  } else {
    bind();
    refresh();
  }
})();
