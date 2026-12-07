# SSH word phrase (ISS-217 / PH1) + display (ISS-209 / PW1)

## Final SSH test-password format (v0.8.17 bake)

| | |
|---|---|
| **When** | Per-boot, **Test / Terminal only** (`stickllm.ssh` on the kernel cmdline). Shipping menu 1 never enables SSH. |
| **Stored / typed** | `word1-word2-word3-word4-word5-word6-word7-word8-word9-word10` |
| **Words** | 10 random BIP39 English words, **all lowercase**, hyphen-joined |
| **Entropy** | ≈ **110 bits** (`10 × log2(2048)`) |
| **Display** | **Exact same string** — dashes with **no spaces** around them. Kiosk Settings keeps it **hidden until View** (or F10 / Show SSH) at **normal 13px mono** (ISS-234 / DP1; PW1 no longer enlarges the Settings font). READY / F10 / console still show the same hyphenated form. |
| **Copy / Paste** | Uses the exact stored hyphenated string (spaces stripped if any). |
| **Fallback** | If BIP39 helper/wordlist missing: OCR alphabet `acdefhkmnpqrtxy3479` as `aaaa-bbbb-cccc-dddd` (lowercase, no look-alikes `0/O 1/l/I 5/S 8/B …`). |

Vault recovery stays a full **BIP39 12-word** mnemonic (128-bit entropy + checksum) — separate from SSH.

## Why this display

Nink reads the password fine; agents struggled with phone photos when display used wide spaces around dashes (`word  -  word`). Display matches storage: single case, tight hyphens. Settings uses normal 13px font and a View/Hide control so the phrase is not always on screen.
