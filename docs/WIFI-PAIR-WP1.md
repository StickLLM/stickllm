# Zero-identity Wi-Fi pairing (`#wp1:`) — StickApp contract

**Status:** Stick-side lab-hotfixed on `10.0.0.165` + in branch `cursor/wifi-pair-no-identity-2433` (ISS-204 / WP1). **Not in any ISO.** StickApp is **read-only** here — Nink implements parse/claim in StickApp.

**Goal:** Fresh stick with **no StickLink identity, email, or trial** can show a QR that opens `https://stickllm.com/app/#wp1:…`. StickApp pairs over the LAN and chats without StickLink/Method C.

**Lab demo:** `scripts/demo-lan-pair-wp1.py` (ping / claim-from-URL / optional SSH mint + chat).

**Encryption (Nink 2026-12-04):** Unencrypted Wi‑Fi/LAN pairing is **acceptable** for `#wp1:`. Kiosk copy (and this doc): *Wi‑Fi pairing is not encrypted. For a fully encrypted link over the internet, start your free 30-day trial.* The kiosk link scrolls to the existing StickLink trial email panel.

**Kiosk UI (consolidated):** Devices → **Same Wi‑Fi — no account** has one button **Wi‑Fi pair (no account)** (`#wp1:`). **Internet pair (StickLink)** is the separate card (trial / `#sl1:`). The old dual Wi‑Fi buttons were confusing: ISS-200 `#sl1:` remint lives under StickLink as **Remint StickLink Wi‑Fi QR**.

---

## 1. Warning-free HTTPS page → LAN stick (step 1 evidence)

### Viable mechanism (chosen)

| Path | Verdict |
|------|---------|
| **HTTP to private IP literal from `https://stickllm.com`** after **Chrome Local Network Access (LNA)** permission | **Works — no certificate UI.** Mixed content is exempted for private IP / `targetAddressSpace: "local"` once LNA is granted. |
| Stick **HTTPS :443 self-signed** (`CN=stickllm`) | **Certificate warning / untrusted.** Lab probe: `SSLCertVerificationError` (self-signed). Do **not** use this for StickApp-from-web. |
| Per-stick hostname + publicly trusted cert (e.g. `*.sticks.stickllm.com` DNS-01 + LAN DNS/SNI) | Viable later; **not required** for `#wp1:` v1. |
| User-installed private CA / mkcert | Bad consumer UX — reject. |

### Lab proof (2026-12-04, America/Toronto)

1. **TLS chain (host Python):** `https://10.0.0.165` → **UNTRUSTED** `SSLCertVerificationError: self-signed certificate`. Peer SHA-256 fingerprint (leaf DER): `bef9815ec1a837d8501999acf8d54bf9fa7fa1ee64e0ba9cff5839b79bf996c2`. Cipher `TLS_AES_256_GCM_SHA384` / TLS1.3.
2. **Stick CORS:** `OPTIONS`/`GET` `http://10.0.0.165/api/lan-pair/ping` with `Origin: https://stickllm.com` → `Access-Control-Allow-Origin: https://stickllm.com`, `Access-Control-Allow-Credentials: true`, `Access-Control-Allow-Private-Network: true`.
3. **Chrome DevTools on live StickApp** (`https://stickllm.com/app/`, Chrome/158): after user gesture + LNA,
   - `navigator.permissions` → **`local-network` = `granted`**
   - `fetch('http://10.0.0.165/api/lan-pair/ping', { mode:'cors', targetAddressSpace:'local' })` → **HTTP 200**, body `lan_pair: true`
   - **No certificate dialog** (HTTP has no cert).
4. **Automation caveat:** DevTools Chrome may ignore cert errors; treat HTTPS-self-signed “200” from that browser as **non-evidence**. Trust the Python SSL failure + the HTTP+LNA success.

### Platform honesty

