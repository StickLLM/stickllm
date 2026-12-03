# StickApp <-> StickLLM Stick Contract

**Applies to:** `cursor/v0.8.12-integration` (v0.8.13 changes: section 6) (StickLLM gateway + StickLink Method C mux)  
**Transport:** Every HTTP call below flows over the StickLink Noise IK mux (`http_req` / `http_chunk` / `http_res`). `methodc_peer` injects `Authorization: Bearer <token>`, `X-StickLLM-Client: ui`, and `X-StickLLM-Via: sticklink`. Server-to-phone pushes arrive as Noise `stick_event` frames (`{"t": "stick_event", "event": "...", ...}`).

---

## 0. Pair Capabilities (`GET /api/pair/status`)

`GET /api/pair/status` works without auth so StickApp can check what the connected stick supports before calling newer APIs:

```json
{
  "require_pair": true,
  "paired": true,
  "this_paired": true,
  "session_mode": "ephemeral",
  "stick_version": "0.8.11",
  "api_capabilities": {
    "direct_chat": true,
    "session_mode": true,
    "attachments": true,
    "attachment_ranges": true,
    "update_status_readonly": true,
    "update_write": false
  }
}
```

---

## 1. Direct Chat

One stick-side API serves both the Kiosk UI and StickApp, completely separate from Agent Zero.

### Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/chat/status` | Engine readiness, stick-selected model, mode, provider, lock & busy flags |
| `POST` | `/api/chat` | Stream or complete a local Direct Chat turn |
| `POST` | `/api/chat/stop` | Cancel the in-flight Direct Chat request on the stick |
| `GET` | `/api/chats` | List saved Vault chats (Vault mode + unlocked only) |
| `GET` | `/api/chats/<id>` | Load one saved Vault chat |
| `POST` | `/api/chats` | Save (`{"id"?, "title", "messages"}`) or delete (`{"delete": true, "id"}`) a Vault chat |
| `GET` / `POST` | `/api/chat-store` | Inspect or select Vault chat store (`ssd` / `usb` + sync flag) |

### `GET /api/chat/status`

```json
{
  "ok": true,
  "supported": true,
  "ready": true,
  "llama_ok": true,
  "engine": "llama.cpp",
  "model": "Qwen2.5-7B-Instruct-Q4_K_M",
  "selected_model": "stickllm",
  "model_id": "qwen25-7b-q4",
  "session_mode": "ephemeral",
  "cloud_allowed": false,
  "local_only": true,
  "provider": "local",
  "cloud_provider": "",
  "session_provider": "local",
  "history_saved": false,
  "vault_unlocked": false,
  "busy": false
}
```

- **Stick selects the model:** StickApp may omit `model` or send `"stickllm"`. The gateway selects the active loaded local model (`selected_model`), never letting a client pick a cloud model in `ephemeral` or `vault`.
- **Vault & Ephemeral are local-only:** `local_only: true`. If the local engine (`:8080`) is down, Direct Chat returns an error and **never** falls back to cloud.
- **Public mode:** `cloud_allowed: true`, `cloud_provider` reports the configured provider (e.g., `"openai"`) **before** any cloud request is sent. On builds where Direct Chat stays local-only in Public, `supported` is `false` and `POST /api/chat` returns `501 unsupported`.

### `POST /api/chat`

Send `stream: true` and `stream_events: true` (plus an optional client-chosen `stream_id`) for real-time StickLink streaming:

```json
{
  "messages": [
    { "role": "user", "content": "Hello" }
  ],
  "stream": true,
  "stream_events": true,
  "stream_id": "dc-1733170000-1",
  "web": "off"
}
```

#### Immediate `http_res` ACK (when streaming starts)
- Status `202`, headers `content-type: application/json`, `x-sticklink-stream: events`.
- Body: `{"ok": true, "streaming": true, "stream_id": "<stream_id>"}`.

