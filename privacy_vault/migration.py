"""Explicit, user-triggered v1 -> v2 vault migration.

Design guarantees:
1. Never writes anything until the user has successfully decrypted v1 in memory
   and typed the literal confirmation string ``yes`` (enforced by CLI caller).
2. Creates an exclusive (never-overwritten) 0600 ciphertext backup first and
   verifies its bytes match the original file.
3. Encrypts with Scrypt + standard AES-256-GCM into v2 format and writes atomically.
4. Re-opens the written file from disk via the real v2 loader and verifies exact
   plaintext equality.
5. On any failure after replacement, restores the original v1 bytes atomically
   and never deletes any backup.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from .constants import NONCE_LEN, SALT_LEN, SCRYPT_N_LOG2, SCRYPT_P, SCRYPT_R
from .crypto import derive_key_scrypt, encrypt_to_bytes
from .legacy_v1 import decrypt_v1_blob, derive_legacy_key, unpack_header_v1
from .storage import Vault, atomic_write, load_vault


class MigrationError(Exception):
    """Raised when migration fails. Original file is rolled back if touched."""


@dataclass(frozen=True)
class MigrationResult:
    backup_path: Path
    platforms: int
    entries: int


def read_v1_plaintext(path: Path, password: str) -> bytes:
    """Read and decrypt a v1 vault without modifying anything on disk.

    Raises ValueError on bad password, corrupted file, or invalid header.
    """
    blob = path.read_bytes()
    header = unpack_header_v1(blob)
    if len(blob) - header.size < 16:
        raise ValueError("ciphertext too short")
    key = derive_legacy_key(password, header.salt, header.iters)
    plaintext = decrypt_v1_blob(key, blob)
    # Validate JSON shape before considering this a successful unlock.
    Vault.from_json(plaintext)
    return plaintext


def summarize_vault(v_obj: Vault) -> tuple[int, int]:
    """Return (platform_count, entry_count) for display in previews."""
    plats = v_obj.data.get("platforms", {}) or {}
    plat_count = len(plats)
    entry_count = 0
    for body in plats.values():
        if isinstance(body, dict) and isinstance(body.get("entries"), list):
            entry_count += len(body["entries"])
    return plat_count, entry_count


def create_encrypted_backup(path: Path, original_blob: bytes, *, timestamp: str | None = None) -> Path:
    """Write an exclusive 0600 backup copy of the original ciphertext bytes."""
    ts = timestamp or time.strftime("%Y%m%d-%H%M%S")
    base_name = f"vault-v1-backup-{ts}"
    candidate = path.parent / f"{base_name}.vault"
    idx = 1
    while True:
        try:
            fd = os.open(str(candidate), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            candidate = path.parent / f"{base_name}-{idx}.vault"
            idx += 1
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(original_blob)
            f.flush()
            os.fsync(f.fileno())
        if candidate.read_bytes() != original_blob:
            raise MigrationError("backup verification failed (byte mismatch)")
    except Exception:
        # Do not leave behind a partial backup that looks trustworthy.
        try:
            candidate.unlink()
        except OSError:
            pass
        raise
    return candidate


def migrate_v1_to_v2(
    path: Path,
    password: str,
    *,
    expected_plaintext: bytes | None = None,
    sleep_fn=time.sleep,
) -> MigrationResult:
    """Perform a verified v1 -> v2 migration of the file at ``path``.

    ``expected_plaintext`` may be supplied when the caller already decrypted v1
    (avoids asking KDF/decrypt twice in preview flows); if omitted it is read here.
    """
    if not path.exists():
        raise MigrationError(f"vault file does not exist: {path}")
    original_blob = path.read_bytes()

    if expected_plaintext is None:
        try:
            plaintext = read_v1_plaintext(path, password)
        except ValueError as exc:
            raise MigrationError("unable to decrypt v1 vault (wrong password or corrupt file)") from exc
    else:
        plaintext = expected_plaintext

    original_vault = Vault.from_json(plaintext)
    canonical_plaintext = original_vault.to_json()
    plat_count, entry_count = summarize_vault(original_vault)

    new_salt = os.urandom(SALT_LEN)
    new_key = derive_key_scrypt(
        password, new_salt, n=1 << SCRYPT_N_LOG2, r=SCRYPT_R, p=SCRYPT_P
    )

    backup_path = create_encrypted_backup(path, original_blob)
    replaced = False
    try:
        v2_blob = encrypt_to_bytes(
            new_key,
            canonical_plaintext,
            salt=new_salt,
            n_log2=SCRYPT_N_LOG2,
            r=SCRYPT_R,
            p=SCRYPT_P,
        )
        atomic_write(path, v2_blob)
        replaced = True

        # Full independent verification: re-read from disk via public v2 loader.
        loaded = load_vault(path, password, sleep_fn=sleep_fn)
        if loaded is None or loaded.to_json() != canonical_plaintext:
            raise MigrationError("post-write reload verification failed")

        return MigrationResult(
            backup_path=backup_path,
            platforms=plat_count,
            entries=entry_count,
        )
    except Exception as exc:
        if replaced:
            try:
                atomic_write(path, original_blob)
            except Exception as rollback_exc:
                raise MigrationError(
                    f"migration failed ({exc}) and automatic rollback failed ({rollback_exc}). "
                    f"Original ciphertext backup is at: {backup_path}"
                ) from rollback_exc
        raise MigrationError(
            f"migration aborted and rolled back to original v1 file ({exc}). "
            f"Ciphertext backup kept at: {backup_path}"
        ) from exc
