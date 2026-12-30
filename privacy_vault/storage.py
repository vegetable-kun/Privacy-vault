"""Vault data model and v2 persistence (atomic write, 0600 permissions)."""
from __future__ import annotations

import hmac
import json
import os
import secrets
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .constants import (
    KEY_LEN,
    MAGIC,
    SALT_LEN,
    SCRYPT_N_LOG2,
    SCRYPT_P,
    SCRYPT_R,
    VERSION,
)
from .crypto import (
    decrypt_from_bytes,
    derive_key_scrypt,
    encrypt_to_bytes,
    pack_header,
    unpack_header,
    validate_scrypt_params,
)
from .i18n import LANG_EN, SUPPORTED_LANGS, t


class LegacyVaultError(Exception):
    """Raised when normal v2 code encounters a legacy v1 vault file."""


def peek_file_version(path: Path) -> int | None:
    """Read only magic and version byte. Returns None if missing, -1 if bad magic."""
    if not path.exists():
        return None
    with path.open("rb") as f:
        head = f.read(5)
    if len(head) < 5 or head[:4] != MAGIC:
        raise ValueError("not a vault file (bad magic or truncated)")
    return head[4]


@dataclass
class Vault:
    data: dict[str, Any] = field(default_factory=dict)
    lang: str = LANG_EN
    path: Path | None = None
    _key: bytes | None = field(default=None, repr=False)
    _salt: bytes | None = field(default=None, repr=False)
    _kdf_n_log2: int = SCRYPT_N_LOG2
    _kdf_r: int = SCRYPT_R
    _kdf_p: int = SCRYPT_P

    def to_json(self) -> bytes:
        out = {"lang": self.lang, **self.data}
        return json.dumps(out, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @classmethod
    def from_json(cls, blob: bytes) -> "Vault":
        try:
            obj = json.loads(blob.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("decrypted payload is not valid UTF-8 JSON") from exc
        if not isinstance(obj, dict):
            raise ValueError("decrypted payload must be a JSON object")
        lang = obj.pop("lang", LANG_EN)
        if lang not in SUPPORTED_LANGS:
            lang = LANG_EN
        plats = obj.get("platforms", {})
        if not isinstance(plats, dict):
            raise ValueError("platforms field must be an object")
        return cls(data=obj, lang=lang)


def _ensure_0600(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        print(t("err.permission", err=exc), file=sys.stderr)


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write(path: Path, blob: bytes) -> None:
    """Write ``blob`` atomically with 0600 permissions and fsync durability."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        # os.fchmod is POSIX-only; Windows relies on the temp file default ACL.
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
        _ensure_0600(path)
        _fsync_dir(path.parent)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def derive_key_for_header(password: str, header_salt: bytes, n_log2: int, r: int, p: int) -> bytes:
    """Derive a v2 Scrypt key from explicit header parameters."""
    return derive_key_scrypt(password, header_salt, n=1 << n_log2, r=r, p=p)


def create_vault(path: Path, password: str, lang: str = LANG_EN) -> Vault:
    """Initialize, persist and return a brand-new v2 vault."""
    salt = secrets.token_bytes(SALT_LEN)
    key = derive_key_scrypt(password, salt, n=1 << SCRYPT_N_LOG2, r=SCRYPT_R, p=SCRYPT_P)
    vault = Vault(
        data={"platforms": {}},
        lang=lang if lang in SUPPORTED_LANGS else LANG_EN,
        path=path,
        _key=key,
        _salt=salt,
        _kdf_n_log2=SCRYPT_N_LOG2,
        _kdf_r=SCRYPT_R,
        _kdf_p=SCRYPT_P,
    )
    save_vault(vault)
    return vault


def load_vault(path: Path, password: str, *, sleep_fn: Any = None) -> Vault | None:
    """Load and decrypt a v2 vault. Returns None on bad password or corrupt data.

    Raises LegacyVaultError if the file is a legacy v1 vault (must be migrated
    explicitly first). Malformed headers never escape as raw tracebacks here;
    they are reported via ValueError so callers can print friendly messages.
    """
    sleeper = sleep_fn if sleep_fn is not None else time.sleep
    if not path.exists():
        return None
    blob = path.read_bytes()
    try:
        version = peek_file_version(path)
    except ValueError:
        sleeper(_jitter())
        return None
    if version == 1:
        raise LegacyVaultError("vault uses legacy v1 format; run with --migrate first")
    if version != VERSION:
        sleeper(_jitter())
        return None
    try:
        header = unpack_header(blob)
        if len(blob) - header.size < 16:
            raise ValueError("ciphertext too short")
        key = derive_key_for_header(password, header.salt, header.n_log2, header.r, header.p)
        plaintext = decrypt_from_bytes(key, blob)
        v_obj = Vault.from_json(plaintext)
    except ValueError:
        sleeper(_jitter())
        return None
    v_obj.path = path
    v_obj._key = key
    v_obj._salt = header.salt
    v_obj._kdf_n_log2 = header.n_log2
    v_obj._kdf_r = header.r
    v_obj._kdf_p = header.p
    return v_obj


def save_vault(vault: Vault) -> None:
    """Persist an unlocked vault as v2 ciphertext (fresh random nonce each write)."""
    if vault.path is None:
        raise RuntimeError("vault.path not set")
    key = vault._key
    salt = vault._salt
    if key is None or len(key) != KEY_LEN:
        raise RuntimeError("vault not unlocked")
    if salt is None or len(salt) != SALT_LEN:
        raise RuntimeError("vault salt missing")
    validate_scrypt_params(1 << vault._kdf_n_log2, vault._kdf_r, vault._kdf_p)
    # encode check to fail fast before I/O
    pack_header(salt, b"\x00" * 12, n_log2=vault._kdf_n_log2, r=vault._kdf_r, p=vault._kdf_p)
    blob = encrypt_to_bytes(
        key,
        vault.to_json(),
        salt=salt,
        n_log2=vault._kdf_n_log2,
        r=vault._kdf_r,
        p=vault._kdf_p,
    )
    atomic_write(vault.path, blob)


def verify_current_password(vault: Vault, password: str) -> bool:
    """Verify an old master password using stored KDF parameters and salt."""
    if vault._key is None or vault._salt is None:
        return False
    try:
        derived = derive_key_for_header(
            password, vault._salt, vault._kdf_n_log2, vault._kdf_r, vault._kdf_p
        )
    except ValueError:
        return False
    return hmac.compare_digest(derived, vault._key)


def _jitter() -> float:
    return 1.5 + secrets.randbelow(1000) / 1000.0  # 1.5–2.5s


# ---------------------------------------------------------------------------
# Domain helpers (shared by commands and importers)
# ---------------------------------------------------------------------------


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


@dataclass
class FindResult:
    status: str  # "ok" | "none" | "ambiguous"
    index: int | None = None
    entry: dict[str, Any] | None = None
    candidates: list[tuple[int, dict[str, Any]]] = field(default_factory=list)


def find_entry_result(entries: list[dict[str, Any]], selector: str) -> FindResult:
    """Resolve an entry selector in deterministic priority order.

    1. Exact full `id` match.
    2. `id` prefix of length >= 4 (matches the 8-char short id shown in lists):
       unique -> ok, multiple -> ambiguous (never silently picks the first).
    3. Pure digits in 1..len(entries) -> 1-based index.
    4. Case-insensitive substring match on `username`: unique -> ok,
       multiple -> ambiguous, zero -> none.
    """
    sel = (selector or "").strip()
    if not sel or not entries:
        return FindResult("none")

    for i, e in enumerate(entries):
        eid = str(e.get("id", ""))
        if eid and eid == sel:
            return FindResult("ok", index=i, entry=e)

    if len(sel) >= 4:
        low_sel = sel.lower()
        pref = [(i, e) for i, e in enumerate(entries) if str(e.get("id", "")).lower().startswith(low_sel)]
        if len(pref) == 1:
            return FindResult("ok", index=pref[0][0], entry=pref[0][1])
        if len(pref) > 1:
            return FindResult("ambiguous", candidates=pref)

    if sel.isdigit():
        idx = int(sel) - 1
        if 0 <= idx < len(entries):
            return FindResult("ok", index=idx, entry=entries[idx])

    low = sel.lower()
    sub = [(i, e) for i, e in enumerate(entries) if low in str(e.get("username", "")).lower()]
    if len(sub) == 1:
        return FindResult("ok", index=sub[0][0], entry=sub[0][1])
    if len(sub) > 1:
        return FindResult("ambiguous", candidates=sub)
    return FindResult("none")


def _find_entry(entries: list[dict[str, Any]], selector: str) -> tuple[int, dict[str, Any]] | None:
    res = find_entry_result(entries, selector)
    if res.status == "ok" and res.index is not None and res.entry is not None:
        return res.index, res.entry
    return None


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")
