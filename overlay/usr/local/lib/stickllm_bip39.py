"""BIP39 English helpers for vault recovery and SSH word phrases (ISS-217 / PH1).

Vault: standard BIP39 12-word mnemonic (128-bit entropy + checksum) ≈ 132 bits displayed.
SSH: 10 random wordlist words hyphen-joined (≥110 bits; no checksum — password, not seed).
"""
from __future__ import annotations

import hashlib
import secrets
from pathlib import Path

_HERE = Path(__file__).resolve()
WORDLIST_PATHS = (
    Path("/usr/local/share/stickllm/bip39-english.txt"),
    # Installed next to this module under overlay/ or /usr/local/
    _HERE.parents[2] / "share/stickllm/bip39-english.txt",
    # Repo checkout: …/overlay/usr/local/lib/this.py → overlay/usr/local/share/…
    _HERE.parents[1] / "share/stickllm/bip39-english.txt",
)


def load_wordlist(path: Path | None = None) -> list[str]:
    paths = (path,) if path else WORDLIST_PATHS
    for p in paths:
        if p and p.is_file():
            words = [w.strip().lower() for w in p.read_text(encoding="utf-8").splitlines() if w.strip()]
            if len(words) == 2048:
                return words
            raise ValueError(f"BIP39 wordlist at {p} has {len(words)} words, need 2048")
    raise FileNotFoundError("BIP39 English wordlist not found")


def _entropy_bits_ok(n_words: int) -> int:
    # BIP39: words = (entropy_bits + checksum_bits) / 11; checksum = entropy/32.
    # 12 words → 128-bit entropy; 15 → 160; 18 → 192; 21 → 224; 24 → 256.
    table = {12: 128, 15: 160, 18: 192, 21: 224, 24: 256}
    if n_words not in table:
        raise ValueError(f"BIP39 word count must be one of {sorted(table)}, got {n_words}")
    return table[n_words]


def mnemonic(n_words: int = 12, wordlist: list[str] | None = None) -> str:
    """Return a BIP39 mnemonic with checksum (space-separated)."""
    words = wordlist or load_wordlist()
    ent_bits = _entropy_bits_ok(n_words)
    ent = secrets.token_bytes(ent_bits // 8)
    cs_bits = ent_bits // 32
    digest = hashlib.sha256(ent).digest()
    # Append checksum bits to entropy, then split into 11-bit indices.
    ent_int = int.from_bytes(ent, "big")
    cs = digest[0] >> (8 - cs_bits)
    full = (ent_int << cs_bits) | cs
    out = []
    for i in range(n_words - 1, -1, -1):
        idx = (full >> (i * 11)) & 0x7FF
        out.append(words[idx])
    return " ".join(out)


def mnemonic_entropy_bits(n_words: int = 12) -> int:
    return _entropy_bits_ok(n_words)


def ssh_word_phrase(n_words: int = 10, wordlist: list[str] | None = None) -> str:
    """Hyphen-joined random BIP39 words for SSH (password-safe; ≥100 bits at n≥10)."""
    if n_words < 10:
        raise ValueError("SSH word phrase needs ≥10 words for ≥110 bits")
    words = wordlist or load_wordlist()
    rng = secrets.SystemRandom()
    return "-".join(rng.choice(words) for _ in range(n_words))


def ssh_phrase_bits(n_words: int = 10) -> float:
    # log2(2048) = 11 bits per word
    return float(n_words * 11)


if __name__ == "__main__":
    import sys

    cmd = (sys.argv[1] if len(sys.argv) > 1 else "vault").strip().lower()
    if cmd in ("vault", "mnemonic", "recovery"):
        print(mnemonic(12))
    elif cmd in ("ssh", "ssh-phrase"):
        print(ssh_word_phrase(10))
    else:
        print("usage: stickllm_bip39.py [vault|ssh]", file=sys.stderr)
        sys.exit(2)
