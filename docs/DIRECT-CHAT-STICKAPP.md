# Direct Chat over StickLink — StickApp Contract

**Applies to:** StickLLM gateway (`overlay/usr/local/bin/stickllm-gateway`) + StickLink Method C mux (`overlay/usr/local/lib/sticklink/app_mux_bridge.py`, `methodc_peer.py`).
**Scope:** Plain local-model chat straight to the currently loaded `:8080` engine (`llama.cpp`, `ninfer-all`, or `strata`), completely separate from Agent Zero and Work mode.

---

## 1. Allowlisted Mux Paths

All Direct Chat paths run over the existing StickLink Noise `http_req` / `http_res` mux (and `stick_event` for streaming):

| Method | Path | Purpose | Auth / Mode Rules |
|---|---|---|---|
| `GET` | `/api/chat/status` | Active model, engine (`llama.cpp` / `ninfer-all` / `strata`), readiness (`llama_ok`), `session_mode`, `history_saved`, `vault_unlocked`, `busy`. No secrets. | StickLink Noise (peer attaches Bearer + `X-StickLLM-Client: ui`). Works with Agent Zero stopped and Vault locked. |
| `POST` | `/api/chat` | Send chat messages to the loaded local model (streaming or buffered). | Always local `:8080` model. Explicit `cloud: true` or non-local `provider` returns `403 cloud_blocked_in_mode` outside Public mode. |
| `POST` | `/api/chat/stop` | Cancel the in-flight generation (`LLAMA_CANCEL`) and wait for idle (up to 8 s). | Safe to send concurrently while `POST /api/chat` is streaming. Returns `200 {"ok": true, "stopped": true}`. |
| `GET` | `/api/chats` | List saved Vault chats (`{"ok": true, "store": "ssd"|"usb", "chats": [...]}`). | **Vault mode + unlocked vault only.** Returns `{"ok": false, "error": "..."}` in Ephemeral or Public. |
| `GET` | `/api/chats/<id>` | Load one saved Vault chat (`{"ok": true, "id": ..., "title": ..., "messages": [...]}`). | Vault mode + unlocked vault only. |
| `POST` | `/api/chats` | Save (`{"id"?, "title", "messages"}`) or delete (`{"delete": true, "id"}`) a Vault chat. | Vault mode + unlocked vault only. Refuses disk writes in Ephemeral or Public (`400 {"ok": false, "error": "..."}`). |
| `GET` | `/api/chat-store` | Inspect Vault chat store (`ssd` / `usb` availability + sync setting). | Read-only safe; `POST` changes preference. |
| `GET` / `POST` | `/api/session-mode` | Read or switch `ephemeral` / `vault` / `public`. | Existing ISS-125 contract. Mode changes emit `{"t": "stick_event", "event": "session_mode", ...}`. |

Still **denied (`403 forbidden path`)** over StickLink mux: `/api/cloud-config`, `/api/system`, `/api/control`, etc.

---

## 2. Headers & Request Body (`POST /api/chat`)

`LocalA0Bridge` automatically attaches `Authorization: Bearer <token>`, `X-StickLLM-Client: ui`, and `X-StickLLM-Via: sticklink`. StickApp should send:

```json
{
  "model": "stickllm",
  "messages": [
    { "role": "system", "content": "You are StickLLM, a local assistant on a Privacy AI USB. Be concise and helpful." },
    { "role": "user", "content": "Explain Noise IK in two sentences." }
  ],
  "stream": true,
  "stream_events": true,
  "stream_id": "dc-1733170000-1",
  "web": "off",
  "temperature": 0.7,
  "max_tokens": 1024
}
```

`web` is `"auto"` (default when omitted: the gateway searches only when the last user message looks time-sensitive, e.g. news, today, price, weather, a URL, a 20xx year), `"on"` (always search) or `"off"` (never). The kiosk Web chip cycles Auto / On / Off and defaults to Auto (ISS-150). Search tries Agent Zero's SearXNG first, then Bing, then DuckDuckGo, and follows the stick Web mode (`none` makes no request; `tor` goes through Tor). The `web` metadata (`stickllm_web` on `/api/chat`, `chat_meta.web` over StickLink) is:

- not searched: `{ "used": false, "results": [] }`
- searched: `{ "used": true, "backend": "searxng" | "bing" | "duckduckgo", "results": [{ "title", "url", "snippet" }] }`
- wanted but failed: `{ "used": false, "results": [], "unavailable": true, "reason": "web_mode_none" | "all_backends_failed", "message": "…" }`. The system prompt and user message are sent unchanged in this case; the model answers without live data.

Optional sampling fields: `top_p` (`0..1`), `top_k` (`0..200`), `repeat_penalty` (`1..2`), `chat_template_kwargs: {"enable_thinking": false}`.
Multimodal content arrays (`[{"type": "text", ...}, {"type": "image_url", "image_url": {"url": "data:image/..."}}]`) work the same as on the kiosk; large POST bodies automatically use chunked `http_req` (`body_len`) + `http_chunk` (`role: "req"`).

---

## 3. Streaming Over StickLink Mux

Because standard `APP-MUX-V1` `http_req`/`http_res` clients buffer whole HTTP bodies until `eof`, `AppMuxBridge` provides two non-blocking streaming modes (both run in a background task so `POST /api/chat/stop`, `ping`/`pong`, and other requests flow concurrently):

### Mode A — Noise `stick_event` Streaming (Recommended for StickApp)

Works directly with StickApp's existing buffered `muxFetch` and existing `stick_event` listener (the same listener already used for `session_mode`).

**How to opt in** (any one of):
- Set `"stream_events": true` in the `POST /api/chat` JSON body (recommended — works through any HTTP wrapper), **or**
- Set HTTP header `X-StickLink-Stream: events`, **or**
- Set `"stream": "events"` on the `http_req` Noise frame.

Also set `"stream": true` in the `POST /api/chat` JSON body so the gateway streams from `:8080`, and optionally pass a client-chosen `"stream_id"` (defaults to the `http_req` `id`) so StickApp can register its listener **before** sending the request (eliminating any event-vs-ACK race).

**Wire sequence:**

1. **Immediate HTTP ACK** (once gateway opens `200 text/event-stream`):
   ```json
   {
     "t": "http_res",
     "id": "<rid>",
     "status": 202,
     "headers": {
       "content-type": "application/json",
       "x-sticklink-stream": "events",
       "x-sticklink-compress": "none"
     },
     "body_b64": "<b64u of {\"ok\":true,\"streaming\":true,\"stream_id\":\"<stream_id>\"}>"
   }
   ```
   If the gateway rejects the request before streaming starts (`400`, `401`, `403 cloud_blocked_in_mode`, `409 busy`, `502`), `http_res` returns that exact status and JSON error body directly, and no `chat_*` `stick_event` frames are emitted.

2. **Initial metadata event (`seq: 0`):**
   ```json
   {
     "t": "stick_event",
     "event": "chat_meta",
     "stream_id": "<stream_id>",
     "seq": 0,
     "web": { "used": false, "results": [] },
     "session": {
       "mode": "ephemeral",
       "provider": "local",
       "cloud_allowed": false,
       "history_saved": false
     }
   }
   ```
   (`attachments` is included when attachment trimming metadata is present.)

3. **Incremental token events (`seq: 1, 2, ...`):**
   ```json
   {
     "t": "stick_event",
     "event": "chat_delta",
     "stream_id": "<stream_id>",
     "seq": 1,
     "content": "Noise IK "
   }
   ```
   Thinking models may emit `"reasoning": "..."` (and/or `"content": "..."`). Append each `content` / `reasoning` delta in `seq` order.