*(If you omit `stream_events: true` and header `X-StickLink-Stream: events` while setting `stream: true`, the mux instead sends `http_res` with `status: 200`, `stream: true` followed by incremental `http_chunk` SSE frames as tokens arrive.)*

#### `stick_event` Streaming Frames
1. `chat_meta` (`seq: 0`):
   `{"t": "stick_event", "event": "chat_meta", "stream_id": "...", "seq": 0, "web": {"used": false, "results": []}, "session": {"mode": "ephemeral", "provider": "local", "cloud_allowed": false, "history_saved": false}}`
2. `chat_delta` (`seq: 1..N`) — emitted immediately per upstream SSE chunk (never buffered until completion):
   `{"t": "stick_event", "event": "chat_delta", "stream_id": "...", "seq": 1, "content": "Hello ", "reasoning": ""}`
3. `chat_done` (terminal success / cancel):
   `{"t": "stick_event", "event": "chat_done", "stream_id": "...", "seq": 42, "done": true, "stopped": false, "reason": "", "content": "...", "reasoning": "", "usage": {...}}`
   - `reason` is `"user_stop"`, `"mode_changed"`, `"vault_locked"`, or `""`.
   - If `content` + `reasoning` exceeds 32 KiB, `content_omitted: true` is set; keep the concatenated `chat_delta` text.
4. `chat_error` (terminal stream failure):
   `{"t": "stick_event", "event": "chat_error", "stream_id": "...", "seq": 12, "error": "...", "code": "engine_unavailable"}`

#### Cancelling & Mid-Reply Mode Change
- **`POST /api/chat/stop`** returns `200 {"ok": true, "stopped": true}` and sets `reason: "user_stop"` on `chat_done`.
- **Mode change or Vault lock mid-reply:** The stick cancels the active generation immediately, emits `chat_done` with `"stopped": true, "reason": "mode_changed"` (or `"vault_locked"`), and emits `session_mode` (and `vault_locked` on lock) so StickApp refreshes its confirmed mode.

### Direct Chat Error Codes

| HTTP | `code` / `error` | Meaning |
|---|---|---|
| `400` | `bad_request` / `invalid_messages` | Malformed JSON or missing `messages` |
| `401` | `pair_required` | Missing or invalid pairing token |
| `403` | `cloud_blocked_in_mode` | Request asked for `cloud: true` or non-local `provider` in `ephemeral` or `vault` |
| `409` | `busy` | Another Direct Chat generation is already running on the stick |
| `501` | `unsupported` | Direct Chat is unsupported in this mode/build (e.g., Public mode local-only build) |
| `503` | `engine_unavailable` | Local engine (`:8080`) is unreachable or no model is loaded (never falls back to cloud) |

---

## 2. Session Mode & Vault Lock

Modes are `ephemeral`, `vault`, and `public`.

### `GET /api/session-mode`

```json
{
  "ok": true,
  "mode": "ephemeral",
  "modes": ["ephemeral", "public", "vault"],
  "default": "ephemeral",
  "state": "confirmed",
  "vault_unlocked": false,
  "cloud_allowed": false,
  "provider": "",
  "allowed_transitions": ["public"],
  "can_request_vault_unlock": true,
  "updated": 1733170000
}
```

- `allowed_transitions`: exact modes StickApp may request right now:
  - Vault locked in `ephemeral`: `["public"]` (`vault` excluded until unlocked on the kiosk, though requesting `"vault"` triggers `409 vault_locked` + kiosk unlock prompt)
  - Vault unlocked in `ephemeral`: `["ephemeral", "vault", "public"]` (requesting `"ephemeral"` locks the vault)
  - In `vault`: `["ephemeral", "public"]`
  - In `public` with vault locked: `["ephemeral"]`; with vault unlocked: `["ephemeral", "vault"]`
- `state`: `"pending"` when a change is waiting on confirmation or vault unlock; `"confirmed"` once applied on the stick.

### `POST /api/session-mode`

Request body:

```json
{
  "mode": "public",
  "confirm_public": true
}
```

