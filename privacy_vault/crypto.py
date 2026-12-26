"""v2 cryptographic primitives: Scrypt KDF and AES-256-GCM via `cryptography`.

All primitives here follow standard constructions (OpenSSL-backed):
- KDF: Scrypt (RFC 7914) with parameters stored in the versioned file header.
- AEAD: AES-256-GCM producing ``ciphertext || tag`` (16-byte tag appended by AESGCM).
- AAD: ``b"vault-v2"`` binds ciphertexts to the v2 format version.

Legacy v1 ciphertexts were produced by a non-standard homemade GCM construction
and MUST be read only via :mod:`privacy_vault.legacy_v1` during migration.
"""
from __future__ import annotations

import secrets
import struct
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .constants import (
    AAD,
    KDF_ID_SCRYPT,
    KEY_LEN,
    MAGIC,
    MAX_SCRYPT_MEMORY_BYTES,
    MAX_SCRYPT_N_LOG2,
    MAX_SCRYPT_P,
    MAX_SCRYPT_R,
    MIN_SCRYPT_N_LOG2,
    NONCE_LEN,
    SALT_LEN,
    SCRYPT_N,
    SCRYPT_N_LOG2,
    SCRYPT_P,
    SCRYPT_R,
    TAG_LEN,
    VERSION,
)


@dataclass(frozen=True)
class V2Header:
    """Parsed and validated v2 file header."""

    salt: bytes
    nonce: bytes
    n_log2: int
    r: int
    p: int
    size: int

    @property
    def n(self) -> int:
        return 1 << self.n_log2


def validate_scrypt_params(n: int, r: int, p: int) -> None:
    """Validate Scrypt parameters against strict DoS-protection bounds."""
    if not isinstance(n, int) or n <= 0 or (n & (n - 1)) != 0:
        raise ValueError("scrypt N must be a positive power of two")
    n_log2 = n.bit_length() - 1
    if not (MIN_SCRYPT_N_LOG2 <= n_log2 <= MAX_SCRYPT_N_LOG2):
        raise ValueError(f"scrypt N out of allowed range [2^{MIN_SCRYPT_N_LOG2}, 2^{MAX_SCRYPT_N_LOG2}]")
    if not isinstance(r, int) or not (1 <= r <= MAX_SCRYPT_R):
        raise ValueError("scrypt r out of allowed range")
    if not isinstance(p, int) or not (1 <= p <= MAX_SCRYPT_P):
        raise ValueError("scrypt p out of allowed range")
    if 128 * n * r > MAX_SCRYPT_MEMORY_BYTES:
        raise ValueError("scrypt memory requirement exceeds hard ceiling")


