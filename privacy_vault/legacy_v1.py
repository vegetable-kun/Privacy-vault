"""Legacy v1 read-only decryption for explicit migration ONLY.

SECURITY NOTE: The original v1 format used a non-standard homemade AES-GCM
variant (incorrect J0 counter placement, non-standard tag formula, and duplicated
length block in GHASH). This module preserves that exact decryption logic so
existing v1 vault files can be decrypted once and migrated to standard v2.

It intentionally exposes NO encryption entry points.
"""
from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass

from .constants import (
    KDF_ID_PBKDF2_SHA256,
    LEGACY_AAD,
    LEGACY_VERSION,
    MAGIC,
    MAX_LEGACY_PBKDF2_ITERS,
    MIN_LEGACY_PBKDF2_ITERS,
    NONCE_LEN,
    PBKDF2_KEY_LEN,
    SALT_LEN,
    TAG_LEN,
)


_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)


_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i


_RCON = (
    0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36, 0x6C, 0xD8, 0xAB, 0x4D, 0x9A,
    0x2F, 0x5E, 0xBC, 0x61, 0xC2, 0x9F, 0x25, 0x4A, 0x94, 0x33, 0x66, 0xCC, 0x83, 0x1D, 0x3A, 0x74,
    0xE8, 0xCB, 0x8D,
)


def _xtime(a: int) -> int:
    return (((a << 1) ^ 0x1B) & 0xFF) if (a & 0x80) else ((a << 1) & 0xFF)


def _mix_single_column(col: list[int]) -> list[int]:
    a = col[:]
    h = [_xtime(x) for x in a]
    r = [0] * 4
    r[0] = h[0] ^ a[1] ^ h[1] ^ a[2] ^ a[3]
    r[1] = a[0] ^ h[1] ^ a[2] ^ h[2] ^ a[3]
    r[2] = a[0] ^ a[1] ^ h[2] ^ a[3] ^ h[3]
    r[3] = a[0] ^ h[0] ^ a[1] ^ a[2] ^ h[3]
    return r


def _bytes_to_state(block: bytes) -> list[list[int]]:
    return [[block[4 * r + c] for c in range(4)] for r in range(4)]


def _state_to_bytes(state: list[list[int]]) -> bytes:
    return bytes(state[r][c] for r in range(4) for c in range(4))


def _add_round_key(state: list[list[int]], rk: bytes) -> list[list[int]]:
    return [[state[r][c] ^ rk[4 * r + c] for c in range(4)] for r in range(4)]


def _sub_bytes(state: list[list[int]]) -> list[list[int]]:
    return [[_SBOX[state[r][c]] for c in range(4)] for r in range(4)]


def _inv_sub_bytes(state: list[list[int]]) -> list[list[int]]:
    return [[_INV_SBOX[state[r][c]] for c in range(4)] for r in range(4)]


def _shift_rows(state: list[list[int]]) -> list[list[int]]:
    s = [row[:] for row in state]
    for r in range(1, 4):
        s[r] = s[r][r:] + s[r][:r]
    return s


def _inv_shift_rows(state: list[list[int]]) -> list[list[int]]:
    s = [row[:] for row in state]
    for r in range(1, 4):
        s[r] = s[r][-r:] + s[r][:-r]
    return s


def _mix_columns(state: list[list[int]]) -> list[list[int]]:
    cols = list(zip(*state))
    mixed = [_mix_single_column(list(col)) for col in cols]
    return [list(row) for row in zip(*mixed)]


