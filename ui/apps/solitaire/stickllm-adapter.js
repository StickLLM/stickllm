/* Read piles and click or drag cards in the visible Solitaire tab.
 * Does not change Solitaire rules. Cards are children of .cardTable, not of
 * .pile, so each card is matched to a pile by where it sits on screen.
 * Card names: rank A 2-9 T J Q K, then suit S H D C. "#" is a face-down card.
 */
(function () {
  "use strict";
  const NAMES = ["stock", "waste", "f1", "f2", "f3", "f4", "t1", "t2", "t3", "t4", "t5", "t6", "t7"];
  const SUITS = { 1: "S", 2: "H", 3: "D", 4: "C" };
  const RANKS = { 1: "A", 10: "T", 100: "J", 101: "Q", 102: "K" };
  const SETTLE_MS = 300;
  // v8: track progress so new_game is idempotent and a real loss can be flagged.
  let movesMade = 0;              // non-draw plays since deal (for new_game no-op)
  let sawStockEmpty = false;      // stock hit 0 during the current pass
  let progressSinceEmpty = false; // a real move since we last saw stock empty / recycle
  let stuckFlag = false;

  function pileEls() {
    return Array.prototype.slice.call(document.querySelectorAll(".pile"));
  }

  function cardName(el) {
    const match = String(el.className || "").match(/\bs(\d)c\d+r(\d+)\b/);
    if (!match) return "?";
    const rank = RANKS[Number(match[2])] || match[2];
    return rank + (SUITS[Number(match[1])] || "?");
  }

  function layout() {
    const piles = pileEls().map(function (el, i) {
      return { name: NAMES[i] || "p" + i, el: el, rect: el.getBoundingClientRect(), cards: [] };
    });
    const cards = Array.prototype.slice.call(document.querySelectorAll(".cardTable .card"));
    cards.forEach(function (el) {
      if (el.classList.contains("dragging")) return;
      const r = el.getBoundingClientRect();
      let best = null;
      piles.forEach(function (p) {
        if (p.rect.top > r.top + 6 || p.rect.left > r.left + 6) return;
        if (!best || p.rect.top > best.rect.top + 6 ||
            (Math.abs(p.rect.top - best.rect.top) <= 6 && p.rect.left > best.rect.left)) best = p;
      });
      if (best) best.cards.push({ el: el, z: Number(el.style.zIndex) || 0, up: el.classList.contains("faceUp") });
    });
    piles.forEach(function (p) { p.cards.sort(function (a, b) { return a.z - b.z; }); });
    return piles;
  }

  function find(piles, name) {
    for (let i = 0; i < piles.length; i++) if (piles[i].name === name) return piles[i];
    return null;
  }

  /* StickLLM manual test (2026-12-08): list the legal moves, best first, as exact app_act actions.
   * Same rules as stickllm_appagent/adapters/browser.py _solitaire_legal(). Lets a small model
   * choose a move instead of computing Klondike rules itself (like Tetris's `suggest`). */
  const RK = "A23456789TJQK";
  function cardsOf(s) {
    s = String(s || "").trim();
    if (!s || s === "-") return [];
    const out = [];
    s.split(/\s+/).forEach(function (t) {
      if (/^#+$/.test(t)) { for (let i = 0; i < t.length; i++) out.push("#"); }
      else if (/^[A2-9TJQK][SHDC]$/.test(t)) out.push(t);
    });
    return out;
  }
  function isRed(c) { return c[1] === "H" || c[1] === "D"; }
  function topUp(p) { const f = p.filter(function (c) { return c !== "#"; }); return f.length ? f[f.length - 1] : ""; }
  function fits(card, dst, piles) {
    const d = cardsOf(piles[dst]); const t = topUp(d);
    if (dst.charAt(0) === "f") {
      if (!t) return card[0] === "A";
      return card[1] === t[1] && RK.indexOf(card[0]) === RK.indexOf(t[0]) + 1;
    }
    if (!t) return card[0] === "K";
    return isRed(card) !== isRed(t) && RK.indexOf(card[0]) === RK.indexOf(t[0]) - 1;
  }
  function legalMoves(piles) {
    const F = ["f1", "f2", "f3", "f4"], T = ["t1", "t2", "t3", "t4", "t5", "t6", "t7"];
    const found = [], waste = [], tab = [];
    const w = cardsOf(piles.waste).filter(function (c) { return c !== "#"; });
    if (w.length) {
      const c = w[w.length - 1];
      for (const f of F) if (fits(c, f, piles)) { found.push({ move: "waste->" + f }); break; }
      for (const t of T) if (fits(c, t, piles)) { waste.push({ move: "waste->" + t }); break; }
    }
    for (const s of T) {
      const cards = cardsOf(piles[s]); const face = cards.filter(function (c) { return c !== "#"; });
      if (!face.length) continue;
      const down = cards.length - face.length; const top = face[face.length - 1];
      for (const f of F) if (fits(top, f, piles)) { found.push({ move: s + "->" + f }); break; }
      if (down > 0) {           // moving the whole face-up run turns over a card
        for (const t of T) if (t !== s && fits(face[0], t, piles)) {
          tab.push(face.length > 1 ? { move: s + "->" + t, card: face[0] } : { move: s + "->" + t }); break;
        }
      }
    }
    const all = found.concat(waste, tab);
    return all.length ? all.slice(0, 8) : [{ draw: true }];
  }

  function snapshot() {
    const piles = layout();
    const out = {};
    piles.forEach(function (p) {
      const shown = p.name === "stock" ? [] : p.cards.filter(function (c) { return c.up; }).map(function (c) { return cardName(c.el); });
      const down = p.cards.length - shown.length;
      out[p.name] = (down ? "#".repeat(Math.min(down, 24)) + " " : "") + (shown.join(" ") || (down ? "" : "-"));
      out[p.name] = out[p.name].trim();
    });
    const stock = find(piles, "stock");
    const score = document.querySelector(".gameScore");
    const legal = legalMoves(out);
    return {
      piles: out,
      stock_count: stock ? stock.cards.length : 0,
      won: !!document.querySelector(".card.won"),
      score: score ? String(score.textContent || "").trim() : "",
      legal_moves: legal,
      stuck: !!stuckFlag,
      help: "legal_moves = moves the game accepts now, best first. Top card is last. f1-f4 are foundations, t1-t7 tableau. #=face down. stuck=true means a full stock cycle with no new move — a real loss.",
    };
  }

  function scoreLooksFresh(score) {
    const s = String(score || "").trim();
    return !s || /^0\b/.test(s) || s.indexOf("0 /") === 0;
  }

  function onlyDraw(legal) {
    return Array.isArray(legal) && legal.length === 1 && legal[0] && legal[0].draw === true && !legal[0].move;
  }

  function resetDealTracking() {
    movesMade = 0;
    sawStockEmpty = false;
    progressSinceEmpty = false;
    stuckFlag = false;
  }

  function noteProgressMove() {
    movesMade += 1;
    progressSinceEmpty = true;
    stuckFlag = false;
  }

  function noteDrawResult(beforeStock, after) {
    const afterStock = after && after.stock_count != null ? after.stock_count : 0;
    const recycled = beforeStock === 0 || afterStock > beforeStock;
    if (recycled) {
      // Full stock cycle complete: emptied, then waste→stock. No new move + only draw → stuck.
      if (sawStockEmpty && !progressSinceEmpty && onlyDraw(after.legal_moves)) {
        stuckFlag = true;
      }
      sawStockEmpty = false;
      progressSinceEmpty = false;
    }
    if (afterStock === 0) sawStockEmpty = true;
    after.stuck = !!stuckFlag;
    return after;
  }

  function fire(target, type, x, y) {
    target.dispatchEvent(new MouseEvent(type, {
      bubbles: true, cancelable: true, view: window, clientX: x, clientY: y,
      button: 0, buttons: type === "mouseup" ? 0 : 1,
    }));
  }

  function clickEl(el) {
    const r = el.getBoundingClientRect();
    const x = r.left + Math.min(10, r.width / 2);
    const y = r.top + Math.min(10, r.height / 2);
    fire(el, "mousedown", x, y);
    fire(window, "mouseup", x, y);
  }

  function dragEl(el, toPile) {
    const a = el.getBoundingClientRect();
    const target = toPile.cards.length ? toPile.cards[toPile.cards.length - 1].el : toPile.el;
    const b = target.getBoundingClientRect();
    // Land the card exactly on the target so it overlaps no other pile.
    const sx = a.left + 10, sy = a.top + 10;
    const ex = b.left + 10, ey = b.top + 10;
    fire(el, "mousedown", sx, sy);
    for (let i = 1; i <= 6; i++) {
      fire(window, "mousemove", sx + (ex - sx) * i / 6, sy + (ey - sy) * i / 6);
    }
    fire(window, "mouseup", ex, ey);
  }

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function fingerprint() {
    return layout().map(key).join("|");
  }

  // Wait for animations and auto-moves to finish, then return value().
  async function settle(value) {
    await sleep(SETTLE_MS);
    let last = fingerprint();
    for (let i = 0; i < 40; i++) {
      await sleep(150);
      const now = fingerprint();
      // StickLLM manual test: a card still flying (class "dragging") is left out of layout(), so wait for it.
      if (now === last && !document.querySelector(".card.dragging")) break;
      last = now;
    }
    return value();
  }

  function key(p) {
    return p ? p.cards.map(function (c) { return cardName(c.el) + (c.up ? "+" : "-"); }).join(",") : "";
  }

  function fail(error) {
    return { ok: false, error: error, state: snapshot() };
  }

  async function doMove(action) {
    const parts = String(action.move).split("->").map(function (s) { return s.trim(); });
    if (parts.length !== 2) return fail("bad_move: use \"t3->f1\"");
    let piles = layout();
    let from = find(piles, parts[0]);
    let to = find(piles, parts[1]);
    if (!from || !to || from === to || parts[0] === "stock") return fail("bad_pile");
    const up = from.cards.filter(function (c) { return c.up; });
    if (!up.length) return fail("no_face_up_card");
    // Try the named card, else the top card, then longer runs (tableau to tableau).
    let tries = up.slice().reverse();
    if (parts[1].charAt(0) === "f") tries = tries.slice(0, 1);
    if (typeof action.card === "string") {
      const want = action.card.toUpperCase().replace("10", "T");
      tries = up.filter(function (c) { return cardName(c.el) === want; });
      if (!tries.length) return fail("card_not_face_up_on_" + parts[0]);
    }
    for (let i = 0; i < tries.length; i++) {
      const moving = tries[i].el;
      dragEl(moving, to);
      await settle(function () { return null; });
      piles = layout();
      to = find(piles, parts[1]);
      const landed = to && to.cards.some(function (c) { return c.el === moving; });
      if (landed) return snapshot();
      const still = find(piles, parts[0]).cards.some(function (c) { return c.el === moving; });
      if (!still) {
        // StickLLM manual test: on a busy kiosk the drop animation can outlast settle(); look again first.
        await sleep(700); await settle(function () { return null; });
        piles = layout(); to = find(piles, parts[1]);
        if (to && to.cards.some(function (c) { return c.el === moving || cardName(c.el) === cardName(moving); })) return snapshot();
        // The game drops an illegal card on the nearest legal pile instead.
        // That is not the move asked for, so take it back.
        const undo = document.getElementById("undoButton");
        if (undo) undo.click();
        await settle(function () { return null; });
        return fail("illegal_move");
      }
    }
    return fail("illegal_move");
  }

  async function act(action) {
    action = action || {};
    if (action.draw) {
      const stock = find(layout(), "stock");
      if (!stock) return fail("no_stock");
      const beforeStock = stock.cards.length;
      const top = stock.cards.length ? stock.cards[stock.cards.length - 1].el : stock.el;
      clickEl(top);
      const after = await settle(snapshot);
      return noteDrawResult(beforeStock, after);
    }
    if (typeof action.click === "string") {
      const pile = find(layout(), action.click);
      if (!pile) return fail("bad_pile");
      const top = pile.cards.length ? pile.cards[pile.cards.length - 1].el : pile.el;
      clickEl(top);
      const after = await settle(snapshot);
      noteProgressMove();
      return after;
    }
    if (typeof action.move === "string") {
      const before = fingerprint();
      const result = await doMove(action);
      if (result && result.ok === false) return result;
      if (fingerprint() !== before) noteProgressMove();
      return result;
    }
    if (action.new_game) {
      const cur = snapshot();
      // Idempotent: A0 often sends new_game twice at start. No moves + fresh score → no-op.
      if (movesMade === 0 && scoreLooksFresh(cur.score)) {
        return Object.assign({ ok: true }, cur);
      }
      const el = document.getElementById("newGameButton");
      if (!el) return fail("no_button");
      el.click();
      resetDealTracking();
      return settle(snapshot);
    }
    const button = action.undo ? "undoButton" : action.redo ? "redoButton" : "";
    if (button) {
      const el = document.getElementById(button);
      if (!el) return fail("no_button");
      el.click();
      return settle(snapshot);
    }
    return fail("unknown_action: use move, draw, click, undo, redo, or new_game");
  }

  window.stickllmApp = {
    describe: function () {
      return {
        id: "solitaire",
        actions: ["move", "draw", "click", "undo", "redo", "new_game"],
        examples: [{ move: "t3->f1" }, { move: "t2->t5", card: "9H" }, { draw: true }, { click: "t4" }, { undo: true }],
      };
    },
    state: snapshot,
    act: act,
  };
  // Test hook (FIX 4): drive stock-cycle / stuck tracking without a full Klondike DOM.
  window.stickllmApp._v8 = {
    noteDrawResult: noteDrawResult,
    noteProgressMove: noteProgressMove,
    resetDealTracking: resetDealTracking,
    trackers: function () {
      return {
        movesMade: movesMade,
        sawStockEmpty: sawStockEmpty,
        progressSinceEmpty: progressSinceEmpty,
        stuckFlag: stuckFlag,
      };
    },
  };
})();