def derive_key_scrypt(
    password: str,
    salt: bytes,
    *,
    n: int = SCRYPT_N,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> bytes:
    """Derive a 256-bit key from a password and salt using Scrypt."""
    if len(salt) != SALT_LEN:
        raise ValueError("salt must be 16 bytes")
    validate_scrypt_params(n, r, p)
    kdf = Scrypt(salt=salt, length=KEY_LEN, n=n, r=r, p=p)
    return kdf.derive(password.encode("utf-8"))


def _read_exact(buf: bytes, off: int, size: int) -> tuple[bytes, int]:
    if size < 0 or off < 0 or off + size > len(buf):
        raise ValueError("truncated vault header")
    return buf[off : off + size], off + size


def pack_header(
    salt: bytes,
    nonce: bytes,
    *,
    n_log2: int = SCRYPT_N_LOG2,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> bytes:
    """Serialize a v2 header after validating all parameters and lengths."""
    if len(salt) != SALT_LEN:
        raise ValueError("salt must be 16 bytes")
    if len(nonce) != NONCE_LEN:
        raise ValueError("nonce must be 12 bytes")
    if not (MIN_SCRYPT_N_LOG2 <= n_log2 <= MAX_SCRYPT_N_LOG2):
        raise ValueError("n_log2 out of allowed range")
    validate_scrypt_params(1 << n_log2, r, p)
    return (
        MAGIC
        + struct.pack(">BB", VERSION, KDF_ID_SCRYPT)
        + struct.pack(">BHHB", n_log2, r, p, SALT_LEN)
        + salt
        + struct.pack(">B", NONCE_LEN)
        + nonce
        + struct.pack(">H", len(AAD))
        + AAD
    )


def unpack_header(buf: bytes) -> V2Header:
    """Parse and strictly validate a v2 header from the start of ``buf``."""
    if len(buf) < 13:
        raise ValueError("file too small")
    off = 0
    raw_magic, off = _read_exact(buf, off, 4)
    if raw_magic != MAGIC:
        raise ValueError("bad magic")
    raw_version, off = _read_exact(buf, off, 1)
    if raw_version[0] != VERSION:
        raise ValueError(f"unsupported version {raw_version[0]}")
    raw_kdf, off = _read_exact(buf, off, 1)
    if raw_kdf[0] != KDF_ID_SCRYPT:
        raise ValueError("unsupported kdf for v2")
    raw_nlog2, off = _read_exact(buf, off, 1)
    r_bytes, off = _read_exact(buf, off, 2)
    raw_p, off = _read_exact(buf, off, 2)
    p_val = struct.unpack(">H", raw_p)[0]
    r_val = struct.unpack(">H", r_bytes)[0]
    n_log2 = raw_nlog2[0]
    if not (MIN_SCRYPT_N_LOG2 <= n_log2 <= MAX_SCRYPT_N_LOG2):
        raise ValueError("scrypt N out of allowed range")
    validate_scrypt_params(1 << n_log2, r_val, p_val)

    salt_len_raw, off = _read_exact(buf, off, 1)
    if salt_len_raw[0] != SALT_LEN:
        raise ValueError("invalid salt length")
    salt, off = _read_exact(buf, off, SALT_LEN)

    nonce_len_raw, off = _read_exact(buf, off, 1)
    if nonce_len_raw[0] != NONCE_LEN:
        raise ValueError("invalid nonce length")
    nonce, off = _read_exact(buf, off, NONCE_LEN)

    aad_len_raw, off = _read_exact(buf, off, 2)
    aad_len = struct.unpack(">H", aad_len_raw)[0]
    if aad_len != len(AAD):
        raise ValueError("aad length mismatch")
    aad, off = _read_exact(buf, off, aad_len)
    if aad != AAD:
        raise ValueError("aad mismatch")

    return V2Header(salt=salt, nonce=nonce, n_log2=n_log2, r=r_val, p=p_val, size=off)


def encrypt_to_bytes(
    key: bytes,
    plaintext: bytes,
    *,
    salt: bytes | None = None,
    n_log2: int = SCRYPT_N_LOG2,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> bytes:
    """Encrypt plaintext into a complete v2 vault file image (header + ct + tag)."""
    if len(key) != KEY_LEN:
        raise ValueError("key must be 32 bytes")
    salt = salt if salt is not None else secrets.token_bytes(SALT_LEN)
    nonce = secrets.token_bytes(NONCE_LEN)
    header = pack_header(salt, nonce, n_log2=n_log2, r=r, p=p)
    data = AESGCM(key).encrypt(nonce, plaintext, AAD)
    return header + data


def decrypt_from_bytes(key: bytes, blob: bytes) -> bytes:
    """Decrypt a complete v2 vault file image. Raises ValueError on failure."""
    if len(key) != KEY_LEN:
        raise ValueError("key must be 32 bytes")
    header = unpack_header(blob)
    if len(blob) - header.size < TAG_LEN:
        raise ValueError("ciphertext too short")
    data = blob[header.size:]
    try:
        return AESGCM(key).decrypt(header.nonce, data, AAD)
    except InvalidTag as exc:
        raise ValueError("authentication tag mismatch") from exc


# Backwards-compatible private aliases for callers/tests that used underscores.
_pack_header = pack_header
_unpack_header = unpack_header
