/* Set the visible textarea and use Notepad's own Save As.
 * StickLLM manual test (2026-12-08, test stick): added append / replace so a small model never has to
 * copy the whole document, turned a literal "\n" (backslash + n) into a new line, and made
 * save_as "NAME" write the file through /api/files instead of the browser file picker (the picker
 * needs a user click; without one Notepad shows a blocking alert and every later agent call times out). */
(function () {
  "use strict";
  function editor() {
    return document.getElementById("textEditor");
  }
  function nl(s) {
    s = String(s == null ? "" : s);
    return s.indexOf("\n") < 0 && s.indexOf("\\n") >= 0 ? s.split("\\n").join("\n") : s;
  }
  function setText(box, t) {
    box.value = t;
    box.dispatchEvent(new Event("input", { bubbles: true }));
    return { text: box.value };
  }
  window.stickllmApp = {
    describe: function () {
      return {
        id: "notepad",
        actions: ["set_text", "append", "replace", "save_as"],
        examples: [{ append: "butter" }, { replace: { old: "milk", new: "oat milk" } }, { set_text: "line 1\nline 2" }, { save_as: "notes.txt" }],
      };
    },
    state: function () {
      const box = editor();
      return { text: box ? box.value : "" };
    },
    act: function (action) {
      const box = editor();
      if (!box) return { ok: false, error: "no_editor" };
      action = action || {};
      if (Object.prototype.hasOwnProperty.call(action, "set_text")) return setText(box, nl(action.set_text));
      if (Object.prototype.hasOwnProperty.call(action, "append")) {
        const old = box.value, add = nl(action.append);
        return setText(box, old + (old && !old.endsWith("\n") ? "\n" : "") + add);
      }
      if (Object.prototype.hasOwnProperty.call(action, "replace")) {
        const r = action.replace;
        const o = nl(Array.isArray(r) ? r[0] : r && (r.old != null ? r.old : r.from));
        const n = nl(Array.isArray(r) ? r[1] : r && (r.new != null ? r.new : r.to));
        if (!o) return { ok: false, error: "bad_replace: use {\"replace\":{\"old\":\"A\",\"new\":\"B\"}}", state: { text: box.value } };
        if (box.value.indexOf(o) < 0) {
          const i = box.value.toLowerCase().indexOf(o.toLowerCase());
          if (i < 0) return { ok: false, error: "not_found: " + o, state: { text: box.value } };
          return setText(box, box.value.slice(0, i) + (n || "") + box.value.slice(i + o.length));
        }
        return setText(box, box.value.split(o).join(n || ""));
      }
      if (Object.prototype.hasOwnProperty.call(action, "save_as")) {
        const name = typeof action.save_as === "string" ? action.save_as.replace(/^\/+/, "").trim() : "";
        if (name) {
          // the files service lets Notepad save only in Home or the unlocked vault (stickllm_files.NOTEPAD_ROOTS)
          return fetch("/api/files/roots", { cache: "no-store", credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (rd) {
            const roots = (rd && rd.roots) || [];
            const pick = roots.find(function (x) { return x.id === "home" && x.available; })
              || roots.find(function (x) { return x.id === "vault" && x.available; });
            if (!pick) throw new Error("no_folder_available");
            return fetch("/api/files/text", {
              method: "POST", cache: "no-store", credentials: "same-origin",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ root: pick.id, path: name, text: box.value }),
            }).then(function (r) { r._root = pick.id; return r; });
          }).then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (j) {
              if (!r.ok || j.ok === false) return { ok: false, error: "save_failed: " + (j.error || j.message || r.status), state: { text: box.value } };
              return { text: box.value, saved: name, where: "Files > " + r._root };
            });
          }).catch(function (e) { return { ok: false, error: "save_failed: " + e, state: { text: box.value } }; });
        }
        if (typeof app !== "undefined" && app && typeof app.saveFileAs === "function") app.saveFileAs();
        else {
          const button = document.getElementById("butSaveAs");
          if (button) button.click();
        }
        return { text: box.value, save_as: true };
      }
      return { ok: false, error: "bad_action", state: { text: box.value } };
    },
  };
})();
