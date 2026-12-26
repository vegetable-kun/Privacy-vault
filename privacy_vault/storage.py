"""Vault model, file serialization and persistence helpers."""
from __future__ import annotations

import json
import os
import secrets
import struct
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .constants import (
    AAD,
    KDF_ID_PBKDF2_SHA256,
    KDF_ITERATIONS,
    MAGIC,
    NONCE_LEN,
    SALT_LEN,
    TAG_LEN,
    VERSION,
)
from .crypto import _aes256_gcm_decrypt, _aes256_gcm_encrypt, derive_key
from .i18n import LANG_EN, SUPPORTED_LANGS, t

@dataclass
class Vault:
    data: dict[str, Any] = field(default_factory=dict)
    lang: str = LANG_EN
    path: Path | None = None
    _key: bytes | None = field(default=None, repr=False)
    _salt: bytes | None = field(default=None, repr=False)

    # ---- serialization -------------------------------------------------

    def to_json(self) -> bytes:
        out = {"lang": self.lang, **self.data}
        return json.dumps(out, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @classmethod
    def from_json(cls, blob: bytes) -> "Vault":
        obj = json.loads(blob.decode("utf-8"))
        lang = obj.pop("lang", LANG_EN)
        if lang not in SUPPORTED_LANGS:
            lang = LANG_EN
        return cls(data=obj, lang=lang)



def _pack_header(salt: bytes, nonce: bytes) -> bytes:
    return (
        MAGIC
        + struct.pack(">B", VERSION)
        + struct.pack(">I", KDF_ITERATIONS)
        + struct.pack(">B", KDF_ID_PBKDF2_SHA256)
        + struct.pack(">B", len(salt))
        + salt
        + struct.pack(">B", len(nonce))
        + nonce
        + struct.pack(">H", len(AAD))
        + AAD
    )


def _unpack_header(buf: bytes) -> tuple[bytes, bytes, int]:
    if len(buf) < 4 + 1 + 4 + 1 + 1 + 1 + 1 + 2:
        raise ValueError("file too small")
    off = 0
    magic = buf[off : off + 4]
    off += 4
    if magic != MAGIC:
        raise ValueError("bad magic")
    version = buf[off]
    off += 1
    if version != VERSION:
        raise ValueError(f"unsupported version {version}")
    iters = struct.unpack(">I", buf[off : off + 4])[0]
    off += 4
    kdf_id = buf[off]
    off += 1
    if kdf_id != KDF_ID_PBKDF2_SHA256:
        raise ValueError("unsupported kdf")
    salt_len = buf[off]
    off += 1
    salt = buf[off : off + salt_len]
    off += salt_len
    nonce_len = buf[off]
    off += 1
    nonce = buf[off : off + nonce_len]
    off += nonce_len
    aad_len = struct.unpack(">H", buf[off : off + 2])[0]
    off += 2
    aad = buf[off : off + aad_len]
    off += aad_len
    if aad != AAD:
        raise ValueError("aad mismatch")
    return salt, nonce, iters


def encrypt_to_bytes(key: bytes, plaintext: bytes, salt: bytes | None = None) -> bytes:
    salt = salt if salt is not None else secrets.token_bytes(SALT_LEN)
    nonce = secrets.token_bytes(NONCE_LEN)
    ct, tag = _aes256_gcm_encrypt(key, nonce, plaintext, AAD)
    header = _pack_header(salt, nonce)
    return header + ct + tag


def decrypt_from_bytes(key: bytes, blob: bytes) -> bytes:
    salt, nonce, _iters = _unpack_header(blob)
    ct = blob[len(_pack_header(salt, nonce)) : -TAG_LEN]
    tag = blob[-TAG_LEN:]
    return _aes256_gcm_decrypt(key, nonce, ct, tag, AAD)



def _ensure_0600(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        print(t("err.permission", err=exc), file=sys.stderr)


def atomic_write(path: Path, blob: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
        _ensure_0600(path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_vault(path: Path, password: str) -> Vault | None:
    """Return Vault if password matches and data parses. Otherwise None (after constant-time-ish sleep)."""
    if not path.exists():
        return None
    blob = path.read_bytes()
    salt, nonce, iters = _unpack_header(blob)
    key = derive_key(password, salt, iters)
    try:
        plaintext = decrypt_from_bytes(key, blob)
    except ValueError:
        # Constant-ish work to discourage timing oracle.
        time.sleep(_jitter())
        return None
    v_obj = Vault.from_json(plaintext)
    v_obj._key = key
    v_obj._salt = salt
    return v_obj


def save_vault(vault: Vault) -> None:
    if vault.path is None:
        raise RuntimeError("vault.path not set")
    key = vault._key
    salt = vault._salt
    if key is None:
        raise RuntimeError("vault not unlocked")
    if salt is None:
        raise RuntimeError("vault salt missing")
    blob = encrypt_to_bytes(key, vault.to_json(), salt=salt)
    atomic_write(vault.path, blob)


def _jitter() -> float:
    return 1.5 + secrets.randbelow(1000) / 1000.0  # 1.5–2.5s



def _is_valid_platform(name: str) -> bool:
    if not name or len(name) > 64:
        return False
    if "/" in name or "\\" in name or ".." in name or name.startswith("."):
        return False
    return True


def _platforms(vault: Vault) -> dict[str, dict[str, Any]]:
    vault.data.setdefault("platforms", {})
    return vault.data["platforms"]


def _entries(vault: Vault, platform: str) -> list[dict[str, Any]]:
    plats = _platforms(vault)
    plats.setdefault(platform, {"entries": []})
    return plats[platform]["entries"]


def _find_entry(entries: list[dict[str, Any]], selector: str) -> tuple[int, dict[str, Any]] | None:
    if not entries:
        return None
    if selector.isdigit():
        idx = int(selector)
        if 0 <= idx < len(entries):
            return idx, entries[idx]
    low = selector.lower()
    for i, e in enumerate(entries):
        if e.get("username", "").lower().find(low) >= 0:
            return i, e
    return None



def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")



def _peek_salt(vault: Vault) -> bytes:
    """Return the salt from the on-disk header. Used only for verifying old pwd during change."""
    if vault.path is None or not vault.path.exists():
        raise RuntimeError("vault path missing")
    blob = vault.path.read_bytes()
    salt, _, _ = _unpack_header(blob)
    return salt