def _expand_key(key: bytes) -> list[bytes]:
    assert len(key) == 32
    Nk = 8
    Nr = 14
    w = [list(key[4 * i : 4 * i + 4]) for i in range(Nk)]
    for i in range(Nk, 4 * (Nr + 1)):
        temp = w[i - 1][:]
        if i % Nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= _RCON[i // Nk]
        elif i % Nk == 4:
            temp = [_SBOX[b] for b in temp]
        w.append([w[i - Nk][j] ^ temp[j] for j in range(4)])
    rks = []
    for k in range(Nr + 1):
        rk_bytes = bytes(w[k * 4][i] for i in range(4)) + bytes(w[k * 4 + 1][i] for i in range(4)) + \
                   bytes(w[k * 4 + 2][i] for i in range(4)) + bytes(w[k * 4 + 3][i] for i in range(4))
        rks.append(rk_bytes)
    return rks


def _aes_encrypt_block(key: bytes, block: bytes) -> bytes:
    assert len(block) == 16
    rks = _expand_key(key)
    state = _bytes_to_state(block)
    state = _add_round_key(state, rks[0])
    for r in range(1, 14):
        state = _sub_bytes(state)
        state = _shift_rows(state)
        state = _mix_columns(state)
        state = _add_round_key(state, rks[r])
    state = _sub_bytes(state)
    state = _shift_rows(state)
    state = _add_round_key(state, rks[14])
    return _state_to_bytes(state)


def _aes_decrypt_block(key: bytes, block: bytes) -> bytes:
    assert len(block) == 16
    rks = _expand_key(key)
    state = _bytes_to_state(block)
    state = _add_round_key(state, rks[14])
    for r in range(13, 0, -1):
        state = _inv_shift_rows(state)
        state = _inv_sub_bytes(state)
        state = _add_round_key(state, rks[r])
        state = _mix_columns(state)
    state = _inv_shift_rows(state)
    state = _inv_sub_bytes(state)
    state = _add_round_key(state, rks[0])
    return _state_to_bytes(state)


# ---------------------------------------------------------------------------
# GHASH (GF(2^128)) and AES-GCM
# ---------------------------------------------------------------------------


def _ghash_mul(x: int, y: int) -> int:
    """Multiply two GF(2^128) elements (NIST polynomial)."""
    z = 0
    v = y
    for i in range(128):
        if x & (1 << (127 - i)):
            z ^= v
        carry = v & 1
        v >>= 1
        if carry:
            v ^= 0xE100_0000_0000_0000_0000_0000_0000_0000
    return z


class _LegacyV1Gcm:
    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("AES-256 requires 32-byte key")
        self._key = key

    def _gctr(self, icb: bytes, data: bytes) -> bytes:
        out = bytearray()
        counter = int.from_bytes(icb, "big")
        for i in range(0, len(data), 16):
            cb = (counter + 1).to_bytes(16, "big")
            ks = _aes_encrypt_block(self._key, cb)
            chunk = data[i : i + 16]
            out += bytes(c ^ k for c, k in zip(chunk.ljust(16, b"\x00"), ks))[: len(chunk)]
            counter += 1
        return bytes(out)

    def _ghash(self, aad: bytes, ct: bytes) -> int:
        h = int.from_bytes(_aes_encrypt_block(self._key, b"\x00" * 16), "big")
        x = 0
        for data in (aad, ct):
            for i in range(0, len(data), 16):
                block = data[i : i + 16].ljust(16, b"\x00")
                x ^= int.from_bytes(block, "big")
                x = _ghash_mul(x, h)
            block = (len(aad) * 8).to_bytes(8, "big") + (len(ct) * 8).to_bytes(8, "big")
            x ^= int.from_bytes(block, "big")
            x = _ghash_mul(x, h)
        return x


    def decrypt(self, nonce: bytes, ciphertext: bytes, tag: bytes, aad: bytes) -> bytes:
        if len(nonce) != 12:
            raise ValueError("nonce must be 12 bytes")
        s = self._ghash(aad, ciphertext)
        j0_int = int.from_bytes(b"\x00" * 4 + nonce, "big")
        expected = _aes_encrypt_block(self._key, (j0_int ^ s).to_bytes(16, "big"))
        if not hmac.compare_digest(expected, tag):
            raise ValueError("authentication tag mismatch")
        j0 = b"\x00" * 4 + nonce
        return self._gctr(j0, ciphertext)


def derive_legacy_key(password: str, salt: bytes, iterations: int) -> bytes:
    """Derive legacy v1 key via PBKDF2-HMAC-SHA256 (strict iteration bounds)."""
    if not (MIN_LEGACY_PBKDF2_ITERS <= iterations <= MAX_LEGACY_PBKDF2_ITERS):
        raise ValueError("legacy PBKDF2 iteration count out of allowed range")
    if len(salt) != SALT_LEN:
        raise ValueError("invalid salt length")
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations, dklen=PBKDF2_KEY_LEN
    )


@dataclass(frozen=True)
class V1Header:
    salt: bytes
    nonce: bytes
    iters: int
    size: int


def _read_exact(buf: bytes, off: int, size: int) -> tuple[bytes, int]:
    if size < 0 or off < 0 or off + size > len(buf):
        raise ValueError("truncated v1 header")
    return buf[off : off + size], off + size


def unpack_header_v1(buf: bytes) -> V1Header:
    """Strictly parse a legacy v1 header for migration reads."""
    off = 0
    magic, off = _read_exact(buf, off, 4)
    if magic != MAGIC:
        raise ValueError("bad magic")
    ver, off = _read_exact(buf, off, 1)
    if ver[0] != LEGACY_VERSION:
        raise ValueError(f"not a v1 file (version={ver[0]})")
    iters_raw, off = _read_exact(buf, off, 4)
    iters = struct.unpack(">I", iters_raw)[0]
    if not (MIN_LEGACY_PBKDF2_ITERS <= iters <= MAX_LEGACY_PBKDF2_ITERS):
        raise ValueError("legacy PBKDF2 iteration count out of allowed range")
    kdf_raw, off = _read_exact(buf, off, 1)
    if kdf_raw[0] != KDF_ID_PBKDF2_SHA256:
        raise ValueError("unsupported v1 kdf id")
    slen_raw, off = _read_exact(buf, off, 1)
    if slen_raw[0] != SALT_LEN:
        raise ValueError("invalid v1 salt length")
    salt, off = _read_exact(buf, off, SALT_LEN)
    nlen_raw, off = _read_exact(buf, off, 1)
    if nlen_raw[0] != NONCE_LEN:
        raise ValueError("invalid v1 nonce length")
    nonce, off = _read_exact(buf, off, NONCE_LEN)
    alen_raw, off = _read_exact(buf, off, 2)
    alen = struct.unpack(">H", alen_raw)[0]
    if alen != len(LEGACY_AAD):
        raise ValueError("v1 aad length mismatch")
    aad, off = _read_exact(buf, off, alen)
    if aad != LEGACY_AAD:
        raise ValueError("v1 aad mismatch")
    return V1Header(salt=salt, nonce=nonce, iters=iters, size=off)


def decrypt_v1_blob(key: bytes, blob: bytes) -> bytes:
    """Decrypt a complete v1 vault image (header + ct + tag)."""
    if len(key) != 32:
        raise ValueError("key must be 32 bytes")
    header = unpack_header_v1(blob)
    if len(blob) - header.size < TAG_LEN:
        raise ValueError("v1 ciphertext too short")
    ct = blob[header.size:-TAG_LEN]
    tag = blob[-TAG_LEN:]
    cipher = _LegacyV1Gcm(key)
    return cipher.decrypt(header.nonce, ct, tag, LEGACY_AAD)
