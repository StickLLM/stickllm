# Short join link (ISS-151 / QR2)

Old phone cameras struggle with the dense kiosk pairing QR. This note defines the QR formats, the sealed short link, and exactly what each side ships. Stick side is in this repo; the pairing worker (private `sticklink` repo) and StickApp (`stickapp` repo) are separate deliverables.

## Formats the QR can carry

| Name | URL in the QR | Length | Kiosk QR (modules) | Who reads it |
|---|---|---|---|---|
| `query` (legacy long, pre-QR2) | `https://stickllm.com/app/?ws=<pct wss>&qr=<pct sl1>` | 215 | 61 (ECC M, shipped) | every StickApp build; also what older sticks show |
| `fragment` (QR2 default) | `https://stickllm.com/app/#sl1:M=…&K=…&P=…&E=…` | 153 | 49 (ECC L) | deployed StickApp (`parseJoinInput` -> `extractSl1(hash)`), no change needed |
| `short` (QR2, opt-in) | `https://stickllm.com/app/#p=<22 char token>` | 50 | 29 (ECC L) | needs StickApp redeem + worker CORS (below) |

Switch: `SL_JOIN_QR_FORMAT=fragment|query|short` (`/etc/stickllm/methodc-peer.env`). `sticklink-join.json` always also carries `url_long` (legacy form) and `qr_format`.

How StickApp tells them apart (after the app strips `#`): `p=` prefix = short token; `sl1:` prefix = inline payload; query string with `qr=` = legacy. `short` never replaces the others on the stick: if the worker refuses the offer the stick keeps showing `#sl1:`.

## Short-link protocol (`#p=<token>`)

Goal: the QR holds nothing but an unguessable lookup handle; the signalling service stores only ciphertext and never learns `M`/`K`/`P`/`E`. `P` is the invite secret, so it must stay end-to-end between stick and phone.

Stick, when minting an invite (`methodc_peer.offer_short_join`), after `pair.ok` yields `M`, with `K`, `P`, `E` known:

1. `token` = 16 random bytes, base64url, 22 chars. Goes only in the QR fragment (`#p=<token>`; a fragment is never sent to a web host).
2. `id` = base64url(HKDF-SHA256(ikm=token, salt=none, info=`sl1/short/id`, 24 bytes)). Lookup handle for the service.
3. `key` = HKDF-SHA256(ikm=token, salt=none, info=`sl1/short/key`, 32 bytes).
4. `plaintext` = `0x01 || M(8) || K(32) || P(32) || E(uint32 big endian)` (77 bytes).
5. `sealed` = base64url(`nonce(12)` || ChaCha20-Poly1305(key, nonce, plaintext, AD=`"sl1/short/v1" || id_bytes`)) -> 140 chars.
6. Send over the existing stick WSS session: `{"t":"resume.put","id":17,"token":"<id>","join":"https://stickllm.com/app/#sq1.<sealed>"}` and wait for `ok`. Nothing new on the worker for this step: it is the shipped `resume.put` (token 16-128 chars, join an `https://` string up to 2048, TTL 10 min = `RESUME_OFFER_MS`, matching `METHODC_PAIR_EXP_SEC=600`).

Phone (StickApp), on `#p=<token>`:

1. Derive `id` and `key` as above.
2. `GET https://link.stickllm.com/v1/resume?t=<id>` (or `Authorization: Bearer <id>`) -> `200 {"v":1,"join":"…#sq1.<sealed>","exp":<ms>}`; `404` = unknown/expired.
3. Parse `join`: take the text after `#sq1.`, open with `key`/AD, check version byte `0x01`, rebuild `sl1:M=<16 hex>&K=<b64u>&P=<b64u>&E=<u32>` (identical to `pair_qr.encode_qr`) and feed it to the **existing** handshake (`pair.join`, `ws` default `PROD_WS`). `checkExpiry` applies to `E`.
4. Show a clear error for 404/expired ("This code expired - refresh the QR on the stick") and for AEAD failure ("Invalid code").

Properties:

- The worker only holds `id` and the ciphertext; reading `id` from a stolen log does not reveal the token (HKDF one way), so it cannot decrypt.
- `P` never reaches the worker in clear, so Method C security properties are unchanged (the worker still only sees `jk`).
- Single use is enforced by the mailbox/`pair.join` (as for `#sl1:`), not by `/v1/resume` (which is not single-use and expires by TTL). A second phone scanning a photo of the QR within the TTL can fetch the blob, exactly like a photo of the `#sl1:` QR can be scanned today; this is not weaker.
- Brute force: 128-bit token; the lookup id is 192 bits.

Test vector: `vectors/short-join-v1.json` (token, id, key, nonce, sealed, resume join, resulting `sl1:`). Stick test: `tests/test_iss151_short_qr_link.py`.

## What must ship, and in what order

1. **Stick (this repo, done in tree, `fragment` default).** Smaller QR immediately; no one else needs to change.
2. **Pairing worker (private repo).** Required for `short`:
   - CORS on `GET /v1/resume`: `Access-Control-Allow-Origin: https://stickllm.com` (and the preview origin if used), `Access-Control-Allow-Methods: GET, OPTIONS`, `Access-Control-Allow-Headers: Authorization`, and an `OPTIONS /v1/resume` handler that answers 204. Today the live worker sends no `Access-Control-Allow-Origin` and `OPTIONS` returns 405, so a browser on `stickllm.com` cannot read the response.
   - Prefer `Cache-Control: no-store`.
   - Optional hardening: accept `resume.put` ids matching `^[A-Za-z0-9_-]{32}$` for this flow, rate-limit `/v1/resume` by IP, delete the entry once a join succeeds (single use, shortens exposure).
   - No schema change: `resume.put` / `/v1/resume` already carry the data.
3. **StickApp (`stickapp` repo).** Parser: `parseJoinInput` must recognize `#p=<22 b64u>` (today it returns `not-join`) and return a "redeem" result; app boot then derives id/key (WebCrypto or `@noble/*` for HKDF-SHA256 and ChaCha20-Poly1305; ChaCha20-Poly1305 is not in WebCrypto), fetches `/v1/resume`, opens the blob, and continues with the rebuilt `sl1:`. Add the error strings above and bump the cache (`stickapp-YYYYMMDD.N`). Keep `#sl1:` and `?ws=&qr=` parsing untouched.
4. **Roll-out order.** (a) Worker CORS. (b) StickApp with redeem, deployed and cached. (c) Lab stick: `SL_JOIN_QR_FORMAT=short` on one stick, scan with an old phone; confirm fallback by blocking `resume.put`. (d) Only then make `short` the image default. Until (b) is live, never set `short` on a stick users may scan. Older sticks keep emitting `?ws=&qr=` and keep working with every StickApp.

## Kiosk rendering (all formats)

`ui/app.js` `paintSticklinkQr`: ECC L (screen is clean, smaller symbol), module size a whole number of pixels (`pairQrLayout`: `cell = clamp(floor(260 / modules), 3, 10)`), and a 4-module quiet zone as padding. Before: 61 modules in 200 px (3.28 px/module, fractional, ~3-module margin). After: `#sl1:` 49 modules at 5 px (245 px, 20 px margin); `#p=` 29 modules at 8 px (232 px, 32 px margin). A weak-decoder simulation (OpenCV) needed about 280 camera pixels across the code before and about 190-240 (`#sl1:`) / 130-150 (`#p=`) after.
