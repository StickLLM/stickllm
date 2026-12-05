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
  function say(text) {
    const el = $("#msg");
    if (el) el.textContent = text || "";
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
      btn.addEventListener("click", () => { root = item.id; rel = ""; refresh(); });
      box.appendChild(btn);
    });
    if (!root) {
      const prefer = (doc.roots || []).find((item) => item.id === "a0work" && item.available)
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
      const crumb = $("#crumb");
      if (crumb) crumb.textContent = root + (doc.path ? " / " + doc.path : "");
      const list = $("#list");
      if (!list) return;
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
   * ISS-214 / FW1: open inside the stick kiosk desktop WinBox (title + taskbar).
   * Never window.open / _blank, and never stickDesk.openBrowser (native Chromium).
   */
  function openEntry(entry) {
    if (entry.outside || entry.symlink) { say("That link points outside the allowed folders."); return; }
    if (entry.dir) { rel = join(entry.name); refresh(); return; }
    const path = join(entry.name);
    const desk = parentDesk();
    if (!desk) {
      say("Open Files from the stick desktop to view files in a window.");
      return;
    }
    try {
      if (isOfficeName(entry.name)) {
        const doc = root === "a0work" ? path : (root + "/" + path);
        const href = "/apps/docs/?open=" + encodeURIComponent(doc);
        if (typeof desk.openAppWithUrl === "function") {
          desk.openAppWithUrl("onlyoffice", href, "Office");
          return;
        }
      }
      const readUrl = "/api/files/read?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(path);
      if (typeof desk.openFileWindow === "function") {
        desk.openFileWindow(readUrl, entry.name);
        return;
      }
      if (typeof desk.openAppWithUrl === "function") {
        desk.openAppWithUrl("fileview", readUrl, entry.name);
        return;
      }
      say("Desktop windows are not available yet — wait for the desk to finish loading.");
    } catch (e) {
      say(e.message || "Could not open that file.");
    }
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