| Client | Expectation |
|--------|-------------|
| **Chrome / Chromium ≥142 (desktop)** | LNA prompt once per origin; then HTTP LAN works without cert warning. StickApp web must pass `targetAddressSpace: "local"` when the host is not an obvious private literal (IP literals are enough). |
| **Android Chrome** | Same LNA direction as desktop when the feature is enabled; verify on target WebView/Chrome version. |
| **iOS Safari / WKWebView** | **No Chrome LNA.** Public HTTPS → `http://LAN` is often **blocked as mixed content**. Prefer **StickApp native** HTTP to the LAN IP (ATS exception for local networks / cleartext to RFC1918), not Safari alone. |
| **StickApp native (Android/iOS)** | Call `http://<H>:<P>/api/lan-pair/*` directly (no browser cert UI). Still send `Origin: https://stickllm.com` on claim so CORS/origin allowlist matches. |

---

## 2. QR URL format (exact)

```text
https://stickllm.com/app/#wp1:C=<code>&H=<ipv4>&P=<port>&S=<scheme>&E=<exp>&N=<nonce>&D=<device_id>&V=1
```

`D=` is **optional for StickApp parsers** (V=1 compatible). Stick always mints it (ISS-208 / DI1).

### Fragment fields

| Key | Name | Format | Notes |
|-----|------|--------|-------|
| `wp1:` | Scheme id | literal prefix | Parallel to StickLink `#sl1:`. **Not** `#lanpair=` (rejected by StickApp). |
| `C` | Pairing code | `[A-Za-z0-9_-]{22}` typical (`token_urlsafe(16)` → ~128 bits) | **One-time.** Only in QR fragment (never query string; never sent to stickllm.com servers). |
| `H` | Stick host | IPv4 literal | LAN address from stick `discover_lan_ip()`. |
| `P` | Port | decimal, default `80` | Gateway HTTP port. |
| `S` | Scheme | `http` (v1) | v1 **must** be `http` for LNA / no-cert path. |
| `E` | Expiry | unix seconds (UTC) | Stick clock; TTL **300 s** from mint. |
| `N` | Nonce | 16 lowercase hex | Binds claim to this offer; prevents confused-deputy reuse of `C` alone. |
| `D` | Public device id | `stk_[A-Za-z0-9_-]{8,40}` | Optional on claim. Soft-bind: if StickApp sends `device_id`/`D`, it must match the offer. **Not a secret.** |
| `V` | Protocol version | `1` | Bump when fields/semantics change. Optional `D=` does **not** bump V. |

**Not in v1 QR:** TLS fingerprint/pin, stick public key, StickLink device id, email, trial token. Auth after claim is the normal StickLLM **Bearer pair token**.

**Parsing tips:** Read `location.hash` only (fragment). Strip `#`. Require prefix `wp1:`. Parse `C,H,P,S,E,N,D?,V` as `key=value` joined by `&`. Reject if `V` missing/unsupported, `E` ≤ now, or `S !== "http"` for v1. Ignore unknown keys.

---

## 3. Stick HTTP interface

Base URL: `http://<H>:<P>` (from QR). All JSON. StickApp origins get CORS.

### Allowed CORS origins

- `https://stickllm.com`
- `https://www.stickllm.com`
- `https://lab.stickllm-com.pages.dev` (preview)

Headers on success: `Access-Control-Allow-Origin: <request Origin>`, `Allow-Credentials: true`, `Vary: Origin`, `Access-Control-Allow-Private-Network: true`.  
Preflight: `OPTIONS` → 204 + `Allow-Methods: GET, POST, OPTIONS`, `Allow-Headers: Content-Type, Authorization`, `Max-Age: 600`.

### Endpoints

#### `GET /api/lan-pair/ping` and `GET /api/lan-pair/info` (public)

Probe / LNA warm-up / public discovery. **No secrets** (no keys, trial tokens, session tokens).

