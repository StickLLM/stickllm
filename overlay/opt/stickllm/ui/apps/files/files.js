/* External script: the gateway CSP is script-src 'self' and blocks inline scripts. */
(function () {
  "use strict";
  if (typeof document === "undefined") return;
  const $ = (s) => document.querySelector(s);
  // Follow the StickLLM theme. In a desktop window or the fallback panel the
  // parent page is same-origin and carries html[data-theme]; standalone tabs
  // fall back to the system colour scheme.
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
  function say(text) { $("#msg").textContent = text || ""; }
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
    box.innerHTML = "";
    (doc.roots || []).forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = item.available ? item.label : item.label + " (not available)";
      btn.disabled = !item.available;
      if (item.id === root) btn.className = "on";
      btn.addEventListener("click", () => { root = item.id; rel = ""; refresh(); });
      box.appendChild(btn);
    });
    if (!root) {
      // Prefer Agent Zero work (where the agent saves PDFs / files).
      const prefer = (doc.roots || []).find((item) => item.id === "a0work" && item.available)
        || (doc.roots || []).find((item) => item.available);
      if (prefer) root = prefer.id;
    }
  }
  async function refresh() {
    try {
      await loadRoots();
      if (!root) { $("#list").innerHTML = ""; say("No folders are available."); return; }
      const doc = await api("/api/files/list?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(rel));
      $("#crumb").textContent = root + (doc.path ? " / " + doc.path : "");
      const list = $("#list");
      list.innerHTML = "";
      if (!doc.exists) say("That folder is not on the drive yet. Upload or create a folder to make it.");
      else say("");
      (doc.entries || []).forEach((entry) => {
        const li = document.createElement("li");
        const open = document.createElement("button");
        open.type = "button";
        open.textContent = (entry.dir ? "Folder  " : "File  ") + entry.name;
        open.addEventListener("click", () => openEntry(entry));
        const del = document.createElement("button");
        del.type = "button";
        del.textContent = "Delete";
        del.addEventListener("click", () => remove(entry.name));
        li.append(open, del);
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
  /** Open in a StickLLM desk window (taskbar / title bar), never a naked fullscreen tab. */
  function openEntry(entry) {
    if (entry.outside || entry.symlink) { say("That link points outside the allowed folders."); return; }
    if (entry.dir) { rel = join(entry.name); refresh(); return; }
    const path = join(entry.name);
    const url = "/api/files/read?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(path);
    try {
      const p = window.parent;
      if (p && p !== window) {
        if (isOfficeName(entry.name) && typeof p.openStickApp === "function") {
          // OnlyOffice / docs in a desk WinBox (same as Agent Zero open_document).
          const doc = root === "a0work" ? path : (root + "/" + path);
          if (p.openStickApp("onlyoffice", doc)) return;
        }
        if (p.stickDesk && typeof p.stickDesk.openBrowser === "function") {
          // Tracked Chromium window with StickLLM taskbar toggle (kiosk).
          p.stickDesk.openBrowser(url, entry.name, true);
          return;
        }
        if (typeof p.openStickApp === "function" && p.stickDesk && p.stickDesk.handles && p.stickDesk.handles("files")) {
          // Desk is up but Browser helper missing — still avoid top-level fullscreen.
          if (p.stickDesk.openApp) { /* stay in Files; toast via parent */ }
        }
      }
    } catch (e) { /* cross-origin / no desk */ }
    // Last resort (LAN tab without desk helpers): named window, not _blank fullscreen.
    window.open(url, "stickllm-file-" + encodeURIComponent(entry.name).slice(0, 40), "noopener,width=1100,height=760");
  }
  async function remove(name) {
    if (!confirm("Delete " + name + "?")) return;
    try {
      await api("/api/files/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root: root, path: join(name) }),
      });
      refresh();
    } catch (e) { say(e.message || "Could not delete that."); }
  }
  $("#up").addEventListener("click", () => {
    if (!rel) return;
    rel = rel.split("/").slice(0, -1).join("/");
    refresh();
  });
  $("#mkdir").addEventListener("click", async () => {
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
  $("#upload").addEventListener("change", async (ev) => {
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
  refresh();
})();
