"""Pure-Python Ed25519 (RFC 8032), no dependencies.

Used by the OS updater to verify release manifests on a stick that ships no
crypto library for this, and by the release tooling to sign. Verification is
slow (tens of milliseconds) which is fine for one manifest per check.
"""
from __future__ import annotations

import hashlib

_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * _inv(_D * y * y + 1)
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BY = 4 * _inv(5) % _P
_BX = _xrecover(_BY)
_B = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)
_IDENT = (0, 1, 1, 0)


def _add(p, q):
    a = (p[1] - p[0]) * (q[1] - q[0]) % _P
    b = (p[1] + p[0]) * (q[1] + q[0]) % _P
    c = 2 * p[3] * q[3] * _D % _P
    d = 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s: int, p):
    q = _IDENT
    while s > 0:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p)
        s >>= 1
    return q


def _encode(p) -> bytes:
    zi = _inv(p[2])
    x = p[0] * zi % _P
    y = p[1] * zi % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decode(s: bytes):
    if len(s) != 32:
        raise ValueError("bad point length")
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= _P:
        raise ValueError("bad point")
    x = _xrecover(y)
    if (x * x - (y * y - 1) * _inv(_D * y * y + 1)) % _P != 0:
        raise ValueError("point not on curve")
    if x & 1 != sign:
        x = _P - x
    return (x, y, 1, x * y % _P)


def _h(m: bytes) -> bytes:
    return hashlib.sha512(m).digest()


def _clamp(h: bytes) -> int:
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a


def public_key(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    return _encode(_mul(_clamp(_h(seed)), _B))


def sign(seed: bytes, message: bytes) -> bytes:
    h = _h(seed)
    a = _clamp(h)
    pub = _encode(_mul(a, _B))
    r = int.from_bytes(_h(h[32:] + message), "little") % _Q
    big_r = _encode(_mul(r, _B))
    k = int.from_bytes(_h(big_r + pub + message), "little") % _Q
    s = (r + k * a) % _Q
    return big_r + int.to_bytes(s, 32, "little")


def verify(pub: bytes, message: bytes, sig: bytes) -> bool:
    if len(pub) != 32 or len(sig) != 64:
        return False
    try:
        a = _decode(pub)
        r = _decode(sig[:32])
    except ValueError:
        return False
    s = int.from_bytes(sig[32:], "little")
    if s >= _Q:
        return False
    k = int.from_bytes(_h(sig[:32] + pub + message), "little") % _Q
    left = _mul(s, _B)
    right = _add(r, _mul(k, a))
    return _encode(left) == _encode(right)