```json
{
  "ok": true,
  "lan_pair": true,
  "version": 1,
  "scheme": "http",
  "host": "10.0.0.165",
  "port": 80,
  "device_id": "stk_…",
  "device_id_durable": true,
  "stick_version": "0.8.16",
  "message": "…"
}
```

Durable id file: `/mnt/stickllm-data/stickllm/lan-device-id.json` (survives A/B OS update + vault reset; wiped on full re-flash of Data).

#### `OPTIONS /api/lan-pair/*`

CORS (+ legacy PNA) preflight.

#### `POST /api/lan-pair/offer` (kiosk / loopback + `X-StickLLM-Client: ui` only)

Mints offer + QR URL. **403** `kiosk_only` from LAN browsers. Remint rate-limited. Independent of StickLink enrollment/trial.

Response (kiosk may include plaintext `code`):

```json
{
  "ok": true,
  "url": "https://stickllm.com/app/#wp1:…",
  "fragment": "wp1:C=…&H=…&P=80&S=http&E=…&N=…&D=stk_…&V=1",
  "host": "10.0.0.165",
  "port": 80,
  "scheme": "http",
  "device_id": "stk_…",
  "device_id_durable": true,
  "exp": 1796442623,
  "ttl_s": 300,
  "nonce": "334915cd89585205",
  "version": 1,
  "via": "lan-pair-wp1",
  "code": "<kiosk-only>"
}
```

#### `GET /api/lan-pair/status` (UI only)

`{ ok, active, exp, host, port, scheme, device_id, device_id_durable, version, ttl_s }` — whether an unused offer is live + public device id for kiosk hints.

#### `POST /api/lan-pair/claim` (StickApp)

Body:

```json
{ "code": "<C>", "nonce": "<N>", "device_id": "<D optional>" }
```

`device_id` / `D` is optional (V=1). If sent and the offer has a device id, they must match (`bad_device` otherwise).

Success **200**:

```json
{
  "ok": true,
  "token": "<bearer>",
  "via": "lan-pair-wp1",
  "stick_version": "0.8.16",
  "host": "10.0.0.165",
  "port": 80,
  "scheme": "http",
  "device_id": "stk_…",
  "message": "Paired over Wi-Fi. Use Authorization: Bearer <token> for chat."
}
```

Also sets StickLLM pair session cookie (useful if the WebView later navigates to the stick origin). **StickApp must store `token` and send `Authorization: Bearer <token>`** for API calls; cross-origin cookies will not attach to `stickllm.com`.

### Auth after pairing

Same as LAN pair today:

- `Authorization: Bearer <token>`
- Header `X-StickLLM-Client: ui` for UI-gated routes

Chat (lab-proven):

```http
POST /api/chat
Authorization: Bearer <token>
X-StickLLM-Client: ui
Content-Type: application/json

{"messages":[{"role":"user","content":"…"}],"stream":false}
```

Also works: `POST /v1/chat/completions` with the same auth.

### Error codes (`claim`)

| HTTP | `error` | Meaning |
|------|---------|---------|
| 400 | `missing_fields` | Need `code` + `nonce` |
| 403 | `bad_code` / `bad_nonce` / `origin_forbidden` | Wrong secret or bad Origin |
| 404 | `no_offer` | Nothing minted on stick |
| 409 | `already_used` | One-time consumed |
| 410 | `expired` | Past `E` / TTL |
| 429 | `rate_limited` | Too many failures (8 / 300 s, then lockout) |

Offer mint: `403 ui_only` / `kiosk_only`, `429 rate_limited`.

---

## 4. StickApp implementation sketch (Nink)

1. Extend join parse: accept `#wp1:…` (and optional future `?qr=wp1:…`). Keep `#sl1:` unchanged.
2. On `#wp1:`: **do not** call StickLink worker. Parse fields; if `E` expired, show “QR expired — refresh on stick”.
3. Warm-up: `GET http://H:P/api/lan-pair/ping` with `targetAddressSpace: "local"` (web) to trigger LNA / cleartext path.
4. `POST http://H:P/api/lan-pair/claim` with `{code:C, nonce:N}`, `Origin: https://stickllm.com`.
5. Persist bearer; open chat UI against `http://H:P` (or stick HTTPS only if you accept cert UX — **not recommended**).
6. If claim fails with `already_used` / `expired`, prompt to rescan.