(`confirm: true` is also accepted as an alias for `confirm_public`.)

| HTTP | Response | Meaning |
|---|---|---|
| `200` | `{"ok": true, "mode": "...", "state": "confirmed", "vault_unlocked": bool, "cloud_allowed": bool, "provider": "...", "fresh_chat": bool, "chat_id": "...", "allowed_transitions": [...], "can_request_vault_unlock": bool, "source": "sticklink"}` | Confirmed on the stick. Entering `public` always sets `fresh_chat: true` with a new `chat_id`. Switching to `ephemeral` locks the vault (`vault_unlocked: false`). |
| `200` | `{"ok": true, "unchanged": true, "mode": "...", "state": "confirmed", ...}` | Already in that mode (note: switching to `ephemeral` while already in `ephemeral` with the vault unlocked still locks the vault). |
| `409` | `{"ok": false, "error": "confirmation_required", "code": "confirmation_required", "state": "pending", "requested_mode": "public", "mode": "...", "provider": "...", "message": "..."}` | Entering `public` requires explicit user confirmation (`confirm_public: true`). Re-send with `confirm_public: true` after the user confirms. |
| `409` | `{"ok": false, "error": "vault_locked", "code": "vault_locked", "state": "pending", "requested_mode": "vault", "kiosk_notified": true, "vault_unlocked": false, ...}` | Vault requested while locked. Kiosk prompts for the passcode; wait for `stick_event` `session_mode`. |

### `stick_event`: `session_mode` & `vault_locked`

1. **Every mode or lock change** emits `session_mode`:
   ```json
   {
     "t": "stick_event",
     "event": "session_mode",
     "mode": "ephemeral",
     "state": "confirmed",
     "fresh_chat": true,
     "chat_id": "a1b2c3d4e5f60708",
     "cloud_allowed": false,
     "provider": "",
     "vault_unlocked": false,
     "allowed_transitions": ["public"],
     "can_request_vault_unlock": true,
     "clear_private_state": true,
     "source": "kiosk"
   }
   ```
2. **Whenever the Vault locks** (via Ephemeral switch, kiosk lock, or `/api/control`), the stick also emits `vault_locked`:
   ```json
   {
     "t": "stick_event",
     "event": "vault_locked",
     "mode": "ephemeral",
     "vault_unlocked": false,
     "clear_private_chat": true,
     "clear_attachments": true,
     "source": "kiosk"
   }
   ```
   **StickApp action on `vault_locked`:** clear cached private chat transcripts and attachment previews immediately; all previously issued attachment `file_id`s are revoked on the stick.

### Cloud Enforcement in `ephemeral` & `vault`

Independent of whether the local `:8080` engine is running:
- `POST /api/chat` with `cloud: true` or non-local `provider` returns `403 {"error": "cloud_blocked_in_mode"}`.
- `POST /api/keys` with `"validate": true` or `"test": true` on any hosted LLM provider (`kind: "llm"`) returns `403 {"error": "cloud_blocked_in_mode", "code": "cloud_blocked_in_mode"}`. (`huggingface` token check remains allowed.)
- Agent Zero proxy and host egress block cloud LLM endpoints outside `public`.

*(See also [STICKAPP-MODE-KEYS-CONTRACT.md](STICKAPP-MODE-KEYS-CONTRACT.md) for `/api/keys` write-only schema.)*

---

## 3. Structured Attachments & Secure Downloads

Reuses the ISS-095 `/api/files/*` security boundary (symlink rejection, root confinement, pairing check, identity body / no gzip on downloads).

