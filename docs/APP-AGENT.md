# StickLLM App agent

Experimental control path (off by default). Enable it in **Settings → Advanced → App agent**, then load it from the chat bar (**App agent: on**). Chat can then drive open StickLLM apps the same way as “play minesweeper”, “open calculator”, “calculate 5 * 7”, “play solitaire”.

It does **not** invent a separate token for Agent Zero. Browser apps are driven through `window.stickllmApp` + `ui/apps/stickllm-bridge.js` (BroadcastChannel `stickllm-appbridge`). Agent Zero uses the existing `open_app` / `app_state` / `app_act` tools against that same adapter.

Service code and per-app manuals live under `overlay/usr/local/lib/stickllm_appagent/` (README + `manuals/MANUAL_*.md`). Loopback API: `127.0.0.1:8795`; browsers use the gateway at `/appagent/...`.

## How the app agent discovers apps

1. `stickllm-appagent` starts with `--apps` (default includes `onlyoffice,nodered,notepad,calculator,solitaire,tetris,minesweeper,media,files,browser`).
2. Chat loads `GET /appagent/apps`. The gateway keeps only apps that are installed / present on this stick.
3. Routing (first match wins): `@files …` / `in files: …`, a pinned app chip, the last-focused controllable app window (2 minutes), then keyword match (e.g. “Data models folder”, “list the files”).
4. “Open / start / show Files” is the fast path and opens `/apps/files/` (same desktop icon). Keep Files open (or pin it) before folder commands.

## What an app must expose to be controllable

For a **browser** app (Notepad, Calculator, games, Media, Files):

1. Ship under `/apps/<id>/` with `window.stickllmApp = { describe(), state(), act(action) }`.
2. Include `/apps/stickllm-bridge.js` so the chat page can call `state` / `act` over `stickllm-appbridge`, and so Agent Zero `app_state` / `app_act` reach the tab.
3. Add a `ClientApp` subclass in `stickllm_appagent/adapters/browser.py` that maps manual action lines → `client_actions` JSON for `act()`.
4. Add `manuals/MANUAL_<id>.md` (knowledge pack the local model reads).
5. List the id in `stickllm-appagent --apps` and in the chat `APPAGENT_CLIENT` / names / aliases / keywords in `ui/app.js`.

Server-side apps (ONLYOFFICE slides, Node-RED) use adapters under `adapters/` that talk to the editor plugin or Admin API instead of the BroadcastChannel.

## Files (file manager)

- **Desktop / StickApp / Open Files / `open_app`** → FileBrowser Quantum at **`/apps/files/`** (pair/apps-session; kiosk loopback auto-trusted). StickApp hardcodes this href and only tunnels `/apps/*` (not `/fb`), so Quantum’s `baseURL` is `/apps/files`. Gateway still accepts `/fb/` as an alias rewritten to `/apps/files`.
- **App agent bridge** → gateway injects `/apps/stickllm-files-adapter.js` (+ bridge) into Quantum HTML; adapter uses `/api/files` hard excludes (`confirm:true`, no `window.confirm`). Old static Files UI (if kept) lives under `/apps/files-legacy/` with the same adapter.
- Adapter actions: list, read, write/text, upload via UI, download/read, rename, move, delete, search, mkdir.
- Hard excludes unchanged: vault image, identity, settings, Docker, `/opt`.
- Destructive delete: chat request is the confirmation (`confirm:true` in the action; no `window.confirm`).
- Manual: `overlay/usr/local/lib/stickllm_appagent/manuals/MANUAL_files.md`.

Example after App agent is on:

- `open files` → Quantum `/apps/files/`
- `@files list the Data models folder` → opens `/apps/files/` if needed, then `root "data"` / `list`
- `@files delete scratch.txt` → adapter delete with `confirm:true` (no Yes/No window)