Kiosk UI: **Wi‑Fi pair (no account)** → `POST /api/lan-pair/offer` and draws the `#wp1:` QR (`https://stickllm.com/app/#wp1:C=…&H=…&P=…&S=http&E=…&N=…&V=1`), plus the short notice that Wi‑Fi pairing is not encrypted and a link to **start your free 30-day trial**. Validator must parse `wp1:C=` (colon before `C`), not only `&C=`.

---

## 5. Security analysis

| Threat | Mitigation |
|--------|------------|
| **Brute-force `C`** | ~128-bit urlsafe code; rate limit 8 fails / 300 s + lockout; need matching `N`. |
| **Replay** | Offer `used=true` after first success → `409 already_used`. |
| **QR shoulder-surfing** | 5-minute TTL; one-time; attacker still needs same LAN + race before owner claims. |
| **LAN attacker (MITM HTTP)** | v1 trades TLS for no-cert UX on LAN. Attacker on LAN can MITM HTTP. **Accepted (Nink):** unencrypted Wi‑Fi pair is OK; kiosk discloses it and points to the free 30-day trial for a fully encrypted internet link. Do not send cloud secrets on this channel. |
| **Evil QR / phishing** | Fragment never hits stickllm.com; StickApp must not reflect `H` to non-RFC1918/link-local without warning. |
| **CSRF from other sites** | Origin allowlist on claim; no wildcard `*`. |
| **StickLink confusion** | Different scheme `wp1` vs `sl1`; no identity required. |

---

## 6. Failure modes

| Symptom | Likely cause | User-facing hint |
|---------|--------------|------------------|
| LNA prompt denied | User blocked local network for stickllm.com | “Allow local network access for StickApp, then rescan.” |
| Mixed content / fail on iOS Safari | No LNA exemption | Use StickApp app, not Safari. |
| `no_offer` | Stick button not pressed / reboot cleared `/run` | “Tap Wi‑Fi pair (no StickLink) on the stick.” |
| `expired` | >5 minutes | Rescan new QR. |
| `already_used` | Double scan / attacker won race | New QR on stick. |
| Wrong Wi‑Fi / bad `H` | Phone not on stick LAN | “Join the same Wi‑Fi as the stick.” |
| Chat 401 | Token lost | Claim again with fresh QR. |
| Stick WAN down | Expected for offline LAN | Pair + chat still work (lab-proven). |

---

## 7. Offline LAN proof (step 2)

On lab stick `10.0.0.165` (America/Toronto, 2026-12-04):

1. iptables OUTPUT chain dropped non-LAN/WAN (`WAN_BLOCKED` to `1.1.1.1`).
2. Minted `#wp1:` offer on kiosk loopback.
3. Claimed from Windows host on LAN with `Origin: https://stickllm.com`.
4. `POST /api/chat` → model replied **`OFFLINE_LAN_OK`**.
5. Mid-test WAN still `WAN_BLOCKED`; then rules restored (`WAN_RESTORED`).

Internet was **not** required after the StickApp page was already loaded.

---

## 8. Stick-side files / bake

| Item | Location |
|------|----------|
| Gateway | `overlay/usr/local/bin/stickllm-gateway` — `/api/lan-pair/*` |
| UI | `overlay/opt/stickllm/ui/{app.js,index.html}` (+ twin `ui/`) — button **Wi‑Fi pair (no StickLink)** |
| Demo | `scripts/demo-lan-pair-wp1.py` |
| Issue | ISS-204 / WP1 |
| Bake | v0.8.16+ (in tree + lab stick; **not** in any shipping ISO) |

StickApp repo: **no edits from this workstream.**
