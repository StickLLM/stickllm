"""ISS-217 / PH1: BIP39 vault mnemonics and SSH word phrases."""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay/usr/local/lib"
sys.path.insert(0, str(LIB))

from stickllm_bip39 import (  # noqa: E402
    load_wordlist,
    mnemonic,
    mnemonic_entropy_bits,
    ssh_phrase_bits,
    ssh_word_phrase,
)


def test_wordlist_2048():
    words = load_wordlist()
    assert len(words) == 2048
    assert words[0] == "abandon"
    assert words[-1] == "zoo"


def test_vault_mnemonic_12_words_checksum_shape():
    words = load_wordlist()
    phrase = mnemonic(12, words)
    parts = phrase.split(" ")
    assert len(parts) == 12
    assert all(p in words for p in parts)
    assert mnemonic_entropy_bits(12) == 128
    # Distinct draws are overwhelmingly likely
    assert mnemonic(12, words) != phrase


def test_ssh_word_phrase_entropy():
    words = load_wordlist()
    phrase = ssh_word_phrase(10, words)
    parts = phrase.split("-")
    assert len(parts) == 10
    assert all(p in words for p in parts)
    bits = ssh_phrase_bits(10)
    assert bits >= 100
    assert math.isclose(bits, 110.0)