### Allowlisted Types & Size Limit
- **Extensions / MIME types:**
  - `.png` (`image/png`)
  - `.jpg` / `.jpeg` (`image/jpeg`)
  - `.pdf` (`application/pdf`)
  - `.pptx` (`application/vnd.openxmlformats-officedocument.presentationml.presentation`)
  - `.xlsx` (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`)
  - `.csv` (`text/csv`)
- **Max size:** 32 MiB (`33,554,432` bytes).

### Attachment Object Shape

Whenever Agent Zero emits or references a generated file (in `/api/agent/poll`, `/agent-zero/api/poll`, `/agent-zero/chat_load`, or `POST /api/docs`), the stick registers it and includes structured attachment objects on the message / `logs[]` / `steps[]` item **and** at the top-level `attachments[]` array:

```json
{
  "file_id": "att_9f4b2c1d8e7a605123456789",
  "display_name": "revenue-q4.pptx",
  "mime_type": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  "ext": "pptx",
  "file_type": {
    "mime": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ext": "pptx"
  },
  "size": 48120,
  "mode": "vault",
  "accept_ranges": true,
  "url": "/api/files/attachments/att_9f4b2c1d8e7a605123456789/content",
  "meta_url": "/api/files/attachments/att_9f4b2c1d8e7a605123456789"
}
```

### Attachment Endpoints

| Method | Path | Behavior |
|---|---|---|
| `POST` | `/api/files/attachments/register` | Explicitly register a file from `root` (`"a0work"`, `"ephemeral_a0work"`, `"vault_docs"`, `"vault"`) + `path` (+ optional `display_name`). Returns `200 {"ok": true, "attachment": {...}}`. |
| `GET` / `HEAD` | `/api/files/attachments/<file_id>` | Return attachment metadata (`200`) after open-time access checks. |
| `GET` / `HEAD` | `/api/files/attachments/<file_id>/content` | Stream file bytes (`Content-Disposition: attachment`, `Accept-Ranges: bytes`, `Cache-Control: no-store`). Supports `Range: bytes=<start>-<end>` -> `206 Partial Content` + `Content-Range: bytes <start>-<end>/<total>`. |

#### Also on `/api/files/read` (ISS-095 compat)
- `GET /api/files/read?root=<root>&path=<rel>` now enforces Vault lock (`423 vault_locked`) for `vault` / `a0work` and supports `HEAD` + `Range` `206` / `416`.

### Open-Time Access Enforcement & Error Codes

Access is checked on **every** metadata or content request (not only at registration time):

| HTTP | `code` / `error` | Meaning |
|---|---|---|
| `401` | `pair_required` | Unpaired client |
| `403` | `access_revoked` | `file_id` was invalidated by a mode change or Vault lock |
| `403` | `unsupported_type` | Extension not in allowlist |
| `404` | `not_found` | Unknown `file_id` or underlying file deleted |
| `413` | `too_large` | File exceeds 32 MiB |
| `416` | `range_not_satisfiable` | Invalid HTTP `Range` (`Content-Range: bytes */<total>`) |
| `423` | `vault_locked` | Vault-backed file requested while Vault is locked |

---

## 4. Read-Only Update Status (Stub in v1)

No updater exists on this build yet. StickApp can read update status and receive read-only status events; all write routes remain blocked over StickLink.

### `GET` / `HEAD /api/update/status`

```json
{
  "ok": true,
  "read_only": true,
  "updater_implemented": false,
  "running_version": "0.8.11",
  "stick_version": "0.8.11",
  "update_in_progress": false,
  "state": "idle",
  "phase": "idle",
  "progress_percent": null,
  "last_trial_boot": null,
  "last_rollback": null,
  "last_result": {
    "status": "none",
    "from_version": null,
    "to_version": null,
    "rolled_back": false,
    "reason": "",
    "at": null
  }
}
```

### `stick_event`: `update_status`

Emitted when stick update status changes on `/run/stickllm/update-status.json`:

```json
{
  "t": "stick_event",
  "event": "update_status",
  "read_only": true,
  "running_version": "0.8.11",
  "update_in_progress": false,
  "state": "idle",
  "phase": "idle",
  "progress_percent": null,
  "last_trial_boot": null,
  "last_rollback": null,
  "last_result": {
    "status": "none",
    "from_version": null,
    "to_version": null,
    "rolled_back": false,
    "reason": "",
    "at": null
  }
}
```

### Blocked Write Routes

Any `POST` / `PUT` / `PATCH` / `DELETE` to `/api/update/*` (including `/api/update/status`, `/api/update/check`, `/api/update/install`, `/api/update/cancel`, `/api/update/reboot`, `/api/update/rollback`) over StickLink is blocked by the mux with:

- **HTTP `403`**: `{"ok": false, "error": "update_write_blocked", "code": "update_write_blocked", "message": "Stick updates are read-only over StickLink."}`

---

## 5. Join QR Formats (kiosk -> StickApp)

The kiosk shows one QR, a URL that opens StickApp (`https://stickllm.com/app/`). The drawn URL is `url` in `GET /api/pair/sticklink-join`; the on-stick join document (`/run/stickllm/sticklink-join.json`) additionally carries `url_long` (legacy long form) and `qr_format` (`short` | `fragment` | `query`). StickApp must accept all three; sticks differ by version and `SL_JOIN_QR_FORMAT`.

| `qr_format` | URL | Notes |
|---|---|---|
| `query` | `https://stickllm.com/app/?ws=<pct wss relay>&qr=<pct sl1:…>` | Pre-v0.8.13 sticks. `ws` carries the relay. |
| `fragment` | `https://stickllm.com/app/#sl1:M=<16 hex>&K=<b64u 32>&P=<b64u 32>&E=<unix s>` | v0.8.13 default. Relay is the production `wss://link.stickllm.com/v1/ws`. A stick with a different relay keeps `query`. |
| `short` | `https://stickllm.com/app/#p=<22 b64u>` | Opt-in. StickApp redeems the token at `GET https://link.stickllm.com/v1/resume?t=<id>` and opens the sealed blob. Not enabled until StickApp and the worker support it. |

Discrimination: after the app strips `#`, `p=` means short token, `sl1:` inline payload; otherwise parse the query (`qr=`). Full short-link protocol, deliverables and rollout order: [sticklink/SHORT-JOIN-LINK.md](sticklink/SHORT-JOIN-LINK.md).

---

## 6. Changes StickApp must make for v0.8.13

Checked 2026-12-03 against the deployed StickApp (`https://stickllm.com/app/`, build `stickapp-20261202.27`) and the StickApp checkout `C:\Users\peter\stickapp` (`0b27eb9`). **Required** = StickApp breaks or a shipped stick feature is unusable without it. **Optional** = nothing breaks if StickApp does not do it.

### 6.1 Summary

| # | Change | Required? | Where | Who/when |
|---|---|---|---|---|
| 1 | Accept `#sl1:` fragment join URL without `ws=` | **Done, no change** | `app/js/join-parse.js` `parseJoinInput` | Verified against the deployed file (below). |
| 2 | Keep accepting the `?ws=…&qr=…` query form | **Done, no change** | same | Older sticks and old QR photos still use it. |
| 3 | Parse `#p=<22 b64u>` and redeem it (short link) | Optional until a stick runs `SL_JOIN_QR_FORMAT=short` | `join-parse.js` + boot code | Needs Worker CORS first. Not in the default QR. |
| 4 | Worker CORS/OPTIONS on `GET /v1/resume` | Required for #3 only | Worker (private repo), not StickApp | Being added locally; not deployed. |
| 5 | Enrollment code form | **Not applicable to StickApp** (kiosk / LAN-browser only) | n/a | See 6.3. |
| 6 | Do not call `/api/pair/sticklink-lab` | **Nothing to change** | n/a | StickApp, the mux allowlist and this contract never used it. |
| 7 | Read `web` in `chat_meta` and send `web: "auto" \| "on" \| "off"` | Optional now; required once StickApp ships Direct Chat | future `/api/chat` client | StickApp has no Direct Chat client yet (only `/agent-zero/api/chat_*`). |
| 8 | Show a "needs enrollment" hint if a stick ever reports it | Optional | `/api/pair/status` | Only visible on the stick screen / LAN. |

### 6.2 QR2 (ISS-151): join URL formats

Default QR for v0.8.13 sticks: `https://stickllm.com/app/#sl1:M=<16 hex>&K=<b64u 32>&P=<b64u 32>&E=<unix s>` (153 chars, 49 modules at ECC L). No `ws=`; the relay is the production `wss://link.stickllm.com/v1/ws`. The long query form stays available as `url_long` in the join document and `GET /api/pair/sticklink-join` (`qr_format: "query"` on pre-v0.8.13 sticks, or on a stick with a different relay).

Verified 2026-12-03 by downloading the **deployed** `join-parse.js` (+ `pair-status.js`) and running `parseJoinInput`:

| Input URL | Result |
|---|---|
| `https://stickllm.com/app/#sl1:M=…&K=…&P=…&E=…` | `ok: true`, `qr: "sl1:…"`, `ws: "wss://link.stickllm.com/v1/ws"`, `source: "app-url"`, `expiryUnix` set |
| `https://stickllm.com/app/?ws=<pct wss>&qr=<pct sl1:…>` | same fields, `ok: true` |
| `https://stickllm.com/app/#p=<22 b64u>` | `ok: false`, `code: "not-join"` (expected until #3 ships) |

The local-checkout version of the first test is `tests/test_iss151_short_qr_link.py::test_deployed_stickapp_parser_accepts_fragment_url`.

Short link (#3, optional): after stripping `#`, if it starts with `p=`:

1. `id`, `key`, `nonce` are derived from the 22-char token exactly as in [sticklink/SHORT-JOIN-LINK.md](sticklink/SHORT-JOIN-LINK.md); test vector `vectors/short-join-v1.json`.
2. `GET https://link.stickllm.com/v1/resume?t=<id>` (or `Authorization: Bearer <id>`) returns `200 {"v":1,"join":"https://stickllm.com/app/#sq1.<sealed>","exp":<ms>}`; `404` means unknown or expired.
3. Open the sealed blob with the derived key, rebuild the `sl1:…` string, then continue the normal join.
4. Errors to show: unknown or expired (404), blocked by CORS, bad seal (decrypt failure). On any of these keep the existing "scan the kiosk QR again" copy.

The deployed parser already contains a message for the CORS case, so the Worker change is the gating item.

**Rollout order (QR2):** (a) Worker CORS/OPTIONS for `GET /v1/resume`; (b) StickApp with `#p=` parse and redeem, deployed and service-worker cache bumped; (c) one lab stick with `SL_JOIN_QR_FORMAT=short`, scanned with an old phone; (d) only then consider `short` as the default. Steps (a) to (d) can be skipped entirely; the v0.8.13 default `fragment` form needs no StickApp change.

### 6.3 EN1 (ISS-135): enrollment

A stick without a StickLink identity has no Ed25519 key registered with the relay, so **StickApp cannot connect to it**. Enrollment is therefore entered on the stick (kiosk) or in a paired LAN browser, never from StickApp. The stick refuses `POST /api/pair/sticklink-enroll` from any StickLink-proxied request (`403 ui_only`), and `/api/pair/sticklink-enroll` is not in the mux allowlist (`ALLOWED_PREFIXES` in `app_mux_bridge.py` lists only `/api/pair/status` under `/api/pair`). StickApp needs no code form.

New stick-side fields, for reference (all absent on pre-v0.8.13 sticks, so treat them as optional):

| Where | Field | Values |
|---|---|---|
| `GET /api/pair/status` | `sticklink_enroll` | `{ "state": "needs_enrollment" \| "enrolling" \| "enrolled" \| "bad_code" \| "code_expired" \| "code_used" \| "rate_limited" \| "unreachable" \| "enroll_unavailable" \| "error", "needs_enrollment": bool, "retry_after"?: seconds, "message": string }` |
| `GET /api/pair/sticklink-join` and `sticklink-join-refresh` 503 | `needs_enrollment`, `enroll_state` | Same state names. `needs_enrollment` is true when the owner must type a code; false for plain "connect to the internet". |
| `GET /api/pair/sticklink-enroll` | same object as `sticklink_enroll` | Loopback / paired LAN browser only. |
| `POST /api/pair/sticklink-enroll` | request `{ "code": "XXXXX-XXXXX-XXXXX" }` | `202 {ok, state:"enrolling"}`, `400 bad_code_format`, `409 already_enrolled`, `429 slow_down`, `403 ui_only`, `401 pair_required`. Kiosk / paired browser only. |

An **already enrolled stick** reports `enroll_state: "enrolled"` and `needs_enrollment: false` and keeps working unchanged; StickApp needs no migration for existing paired sticks.

Removed on the stick (v0.8.13): `POST /api/pair/sticklink-lab` (replaced by the loopback-only, root-initiated `/api/pair/sticklink-grant`, which is not reachable over StickLink), `pair_qr_lab.py`, `webrtc_lab.py`, the `stickllm-sticklink-lab-grant` helper, and the `dev_auth` fields in the join document. Search result: StickApp (`app/`), `app_mux_bridge.py` and this contract never referenced `sticklink-lab`, `pair_qr_lab` or `dev_auth`, so no StickApp change is needed. The bridge's websocket User-Agent `StickLink-lab-ws-mux` is unchanged; the gateway recognises mux traffic by `X-StickLLM-Via: sticklink`, which the bridge sets on every request.

### 6.4 ISS-147 to ISS-150: contract effects

| Issue | Contract effect | StickApp action |
|---|---|---|
| ISS-147 (setup wizard sees existing vault) | Kiosk-only; no API change over StickLink | None |
| ISS-148 (models list after unlock) | Kiosk UI refresh only | None |
| ISS-149 (join key button, registration retry) | `needs_enrollment: false` + message "connect to the internet" when only the network is missing; `no_identity: true` on join payloads (existing) | None; optional message display |
| ISS-150 (web search) | See below | Optional until StickApp has a Direct Chat client |

ISS-150 details for `POST /api/chat`:

- Request field `web`: `"auto"` (default when omitted) searches only when the message looks time-sensitive (`needs_web`); `"on"` / `true` always searches; `"off"` / `false` never searches. The kiosk now defaults to `"auto"` (it used to send a forced `"on"`). StickApp should omit `web` or send `"auto"` by default, and send `"on"` or `"off"` only for an explicit user choice.
- `chat_meta.web` (first `stick_event`, `seq: 0`; the non-streaming JSON and the SSE meta carry the same object as `stickllm_web`):
  - searched: `{ "used": true, "results": [{ "title", "url", "snippet" }, …], "backend": "searxng" \| "bing" \| "duckduckgo" }`
  - not wanted: `{ "used": false, "results": [] }`
  - wanted but failed: `{ "used": false, "results": [], "unavailable": true, "reason": "web_mode_none" \| "all_backends_failed", "message": "<user-facing text>", "web_mode": "internet" \| "tor" \| "none" }`
- On failure the user's prompt is no longer rewritten, and the model answers without live data. StickApp should show `message` as a small notice (for example "Live web lookup is unavailable") when `unavailable` is true; it must not treat it as a chat error and must not retry the turn.
- `web_mode: "none"` means the stick's Web mode is "No internet": no outbound request is made.

### 6.5 Order of work for StickApp

1. Nothing is required to ship v0.8.13 sticks with the default `#sl1` fragment QR: the deployed parser already accepts it (6.2).
2. Optional, in order: Worker CORS for `/v1/resume`, then StickApp `#p=` redeem, then lab test with `SL_JOIN_QR_FORMAT=short`.
3. Optional, when Direct Chat lands in StickApp: send `web: "auto"`, read `chat_meta.web` including `unavailable`/`reason`/`message`.
