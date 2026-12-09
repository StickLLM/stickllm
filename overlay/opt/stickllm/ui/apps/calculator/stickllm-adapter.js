/* Press the on-screen calculator keys for an expression. */
(function () {
  "use strict";
  function screen() {
    const el = document.getElementById("screen");
    return el ? el.textContent : "";
  }
  function hasKey(key) {
    const buttons = document.querySelectorAll("#keys button");
    for (let i = 0; i < buttons.length; i++) {
      if (buttons[i].textContent === key) return true;
    }
    return false;
  }
  function pressKey(key) {
    const buttons = document.querySelectorAll("#keys button");
    for (let i = 0; i < buttons.length; i++) {
      if (buttons[i].textContent === key) {
        buttons[i].click();
        return true;
      }
    }
    return false;
  }
  window.stickllmApp = {
    describe: function () {
      return { id: "calculator", actions: ["expr"] };
    },
    state: function () {
      return { display: screen() };
    },
    act: function (action) {
      const expr = action && action.expr != null ? String(action.expr) : "";
      if (!expr) return { ok: false, error: "bad_expr", state: { display: screen() } };
      const keys = [];
      for (let i = 0; i < expr.length; i++) {
        const ch = expr[i];
        if (ch === " " || ch === "\t") continue;
        if (!hasKey(ch)) return { ok: false, error: "bad_key", state: { display: screen() } };
        keys.push(ch);
      }
      // Clear first so a new expr does not append onto leftover digits (e.g. 9×8 → 17832).
      pressKey("C") || pressKey("AC") || pressKey("CE");
      for (let i = 0; i < keys.length; i++) {
        if (!pressKey(keys[i])) return { ok: false, error: "bad_key", state: { display: screen() } };
      }
      return { display: screen() };
    },
  };
})();
