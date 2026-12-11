/* StickLLM desktop layout (DOM side). Plan: PLAN-desktop-ui.md.
 * Windows: WinBox.js 0.2.82, vendored at vendor/winbox-0.2.82/ (Apache-2.0,
 * see THIRD_PARTY_NOTICES.md). Loaded only when the desktop layout starts.
 * Runs after app.js and reuses its globals (openSettings, showApps,
 * lockVault, toast). Classic/mobile layout is left exactly as it was.
 * 0.5.6: the chat window is chat only. Settings, Models, the App Store,
 * the Agent and the Browser are their own desktop apps; installed catalog
 * apps get a desktop icon and a launcher entry; the taskbar carries the
 * Ephemeral/Vault switch (with unlock), Web (Internet/Tor/No internet),
 * and the model button. */
(function () {
  "use strict";
  const core = window.StickDeskCore;
  if (!core || !document.getElementById("app")) return;
  const WINBOX_SRC = "vendor/winbox-0.2.82/winbox.bundle.min.js";
  const store = core.localStore(window.localStorage);
  const $ = (s, r) => (r || document).querySelector(s);

  // Bundled starter apps: window size and the name shown in the launcher.
  const APPS = {
    files: { title: "Files", w: 920, h: 600 },
    notepad: { title: "Notepad", w: 780, h: 540 },
    calculator: { title: "Calculator", w: 360, h: 560 },
    minesweeper: { title: "Minesweeper", w: 940, h: 680 },
    solitaire: { title: "Solitaire", w: 1040, h: 720 },
    tetris: { title: "Tetris", w: 620, h: 760 },
    media: { title: "Media", w: 900, h: 600 },
    monitor: { title: "System monitor", w: 760, h: 540 },
  };
  const CHAT = "chat";
  const DIRECT_CHAT = "directchat";
  // StickLLM's own apps (0.5.6). Settings, Models and the App Store mount the
  // existing panels from index.html; Agent and catalog apps are iframes.
  const SYS = {
    // 0.6.5: one Agent Zero window (legacy StickLLM Chat chrome + icon retired).
    chat: { title: "Agent Zero", w: 1180, h: 800 },
    // ISS-078 / CW1: plain local-model chat separate from Agent Zero / Work mode.
    directchat: { title: "Direct Chat", w: 960, h: 720 },
    browser: { title: "Browser", w: 1180, h: 780 },
    // 0.8.3: real Linux terminal on the stick screen; tracked on the StickLLM
    // taskbar like Browser (minimise / restore via stickllm-control).
    terminal: { title: "Terminal", w: 900, h: 560 },
    agent: { title: "Agent Zero", w: 1180, h: 800 },
    store: { title: "App Store", w: 1000, h: 700 },
    models: { title: "Models", w: 1060, h: 740 },
    settings: { title: "Settings", w: 1000, h: 720 },
  };
  const GLYPH = {
    // agent: use agent-zero.png via iconFor() — not this SVG robot.
    directchat: '<svg viewBox="0 0 24 24"><path d="M21 11.5a8.5 8.5 0 01-8.5 8.5 8.6 8.6 0 01-3.8-.9L3 21l1.9-5.7a8.5 8.5 0 1116.1-3.8z"/></svg>',
    browser: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18"/></svg>',
    terminal: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12 15h5"/></svg>',
    store: '<svg viewBox="0 0 24 24"><path d="M5 8h14l-1 12H6z"/><path d="M9 8V6a3 3 0 016 0v2"/></svg>',
    models: '<svg viewBox="0 0 24 24"><rect x="5" y="5" width="14" height="14" rx="2"/><path d="M9 9h6v6H9zM9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/></svg>',
    settings: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 01-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 010-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 014 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 010 4h-.1a1.7 1.7 0 00-1.5 1z"/></svg>',
  };
  // Desktop order: Agent Zero once (no separate Chat icon), then Browser /
  // Terminal / Store; starter + catalog apps; Models/Settings at the end.
  // Terminal is stick-screen only (native X11) — omitted on LAN / StickLink.
  const FRONT = ["agent", "browser", "terminal", "store"];
  const BACK = ["models", "settings"];
  let catalog = [];         // [{id,title,label,color,svg,frame,running,state}] from app.js
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const catalogApp = (id) => catalog.find((a) => a.id === id) || null;
  // Stick kiosk Chromium loads via loopback; LAN / StickLink use the stick IP.
  function isLocal() {
    const h = location.hostname;
    return h === "127.0.0.1" || h === "localhost" || h === "::1" || h === "[::1]";
  }
  function appTitle(id) {
    if (has(SYS, id)) return SYS[id].title;
    if (has(APPS, id)) return APPS[id].title;
    const c = catalogApp(id);
    return c ? c.title : id;
  }
  function appOrder() {
    const front = isLocal() ? FRONT : FRONT.filter((id) => id !== "terminal");
    const withDirect = front.slice(0, 1).concat([DIRECT_CHAT], front.slice(1));
    return withDirect.concat(Object.keys(APPS), catalog.map((a) => a.id), BACK);
  }
  function hideTerminalOffStick() {
    document.querySelectorAll('a.deskIcon[data-starter="terminal"]').forEach((a) => {
      a.hidden = !isLocal();
    });
  }
  hideTerminalOffStick();

  let on = false;
  // Published by app.js (window.stickApp); absent until app.js has run.
  const appApi = () => window.stickApp || {};
  let wm = null;
  let ui = null;           // nodes we created
  let moved = [];          // [{node, parent, next}] to put back on leave
  let starting = null;

  function iconFor(id) {
    if (has(GLYPH, id)) {
      const s = document.createElement("span");
      s.className = "deskGlyph";
      s.innerHTML = GLYPH[id];
      return s;
    }
    if (id === "agent" || id === CHAT) {
      const s = document.createElement("span");
      s.className = "deskGlyph deskGlyphImg";
      s.innerHTML = '<img src="agent-zero.png?v=desk7" alt="Agent Zero">';
      return s;
    }
    const c = catalogApp(id);
    if (c) {
      const s = document.createElement("span");
      s.className = "deskGlyph deskGlyphCat";
      if (c.color) s.style.background = c.color;
      if (c.svg) s.innerHTML = /^\s*<svg/.test(c.svg) ? c.svg : '<svg viewBox="0 0 24 24">' + c.svg + "</svg>";
      else s.textContent = (c.label || c.title || "?").slice(0, 2);
      return s;
    }
    const g = $('#deskIcons a.deskIcon[data-starter="' + id + '"] .deskGlyph');
    if (g) return g.cloneNode(true);
    const s = document.createElement("span");
    s.className = "deskGlyph";
    return s;
  }
  function appHref(id) {
    const a = $('#deskIcons a.deskIcon[data-starter="' + id + '"]');
    return (a && a.getAttribute("href")) || "/apps/" + id + "/";
  }

  // 0.5.6: on the stick's own screen this page is a window on the Xfce
  // desktop (stickllm-xfce-open adds ?shell=xfce), which already gives real
  // windows and a taskbar, so "auto" keeps the classic page there.
  function hostShell() {
    try {
      if (/[?&]shell=xfce(?:&|$)/.test(location.search)) sessionStorage.setItem("stickllm.shell", "xfce");
      return sessionStorage.getItem("stickllm.shell") || "";
    } catch (e) { return ""; }
  }
  function wantDesktop() {
    if (hostShell() === "xfce" && core.readOverride(store) === "auto") return false;
    return core.detectLayout({
      pointerFine: matchMedia("(pointer:fine)").matches,
      hover: matchMedia("(hover:hover)").matches,
      width: window.innerWidth,
      height: window.innerHeight,
      override: core.readOverride(store),
    }) === "desktop";
  }

  function loadWinBox() {
    if (window.WinBox) return Promise.resolve(window.WinBox);
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = WINBOX_SRC;
      s.onload = () => (window.WinBox ? resolve(window.WinBox) : reject(new Error("WinBox missing")));
      s.onerror = () => reject(new Error("WinBox failed to load"));
      document.head.appendChild(s);
    });
  }

  function move(node, parent, before) {
    if (!node) return;
    moved.push({ node: node, parent: node.parentNode, next: node.nextSibling });
    parent.insertBefore(node, before || null);
  }
  function putBack() {
    for (let i = moved.length - 1; i >= 0; i--) {
      const m = moved[i];
      try { m.parent.insertBefore(m.node, m.next && m.next.parentNode === m.parent ? m.next : null); } catch (e) {}
    }
    moved = [];
  }

  // ---------- DOM ----------
  function el(tag, cls, html) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  }
  const SVG = {
    lockOpen: '<svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 017.7-1.5"/></svg>',
    lockShut: '<svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/></svg>',
    net: '<svg viewBox="0 0 24 24"><path d="M2 8.5a15 15 0 0120 0M5 12a10 10 0 0114 0M8.5 15.5a5 5 0 017 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/></svg>',
    web: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18"/></svg>',
    speaker: '<svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M16 8.5a4.5 4.5 0 010 7M18.5 6a8 8 0 010 12"/></svg>',
    speakerMute: '<svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M16 9l5 6M21 9l-5 6"/></svg>',
    netOff: '<svg viewBox="0 0 24 24"><path d="M2 8.5a15 15 0 0120 0M5 12a10 10 0 0114 0M8.5 15.5a5 5 0 017 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/><path d="M4 4l16 16"/></svg>',
    gear: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/></svg>',
    apps: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/></svg>',
    classic: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>',
  };

  function build() {
    const layer = el("div", "deskLayer");
    layer.id = "deskLayer";
    const wall = el("div", "deskWall");
    wall.id = "deskWall";
    wall.setAttribute("role", "list");
    wall.setAttribute("aria-label", "Desktop");
    // Single click: raise if already open, otherwise open. Double-click also
    // opens (Windows habit). Phone / coarse-pointer LAN clients cannot dblclick
    // reliably — the old raise-only click left Agent Zero / Minesweeper dead.
    wall.addEventListener("click", (e) => {
      const b = e.target.closest(".wallIcon");
      if (!b) return;
      if (raiseApp(b.dataset.app)) return;
      openApp(b.dataset.app);
    });
    wall.addEventListener("dblclick", (e) => {
      const b = e.target.closest(".wallIcon");
      if (b) openApp(b.dataset.app);
    });
    wall.addEventListener("keydown", (e) => {
      const b = e.target.closest(".wallIcon");
      if (b && e.key === "Enter") { e.preventDefault(); openApp(b.dataset.app); }
    });
    layer.appendChild(wall);

    const bar = el("nav", "taskbar");
    bar.id = "taskbar";
    bar.setAttribute("aria-label", "Taskbar");
    const start = el("button", "startBtn", '<span class="logo" aria-hidden="true"></span><span>Start</span>');
    start.type = "button";
    start.id = "startBtn";
    start.title = "Apps (Ctrl+Alt+Space)";
    start.setAttribute("aria-haspopup", "menu");
    start.setAttribute("aria-expanded", "false");
    start.addEventListener("click", (e) => { e.stopPropagation(); toggleLauncher(); });
    const tasks = el("div", "taskApps");
    tasks.id = "taskApps";
    tasks.setAttribute("role", "toolbar");
    tasks.setAttribute("aria-label", "Open windows");
    tasks.addEventListener("click", (e) => {
      const b = e.target.closest(".taskBtn");
      if (b && b.classList.contains("taskExt")) {
        // Like any taskbar: minimised -> restore, front -> minimise, else bring to front.
        const kind = b.dataset.kind || "browser";
        if (kind === "terminal") terminalOp(b.dataset.ext, "toggle");
        else browserOp(b.dataset.ext, "toggle");
        return;
      }
      if (b && wm) {
        // Native X11 windows (Browser / Terminal) sit above the desktop page,
        // so a "focused" WinBox behind them is not really in front. Raise it
        // (minimise the native windows) instead of minimising it.
        if (nativeCovers()) { yieldNative(); wm.focus(b.dataset.app); }
        else wm.taskbarClick(b.dataset.app);
      }
    });
    // Right-click a Browser/Terminal button: Restore / Minimise / Maximise / Close.
    tasks.addEventListener("contextmenu", (e) => {
      const b = e.target.closest(".taskBtn.taskExt");
      if (!b) return;
      e.preventDefault();
      showExtMenu(b);
    });
    const tray = el("div", "tray");
    tray.id = "deskTray";
    bar.append(start, tasks, tray);
    // WinBox blurs the active window on any body mousedown outside a window.
    // The taskbar and launcher must not count: "click the active window's
    // button to minimise it" needs the window to still be active at click.
    const keepFocus = (e) => e.stopPropagation();
    bar.addEventListener("mousedown", keepFocus);

    const launcher = el("div", "launcher");
    launcher.id = "launcher";
    launcher.addEventListener("mousedown", keepFocus);
    launcher.hidden = true;
    launcher.setAttribute("role", "dialog");
    launcher.setAttribute("aria-label", "Launcher");
    launcher.innerHTML =
      '<input type="search" class="launchSearch" id="launchSearch" placeholder="Search apps" aria-label="Search apps" autocomplete="off">' +
      '<div class="launchHead">Apps</div><div class="launchGrid" id="launchGrid" role="menu"></div>' +
      '<div class="launchFoot" id="launchFoot"></div>';
    const grid = launcher.querySelector("#launchGrid");
    const foot = launcher.querySelector("#launchFoot");
    const footBtn = (key, label, svg) => {
      const b = el("button", "launchAct", svg + "<span></span>");
      b.type = "button";
      b.dataset.act = key;
      b.querySelector("span").textContent = label;
      foot.appendChild(b);
      return b;
    };
    footBtn("apps", "App Store", SVG.apps);
    footBtn("settings", "Settings", SVG.gear);
    footBtn("lock", "Lock vault", SVG.lockShut).hidden = true;
    // 0.6.1: Power off (stick screen only; asks first).
    footBtn("power", "Power off", '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 3v9"/><path d="M6.3 7.5a8 8 0 1 0 11.4 0"/></svg>').hidden = !isLocal();
    launcher.addEventListener("click", (e) => {
      const it = e.target.closest(".launchItem");
      if (it) { toggleLauncher(false); openApp(it.dataset.app); return; }
      const act = e.target.closest(".launchAct");
      if (act) { toggleLauncher(false); launcherAction(act.dataset.act); }
    });
    launcher.querySelector("#launchSearch").addEventListener("input", filterLauncher);
    launcher.querySelector("#launchSearch").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        const first = [...grid.children].find((b) => !b.hidden);
        if (first) { e.preventDefault(); toggleLauncher(false); openApp(first.dataset.app); }
      } else if (e.key === "ArrowDown") {
        const first = [...grid.children].find((b) => !b.hidden);
        if (first) { e.preventDefault(); first.focus(); }
      }
    });
    grid.addEventListener("keydown", (e) => {
      const items = [...grid.children].filter((b) => !b.hidden);
      const i = items.indexOf(document.activeElement);
      if (i < 0) return;
      const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: 4, ArrowUp: -4 }[e.key];
      if (step) { e.preventDefault(); const n = items[i + step]; (n || (step < 0 ? launcher.querySelector("#launchSearch") : items[items.length - 1])).focus(); }
    });

    // Hidden parking spot for panels while their window is closed.
    const hold = el("div", "deskHold");
    hold.id = "deskHold";
    hold.hidden = true;
    document.body.append(layer, bar, launcher, hold);
    return { layer: layer, wall: wall, bar: bar, start: start, tasks: tasks, tray: tray, launcher: launcher, grid: grid, hold: hold };
  }

  // Wall icons and launcher entries, rebuilt when the installed set changes.
  let iconSig = "";
  function renderIcons() {
    if (!ui) return;
    const order = appOrder();
    const sig = order.join(",") + "|" + catalog.map((a) => a.title + a.color).join(",");
    if (sig === iconSig) return;
    iconSig = sig;
    ui.wall.textContent = "";
    ui.grid.textContent = "";
    order.forEach((id) => {
      const title = appTitle(id);
      const b = el("button", "wallIcon");
      b.type = "button";
      b.dataset.app = id;
      if (catalogApp(id)) b.dataset.catalog = "1";
      b.setAttribute("role", "listitem");
      b.title = "Open " + title + " (click; click again brings an open window to the front)";
      b.appendChild(iconFor(id));
      b.appendChild(el("span", "wallLabel")).textContent = title;
      ui.wall.appendChild(b);
      const l = el("button", "launchItem");
      l.type = "button";
      l.dataset.app = id;
      l.setAttribute("role", "menuitem");
      l.appendChild(iconFor(id));
      l.appendChild(el("span", "launchLabel")).textContent = title;
      ui.grid.appendChild(l);
    });
  }
  // Installed catalog apps come from app.js (the same /api/apps rows the App
  // Store shows). Windows of apps that were uninstalled are closed.
  function syncCatalog() {
    if (!on) return;
    const api = appApi();
    const next = api.deskCatalog ? api.deskCatalog() : [];
    const gone = catalog.filter((a) => !next.some((b) => b.id === a.id)).map((a) => a.id);
    catalog = next;
    gone.forEach((id) => { if (wm && wm.has(id)) wm.close(id, true); });
    renderIcons();
    renderTasks();
  }
  let catT = 0;
  function scheduleCatalog() { clearTimeout(catT); catT = setTimeout(syncCatalog, 80); }

  function filterLauncher() {
    const q = ui.launcher.querySelector("#launchSearch").value.trim().toLowerCase();
    ui.launcher.querySelectorAll(".launchItem").forEach((b) => {
      b.hidden = !!q && !b.textContent.toLowerCase().includes(q) && !b.dataset.app.includes(q);
    });
  }
  function toggleLauncher(force) {
    if (!ui) return;
    const open = force == null ? ui.launcher.hidden : !!force;
    ui.launcher.hidden = !open;
    ui.start.setAttribute("aria-expanded", String(open));
    ui.start.classList.toggle("on", open);
    if (open) {
      const lock = ui.launcher.querySelector('[data-act="lock"]');
      lock.hidden = vaultState() !== "open";
      const s = ui.launcher.querySelector("#launchSearch");
      s.value = "";
      filterLauncher();
      setTimeout(() => s.focus(), 0);
    }
  }
  function launcherAction(act) {
    if (act === "settings") openApp("settings");
    else if (act === "lock") { if (appApi().lockVault) appApi().lockVault(); }
    else if (act === "apps") openApp("store");
    else if (act === "power") powerOff();
  }
  // 0.6.1: kiosk Power off with confirm. The gateway only accepts it from the
  // stick's own screen (loopback) and only with confirm:true.
  // Native Browser/Terminal X11 windows sit above the desk page — window.confirm
  // (and the in-page modal) stay on that page and were hidden behind an open
  // browser. Yield natives first, then use the in-desk confirmBox.
  function powerOff() {
    if (!isLocal()) return;
    // Always minimise natives (bypass yieldNative debounce) so the confirm is visible.
    yieldBrowser();
    yieldTerminal();
    const api = appApi();
    const doPower = () => {
      if (api.toast) api.toast("Powering off\u2026");
      fetch("/api/system/power", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-StickLLM-Client": "ui" },
        body: JSON.stringify({ action: "poweroff", confirm: true }),
      }).then((r) => r.json().catch(() => ({}))).then((j) => {
        if (!j || !j.ok) { if (api.toast) api.toast((j && j.message) || "Power off failed"); }
      }).catch((e) => { if (api.toast) api.toast("Power off failed: " + e.message); });
    };
    const ask = () => {
      if (typeof api.confirmBox === "function") {
        api.confirmBox({
          title: "Power off",
          text: "Power off this computer now?\n\nUnsaved work in open apps is lost. Your vault, chats and models are kept.",
          ok: "Power off",
          danger: true,
          cb: doPower,
        });
        return;
      }
      if (window.confirm("Power off this computer now?\n\nUnsaved work in open apps is lost. Your vault, chats and models are kept.")) doPower();
    };
    // Brief beat so minimise hits the compositor before the modal paints.
    setTimeout(ask, 120);
  }

  // ---------- tray ----------
  function vaultState() {
    const t = (($("#popVault") || {}).textContent || "").trim().toLowerCase();
    if (t === "unlocked") return "open";
    if (t === "not set up") return "none";
    return "locked";
  }
  function buildTray() {
    const tray = ui.tray;
    // ONE mode control (ISS-127): shows the active mode; clicking opens the single
    // mode popup (#vaultPop) with Ephemeral / Vault / Public. app.js's
    // setSessionMode keeps every guard (vault unlocked, stale-response epoch).
    const mode = el("div", "trayMode");
    mode.id = "trayMode";
    mode.innerHTML =
      '<button type="button" class="tmCur" aria-haspopup="dialog" aria-expanded="false" aria-label="Session mode">' +
      '<span class="tmIcon"></span><span class="tmLabel"></span>' +
      '<svg class="tmChev" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></button>';
    mode.addEventListener("click", (e) => { e.stopPropagation(); toggleVaultPop(); });
    mode.addEventListener("mousedown", (e) => e.stopPropagation());
    // Model button: the model name opens the Models window.
    const model = el("button", "trayModel");
    model.type = "button";
    model.id = "trayModel";
    model.innerHTML = '<span class="dot"></span><span class="tmName"></span><span class="tmMeta"></span><span class="chipLoad tmLoad" hidden><span class="chipLoadFill"></span></span>';
    model.addEventListener("click", () => openApp("models"));
    // The old chip and its popover stay in the DOM (app.js writes to them)
    // but are parked out of sight.
    const chipWrap = el("div", "trayChip");
    chipWrap.hidden = true;
    tray.appendChild(chipWrap);
    move($("#statusChip"), chipWrap);
    move($("#statusPop"), chipWrap);
    const pairSrc = $(".topPair");
    let pair = null;
    if (pairSrc) {
      pair = pairSrc.cloneNode(true);
      pair.classList.remove("topPair");
      pair.classList.add("trayBtn", "trayPair");
      pair.addEventListener("click", (e) => { e.preventDefault(); pairSrc.click(); });
      ui.pairObs = new MutationObserver(() => { pair.dataset.state = pairSrc.dataset.state || ""; pair.title = pairSrc.title; });
      ui.pairObs.observe(pairSrc, { attributes: true });
    }
    const net = el("button", "trayBtn trayNet");
    net.type = "button";
    net.id = "trayNet";
    net.addEventListener("click", () => openSettings("network"));
    const audio = el("button", "trayBtn trayAudio");
    audio.type = "button";
    audio.id = "trayAudio";
    audio.innerHTML = SVG.speaker;
    audio.title = "Sound";
    audio.setAttribute("aria-label", "Sound");
    audio.addEventListener("click", (e) => { e.stopPropagation(); toggleAudioPop(); });
    const web = el("button", "trayBtn trayWeb");
    web.type = "button";
    web.id = "trayWeb";
    web.innerHTML = SVG.web;
    web.addEventListener("click", (e) => { e.stopPropagation(); toggleWebPop(); });
    const theme = el("button", "trayBtn trayTheme", '<svg viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z"/></svg>');
    theme.type = "button";
    theme.title = "Toggle theme";
    theme.setAttribute("aria-label", "Toggle light/dark theme");
    theme.addEventListener("click", () => { const t = $("#themeBtn"); if (t) t.click(); });
    const clock = el("div", "trayClock");
    clock.id = "trayClock";
    tray.append(mode, el("span", "traySep"), model, el("span", "traySep"));
    if (pair) tray.appendChild(pair);
    tray.append(audio, net, web, theme, clock);
    buildVaultPop();
    buildWebPop();
    buildAudioPop();
    syncTray();
    refreshWebTray();
    refreshAudioTray();
    const obs = new MutationObserver(syncTray);
    ["#popVault", "#popUplink", "#statusChip", "#popModel", "#popCtx", "#popBackend", "#unlockMsg"].forEach((s) => {
      const n = $(s);
      if (n) obs.observe(n, { childList: true, characterData: true, subtree: true, attributes: true });
    });
    document.querySelectorAll(".modeSeg [data-mode]").forEach((n) => obs.observe(n, { attributes: true }));
    ui.obs = obs;
    tickClock();
    ui.clockT = setInterval(tickClock, 15000);
  }

  // ---------- vault popover (taskbar) ----------
  function curMode() {
    const api = appApi();
    if (api.sessionMode) { const sm = api.sessionMode(); return sm === "vault" || sm === "public" ? sm : "ephemeral"; }
    const b = $(".modeSeg [data-mode].on");
    return b ? b.dataset.mode : "ephemeral";
  }
  function openSettings(sec) { if (appApi().openSettings) appApi().openSettings(sec); }

  // ---------- Web mode popover (Internet / Tor / No internet) ----------
  let webState = { mode: "internet", tor_ready: false, note: "" };
  function curWebMode() {
    const api = appApi();
    if (api.webMode) return api.webMode() || webState.mode || "internet";
    return webState.mode || "internet";
  }
  function buildWebPop() {
    const pop = el("div", "webPop");
    pop.id = "webPop";
    pop.hidden = true;
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Web");
    pop.innerHTML =
      '<div class="wpHead"><span class="wpIcon"></span><div><b class="wpTitle">Web</b><small class="wpSub">Stick browser only</small></div></div>' +
      '<div class="wpModes" role="radiogroup" aria-label="Web mode">' +
      '<button type="button" class="wpMode" data-web="internet"><span class="wpDot internet"></span><span class="wpLabel"><b>Internet</b><small>Normal uplink</small></span></button>' +
      '<button type="button" class="wpMode" data-web="tor"><span class="wpDot tor"></span><span class="wpLabel"><b>Tor</b><small>Anonymous via Tor</small></span></button>' +
      '<button type="button" class="wpMode" data-web="none"><span class="wpDot none"></span><span class="wpLabel"><b>No internet</b><small>Block public web</small></span></button>' +
      "</div>" +
      '<small class="wpNote">Tor applies to new Browser windows on the stick. StickLLM Settings / Wi-Fi stay direct. Remote LAN clients use their own network.</small>' +
      '<small class="wpStatus" hidden></small>' +
      '<button type="button" class="btn sm ghost wpSet">Network settings\u2026</button>';
    pop.addEventListener("mousedown", (e) => e.stopPropagation());
    pop.querySelectorAll(".wpMode").forEach((b) => {
      b.addEventListener("click", () => {
        const want = b.dataset.web;
        if (appApi().setWebMode) {
          appApi().setWebMode(want).then((j) => {
            syncWebMode(j);
            if (want !== "tor" || (j && j.tor_ready)) toggleWebPop(false);
          }).catch(() => {});
        }
      });
    });
    pop.querySelector(".wpSet").addEventListener("click", () => { toggleWebPop(false); openSettings("network"); });
    document.body.appendChild(pop);
    ui.webPop = pop;
  }
  function toggleWebPop(force) {
    if (!ui || !ui.webPop) return false;
    const pop = ui.webPop;
    const open = force == null ? pop.hidden : !!force;
    pop.hidden = !open;
    if (open) {
      toggleVaultPop(false);
      toggleLauncher(false);
      refreshWebTray();
      syncWebPop();
    }
    return true;
  }
  function syncWebMode(j) {
    if (j && typeof j === "object") {
      webState = {
        mode: j.mode || webState.mode || "internet",
        tor_ready: !!j.tor_ready,
        tor_active: !!j.tor_active,
        note: j.note || "",
      };
    }
    syncTray();
    syncWebPop();
  }
  function syncWebPop() {
    const pop = ui && ui.webPop;
    if (!pop) return;
    const mode = curWebMode();
    pop.dataset.mode = mode;
    pop.querySelectorAll(".wpMode").forEach((b) => {
      const on = b.dataset.web === mode;
      b.classList.toggle("on", on);
      b.setAttribute("aria-checked", String(on));
    });
    const st = pop.querySelector(".wpStatus");
    if (st) {
      let line = webState.note || "";
      if (mode === "tor" && !webState.tor_ready) line = line || "Tor is starting\u2026";
      st.textContent = line;
      st.hidden = !line;
    }
    const sub = pop.querySelector(".wpSub");
    if (sub) {
      sub.textContent = mode === "tor"
        ? (webState.tor_ready ? "Tor verified — use Browser app" : "Tor — verifying exit\u2026")
        : mode === "none" ? "No internet — public web blocked" : "Internet — normal uplink";
    }
    pop.querySelector(".wpIcon").innerHTML = SVG.web;
  }
  function refreshWebTray() {
    const api = appApi();
    const go = api.refreshWebMode ? api.refreshWebMode() : Promise.resolve(null);
    Promise.resolve(go).then((j) => { if (j) syncWebMode(j); }).catch(() => {});
  }
  let audioState = { volume: 0.65, muted: false, sinks: [], sources: [] };
  function buildAudioPop() {
    const pop = el("div", "webPop audioPop");
    pop.id = "audioPop";
    pop.hidden = true;
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Sound");
    pop.innerHTML =
      '<div class="wpHead"><span class="wpIcon"></span><div><b class="wpTitle">Sound</b><small class="wpSub">Speakers and mic</small></div></div>' +
      '<label class="apRow"><span>Volume</span><input type="range" id="apVol" min="0" max="100" step="1" value="65"></label>' +
      '<label class="apRow"><input type="checkbox" id="apMute"> Mute</label>' +
      '<label class="apRow"><span>Output</span><select id="apSink"></select></label>' +
      '<label class="apRow"><span>Input</span><select id="apSource"></select></label>' +
      '<div class="apActs"><button type="button" class="btn sm" id="apTest">Test sound</button></div>' +
      '<small class="wpNote">Choices persist on the settings partition and apply through PipeWire.</small>';
    pop.addEventListener("mousedown", (e) => e.stopPropagation());
    pop.querySelector(".wpIcon").innerHTML = SVG.speaker;
    const vol = pop.querySelector("#apVol");
    const mute = pop.querySelector("#apMute");
    const sink = pop.querySelector("#apSink");
    const source = pop.querySelector("#apSource");
    const apply = (extra) => {
      const api = appApi();
      if (!api.control) return;
      const body = Object.assign({
        volume: Number(vol.value) / 100,
        mute: !!mute.checked,
        sink_name: sink.selectedOptions && sink.selectedOptions[0]
          ? (sink.selectedOptions[0].dataset.name || sink.selectedOptions[0].textContent || "").trim()
          : undefined,
        source_name: source.selectedOptions && source.selectedOptions[0]
          ? (source.selectedOptions[0].dataset.name || source.selectedOptions[0].textContent || "").trim()
          : undefined,
      }, extra || {});
      api.control("audio_set", body).then((j) => {
        if (j && j.status) syncAudioState(j.status);
        else refreshAudioTray();
      }).catch(() => {});
    };
    vol.addEventListener("change", () => apply());
    mute.addEventListener("change", () => apply({ mute: mute.checked }));
    sink.addEventListener("change", () => apply({ sink_id: Number(sink.value) }));
    source.addEventListener("change", () => apply({ source_id: Number(source.value) }));
    pop.querySelector("#apTest").addEventListener("click", () => {
      const api = appApi();
      if (api.control) api.control("audio_test", {}).catch(() => {});
    });
    document.body.appendChild(pop);
    ui.audioPop = pop;
  }
  function toggleAudioPop(force) {
    if (!ui || !ui.audioPop) return false;
    const pop = ui.audioPop;
    const open = force == null ? pop.hidden : !!force;
    pop.hidden = !open;
    if (open) {
      toggleWebPop(false);
      toggleVaultPop(false);
      toggleLauncher(false);
      refreshAudioTray(true);
    }
    return true;
  }
  function syncAudioState(j) {
    if (!j || typeof j !== "object") return;
    audioState = {
      volume: typeof j.volume === "number" ? j.volume : audioState.volume,
      muted: !!j.muted,
      sinks: j.sinks || audioState.sinks || [],
      sources: j.sources || audioState.sources || [],
    };
    const btn = $("#trayAudio");
    if (btn) {
      btn.innerHTML = audioState.muted ? SVG.speakerMute : SVG.speaker;
      btn.title = audioState.muted ? "Sound (muted)" : "Sound";
      btn.classList.toggle("muted", !!audioState.muted);
    }
    const pop = ui && ui.audioPop;
    if (!pop || pop.hidden) return;
    const vol = pop.querySelector("#apVol");
    const mute = pop.querySelector("#apMute");
    const sink = pop.querySelector("#apSink");
    const source = pop.querySelector("#apSource");
    if (vol) vol.value = String(Math.round((audioState.volume || 0) * 100));
    if (mute) mute.checked = !!audioState.muted;
    const fill = (sel, rows) => {
      if (!sel) return;
      const cur = sel.value;
      sel.innerHTML = (rows || []).map((r) => {
        const nm = String(r.name || ("Device " + r.id)).replace(/[<>&]/g, "");
        return `<option value="${r.id}" data-name="${nm}"${r.default ? " selected" : ""}>${nm}</option>`;
      }).join("");
      if (cur && [...sel.options].some((o) => o.value === cur)) sel.value = cur;
    };
    fill(sink, audioState.sinks);
    fill(source, audioState.sources);
  }
  function refreshAudioTray(fillPop) {
    const api = appApi();
    if (!api.control) return;
    api.control("audio_status", {}).then((j) => {
      if (j && j.ok !== false) syncAudioState(j);
      if (fillPop) syncAudioState(j || audioState);
    }).catch(() => {});
  }
  const MODE_ICON = {
    ephemeral: '<svg viewBox="0 0 24 24"><path d="M12 3c3 4 6 7 6 11a6 6 0 01-12 0c0-4 3-7 6-11z"/></svg>',
    public: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18"/></svg>',
  };
  const MODE_LABEL = { ephemeral: "Ephemeral", vault: "Vault", public: "Public" };
  function buildVaultPop() {
    const pop = el("div", "vaultPop");
    pop.id = "vaultPop";
    pop.hidden = true;
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Session mode");
    pop.innerHTML =
      '<div class="mpOpts" role="radiogroup" aria-label="Session mode">' +
      '<button type="button" role="radio" class="mpOpt" data-tmode="ephemeral"><span class="mpIcon">' + MODE_ICON.ephemeral + '</span><span class="mpText"><b>Ephemeral</b><small>Nothing is saved. Locks the vault. Local models only.</small></span></button>' +
      '<button type="button" role="radio" class="mpOpt" data-tmode="vault"><span class="mpIcon tmLock"></span><span class="mpText"><b>Vault</b><small class="mpVaultSub"></small></span></button>' +
      '<button type="button" role="radio" class="mpOpt" data-tmode="public"><span class="mpIcon">' + MODE_ICON.public + '</span><span class="mpText"><b>Public</b><small>Your own cloud keys may be used. Cloud providers may see messages.</small></span></button>' +
      '</div>' +
      '<form class="vpUnlock" autocomplete="off"><input type="text" class="secret vpPass" placeholder="Vault passcode" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" data-lpignore="true" data-1p-ignore data-form-type="other" readonly aria-label="Vault passcode"><button class="btn primary sm">Unlock</button></form>' +
      '<small class="vpMsg" role="alert" hidden></small>' +
      '<div class="vpActs"><button type="button" class="btn sm ghost vpSet">Storage &amp; Vault settings\u2026</button></div>' +
      '<small class="vpKeys">Outside Public there is no cloud model access. Ctrl+Shift+L locks the vault and clears the chat.</small>';
    pop.addEventListener("mousedown", (e) => e.stopPropagation());
    const vpPass = pop.querySelector(".vpPass");
    if (vpPass) {
      const unlock = () => { try { vpPass.removeAttribute("readonly"); } catch (_) {} };
      vpPass.addEventListener("pointerdown", unlock);
      vpPass.addEventListener("touchstart", unlock, { passive: true });
      vpPass.addEventListener("focus", unlock);
    }
    pop.querySelector(".mpOpts").addEventListener("click", (e) => {
      const b = e.target.closest("[data-tmode]");
      if (!b) return;
      e.stopPropagation();
      chooseMode(b.dataset.tmode);
    });
    pop.querySelector(".vpUnlock").addEventListener("submit", (e) => {
      e.preventDefault();
      const v = pop.querySelector(".vpPass");
      const src = $("#vaultPass"), form = $("#unlockForm");
      if (!src || !form) { toggleVaultPop(false); openSettings("storage"); return; }
      if (!v.value) { showVpMsg("Enter the vault passcode."); v.focus(); return; }
      src.value = v.value;
      // Keep tray pass until unlock succeeds — clearing early re-prompted on Enter/fail.
      showVpMsg("Unlocking\u2026", true);
      // The Storage panel's own unlock form does the work (one code path).
      const done = () => {
        try { if (vaultState() === "open") v.value = ""; } catch (_) {}
      };
      if (form.requestSubmit) form.requestSubmit();
      else form.dispatchEvent(new Event("submit", { cancelable: true }));
      setTimeout(done, 800);
    });
    pop.querySelector(".vpSet").addEventListener("click", () => { toggleVaultPop(false); openSettings("storage"); });
    document.body.appendChild(pop);
    ui.vaultPop = pop;
  }
  // One popup, all choices (ISS-127).
  //   Ephemeral: lock the vault (if open) and go Ephemeral.
  //   Vault: locked -> ask for the passcode, then enter Vault; unlocked and
  //          already in Vault -> lock it (toggle); unlocked elsewhere -> enter Vault.
  //   Public: cloud keys allowed; everything else is blocked in code.
  function chooseMode(want) {
    const api = appApi();
    const v = vaultState();
    const m = curMode();
    if (want === "ephemeral") {
      toggleVaultPop(false);
      if (api.chooseEphemeral) api.chooseEphemeral();
      else if (api.setSessionMode) api.setSessionMode("ephemeral");
      return;
    }
    if (want === "vault") {
      if (v === "none") { toggleVaultPop(false); openSettings("storage"); return; }
      if (v !== "open") { ui.wantVault = true; syncTray(); const p = ui.vaultPop.querySelector(".vpPass"); if (p) setTimeout(() => p.focus(), 0); return; }
      if (m === "vault") { toggleVaultPop(false); if (api.lockVault) api.lockVault(); return; }
      toggleVaultPop(false);
      if (api.setSessionMode) api.setSessionMode("vault");
      return;
    }
    toggleVaultPop(false);
    if (want !== m && api.setSessionMode) api.setSessionMode("public");
  }
  function showVpMsg(t, info) {
    const m = ui && ui.vaultPop && ui.vaultPop.querySelector(".vpMsg");
    if (!m) return;
    m.textContent = t || "";
    m.hidden = !t;
    m.classList.toggle("info", !!info);
  }
  function toggleVaultPop(force, wantVault) {
    if (!ui || !ui.vaultPop) return false;
    const pop = ui.vaultPop;
    const open = force == null ? pop.hidden : !!force;
    pop.hidden = !open;
    ui.wantVault = open ? !!wantVault : false;
    const cur = $("#trayMode .tmCur");
    if (cur) cur.setAttribute("aria-expanded", String(open));
    if (open) {
      toggleWebPop(false);
      toggleLauncher(false);
      showVpMsg("");
      const um = $("#unlockMsg");
      if (um) { um.hidden = true; um.textContent = ""; }
      syncTray();
      if (vaultState() === "locked" && ui.wantVault) setTimeout(() => pop.querySelector(".vpPass").focus(), 0);
    }
    return true;
  }
  function tickClock() {
    const c = $("#trayClock");
    if (!c) return;
    const d = new Date();
    c.textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    c.title = d.toLocaleDateString([], { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  }
  function syncTray() {
    const net = $("#trayNet"), web = $("#trayWeb"), vault = $("#trayVault");
    const v = vaultState();
    const m = curMode();
    const txt = (s) => (($(s) || {}).textContent || "").trim();
    if (net) {
      const up = txt("#popUplink");
      const model = txt("#chipModel");
      let st = "unknown", label = "Network: checking";
      if (/not answering/i.test(model)) { st = "down"; label = "Network: stick not answering"; }
      else if (/^online$/i.test(up)) { st = "ok"; label = "Network: online (uplink)"; }
      else if (up && up !== "\u2014") { st = "local"; label = "Network: " + up + " (local only)"; }
      net.dataset.state = st;
      net.innerHTML = st === "ok" || st === "unknown" ? SVG.net : SVG.netOff;
      net.title = label + " \u2014 click for Network settings";
      net.setAttribute("aria-label", label);
    }
    if (web) {
      const wm = curWebMode();
      let st = wm, label = "Web: Internet (stick browser)";
      if (wm === "tor") label = webState.tor_ready ? "Web: Tor (verified)" : "Web: Tor verifying\u2026";
      else if (wm === "none") label = "Web: No internet (stick browser)";
      web.dataset.state = st;
      web.innerHTML = SVG.web;
      web.title = label + " \u2014 click to change";
      web.setAttribute("aria-label", label);
    }
    if (vault) {
      const label = v === "open" ? "Vault unlocked \u2014 click to lock or manage"
        : v === "none" ? "Vault not set up \u2014 click to set one up" : "Vault locked \u2014 click to unlock";
      vault.dataset.state = v;
      vault.innerHTML = v === "open" ? SVG.lockOpen : SVG.lockShut;
      vault.title = label;
      vault.setAttribute("aria-label", label);
    }
    const tm = $("#trayMode");
    if (tm) {
      tm.dataset.mode = m;
      tm.dataset.vault = v;
      const lock = v === "open" ? SVG.lockOpen : SVG.lockShut;
      tm.querySelector(".tmIcon").innerHTML = m === "vault" ? lock : (MODE_ICON[m] || "");
      tm.querySelector(".tmLabel").textContent = MODE_LABEL[m] || "Ephemeral";
      const tip = m === "public" ? "Public: cloud providers may receive messages you send"
        : m === "vault" ? "Vault: chats are saved encrypted; local models only"
        : "Ephemeral: nothing is saved; local models only";
      const cur = tm.querySelector(".tmCur");
      cur.title = tip + " \u2014 click to change mode";
      cur.setAttribute("aria-label", "Session mode: " + (MODE_LABEL[m] || "Ephemeral") + ". Click to change.");
    }
    const tb = $("#trayModel");
    if (tb) {
      const name = txt("#chipModel");
      const meta = txt("#chipMeta");
      const none = !name || /^none$/i.test(name) || name === "\u2014";
      const dot = $("#statusChip .dot");
      tb.querySelector(".dot").className = dot ? dot.className : "dot";
      tb.querySelector(".tmName").textContent = none ? "Open Model" : name;
      tb.querySelector(".tmMeta").textContent = none || !meta || meta === "?" ? "" : meta;
      tb.classList.toggle("none", none);
      const ld = $("#chipLoad"), lf = $("#chipLoadFill");
      const tl = tb.querySelector(".tmLoad");
      tl.hidden = !ld || ld.hidden;
      if (lf) tl.firstChild.style.width = lf.style.width;
      const pm = txt("#popModel"), ctx = txt("#popCtx"), be = txt("#popBackend");
      tb.title = none ? "No model loaded \u2014 click to open one"
        : "Model: " + (pm && pm !== "\u2014" ? pm : name) + (ctx && ctx !== "\u2014" ? " \u00b7 context " + ctx : "") + (be && be !== "\u2014" ? " \u00b7 " + be : "") + " \u2014 click for Models";
    }
    const pop = ui && ui.vaultPop;
    if (pop) {
      pop.dataset.vault = v;
      pop.dataset.mode = m;
      pop.querySelectorAll("[data-tmode]").forEach((b) => {
        const sel = b.dataset.tmode === m;
        b.classList.toggle("on", sel);
        b.setAttribute("aria-checked", String(sel));
      });
      const vb = pop.querySelector('[data-tmode="vault"] .tmLock');
      if (vb) vb.innerHTML = v === "open" ? SVG.lockOpen : SVG.lockShut;
      const vsub = pop.querySelector(".mpVaultSub");
      if (vsub) {
        vsub.textContent = v === "none" ? "No vault yet \u2014 click to set one up."
          : v !== "open" ? "Locked \u2014 click to unlock with your passcode."
          : m === "vault" ? "Unlocked \u2014 chats saved encrypted. Click to lock."
          : "Unlocked \u2014 click to save chats in the vault.";
      }
      pop.querySelector(".vpUnlock").hidden = !(v === "locked" && ui.wantVault);
      pop.querySelector(".vpSet").textContent = v === "none" ? "Set up a vault\u2026" : "Storage & Vault settings\u2026";
      const um = $("#unlockMsg");
      const msg = um && !um.hidden ? (um.textContent || "").trim() : "";
      const curMsg = pop.querySelector(".vpMsg").textContent;
      if (msg && !pop.hidden) showVpMsg(msg);
      else if (v === "open" && !pop.hidden && ui.wantVault) {
        ui.wantVault = false;
        toggleVaultPop(false);
        if (m !== "vault" && appApi().setSessionMode) appApi().setSessionMode("vault", { quiet: false });
      } else if (v === "open" && !pop.hidden && /Unlocking/.test(curMsg)) toggleVaultPop(false);
    }
  }

  // ---------- taskbar ----------
  let renderQ = false;
  function renderTasks() {
    if (renderQ) return;
    renderQ = true;
    requestAnimationFrame(() => {
      renderQ = false;
      if (!ui || !wm) return;
      const list = wm.list();
      const have = new Map([...ui.tasks.children].map((b) => [b.dataset.app, b]));
      list.forEach((w, i) => {
        let b = have.get(w.id);
        if (!b) {
          b = el("button", "taskBtn");
          b.type = "button";
          b.dataset.app = w.id;
          b.appendChild(iconFor(w.id));
          b.appendChild(el("span", "taskLabel"));
        }
        have.delete(w.id);
        b.querySelector(".taskLabel").textContent = w.title;
        b.classList.toggle("active", w.active);
        b.classList.toggle("min", w.min);
        b.setAttribute("aria-pressed", String(w.active));
        b.title = w.title + (w.min ? " (minimised) \u2014 click to restore" : w.active ? " \u2014 click to minimise" : " \u2014 click to bring to front");
        if (ui.tasks.children[i] !== b) ui.tasks.insertBefore(b, ui.tasks.children[i] || null);
      });
      browserWins.forEach((bw, j) => {
        const key = "chrome:" + (bw.id || j);
        let b = have.get(key);
        if (!b) {
          b = el("button", "taskBtn taskExt");
          b.type = "button";
          b.dataset.app = key;
          b.dataset.ext = String(bw.id || "");
          b.dataset.kind = "browser";
          b.appendChild(iconFor("browser"));
          b.appendChild(el("span", "taskLabel"));
          ui.tasks.appendChild(b);
        }
        have.delete(key);
        const label = bw.page_title || bw.title || "Browser";
        b.querySelector(".taskLabel").textContent = label;
        b.classList.toggle("active", !!bw.focused && !bw.minimised);
        b.classList.toggle("min", !!bw.minimised);
        b.setAttribute("aria-pressed", String(!!bw.focused && !bw.minimised));
        b.title = label + (bw.minimised ? " (minimised) \u2014 click to restore" : bw.focused ? " \u2014 click to minimise" : " \u2014 click to bring to front") + " \u00b7 right-click for more";
      });
      terminalWins.forEach((tw, j) => {
        const key = "term:" + (tw.id || j);
        let b = have.get(key);
        if (!b) {
          b = el("button", "taskBtn taskExt");
          b.type = "button";
          b.dataset.app = key;
          b.dataset.ext = String(tw.id || "");
          b.dataset.kind = "terminal";
          b.appendChild(iconFor("terminal"));
          b.appendChild(el("span", "taskLabel"));
          ui.tasks.appendChild(b);
        }
        have.delete(key);
        const label = tw.page_title || tw.title || "Terminal";
        b.querySelector(".taskLabel").textContent = label;
        b.classList.toggle("active", !!tw.focused && !tw.minimised);
        b.classList.toggle("min", !!tw.minimised);
        b.setAttribute("aria-pressed", String(!!tw.focused && !tw.minimised));
        b.title = label + (tw.minimised ? " (minimised) \u2014 click to restore" : tw.focused ? " \u2014 click to minimise" : " \u2014 click to bring to front") + " \u00b7 right-click for more";
      });
      have.forEach((b) => b.remove());
      document.body.classList.toggle("deskHasActive", !!wm.activeId());
    });
  }

  // ---------- windows ----------
  function frameHooks(frame, id) {
    // Clicks inside a same-origin app don't reach this page: focus the window
    // ourselves, and forward the global shortcuts (lock first of all).
    frame.addEventListener("load", () => {
      // A0 sometimes navigates the iframe to http://127.0.0.1:5099/ — pull it
      // back under same-origin /agent-zero/ before Chromium shows refused.
      if (id === CHAT || id === "agent") {
        try {
          const href = String((frame.contentWindow && frame.contentWindow.location && frame.contentWindow.location.href) || "");
          if (/:\/\/(127\.0\.0\.1|localhost|\[::1\])\:(5099|5443)\b/i.test(href)) {
            const api = appApi();
            const next = (api.deskAgent && api.deskAgent().href) || "/agent-zero/";
            const safe = (next && String(next).indexOf("/agent-zero") >= 0) ? next : "/agent-zero/";
            frame.src = safe;
            return;
          }
        } catch (_) { /* cross-origin refuse page — reloadChatAgentFrame handles */ }
        try { reloadChatAgentFrame(); } catch (_) {}
      }
      let w;
      try { w = frame.contentWindow; void w.document; } catch (e) { return; }
      try {
        w.addEventListener("pointerdown", () => { if (wm) wm.focus(id); }, true);
        // "Back to Apps" / "StickLLM" links point at the main page, which
        // refuses to be framed. In a window they mean "back to the desktop".
        w.addEventListener("click", (e) => {
          if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
          const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
          if (!a) return;
          let u;
          try { u = new URL(a.getAttribute("href"), w.location.href); } catch (_) { return; }
          if (u.origin !== location.origin || u.pathname !== "/") return;
          e.preventDefault();
          try { frame.blur(); window.focus(); } catch (_) {}
          if (wm) wm.minimize(id);
          if (u.hash === "#apps") toggleLauncher(true);
          else if (wm) wm.focus(CHAT);
        }, true);
        w.addEventListener("keydown", (e) => {
          if (!isGlobalKey(e)) return;
          e.preventDefault();
          e.stopPropagation();
          window.dispatchEvent(new KeyboardEvent("keydown", {
            key: e.key, code: e.code, ctrlKey: e.ctrlKey, shiftKey: e.shiftKey, altKey: e.altKey, metaKey: e.metaKey,
            repeat: e.repeat, bubbles: true, cancelable: true,
          }));
        }, true);
      } catch (e) {}
    });
  }
  function isGlobalKey(e) {
    const k = (e.key || "").toLowerCase();
    if (e.key === "F9" || e.key === "F10") return true;
    if (e.ctrlKey && e.shiftKey && k === "l") return true;
    if (e.ctrlKey && e.altKey && !e.shiftKey) return [" ", "w", "m", "n", "c", "arrowup"].includes(k);
    return false;
  }

  function appFrameLooksUnauthorized(frame) {
    try {
      const doc = frame.contentDocument;
      if (!doc) return false;
      const text = String((doc.body && doc.body.innerText) || "").trim();
      if (!text) return false;
      if (/pair_required|unauthorized/i.test(text)) return true;
      if (text.charAt(0) === "{") {
        try {
          const j = JSON.parse(text);
          return !!(j && (j.error === "pair_required" || j.error === "unauthorized"));
        } catch (_) {}
      }
      return false;
    } catch (_) {
      return false;
    }
  }
  function armAppFramePairRetry(frame, url) {
    // LAN / StickLink: apps-session cookie can lag the first iframe navigation,
    // so Minesweeper (and other /apps/*) intermittently paint 401 JSON. Reload
    // once after re-priming the session cookie.
    if (isLocal() || !url || String(url).indexOf("/apps/") < 0) return;
    let tries = 0;
    const onLoad = () => {
      if (tries >= 2) return;
      if (!appFrameLooksUnauthorized(frame)) return;
      tries += 1;
      const api = appApi();
      Promise.resolve(api.primeAppsSession ? api.primeAppsSession(true) : true)
        .then(() => new Promise((r) => setTimeout(r, 80)))
        .then(() => {
          try {
            const u = String(url);
            frame.src = u + (u.indexOf("?") >= 0 ? "&" : "?") + "_pairretry=" + tries;
          } catch (_) {}
        })
        .catch(() => {});
    };
    frame.addEventListener("load", onLoad);
  }
  function createWin(params, spec) {
    const wb = new window.WinBox(Object.assign(params, {
      root: ui.layer,
      class: ["no-full", "dk-win", "dk-" + spec.id],
    }));
    if (spec.mountNode) wb.mount(spec.mountNode);
    else {
      const f = document.createElement("iframe");
      f.name = "stickllm-" + spec.id;          // the app bridge answers Agent Zero for named apps
      f.title = spec.title;
      if (spec.url && typeof spec.url.then === "function") {
        spec.url.then((u) => {
          f.src = u || "about:blank";
          armAppFramePairRetry(f, u);
        }, () => { f.src = "about:blank"; });
      } else {
        f.src = spec.url;
        armAppFramePairRetry(f, spec.url);
      }
      // Explicit feature allow-list so Chat/Agent embeds can call getUserMedia
      // when the top page is a secure context (https://stick-ip/).
      f.setAttribute("allow", "microphone *; camera *; autoplay; clipboard-read; clipboard-write; fullscreen");
      f.setAttribute("allowfullscreen", "");
      // Paint containment: A0 token/tool DOM thrash stays inside the frame.
      f.style.cssText = "width:100%;height:100%;border:0;display:block;contain:strict;isolation:isolate";
      frameHooks(f, spec.id);
      wb.body.appendChild(f);
      // LAN / StickLink: Agent loads same-origin /agent-zero/ in the frame.
      // Offer a same-origin new tab if the frame stays blank (pair cookie lag).
      if (spec.id === "agent" && !isLocal()) {
        const bar = document.createElement("div");
        bar.className = "dkFrameFallback";
        bar.innerHTML = '<span>Agent Zero not showing?</span> <button type="button" class="btn sm">Open Agent Zero in a new tab</button> <button type="button" class="btn sm ghost" aria-label="Hide">×</button>';
        const [openBtn, hideBtn] = bar.querySelectorAll("button");
        openBtn.onclick = (ev) => { ev.stopPropagation(); openOutside("agent"); };
        hideBtn.onclick = (ev) => { ev.stopPropagation(); bar.remove(); };
        wb.body.appendChild(bar);
      }
      if (spec.popOut && wb.addControl) {
        wb.addControl({ index: 0, class: "wb-pop", image: POP_ICON, click: (ev) => { ev.stopPropagation(); spec.popOut(); } });
      }
    }
    return wb;
  }

  function setupBlocksA0() {
    const api = appApi();
    return !!(api.setupBlocksAgent && api.setupBlocksAgent())
      || document.body.classList.contains("setup-active")
      || !!(document.getElementById("setupWizard") && document.getElementById("setupWizard").classList.contains("show"));
  }
  function chatSpec(ag, opts) {
    // 0.6.5: Agent Zero window only — never mount StickLLM #app into WinBox
    // (that pulled the old thread UI onto the kiosk and distorted the desk).
    // 0.6.8: iframe only when HTTP is confirmed ready (opts.httpReady) — never
    // navigate to a dead /agent-zero/ or loopback port.
    ag = ag || (appApi().deskAgent ? appApi().deskAgent() : { installed: false, running: false });
    const embed = !!(opts && opts.httpReady) && !!(ag.installed && ag.running);
    if (embed) {
      return {
        id: CHAT, title: "Agent Zero", w: 1180, h: 800, pinned: true,
        url: urlFor("agent"), popOut: () => openOutside("agent"),
      };
    }
    return { id: CHAT, title: "Agent Zero", w: 1000, h: 720, pinned: true, mountNode: ui.agentPanel };
  }
  const POP_ICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23fff' stroke-width='2.2'%3E%3Cpath d='M14 4h6v6M20 4l-9 9M18 14v6H4V6h6'/%3E%3C/svg%3E";
  function urlFor(id, opts) {
    const api = appApi();
    return Promise.resolve(api.deskAppUrl ? api.deskAppUrl(id, opts) : "").then((u) => u || "");
  }
  // An app that refuses to be framed opens outside the desktop: a kiosk
  // Chrome window on the stick's own screen, a named tab on a paired laptop.
  function openOutside(id) {
    // Agent Zero: stay on same-origin /agent-zero/ even in a new tab.
    // :5443 handoff breaks StickLink (no tunnel to that port) and often fails
    // on LAN until a second self-signed cert is trusted.
    const pop = undefined;
    return urlFor(id, pop).then((u) => {
      if (!u) return;
      if (isLocal()) openBrowser(u, appTitle(id), true);
      else window.open(u, "stickllm-" + id);
    });
  }
  // Panels (Settings, Models, App Store, Agent setup) are mounted; WinBox
  // puts them back in their parking spot when the window closes.
  function mountSpec(id, node) {
    const a = SYS[id];
    return { id: id, title: a.title, w: a.w, h: a.h, mountNode: node };
  }
  // Wall icon id → WindowManager id. Agent Zero's desktop icon is "agent";
  // its WinBox is the pinned "chat" window.
  function winIdFor(id) {
    return id === "agent" ? CHAT : id;
  }
  // Raise an already-open WinBox (restore if minimised) — same as the
  // taskbar's focus/restore path (wm.focus), without the "click again to
  // minimise" toggle. Returns true when a window was found.
  function raiseApp(id) {
    if (!on || !wm) return false;
    const wid = winIdFor(id);
    if (!wm.has(wid)) return false;
    if (nativeCovers()) yieldNative();
    return wm.focus(wid);
  }
  // App the user tried to open while unpaired — reopen after pair succeeds.
  let pendingPairApp = "";
  function needsLanPair(id) {
    // Kiosk Chromium is always http://127.0.0.1/ — never show a pair dialog
    // for local Files / desk apps. Gateway also reports pair.local for loopback.
    if (isLocal()) return false;
    const api = appApi();
    try {
      if (api && typeof api.detectLocalHost === "function" && api.detectLocalHost()) return false;
      if (api && typeof api.isLocalMode === "function" && api.isLocalMode()) return false;
    } catch (_) {}
    if (id === CHAT || id === "agent" || id === DIRECT_CHAT) return true;
    if (has(APPS, id)) return true;
    if (catalogApp(id)) return true;
    return false;
  }
  function openAppWithUrl(id, url, titleOpt) {
    // Open (or reuse) a desk WinBox pointed at a same-origin URL
    // (e.g. OnlyOffice /apps/docs/?open=…). Lives inside the kiosk shell
    // with the normal title / taskbar toggle — never window.open / Chromium.
    if (!on || !wm) return null;
    if (nativeCovers()) yieldNative();
    const wid = winIdFor(id);
    const href = String(url || "");
    if (!href) return openApp(id);
    if (wm.has(wid)) {
      try {
        const w = wm.get(wid);
        const frame = w && w.body && w.body.querySelector && w.body.querySelector("iframe");
        if (frame) frame.src = href;
      } catch (_) {}
      return wm.focus(wid);
    }
    const title = String(titleOpt || "").trim()
      || (id === "onlyoffice" || id === "docs" ? "Office" : appTitle(id));
    const size = (has(SYS, id) && SYS[id]) || (has(APPS, id) && APPS[id]) || { w: 1100, h: 760 };
    return wm.open({
      id: wid,
      title: title,
      w: size.w || 1100,
      h: size.h || 760,
      url: href,
      popOut: () => openOutside(id),
    });
  }
  /** Files app: open a preview WinBox inside the kiosk desk (ISS-214 / FW1). */
  function openFileWindow(url, title) {
    if (!on || !wm) return null;
    if (nativeCovers()) yieldNative();
    const href = String(url || "");
    if (!href) return null;
    const label = String(title || "File").slice(0, 80) || "File";
    const safe = label.replace(/[^a-zA-Z0-9._-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48) || "file";
    const wid = "file-" + safe;
    if (wm.has(wid)) {
      try {
        const w = wm.get(wid);
        const frame = w && w.body && w.body.querySelector && w.body.querySelector("iframe");
        if (frame) frame.src = href;
        if (w && typeof w.setTitle === "function") w.setTitle(label);
      } catch (_) {}
      return wm.focus(wid);
    }
    return wm.open({
      id: wid,
      title: label,
      w: 1100,
      h: 760,
      url: href,
    });
  }
  function openApp(id) {
    if (!on || !wm) return null;
    // Opening/raising a WinBox app must bring it above Browser / Terminal.
    if (nativeCovers()) yieldNative();
    const api = appApi();
    // LAN / StickLink: /apps/* and /agent-zero/ need pair cookies. Without a
    // gate, WinBox opens a 401 JSON iframe and Agent Zero is a silent no-op.
    if (needsLanPair(id) && api.ensurePaired) {
      // Per-id gate: a shared _pairing promise used to open the *first* click's
      // app when Minesweeper was clicked during an Agent Zero pair — intermittent
      // "sometimes opens, sometimes doesn't" on the desk.
      if (!openApp._pairingById) openApp._pairingById = Object.create(null);
      if (openApp._pairingById[id]) return openApp._pairingById[id];
      openApp._pairingById[id] = Promise.resolve(api.ensurePaired())
        .then(async (ok) => {
          if (!ok) {
            pendingPairApp = id;
            if (api.toast) api.toast("Pair this browser with the code on the stick screen (F9). Files will open when pairing finishes.");
            return null;
          }
          pendingPairApp = "";
          try { if (api.startAppStatus) api.startAppStatus(); } catch (_) {}
          // Force a fresh apps-session cookie before the iframe navigates.
          try { if (api.primeAppsSession) await api.primeAppsSession(true); } catch (_) {}
          // Brief yield so Set-Cookie is visible to the iframe navigation.
          await new Promise((r) => setTimeout(r, 50));
          try { if (api.refreshStatus) await api.refreshStatus(); } catch (_) {}
          return openAppNow(id);
        })
        .catch(() => null)
        .finally(() => { if (openApp._pairingById) delete openApp._pairingById[id]; });
      return openApp._pairingById[id];
    }
    return openAppNow(id);
  }
  function openAppNow(id) {
    if (!on || !wm) return null;
    if (nativeCovers()) yieldNative();
    const api = appApi();
    if (id === CHAT) {
      // Wizard / mid vault-create owns the screen — do not open A0 yet.
      if (setupBlocksA0()) {
        if (api.toast) {
          api.toast(isLocal()
            ? "Finish setup or unlock the vault before opening Agent Zero."
            : "Pair this browser (stick screen F9), wait for the desktop to sync, then open Agent Zero.");
        }
        return null;
      }
      // ISS-076: a locked vault is not a gate. A0 runs ephemeral (RAM-only)
      // until unlock moves it onto the vault profile.
      try { if (api.ensureAgentZeroStarted) api.ensureAgentZeroStarted(); } catch (e) {}
      const cur = wm.get(CHAT);
      // Already showing the embed — just raise it (no reload thrash).
      if (cur && !cur.agentPanel) return wm.focus(CHAT);
      const openPanel = (ag) => {
        const w = wm.open(chatSpec(ag, { httpReady: false }));
        if (w) { w.agentPanel = true; startChatAgentPoll(); }
        return w;
      };
      const ag0 = api.deskAgent ? api.deskAgent() : {};
      // Always show Waiting/Install panel first; upgrade to iframe only after
      // agentHttpReady (never navigate to a dead port on first paint).
      if (cur && cur.agentPanel) {
        renderAgentPanel(ag0);
        startChatAgentPoll();
        return cur;
      }
      const w = openPanel(ag0);
      Promise.resolve(api.refreshAgentLink ? api.refreshAgentLink() : null)
        .then(() => (api.agentHttpReady ? api.agentHttpReady(true) : Promise.resolve(false)))
        .then((ok) => {
          if (!ok || setupBlocksA0() || !wm || !wm.has(CHAT) || !chatWinIsPanel()) return;
          const ag = api.deskAgent ? api.deskAgent() : ag0;
          if (ag.installed && ag.running) upgradeChatToAgent(ag);
          else renderAgentPanel(ag);
        })
        .catch(() => {});
      return w;
    }
    if (id === DIRECT_CHAT) {
      // ISS-078 / CW1: plain local-model chat — independent of Agent Zero and
      // works even when the vault is locked (Ephemeral/Public) or A0 is stopped.
      const appEl = $("#app");
      if (!appEl) return null;
      if (!ui.sideObs) chatSidebar();
      const w = wm.open(mountSpec(DIRECT_CHAT, appEl));
      try {
        if (api.sessionMode && api.sessionMode() === "vault" && api.vaultOpen && api.vaultOpen() && api.loadVaultChats) {
          api.loadVaultChats().catch(() => {});
        } else if (api.renderConvs) {
          api.renderConvs();
        }
      } catch (_) {}
      setTimeout(() => { try { const box = $("#input"); if (box) box.focus(); } catch (_) {} }, 20);
      return w;
    }
    if (id === "settings") {
      const w = wm.open(mountSpec("settings", ui.settings));
      if (api.openSettings && !$("#settings .setScroll > section:not([hidden])")) api.openSettings("general");
      return w;
    }
    if (id === "models") {
      const w = wm.open(mountSpec("models", ui.models));
      if (!$("#sec-models:not([hidden]), #sec-downloads:not([hidden])", ui.models) && api.showSec) api.showSec("models");
      if (api.refreshModels) try { api.refreshModels(); } catch (e) {}
      return w;
    }
    if (id === "store") {
      const w = wm.open(mountSpec("store", ui.store));
      if (api.refreshApps) api.refreshApps().then(scheduleCatalog, () => {});
      return w;
    }
    if (id === "agent") {
      // 0.6.3: Agent launcher opens the main Chat (A0) window.
      return openApp(CHAT);
    }
    if (id === "browser") { openBrowser("", "Browser"); return true; }
    if (id === "terminal") { openTerminal(); return true; }
    if (has(APPS, id)) {
      const a = APPS[id];
      return wm.open({ id: id, title: a.title, w: a.w, h: a.h, url: appHref(id) });
    }
    const c = catalogApp(id);
    if (c) {
      if (c.frame === false) { openOutside(id); return true; }
      return wm.open({ id: id, title: c.title, w: 1180, h: 780, url: urlFor(id), popOut: () => openOutside(id) });
    }
    return null;
  }
  // 0.6.2 (A3): the Agent window shows Agent Zero's page only once it
  // answers. While it installs or starts the window shows "Starting… step X
  // of 6", a bar and Retry, polls every 1.5 s and switches by itself; it
  // never shows a "refused to connect" page.
  let agentPoll = null;
  function stopAgentPoll() { if (agentPoll) { clearInterval(agentPoll); agentPoll = null; } }
  function agentWinIsPanel() { const w = wm && wm.get("agent"); return !!(w && w.agentPanel); }
  // 0.6.7: Chat (pinned Agent Zero) used startChatAgentPoll without a
  // definition — after a remote pair the Install/Unlock panel stayed forever
  // until F5. Poll like the legacy Agent window and swap in the embed.
  let chatAgentPoll = null;
  function stopChatAgentPoll() {
    if (chatAgentPoll) { clearInterval(chatAgentPoll); chatAgentPoll = null; }
  }
  function chatWinIsPanel() {
    const w = wm && wm.get(CHAT);
    return !!(w && w.agentPanel);
  }
  let chatUpgradeLock = null;
  function upgradeChatToAgent(ag) {
    if (!wm || setupBlocksA0()) return null;
    // Single-flight: openApp + startChatAgentPoll must not close+reopen thrash
    // (that paints splash / "Unable to load" / refused-to-connect on reload).
    if (chatUpgradeLock) return chatUpgradeLock;
    const api = appApi();
    const go = () => {
      stopChatAgentPoll();
      chatFrameReloadN = 0;
      const cur = wm.get(CHAT);
      if (cur && cur.agentPanel) wm.close(CHAT, true);
      else if (cur && !cur.agentPanel) { try { wm.focus(CHAT); } catch (_) {} return cur; }
      return wm.open(chatSpec(ag || (api.deskAgent ? api.deskAgent() : {}), { httpReady: true }));
    };
    // Confirm HTTP before swapping panel → iframe (no refused-to-connect).
    const run = api.agentHttpReady
      ? Promise.resolve(api.agentHttpReady(true)).then((ok) => {
          if (!ok || setupBlocksA0() || !wm) {
            if (wm && wm.has(CHAT) && chatWinIsPanel()) {
              renderAgentPanel(ag || (api.deskAgent ? api.deskAgent() : {}));
              startChatAgentPoll();
            }
            return null;
          }
          return go();
        }).catch(() => null)
      : Promise.resolve(go());
    chatUpgradeLock = Promise.resolve(run).finally(() => { chatUpgradeLock = null; });
    return chatUpgradeLock;
  }
  function startChatAgentPoll() {
    const api = appApi();
    stopChatAgentPoll();
    let kicks = 0;
    let ticks = 0;
    const tick = () => {
      if (!wm || !wm.has(CHAT) || !chatWinIsPanel()) { stopChatAgentPoll(); return; }
      if (setupBlocksA0()) { stopChatAgentPoll(); return; }
      ticks += 1;
      const kick = () => {
        // Reboot unlock: keep asking A0 to start while the panel is up.
        if (kicks < 8 && api.ensureAgentZeroStarted) {
          kicks += 1;
          try { api.ensureAgentZeroStarted(); } catch (_) {}
        }
      };
      kick();
      if (!api.refreshAgentLink) return;
      Promise.resolve(api.refreshAgentLink())
        .then(() => (api.agentHttpReady ? api.agentHttpReady(true) : Promise.resolve(false)))
        .then((ok) => {
          const now = api.deskAgent ? api.deskAgent() : {};
          if (!chatWinIsPanel()) return;
          // Prefer HTTP-ready; after ~20s of "running" still on panel, force embed
          // so Ready is never a dead end when csrf probes flap.
          // Upgrade only when HTTP-ready — never force-embed; user opens A0.
          if (ok && now.running) upgradeChatToAgent(now);
          else renderAgentPanel(now);
        }).catch(() => {});
    };
    tick();
    chatAgentPoll = setInterval(tick, 1500);
  }
  /** Do not force-embed without agentHttpReady — leaves Waiting panel + poll. */
  function forceChatEmbed(ag) {
    if (!wm || setupBlocksA0()) return null;
    const api = appApi();
    if (chatWinIsPanel()) {
      renderAgentPanel(ag || (api.deskAgent ? api.deskAgent() : {}));
      startChatAgentPoll();
    }
    return null;
  }
  /** Same-origin /agent-zero/ that loaded before pair cookies → blank / pair_required. */
  function chatFrameNeedsReload(frame) {
    if (!frame) return false;
    try {
      const href = String((frame.contentWindow && frame.contentWindow.location && frame.contentWindow.location.href) || "");
      if (!href || href === "about:blank") return true;
      const text = String((frame.contentDocument && frame.contentDocument.body && frame.contentDocument.body.innerText) || "");
      return /pair_required|not paired|pair this browser|unauthorized|agent_not_running|refused to connect|err_connection_refused|unable to load agent zero|could not get data|this site can.?t be reached|err_empty_response/i.test(text);
    } catch (_) {
      return false;
    }
  }
  let chatFrameReloadAt = 0;
  let chatFrameReloadN = 0;
  function reloadChatAgentFrame() {
    if (!wm || !wm.has(CHAT)) return false;
    if (setupBlocksA0()) return false;
    const cur = wm.get(CHAT);
    if (!cur || cur.agentPanel) return false;
    const frame = cur.body && cur.body.querySelector ? cur.body.querySelector("iframe") : null;
    if (!chatFrameNeedsReload(frame)) { chatFrameReloadN = 0; return false; }
    const now = Date.now();
    // Cap reload thrash (pair_required / blank) — in-place only, never close+reopen.
    if (now - chatFrameReloadAt < 4000) return false;
    if (chatFrameReloadN >= 3) return false;
    chatFrameReloadAt = now;
    chatFrameReloadN += 1;
    const api = appApi();
    const href = (api.deskAgent && api.deskAgent().href) || "/agent-zero/";
    try {
      // Same-origin embed only — never poke raw 127.0.0.1:5099.
      const next = (href && String(href).indexOf("/agent-zero") >= 0) ? href : "/agent-zero/";
      frame.src = next + (next.indexOf("?") >= 0 ? "&" : "?") + "_r=" + chatFrameReloadN;
    } catch (_) {}
    return true;
  }
  /** After remote pair: resume the app that triggered pairing, else Chat / A0. */
  async function onPaired() {
    if (!on) {
      evaluate();
      await new Promise((r) => setTimeout(r, 120));
    }
    if (!on || !wm) return;
    const resume = pendingPairApp;
    pendingPairApp = "";
    if (resume) {
      try {
        const api = appApi();
        try { if (api.primeAppsSession) await api.primeAppsSession(true); } catch (_) {}
        await new Promise((r) => setTimeout(r, 50));
        openAppNow(resume);
      } catch (_) {}
      return;
    }
    if (setupBlocksA0()) return;
    const api = appApi();
    try { if (api.refreshAgentLink) await api.refreshAgentLink(); } catch (_) {}
    const ag = api.deskAgent ? api.deskAgent() : {};
    if (!wm.has(CHAT)) {
      openApp(CHAT);
      return;
    }
    const cur = wm.get(CHAT);
    if (cur && cur.agentPanel) {
      renderAgentPanel(ag);
      startChatAgentPoll(); // upgrades only after agentHttpReady
      try { wm.focus(CHAT); } catch (_) {}
      return;
    }
    if (reloadChatAgentFrame()) {
      try { wm.focus(CHAT); } catch (_) {}
      return;
    }
    try { wm.focus(CHAT); } catch (_) {}
  }
  function openAgent() {
    // 0.6.5+: Agent launcher opens the pinned Chat window (same HTTP-ready path).
    return openApp(CHAT);
  }
  // Explicit Open Agent Zero only — single-flight so mash clicks are ignored.
  let openA0Busy = false;
  let openA0Flight = null;
  function renderAgentPanel(ag) {
    const p = ui && ui.agentPanel;
    if (!p) return;
    ag = ag || {};
    const api = appApi();
    const vaultOpen = !!(api.vaultOpen && api.vaultOpen()) || !!ag.vaultUnlocked;
    const st = String(ag.status || "");
    // ISS-076: only an open vault needs settings; locked is ephemeral A0, not a gate.
    const settingsGap = vaultOpen && st === "settings_missing";
    const working = !settingsGap && (st === "installing" || st === "starting" || st === "locked"
      || (ag.installed && !ag.running && st !== "error" && st !== "pull_failed" && st !== "stopped")
      || openA0Busy);
    const pct = Number.isFinite(Number(ag.progress)) && ag.progress !== null && ag.progress !== "" ? Math.max(0, Math.min(99, Math.round(Number(ag.progress)))) : null;
    let line;
    if (settingsGap) line = ag.message || "USB settings still locked — unlock the vault again.";
    else if (openA0Busy) {
      line = ag.running
        ? "Agent Zero is running — opening…"
        : (ag.message || (ag.step ? "Starting… step " + ag.step + " of " + (ag.steps || 6) : "Starting Agent Zero…"));
    }
    else if (st === "locked" || working) line = ag.message || (ag.step ? "Starting… step " + ag.step + " of " + (ag.steps || 6) : "Starting Agent Zero…");
    else if (st === "error" || st === "pull_failed") line = ag.message || "Agent Zero did not start.";
    else if (!ag.installed && !ag.preinstalled) line = ag.state && ag.state !== "Not installed" ? ag.state : "Agent Zero is not installed yet.";
    else if (ag.running) line = "Agent Zero is ready.";
    else line = ag.message || ag.state || "Agent Zero is installed — open to start.";
    p.querySelector(".apState").textContent = line;
    const bar = p.querySelector(".apBar");
    if (bar) {
      bar.hidden = !working;
      const fill = bar.querySelector("i");
      if (fill) fill.style.width = (pct !== null ? pct : (openA0Busy ? 12 : 5)) + "%";
      bar.classList.toggle("indet", pct === null);
    }
    const inst = p.querySelector(".apInstall");
    const retry = p.querySelector(".apRetry");
    const store = p.querySelector(".apStore");
    if (inst) {
      if (settingsGap) {
        // 0.6.7: stale Install/Open/Retry while locked confused first-boot.
        openA0Busy = false;
        inst.hidden = false;
        inst.disabled = false;
        inst.classList.remove("busy");
        inst.dataset.mode = "unlock";
        inst.textContent = "Unlock vault";
      } else if (openA0Busy) {
        // Keep Starting… while Open is in flight — status polls must not
        // re-enable the button (that caused mash-click restarts).
        inst.hidden = false;
        inst.disabled = true;
        inst.classList.add("busy");
        inst.dataset.mode = "open";
        inst.textContent = "Starting…";
      } else if (ag.running) {
        // Running but still on Waiting panel: keep Open so csrf wait / upgrade
        // can be retried — never leave the user with no way into A0.
        inst.hidden = false;
        inst.disabled = false;
        inst.classList.remove("busy");
        inst.dataset.mode = "open";
        inst.textContent = "Open Agent Zero";
      } else if (working || ag.busy) {
        inst.hidden = false;
        inst.disabled = true;
        inst.classList.add("busy");
        inst.dataset.mode = "open";
        inst.textContent = "Starting…";
      } else {
        const showInstall = !!ag.needsInstall && !ag.installed && !ag.preinstalled;
        const showOpen = (!!ag.installed || !!ag.preinstalled) && !ag.running && !ag.needsInstall;
        inst.hidden = !(showInstall || showOpen);
        inst.disabled = !!ag.busy;
        inst.classList.toggle("busy", !!ag.busy);
        inst.dataset.mode = showOpen ? "open" : "install";
        inst.textContent = showOpen
          ? (ag.busy ? "Starting…" : "Open Agent Zero")
          : (ag.busy ? "Installing…" : "Install Agent Zero");
      }
    }
    if (retry) {
      // Hide Retry while locked, starting, or already running — reboot unlock
      // must not leave Open/Retry/Store looking like a failed install.
      retry.hidden = settingsGap || working || openA0Busy || !!ag.busy || !ag.installed
        || !!ag.needsInstall || !!ag.running || st === "installing" || st === "starting";
      retry.disabled = st === "installing" || st === "starting" || working || openA0Busy;
    }
    if (store) store.hidden = settingsGap || working || openA0Busy || !!ag.busy || !!ag.running;
  }
  // The Browser is a real Chrome window on the stick's screen (kiosk),
  // placed over the desktop like the other windows (stickllm-control). On a
  // paired laptop the page is already in a browser: a new tab → Browser home
  // so session / Web mode status is visible (remote tabs are not Incognito /
  // Tor — those apply to stick Chromium only).
  // Browser icon / unframeable apps: a real Chromium window on the stick's
  // screen (stickllm-control browser_open). app=true opens a bare app window
  // for one site; the Browser icon gets a normal window with an address bar.
  function openBrowser(url, title, app) {
    const api = appApi();
    if (!isLocal() || !api.control) {
      window.open(url || "/browser-home.html", "_blank", "noopener");
      return;
    }
    const r = (ui && ui.layer) ? ui.layer.getBoundingClientRect()
      : { width: window.innerWidth || 1280, height: window.innerHeight || 800 };
    const k = window.devicePixelRatio || 1;
    const bx = window.screenX || 0, by = window.screenY || 0;
    const w = Math.min(1180, Math.round(r.width - 80)), h = Math.min(780, Math.round(r.height - 60));
    const geo = { x: Math.round((bx + (r.width - w) / 2) * k), y: Math.round((by + 30) * k), w: Math.round(w * k), h: Math.round(h * k) };
    api.control("browser_open", { url: url || "", title: title || "Browser", app: !!app, geometry: geo }).then((res) => {
      if (res && res.ok === false) {
        // No Chromium/screen (e.g. cog kiosk): fall back to a page tab.
        if ((res.error === "no_browser" || res.error === "no_display") && url) window.open(url, "_blank");
        if (api.toast) api.toast(res.message || res.error || "The browser could not start");
        return;
      }
      if (api.toast) api.toast((res && res.downloads === "vault" ? "Downloads go to the vault." : "Downloads are off while the vault is locked.") + " Drag the title bar to move it; the taskbar minimises and restores it.");
      pollBrowser();
    }).catch((e) => { if (api.toast) api.toast("Browser: " + e.message); });
  }
  // 0.8.3: Linux terminal on the stick screen (stickllm-control terminal_open).
  // Tracked on the StickLLM taskbar like Browser. Remote clients get a toast only.
  function openTerminal() {
    const api = appApi();
    if (!isLocal() || !api.control) {
      if (api.toast) api.toast("Terminal opens only on the stick screen.");
      return;
    }
    api.control("terminal_open", {}).then((res) => {
      if (res && res.ok === false) {
        if (api.toast) api.toast(res.message || res.error || "The terminal could not start");
        return;
      }
      if (api.toast) api.toast("Terminal opened. The taskbar minimises and restores it.");
      pollTerminal();
    }).catch((e) => { if (api.toast) api.toast("Terminal: " + e.message); });
  }
  // Window ops go to the compositor (stickllm-control browser_window / terminal_window,
  // which talk to the X11 window manager via wmctrl). Taskbar height reserved when maximising.
  function browserOp(id, op) {
    const api = appApi();
    if (!api.control || !id) return Promise.resolve(null);
    const taskbar = Math.round(48 * (window.devicePixelRatio || 1));
    return api.control("browser_window", { id: id, op: op, taskbar: taskbar }).then((res) => {
      if (res && res.ok === false && res.error === "not_found") { pollBrowser(); return res; }
      if (res && res.ok === false && api.toast) api.toast(res.message || "That window could not be changed");
      const bw = browserWins.find((x) => x.id === id);
      if (bw && res && res.window) Object.assign(bw, { minimised: res.window.minimised, focused: res.window.focused, maximised: res.window.maximised });
      renderTasks();
      setTimeout(pollBrowser, 600);
      return res;
    }).catch(() => { pollBrowser(); return null; });
  }
  function terminalOp(id, op) {
    const api = appApi();
    if (!api.control || !id) return Promise.resolve(null);
    const taskbar = Math.round(48 * (window.devicePixelRatio || 1));
    return api.control("terminal_window", { id: id, op: op, taskbar: taskbar }).then((res) => {
      if (res && res.ok === false && res.error === "not_found") { pollTerminal(); return res; }
      if (res && res.ok === false && api.toast) api.toast(res.message || "That window could not be changed");
      const tw = terminalWins.find((x) => x.id === id);
      if (tw && res && res.window) Object.assign(tw, { minimised: res.window.minimised, focused: res.window.focused, maximised: res.window.maximised });
      renderTasks();
      setTimeout(pollTerminal, 600);
      return res;
    }).catch(() => { pollTerminal(); return null; });
  }
  // Native X11 windows sit above the desktop page.
  function browserCovers() { return browserWins.some((x) => x && !x.minimised); }
  function terminalCovers() { return terminalWins.some((x) => x && !x.minimised); }
  function nativeCovers() { return browserCovers() || terminalCovers(); }
  function yieldBrowser() {
    browserWins.filter((x) => x && !x.minimised).forEach((x) => { x.minimised = true; browserOp(x.id, "minimise"); });
  }
  function yieldTerminal() {
    // Prefer one-shot server yield (all orphans + tracked). Per-id fallback
    // if the new action is missing on an older stickllm-control.
    const api = appApi();
    const taskbar = Math.round(48 * (window.devicePixelRatio || 1));
    if (api.control && isLocal()) {
      api.control("terminal_yield", { taskbar: taskbar }).then((res) => {
        if (res && res.ok === false) {
          terminalWins.filter((x) => x && !x.minimised).forEach((x) => terminalOp(x.id, "minimise"));
          return;
        }
        terminalWins.forEach((x) => { if (x) x.minimised = true; });
        setTimeout(pollTerminal, 400);
      }).catch(() => {
        terminalWins.filter((x) => x && !x.minimised).forEach((x) => terminalOp(x.id, "minimise"));
      });
      return;
    }
    terminalWins.filter((x) => x && !x.minimised).forEach((x) => { x.minimised = true; terminalOp(x.id, "minimise"); });
  }
  let yieldAt = 0;
  function yieldNative() {
    // Debounce: WinBox focus + capture pointerdown both fire on one click.
    const now = Date.now();
    if (now - yieldAt < 250) return;
    yieldAt = now;
    yieldBrowser();
    yieldTerminal();
  }
  let extMenu = null;
  function hideExtMenu() {
    if (extMenu) { extMenu.remove(); extMenu = null; }
    document.removeEventListener("mousedown", hideExtMenu, true);
  }
  function showExtMenu(btn) {
    hideExtMenu();
    const id = btn.dataset.ext;
    const kind = btn.dataset.kind || "browser";
    const list = kind === "terminal" ? terminalWins : browserWins;
    const opFn = kind === "terminal" ? terminalOp : browserOp;
    const win = list.find((x) => x.id === id) || {};
    const m = el("div", "taskMenu");
    m.setAttribute("role", "menu");
    const items = [
      win.minimised ? ["restore", "Restore"] : ["minimise", "Minimise"],
      ["maximise", win.maximised ? "Restore size" : "Maximise"],
      ["close", "Close"],
    ];
    items.forEach(([op, label]) => {
      const it = el("button", "taskMenuItem");
      it.type = "button";
      it.setAttribute("role", "menuitem");
      it.dataset.op = op;
      it.textContent = label;
      it.addEventListener("mousedown", (e) => e.stopPropagation());
      it.addEventListener("click", (e) => {
        e.stopPropagation();
        hideExtMenu();
        opFn(id, op);
      });
      m.appendChild(it);
    });
    document.body.appendChild(m);
    const r = btn.getBoundingClientRect();
    m.style.left = Math.max(4, Math.min(r.left, window.innerWidth - m.offsetWidth - 4)) + "px";
    m.style.bottom = (window.innerHeight - r.top + 6) + "px";
    extMenu = m;
    setTimeout(() => document.addEventListener("mousedown", hideExtMenu, true), 0);
  }
  // Chrome + Terminal windows show on the taskbar while they run.
  let browserT = 0;
  let browserWins = [];
  let terminalT = 0;
  let terminalWins = [];
  window.addEventListener("stickllm-browser-changed", () => pollBrowser());
  function pollBrowser() {
    clearTimeout(browserT);
    const api = appApi();
    if (!on || !api.control || !isLocal()) return;
    api.control("browser_status").then((res) => {
      if (!on) return;
      browserWins = res && Array.isArray(res.windows) ? res.windows : [];
      renderTasks();
      if (browserWins.length) browserT = setTimeout(pollBrowser, res && res.wm ? 1500 : 4000);
    }).catch(() => {});
  }
  function pollTerminal() {
    if (!isLocal()) { terminalWins = []; return; }
    clearTimeout(terminalT);
    const api = appApi();
    if (!on || !api.control || !isLocal()) return;
    api.control("terminal_status").then((res) => {
      if (!on) return;
      terminalWins = res && Array.isArray(res.windows) ? res.windows : [];
      renderTasks();
      if (terminalWins.length) terminalT = setTimeout(pollTerminal, res && res.wm ? 1500 : 4000);
    }).catch(() => {});
  }
  // Desktop-only panels built around the existing Settings sections.
  function buildPanels() {
    // Settings window: the existing settings dialog; Models/Downloads are
    // the Models app now (hidden from its nav by desktop.css).
    ui.settings = $("#settings > .modal");
    const m = el("div", "deskPanel deskModels");
    m.id = "deskModels";
    m.innerHTML = '<div class="deskTabs" role="tablist"><button type="button" class="on" data-desk-sec="models" role="tab">Models</button><button type="button" data-desk-sec="downloads" role="tab">Downloads</button></div><div class="deskScroll"></div>';
    const scroll = m.querySelector(".deskScroll");
    ui.hold.appendChild(m);
    move($("#sec-models"), scroll);
    move($("#sec-downloads"), scroll);
    m.querySelector(".deskTabs").addEventListener("click", (e) => {
      const b = e.target.closest("[data-desk-sec]");
      if (b) openSettings(b.dataset.deskSec);
    });
    ui.models = m;
    // App Store window: the catalog of the old Apps page.
    const st = el("div", "deskPanel deskStore");
    st.id = "deskStore";
    st.innerHTML = '<div class="deskPanelHead"><b>App Store</b><small>Apps install onto the vault. Installed apps get a desktop icon and a Start entry.</small></div><div class="deskScroll"></div>';
    ui.hold.appendChild(st);
    move($("#appsMenu .appsInner"), st.querySelector(".deskScroll"));
    ui.store = st;
    // Agent window while Agent Zero is not installed.
    const ag = el("div", "deskPanel deskAgentPanel");
    ag.innerHTML = '<div class="apCard"><img src="agent-zero.png?v=desk7" alt="Agent Zero"><h2>Agent Zero</h2><p>Agent Zero works on tasks for you with the local model. The program installs to the StickLLM data drive (/mnt/stickllm-data/stickllm-docker); its chats, memory and settings stay in your encrypted vault.</p><p class="apState" aria-live="polite"></p><div class="apBar" hidden><i></i></div><div class="apActs"><button type="button" class="btn primary apInstall">Install Agent Zero</button><button type="button" class="btn apRetry" hidden>Retry</button><button type="button" class="btn ghost apStore">Open App Store</button></div></div>';
    ag.querySelector(".apInstall").addEventListener("click", (e) => {
      const api = appApi();
      const b = e.currentTarget;
      if (b.dataset.mode === "unlock") {
        if (api.focusVaultUnlock) Promise.resolve(api.focusVaultUnlock()).catch(() => {});
        else if (api.openSettings) api.openSettings("storage");
        if (api.toast) api.toast("Unlock the vault to use Agent Zero");
        return;
      }
      if (b.dataset.mode === "open") {
        // Single-flight Open: ignore mash clicks; keep Starting… until embed.
        if (openA0Flight || openA0Busy) return;
        openA0Busy = true;
        b.disabled = true; b.classList.add("busy"); b.textContent = "Starting…";
        renderAgentPanel(api.deskAgent ? api.deskAgent() : {});
        openA0Flight = (async () => {
          let last = {};
          try {
            // Kick docker start in parallel — do not serialize behind first CSRF probe.
            const startP = Promise.resolve(api.ensureAgentZeroStarted ? api.ensureAgentZeroStarted() : null)
              .catch(() => null);
            for (let n = 0; n < 50; n++) {
              if (!wm || !wm.has(CHAT) || !chatWinIsPanel()) return;
              if (n === 0) {
                await Promise.race([startP, new Promise((r) => setTimeout(r, 150))]);
              }
              try { if (api.refreshAgentLink) await api.refreshAgentLink(); } catch (_) {}
              last = api.deskAgent ? api.deskAgent() : {};
              renderAgentPanel(last);
              const httpOk = api.agentHttpReady ? await api.agentHttpReady(true) : false;
              // Only embed when /agent-zero/ CSRF answers — never force-embed on
              // status.running alone (that painted Chromium "127.0.0.1 refused
              // to connect" when A0 redirected the iframe to :5099 too early).
              if (httpOk && last.running) {
                await Promise.resolve(upgradeChatToAgent(last));
                return;
              }
              await new Promise((r) => setTimeout(r, 400));
            }
            if (api.toast) api.toast("Agent Zero is still starting — press Open again in a moment");
          } catch (_) {
            if (api.toast) api.toast("Could not open Agent Zero — try again");
          } finally {
            openA0Busy = false;
            openA0Flight = null;
            if (wm && wm.has(CHAT) && chatWinIsPanel()) {
              const now = api.deskAgent ? api.deskAgent() : last;
              renderAgentPanel(now);
              startChatAgentPoll();
            }
          }
        })();
        return;
      }
      b.disabled = true; b.classList.add("busy"); b.textContent = "Installing…";
      if (api.installAgent) Promise.resolve(api.installAgent()).catch(() => {});
      setTimeout(() => {
        if (wm && wm.has(CHAT) && wm.get(CHAT) && wm.get(CHAT).agentPanel) startChatAgentPoll();
        else if (wm && wm.has("agent")) openAgent();
      }, 1500);
    });
    ag.querySelector(".apRetry").addEventListener("click", (e) => {
      const api = appApi();
      const b = e.currentTarget;
      b.disabled = true; b.classList.add("busy"); b.textContent = "Retrying…";
      fetch("/api/agent/start", { method: "POST", cache: "no-store", credentials: "same-origin",
        headers: api.authHeaders ? api.authHeaders({ "Content-Type": "application/json" }) : { "Content-Type": "application/json" }, body: "{}" })
        .then((r) => r.json().catch(() => ({})).then((j) => { if (!r.ok && api.toast) api.toast(j.message || "Could not restart Agent Zero"); }))
        .catch(() => {})
        .finally(() => setTimeout(() => { b.disabled = false; b.classList.remove("busy"); b.textContent = "Retry"; if (wm && wm.has("agent")) openAgent(); }, 1500));
    });
    ag.querySelector(".apStore").addEventListener("click", () => openApp("store"));
    ui.hold.appendChild(ag);
    ui.agentPanel = ag;
  }
  // ---------- enter / leave ----------
  // 0.5.6: the chat list stays a collapsible sidebar inside the Chat window.
  // The sidebar's own button collapses it, the header button brings it back
  // (Ctrl+B toggles); the state is remembered for this browser.
  const SIDE_KEY = "stickllm.desk.chatSidebar";
  function syncSideButtons(desk) {
    const appEl = $("#app");
    const collapsed = !!(appEl && appEl.classList.contains("collapsed"));
    const menu = $("#menuBtn"), col = $("#collapseBtn");
    if (menu) {
      menu.setAttribute("aria-expanded", String(!collapsed));
      menu.title = desk ? "Show chats (Ctrl+B)" : "Conversations (Ctrl+B)";
      menu.setAttribute("aria-label", desk ? "Show chats" : "Open conversations");
    }
    if (col) {
      col.setAttribute("aria-expanded", String(!collapsed));
      col.title = desk ? "Hide chats (Ctrl+B)" : "Collapse sidebar (Ctrl+B)";
      col.setAttribute("aria-label", desk ? "Hide chats" : "Collapse sidebar");
    }
  }
  function chatSidebar() {
    const appEl = $("#app");
    if (!appEl) return;
    ui.sidePrev = appEl.classList.contains("collapsed");
    appEl.classList.toggle("collapsed", store.get(SIDE_KEY) === "collapsed");
    syncSideButtons(true);
    ui.sideObs = new MutationObserver(() => {
      if (!on) return;
      store.set(SIDE_KEY, appEl.classList.contains("collapsed") ? "collapsed" : "open");
      syncSideButtons(true);
    });
    ui.sideObs.observe(appEl, { attributes: true, attributeFilter: ["class"] });
  }
  async function enter() {
    if (on || starting) return starting;
    starting = (async () => {
      try { await loadWinBox(); } catch (e) {
        if (appApi().toast) appApi().toast("Desktop layout unavailable: " + e.message);
        return;
      }
      if (!wantDesktop()) return;
      on = true;
      document.body.classList.add("deskMode");
      hideTerminalOffStick();
      ui = build();
      // Overlays must not sit inside a window (WinBox windows contain
      // fixed-position children): dialogs, load bar and toast go to <body>.
      document.querySelectorAll("#app > .modalWrap, #app > #loadStatus, #app > #toast").forEach((n) => move(n, document.body));
      buildTray();
      buildPanels();
      wm = new core.WindowManager({
        create: createWin,
        store: store,
        area: () => ({ w: window.innerWidth, h: window.innerHeight - core.TASKBAR_H }),
        onchange: renderTasks,
      });
      // Desk Chromium is _NET_WM_STATE_BELOW, so native Terminal/Browser always
      // paint above WinBox apps. Yield on focus AND on any desk pointerdown —
      // clicking an already-focused WinBox does not call wm.focus, so Terminal
      // used to stay on top until the user hit the taskbar.
      const _wmFocus = wm.focus.bind(wm);
      wm.focus = (id) => {
        yieldNative();
        return _wmFocus(id);
      };
      ui.layer.addEventListener("pointerdown", (e) => {
        if (!isLocal()) return;
        if (e.target && e.target.closest && e.target.closest(".taskExt, .taskMenu")) return;
        yieldNative();
      }, true);
      syncCatalog();
      ui.catObs = new MutationObserver(scheduleCatalog);
      const di = $("#deskIcons"), al = $("#agentLink");
      if (di) ui.catObs.observe(di, { childList: true, subtree: true, attributes: true });
      if (al) ui.catObs.observe(al, { attributes: true });
      if (appApi().refreshApps) appApi().refreshApps().then(scheduleCatalog, () => {});
      ui.catT = setInterval(() => { if (appApi().refreshApps) appApi().refreshApps().then(scheduleCatalog, () => {}); }, 60000);
      // 0.6.5: #app is no longer the Chat window content. Park the legacy shell
      // in deskHold so composer / New chat / chat-slide cannot paint through the
      // transparent desktop wall. Chat opens Agent Zero (or the Agent panel).
      try {
        const appEl = $("#app");
        if (appEl && ui.hold) move(appEl, ui.hold);
      } catch (e) {}
      // Never auto-open Agent Zero on desktop start — first-boot A0 open breaks it.
      // User opens Chat from the dock/icon when ready.
      pollBrowser();
      pollTerminal();
      window.addEventListener("resize", onResize);
      renderTasks();
      syncLayoutSeg();
    })();
    try { await starting; } finally { starting = null; }
  }
  function leave() {
    if (!on) return;
    on = false;
    stopChatAgentPoll();
    stopAgentPoll();
    toggleLauncher(false);
    try { wm.closeAll(true); } catch (e) {}
    const appNode = $("#app");
    if (appNode && appNode.parentNode !== document.body) document.body.insertBefore(appNode, document.body.firstChild);
    putBack();
    if (ui) {
      if (ui.obs) ui.obs.disconnect();
      if (ui.catObs) ui.catObs.disconnect();
      if (ui.pairObs) ui.pairObs.disconnect();
      if (ui.sideObs) ui.sideObs.disconnect();
      const appEl = $("#app");
      if (appEl) appEl.classList.toggle("collapsed", !!ui.sidePrev);
      syncSideButtons(false);
      clearInterval(ui.clockT);
      clearInterval(ui.catT);
      clearTimeout(browserT);
      clearTimeout(terminalT);
      ui.layer.remove(); ui.bar.remove(); ui.launcher.remove(); ui.hold.remove();
      if (ui.vaultPop) ui.vaultPop.remove();
      if (ui.webPop) ui.webPop.remove();
      if (ui.audioPop) ui.audioPop.remove();
    }
    ui = null;
    wm = null;
    catalog = [];
    iconSig = "";
    browserWins = [];
    terminalWins = [];
    window.removeEventListener("resize", onResize);
    document.body.classList.remove("deskMode", "deskHasActive");
    syncLayoutSeg();
  }
  let resizeT = 0;
  function onResize() {
    clearTimeout(resizeT);
    resizeT = setTimeout(() => { if (wm) wm.fit(); }, 120);
  }
  let evalT = 0;
  function evaluate() {
    clearTimeout(evalT);
    evalT = setTimeout(() => {
      const want = wantDesktop();
      if (want && !on) enter();
      else if (!want && on) leave();
      syncLayoutSeg();
    }, 60);
  }

  // ---------- settings: Layout ----------
  function syncLayoutSeg() {
    const v = core.readOverride(store);
    document.querySelectorAll("#layoutSeg button").forEach((b) => b.classList.toggle("on", b.dataset.layout === v));
    const now = $("#layoutNow");
    if (now) now.textContent = "Now: " + (on ? "desktop" : "simple") + (v === "auto" ? " (auto)" : "");
  }
  document.querySelectorAll("#layoutSeg button").forEach((b) => {
    b.addEventListener("click", () => { core.writeOverride(store, b.dataset.layout); syncLayoutSeg(); evaluate(); });
  });

  // ---------- keys ----------
  window.addEventListener("keydown", (e) => {
    if (!on) return;
    const k = (e.key || "").toLowerCase();
    if (e.key === "Escape" && ui && ui.webPop && !ui.webPop.hidden) {
      e.preventDefault(); e.stopImmediatePropagation(); toggleWebPop(false); return;
    }
    if (e.key === "Escape" && ui && ui.audioPop && !ui.audioPop.hidden) {
      e.preventDefault(); e.stopImmediatePropagation(); toggleAudioPop(false); return;
    }
    if (e.key === "Escape" && ui && ui.vaultPop && !ui.vaultPop.hidden) {
      e.preventDefault(); e.stopImmediatePropagation(); toggleVaultPop(false); return;
    }
    if (e.key === "Escape" && ui && !ui.launcher.hidden) {
      e.preventDefault(); e.stopImmediatePropagation(); toggleLauncher(false); ui.start.focus(); return;
    }
    if (!(e.ctrlKey && e.altKey) || e.shiftKey) return;
    const act = wm && wm.activeId();
    let done = true;
    if (k === " ") toggleLauncher();
    else if (k === "c") openApp(CHAT);
    else if (k === "n") wm.next();
    else if (k === "w" && act) wm.close(act);
    else if (k === "m" && act) wm.minimize(act);
    else if (k === "arrowup" && act) wm.toggleMax(act);
    else done = false;
    if (done) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  document.addEventListener("pointerdown", (e) => {
    if (ui && ui.webPop && !ui.webPop.hidden && !ui.webPop.contains(e.target) && !e.target.closest("#trayWeb")) toggleWebPop(false);
    if (ui && ui.audioPop && !ui.audioPop.hidden && !ui.audioPop.contains(e.target) && !e.target.closest("#trayAudio")) toggleAudioPop(false);
    if (ui && ui.vaultPop && !ui.vaultPop.hidden && !ui.vaultPop.contains(e.target) && !e.target.closest("#trayMode")) toggleVaultPop(false);
    if (!ui || ui.launcher.hidden) return;
    if (!ui.launcher.contains(e.target) && !ui.start.contains(e.target)) toggleLauncher(false);
  }, true);
  // Same-origin app iframes take focus without a click reaching us (keyboard,
  // programmatic): when this page blurs into an app frame, mark it active.
  window.addEventListener("blur", () => {
    setTimeout(() => {
      const a = document.activeElement;
      if (!wm || !a || a.tagName !== "IFRAME") return;
      const box = a.closest(".winbox");
      const id = box && box.id && box.id.replace(/^win-/, "");
      const w = id && wm.has(id) ? wm.get(id) : null;
      if (w && !w.min && wm.activeId() !== id) wm.focus(id);
    }, 0);
  });

  // Lock while in use: blank/close A0 embeds BEFORE vault_lock stops the
  // container, so Chromium never paints "127.0.0.1 refused" / A0 "not
  // responding" over a dead iframe. Also close vault app windows.
  function prepareForVaultLock() {
    stopChatAgentPoll();
    stopAgentPoll();
    openA0Busy = false;
    openA0Flight = null;
    chatFrameReloadN = 0;
    chatUpgradeLock = null;
    toggleLauncher(false);
    if (!wm) return;
    // Blank any live A0 iframe immediately (pinned Chat survives closeAll).
    try {
      const cur = wm.get(CHAT);
      const frame = cur && cur.body && cur.body.querySelector
        ? cur.body.querySelector("iframe") : null;
      if (frame) {
        try { frame.removeAttribute("src"); } catch (_) {}
        try { frame.src = "about:blank"; } catch (_) {}
      }
    } catch (_) {}
    // Force-close Chat (pinned) so unlock later opens a fresh panel, not a
    // leftover dead /agent-zero/ or loopback frame.
    if (wm.has(CHAT)) {
      try { wm.close(CHAT, true); } catch (_) {}
    }
    // Other vault apps (Trilium, Docs, …) — keep Settings/Models usable.
    try { wm.closeAll(false); } catch (_) {}
  }

  // Public hooks for app.js.
  window.stickDesk = {
    active: () => on,
    handles: (id) => on && (id !== "terminal" || isLocal()) && (has(APPS, id) || has(SYS, id) || !!catalogApp(id)),
    // app.js: openSettings(sec) in the desktop picks the window.
    onSettings: (sec) => {
      if (!on || !wm) return;
      if (sec === "models" || sec === "downloads") {
        openApp("models");
        if (ui && ui.models) ui.models.querySelectorAll("[data-desk-sec]").forEach((b) => b.classList.toggle("on", b.dataset.deskSec === sec));
      } else if (sec !== "__nav") {
        if (!wm.has("settings")) openApp("settings");
        else wm.focus("settings");
      }
    },
    onSettingsClose: () => { if (wm && wm.has("settings")) wm.close("settings"); },
    vaultPrompt: () => on && toggleVaultPop(true, true),
    syncWebMode: (j) => { if (on) syncWebMode(j); },
    refreshCatalog: scheduleCatalog,
    openApp: (id) => openApp(id),
    openAppWithUrl: (id, url, title) => openAppWithUrl(id, url, title),
    openFileWindow: (url, title) => openFileWindow(url, title),
    openBrowser: (url, title, app) => openBrowser(url, title, app),
    openTerminal: () => openTerminal(),
    onPaired: () => onPaired(),
    closeAll: () => { if (wm) wm.closeAll(false); toggleLauncher(false); },
    prepareForVaultLock: () => prepareForVaultLock(),
    list: () => (wm ? wm.list() : []),
    _wm: () => wm,
    evaluate: evaluate,
  };

  // Vault / agent status: upgrade the Chat panel → A0 embed without F5.
  // Pair success calls stickDesk.onPaired() from app.js afterPairSuccess (awaited).
  // 0.6.7 reboot: unlock must start A0 and clear Open/Retry/Store — do not
  // require a second click when the panel was left open while locked.
  window.addEventListener("stickllm:vault-unlocked", () => {
    if (!on || !wm) return;
    const api = appApi();
    // Setup wizard owns the screen — close any premature A0 window.
    if (setupBlocksA0()) {
      if (wm.has(CHAT)) try { wm.close(CHAT, true); } catch (_) {}
      return;
    }
    // Never auto-open or auto-start Agent Zero — only explicit Open.
    if (!wm.has(CHAT)) return;
    Promise.resolve(api.refreshAgentLink ? api.refreshAgentLink() : null)
      .then(() => {
        if (!wm.has(CHAT) || !chatWinIsPanel()) return;
        renderAgentPanel(api.deskAgent ? api.deskAgent() : {});
      })
      .catch(() => {});
  });
  window.addEventListener("stickllm:agent-status", () => {
    if (!on || !wm || !chatWinIsPanel() || setupBlocksA0()) return;
    const ag = appApi().deskAgent ? appApi().deskAgent() : {};
    renderAgentPanel(ag);
    // Poll owns the HTTP-ready upgrade — do not close+reopen on every status tick.
  });

  ["(pointer:fine)", "(hover:hover)"].forEach((q) => {
    try { matchMedia(q).addEventListener("change", evaluate); } catch (e) {}
  });
  window.addEventListener("resize", evaluate);
  syncLayoutSeg();
  evaluate();
})();