4. **Terminal event (`chat_done` or `chat_error`):**
   ```json
   {
     "t": "stick_event",
     "event": "chat_done",
     "stream_id": "<stream_id>",
     "seq": 42,
     "done": true,
     "stopped": false,
     "content": "Full reply text...",
     "reasoning": "",
     "usage": { "prompt_tokens": 38, "completion_tokens": 24, "total_tokens": 62 }
   }
   ```
   - To keep every Noise frame safely under `SESS_BOX_MAX` (64 KiB), if `content` + `reasoning` exceeds 32 KiB UTF-8, `chat_done` omits them and sets `"content_omitted": true` — StickApp should always rely on the accumulated `chat_delta` text.
   - If generation was stopped via `/api/chat/stop` or `http_cancel`, `chat_done` has `"stopped": true`.
   - If the upstream socket breaks unexpectedly mid-stream before `done: true`, the stick emits:
     ```json
     { "t": "stick_event", "event": "chat_error", "stream_id": "<stream_id>", "seq": 12, "error": "..." }
     ```

### Mode B — Incremental `http_res` + `http_chunk` SSE Streaming (Alternative)

If StickApp calls `POST /api/chat` with `"stream": true` (and **without** `stream_events: true` / `X-StickLink-Stream: events`), `AppMuxBridge` does **not** buffer the body:

1. Sends `http_res` immediately when upstream opens:
   ```json
   {
     "t": "http_res",
     "id": "<rid>",
     "status": 200,
     "stream": true,
     "headers": {
       "content-type": "text/event-stream; charset=utf-8",
       "x-sticklink-stream": "1",
       "x-sticklink-compress": "none"
     }
   }
   ```
   (Notice: no `body_len`, no `body_b64`, no gzip.)
2. Emits one `http_chunk` (`role: "res"`, incrementing `seq`, `"eof": false`) per SSE `data: {...}\n\n` event as tokens arrive.
3. Emits a final `http_chunk` with `"eof": true, "body_b64": null` on completion or cancel.

---

## 4. Stopping / Cancelling Mid-Stream

While a reply is streaming:
- **Preferred:** `POST /api/chat/stop` (regular `http_req`). Runs concurrently while the stream is active, cancels `LLAMA_CANCEL`, returns `200 {"ok": true, "stopped": true}`, and causes the active stream to finish cleanly with `chat_done` (`stopped: true`).
- **Transport abort:** Send `{"t": "http_cancel", "id": "<rid>"}` (or `"stream_id": "<stream_id>"`) over Noise to close the upstream reader immediately (pair with `POST /api/chat/stop` to also abort llama GPU work).

---

## 5. Session Mode & History Rules

- **Ephemeral:** Direct Chat runs on the loaded local model only. StickApp keeps messages in memory only; **do not** persist to disk or call `POST /api/chats` (gateway refuses with `400`).
- **Vault:** Direct Chat runs on the loaded local model only. After each completed turn, StickApp saves the conversation via `POST /api/chats` (`{"id"?, "title", "messages"}`) and lists/loads/deletes saved chats via `GET /api/chats`, `GET /api/chats/<id>`, `POST /api/chats` (`{"delete": true, "id"}`).
- **Public:** Entering or leaving Public triggers `stick_event` `session_mode` with `fresh_chat: true` — StickApp must start a fresh chat and **not** carry private history across the boundary, and **not** save Public chats to Vault. Direct Chat itself stays on the loaded local model (`provider: "local"`).
- **Cloud policy:** Outside Public mode, any request attempting `"cloud": true` or a non-local `"provider"` is rejected by the gateway with `403 {"ok": false, "error": "cloud_blocked_in_mode", "mode": "..."}`.

---

## 6. Error Codes

| HTTP Status | `error` | Meaning |
|---|---|---|
| `400` | `too_many_files` / `attachment_budget` | Attachment limit or context budget exceeded (or `/api/chats` called outside Vault mode). |
| `401` | `pair_required` | Bearer token missing/expired (`AppMuxBridge` auto-remints and retries once). |
| `403` | `cloud_blocked_in_mode` | Request asked for a cloud provider outside Public mode. |
| `403` | `forbidden path` | Path is not in StickLink mux `ALLOWED_PREFIXES`. |
| `409` | `busy` | Another Direct Chat generation is already in flight — call `POST /api/chat/stop` first. |
| `502` | *(message)* | Local `:8080` model engine is not running or still loading. |
