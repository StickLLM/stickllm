# StickApp contract: session mode + API keys (stick side)

Stick-side behaviour for ISS-127 / ISS-128 / ISS-129. StickApp is not edited in
this repo. All HTTP below goes through the existing StickLink app mux
(`app_mux_bridge.ALLOWED_PREFIXES`), which adds `X-StickLLM-Client: ui` and
`X-StickLLM-Via: sticklink`. The mux channel is the Noise-authenticated
pairing. A paired LAN browser uses the same paths with its pair token.

No secret ever travels stick -> phone. Keys are stored only in the vault
(LUKS settings partition, 0600; mirrored into the unlocked vault).

## Session mode

Modes: `ephemeral`, `vault`, `public`. Cloud model access exists only in
`public`; in every other mode it is blocked in code (control, agent proxy,
egress proxy) and hosted keys are removed from Agent Zero.

### Phone -> stick (request a change)

`POST /api/session-mode` body `{"mode":"ephemeral|vault|public"}`

| Result | Meaning |
|--------|---------|
| `200 {ok, mode, cloud_allowed, provider, fresh_chat, chat_id, vault_unlocked, source}` | Applied. Entering or leaving Public starts a fresh chat (`fresh_chat`, `chat_id`). |
| `200 {ok, unchanged:true}` | Already in that mode. |
| `409 {error:"vault_locked", kiosk_notified:true}` | Vault requested while locked. Mode is unchanged; the kiosk shows an unlock prompt. Wait for the `session_mode` frame. |

Switching to `ephemeral` always locks the vault (`vault_lock` in the
response, `vault_unlocked:false`). `GET /api/session-mode` returns
`{mode, modes, default, vault_unlocked}`.

### Stick -> phone (every change, kiosk or remote)

Noise frame, sent to the live paired client:

```json
{"t":"stick_event","event":"session_mode","mode":"vault","fresh_chat":false,
 "chat_id":"","cloud_allowed":false,"provider":"local",
 "vault_unlocked":true,"source":"kiosk"}
```

`source` is `kiosk`, `sticklink` or `browser` (who asked). New fields
`vault_unlocked` and `source` are additive; older parsers can ignore them.

Locking the vault by itself does not change the mode; read
`vault_unlocked` from the frame or `GET /api/session-mode`.

## API keys (Settings > API keys) - WRITE-ONLY from remote clients

A phone or paired browser can set, replace or delete a key and see masked
status. It can never read a key back.

`GET /api/keys` ->

```json
{"ok":true,"unlocked":true,"mode":"vault","cloud_allowed":false,
 "can_reveal":false,"write_only":true,
 "providers":[{"id":"openai","label":"OpenAI","kind":"llm","hint":"sk-...",
               "set":true,"masked":"\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u20221234"}]}
```

`masked` is bullets plus the last 4 characters only when the key is 12+
characters. `kind` is `llm` (hosted model provider) or `token`.
Provider ids: `openai`, `anthropic`, `google`, `xai`, `openrouter`, `groq`,
`mistral`, `deepseek`, `together_ai`, `fireworks`, `perplexity`, `cohere`
(llm); `huggingface`, `github`, `brave_search`, `tavily` (token).

`POST /api/keys`

| Body | Effect |
|------|--------|
| `{"id":"openai","value":"..."}` | Set or replace. |
| `{"id":"openai","delete":true}` | Delete. |
| `{"id":"huggingface","test":true}` | Check the saved Hugging Face token. |
| `{"sync":true}` | Re-push keys into Agent Zero for the current mode. |
| `{"id":"openai","reveal":true}` | `403 {error:"write_only_remote"}` for phone and browser. Kiosk only. |

Every POST response carries the refreshed masked `providers` list and never
echoes a value. Errors: `locked` (vault locked: unlock on the stick first),
`invalid_key`, `unknown_provider`, `pair_required` (401), `ui_only` (403).

Keys can be written in any mode (storage only). Hosted-provider keys are used
by, and pushed into, Agent Zero only while the mode is `public`.

`/api/control` and `/api/cloud-config` are NOT routable over StickLink.

## Deferred

A vault-passphrase re-prompt for the keys tab is not implemented. The hook is
`KEYS_REQUIRE_PASSPHRASE` / `keys_gate()` in `stickllm-control` and
`keysGate()` in `ui/app.js`.
