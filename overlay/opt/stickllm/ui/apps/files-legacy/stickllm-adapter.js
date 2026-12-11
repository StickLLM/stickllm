/* App agent + Agent Zero open_app: drive Files via /api/files (same hard excludes). */
(function () {
  "use strict";

  let root = "";
  let rel = "";
  let lastEntries = [];
  let lastMsg = "";
  let lastText = "";

  function api(url, opt) {
    return fetch(url, Object.assign({ cache: "no-store", credentials: "same-origin" }, opt || {})).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (r.status === 401) {
          const err = new Error("pair_required");
          err.code = "pair_required";
          throw err;
        }
        if (!r.ok || j.ok === false) {
          const err = new Error(j.message || j.error || "request_failed");
          err.code = j.error || "request_failed";
          throw err;
        }
        return j;
      });
    });
  }

  function join(name) {
    return rel ? rel + "/" + name : name;
  }

  function stateFrom(doc) {
    lastEntries = (doc && doc.entries) || lastEntries || [];
    return {
      id: "files",
      root: root,
      path: rel,
      entries: lastEntries.map(function (e) {
        return {
          name: e.name,
          dir: !!e.dir,
          size: e.size || 0,
          protected: !!e.protected,
          deletable: e.deletable !== false && !e.protected,
        };
      }),
      message: lastMsg || "",
      text: lastText || "",
    };
  }

  function quantumSourceName(id) {
    /* Map adapter root ids to Quantum source names that actually exist. */
    const map = {
      home: "Home",
      data: "Data models",
      strata_data: "Strata-data",
      experimental: "Experimental",
      ssd_drive: "SSD Data drive",
      ssd: "SSD Data drive",
      vault: "Vault",
      a0work: "Vault",
    };
    return map[id] || id;
  }

  function followQuantumView() {
    /* Drive FileBrowser Quantum's SPA only into a source Quantum actually has. */
    try {
      const source = quantumSourceName(root);
      const pathPart = String(rel || "").replace(/^\/+/, "");
      const go = function (allowed) {
        if (!allowed) return;
        const targetPath = "/files/" + encodeURIComponent(source) + "/" + pathPart;
        const router = window.__filebrowserRouter
          || (window.$nuxt && window.$nuxt.$router)
          || (window.__VUE_ROUTER__);
        if (router && typeof router.push === "function") {
          router.push(targetPath);
          return;
        }
        const base = (window.location.pathname || "/apps/files/").replace(/\/files\/.*$/, "/");
        const next = (base.replace(/\/?$/, "/")) + "files/" + encodeURIComponent(source) + (pathPart ? "/" + pathPart : "");
        if (window.history && typeof window.history.pushState === "function") {
          window.history.pushState({}, "", next);
          window.dispatchEvent(new PopStateEvent("popstate"));
        } else {
          window.location.hash = "#/files/" + encodeURIComponent(source) + "/" + pathPart;
        }
      };
      return fetch("/apps/files/api/settings/sources", { cache: "no-store", credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (doc) {
          const names = [];
          const list = (doc && (doc.sources || doc)) || [];
          if (Array.isArray(list)) {
            list.forEach(function (s) {
              const n = (s && (s.name || s.sourceName || s)) || "";
              if (n) names.push(String(n));
            });
          } else if (list && typeof list === "object") {
            Object.keys(list).forEach(function (k) { names.push(k); });
          }
          go(names.length === 0 || names.indexOf(source) >= 0);
        })
        .catch(function () { /* no follow on probe failure — avoids Home 403 */ });
    } catch (e) { /* view-follow is best-effort */ }
  }

  function refresh() {
    return api("/api/files/roots").then(function (rootsDoc) {
      const roots = rootsDoc.roots || [];
      if (!root) {
        /* Prefer Quantum-backed roots; never default to home (no Home source → 403). */
        const prefer = roots.find(function (item) { return item.id === "data" && item.available; })
          || roots.find(function (item) { return item.id === "ssd_drive" && item.available; })
          || roots.find(function (item) { return item.id === "vault" && item.available; })
          || roots.find(function (item) { return item.id !== "home" && item.available; })
          || roots.find(function (item) { return item.available; });
        if (prefer) root = prefer.id;
      }
      if (!root) {
        lastMsg = "No folders are available.";
        return { ok: true, state: stateFrom({ entries: [] }) };
      }
      return api("/api/files/list?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(rel)).then(function (doc) {
        lastMsg = "";
        followQuantumView();
        return { ok: true, state: stateFrom(doc) };
      });
    });
  }

  function fail(code, extra) {
    return refresh().then(function (st) {
      return Object.assign({ ok: false, error: code }, extra || {}, { state: st.state });
    }).catch(function () {
      return Object.assign({ ok: false, error: code }, extra || {}, { state: stateFrom({}) });
    });
  }

  function fullPath(path) {
    path = String(path || "").replace(/^\/+/, "");
    if (!path) return "";
    if (path.indexOf("/") >= 0 || !rel) return path;
    return join(path);
  }

  function act(action) {
    action = action || {};

    if (action.root) {
      root = String(action.root);
      rel = "";
      lastText = "";
      return refresh();
    }
    if (action.up) {
      if (!rel) return refresh();
      rel = rel.split("/").slice(0, -1).join("/");
      lastText = "";
      return refresh();
    }
    if (action.cd || action.open) {
      const name = String(action.cd || action.open || "");
      const hit = lastEntries.find(function (e) { return e.name === name; });
      if (hit && hit.dir) {
        rel = join(name);
        lastText = "";
        return refresh();
      }
      if (action.cd && name.indexOf("/") >= 0) {
        rel = name.replace(/^\/+/, "");
        lastText = "";
        return refresh();
      }
      return fail("not_a_folder");
    }
    if (action.list) {
      lastText = "";
      return refresh();
    }
    if (Object.prototype.hasOwnProperty.call(action, "mkdir")) {
      const name = String(action.mkdir || "").trim();
      if (!name) return fail("bad_name");
      return api("/api/files/mkdir", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root: root, path: join(name) }),
      }).then(function () { return refresh(); });
    }
    if (Object.prototype.hasOwnProperty.call(action, "write") || Object.prototype.hasOwnProperty.call(action, "write_text")
        || Object.prototype.hasOwnProperty.call(action, "upload_text")) {
      const spec = action.write || action.write_text || action.upload_text || {};
      const path = String(spec.path || spec.name || "").replace(/^\/+/, "");
      const text = spec.text == null ? "" : String(spec.text);
      if (!path) return fail("bad_path");
      return api("/api/files/text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root: root, path: fullPath(path), text: text }),
      }).then(function () { lastText = text; return refresh(); });
    }
    if (Object.prototype.hasOwnProperty.call(action, "read") || Object.prototype.hasOwnProperty.call(action, "read_text")) {
      const path = String(action.read || action.read_text || action.path || "").replace(/^\/+/, "");
      if (!path) return fail("bad_path");
      const full = fullPath(path);
      return fetch("/api/files/read?root=" + encodeURIComponent(root) + "&path=" + encodeURIComponent(full), {
        cache: "no-store",
        credentials: "same-origin",
      }).then(function (r) {
        if (r.status === 401) throw new Error("pair_required");
        if (!r.ok) throw new Error("read_failed");
        return r.text().then(function (text) {
          lastText = text;
          lastMsg = "Read " + full + " (" + text.length + " chars)";
          return refresh().then(function (st) {
            return { ok: true, text: text, path: full, state: st.state };
          });
        });
      }).catch(function (err) {
        return fail(String(err && err.message || err || "read_failed"));
      });
    }
    if (Object.prototype.hasOwnProperty.call(action, "delete") || Object.prototype.hasOwnProperty.call(action, "remove")) {
      const path = String(action.delete || action.remove || action.path || "").replace(/^\/+/, "");
      if (!path) return fail("bad_path");
      const full = fullPath(path);
      const hit = lastEntries.find(function (e) { return e.name === path || join(e.name) === full; });
      if (hit && (hit.protected || hit.deletable === false)) return fail("protected");
      const isDir = !!(hit && hit.dir);
      const msg = isDir
        ? "Delete folder \"" + path + "\" and everything inside?"
        : "Delete file \"" + path + "\"?";
      // No window.confirm (freezes under the agent). Caller confirms with "confirm": true.
      if (!(action.confirm === true || action.yes === true)) {
        lastMsg = msg + " Send the delete again with \"confirm\": true to do it.";
        return refresh().then(function (st) {
          return { ok: false, error: "confirm_required", hint: "add \"confirm\": true", state: st.state };
        });
      }
      return api("/api/files/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root: root, path: full }),
      }).then(function () { lastText = ""; return refresh(); });
    }
    if (Object.prototype.hasOwnProperty.call(action, "rename")) {
      const spec = typeof action.rename === "object" ? action.rename : { path: action.path, name: action.rename };
      const path = String(spec.path || "").replace(/^\/+/, "");
      const name = String(spec.name || spec.to || "").trim();
      if (!path || !name) return fail("bad_path");
      return api("/api/files/rename", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root: root, path: fullPath(path), name: name }),
      }).then(function () { return refresh(); });
    }
    if (Object.prototype.hasOwnProperty.call(action, "move")) {
      const spec = typeof action.move === "object" ? action.move : {};
      const path = String(spec.path || action.path || "").replace(/^\/+/, "");
      const dest = String(spec.dest || spec.to || "").replace(/^\/+/, "");
      if (!path || !dest) return fail("bad_path");
      return api("/api/files/move", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root: root, path: path, dest: dest }),
      }).then(function () { return refresh(); });
    }
    if (Object.prototype.hasOwnProperty.call(action, "search") || Object.prototype.hasOwnProperty.call(action, "query")) {
      const q = String(action.search || action.query || "");
      return api("/api/files/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root: root, path: rel, query: q }),
      }).then(function (doc) {
        const hits = doc.hits || [];
        lastMsg = "Search \"" + q + "\": " + hits.length + (doc.truncated ? "+ (truncated)" : "") + " hit(s)";
        return refresh().then(function (st) {
          return { ok: true, hits: hits, truncated: !!doc.truncated, state: st.state };
        });
      });
    }
    return fail("unknown_action");
  }

  window.stickllmApp = {
    describe: function () {
      return {
        id: "files",
        actions: [
          "root", "list", "cd", "open", "up", "mkdir", "write", "write_text", "upload_text",
          "read", "read_text", "delete", "remove", "rename", "move", "search",
        ],
        roots_hint: "data | strata_data | experimental | ssd_drive | vault | a0work | home | ssd",
      };
    },
    state: function () {
      return refresh().then(function (st) { return st.state; });
    },
    act: act,
  };

  refresh().catch(function () {});
})();
