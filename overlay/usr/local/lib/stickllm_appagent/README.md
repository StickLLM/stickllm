# StickLLM app agent

Small HTTP service beside llama-server. Enable it in **Settings → Advanced → App agent** (experimental,
off by default), then turn **App agent: on** in chat. The chat UI sends one request for one app; the local
model reads the app manual + live state + this session's history and writes a plan; the frozen plan
checker (`checker.py`, sha256 6efd3e88...188fa) flags bad plans and the model gets one re-ask; the plan
lines then run against the app (hybrid exec: on an ERROR the model may repair the line, at most 2 tries,
`skip` allowed). Each request is one undo step.

User-facing flow and the Files entry are documented in [docs/APP-AGENT.md](../../../../../docs/APP-AGENT.md).

API (loopback `127.0.0.1:8795`; browsers use the gateway at `/appagent/...`):

* `GET  /apps` -> `[{name, description, connected?}]`
* `POST /act   {app, request, session}` -> `{understanding, plan, results, state, check_flags, reask, ...}`
* `POST /undo  {app, session}` -> undoes the last request
* `GET  /state?app=&session=` -> manual-format state text plus `objs` / `flows`
* `POST /reset {app, session, start}` (tests)

Adapters (`adapters/`): `name`, `manual`, `state()`, `list_actions()`, `do(line)`, `undo()`, plus
`begin_request()` / `end_request()`.

* `onlyoffice`: the presentation open in the ONLYOFFICE editor. The editor loads the system plugin
  `plugin/` (autostart, set by `stickllm_docs.editor_config(agent_plugin_url=...)`); it long-polls
  `/oo/poll`, runs `Api.*` JS with `callCommand`, posts results to `/oo/result`. State is read from the
  real document every request.
* `nodered`: the Node-RED add-on admin API (127.0.0.1:8105).
* `slides`: in-memory simulator (tests).
* Browser apps (`adapters/browser.py` + `ui/apps/*/stickllm-adapter.js` + `stickllm-bridge.js`):
  notepad, calculator, solitaire, tetris, minesweeper, media, **files**, browser. Chat reads
  `window.stickllmApp.state()` and runs `client_actions` via `act()`. Files uses `/api/files` with the
  same hard excludes; delete sends confirm:true (no Yes/No window); manual `manuals/MANUAL_files.md`.
