# SSH word phrase (ISS-217 / PH1)

## Proposal (accepted in tree for v0.8.17)

Test/Terminal SSH passwords are **10 BIP39 English words**, hyphen-joined in storage
(`word1-word2-…-word10`, ≈ **110 bits**). READY / F10 / kiosk show the same words with
wide separators for phone photos.

Vault recovery uses a full **BIP39 12-word** mnemonic (128-bit entropy + checksum).

## Why not keep OCR groups only?

ISS-209 OCR groups (`aaaa-bbbb-cccc-dddd`, alphabet `acdefhkmnpqrtxy3479`) stay as a
**fallback** if the BIP39 helper or wordlist is missing on a broken image. Word phrases
are easier to dictate and still avoid look-alike digits/letters.

## Charset look-alikes (OCR fallback)

Alphabet excludes `0/o`, `1/l/i`, `5/s`, `8/b`, `2/z`, `6/g`, `u/v` (same as PW1).
