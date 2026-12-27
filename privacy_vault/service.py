"""Non-interactive domain/service layer shared by CLI wrappers and TUI.

Design rules:
- No `input`, `print`, `IO`, or Textual imports here.
- Pure memory mutators (`add_entry`, `update_entry`, `delete_entry`,
  `rename_platform`, `delete_platform`, `toggle_language`) do NOT call
  `save_vault` themselves; callers either call `save_vault` explicitly (legacy
  CLI wrappers) or wrap them in :class:`VaultSession` (TUI: conflict check +
  atomic write + in-memory rollback on failure + disk stat baseline update).
- Queries return deep copies so UI callers never hold stale mutable references.
- All operations work purely on `Vault` data and never touch paths outside what
  the caller explicitly passes.
"""
from __future__ import annotations

import copy
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, TypeVar

from .constants import MIN_MASTER_LEN, SALT_LEN
from .crypto import decrypt_from_bytes, derive_key_scrypt, unpack_header
from .i18n import LANG_EN, LANG_ZH, t
from .importers import (
    ImportPlan,
    UnknownBrowserCsvError,
    _csv_bytes,
    _detect_browser_csv,
    _load_browser_csv_rows,
    _load_csv_staged,
    _load_json_staged,
    _normalize_entry,
    _platform_name_from_url,
    apply_import_plan,
    classify_staged,
)
from .storage import (
    Vault,
    _entries,
    _is_valid_platform,
    _jitter,
    _now_iso,
    _platforms,
    atomic_write,
    save_vault,
    verify_current_password,
)

T = TypeVar("T")
_UNSET = object()
MAX_FIELD_KEY_LEN = 64


class ServiceError(Exception):
    """Domain error carrying a translatable code and format parameters."""

    def __init__(self, code: str, **params: Any) -> None:
        super().__init__(code)
        self.code = code
        self.params = params

    def message(self, lang: str = LANG_EN) -> str:
        mapping = {
            "service.invalid_platform": "platform.invalid",
            "service.platform_not_found": "platform.not_found",
            "service.platform_exists": "service.platform_exists",
            "service.username_required": "entry.username_required",
            "service.field_key_invalid": "entry.field_invalid",
            "service.field_key_empty": "service.field_key_empty",
            "service.field_key_duplicate": "service.field_key_duplicate",
            "service.entry_not_found": "entry.not_found",
            "service.bad_old_password": "unlock.fail",
            "service.password_too_short": "init.short",
            "service.password_mismatch": "init.mismatch",
            "service.external_modified": "service.external_modified",
            "service.reload_decrypt_failed": "service.reload_decrypt_failed",
            "service.export_exists": "service.export_exists",
            "service.browser_unknown": "browser.unknown",
        }
        i18n_key = mapping.get(self.code, self.code)
        params = dict(self.params)
        if self.code == "service.password_too_short":
            params.setdefault("n", MIN_MASTER_LEN)
        return t(i18n_key, lang=lang, **params)

    def __str__(self) -> str:
        return self.message(LANG_EN)


# ---------------------------------------------------------------------------
# Field / tag validation helpers
# ---------------------------------------------------------------------------


def validate_field_key(raw_key: str) -> str:
    """Validate and strip a custom-field key (mirrors CLI key rules)."""
    key = (raw_key or "").strip()
    if not key or "=" in key or len(key) > MAX_FIELD_KEY_LEN or "\n" in key or "\r" in key:
        raise ServiceError("service.field_key_invalid")
    return key


def normalize_fields_rows(rows: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Build a `fields` dict from UI rows `(raw_key, raw_value)`.

    - Fully blank rows (both key and value whitespace-only) are ignored.
    - Non-empty value with empty key raises `service.field_key_empty`.
    - Duplicate keys (after stripping) raise `service.field_key_duplicate`.
    - Values are stored verbatim (no `.strip()`).
    """
    out: dict[str, str] = {}
    for raw_key, raw_value in rows:
        k_raw = raw_key or ""
        v_raw = raw_value if raw_value is not None else ""
        if not k_raw.strip() and not v_raw.strip():
            continue
        if not k_raw.strip():
            raise ServiceError("service.field_key_empty")
        k = validate_field_key(k_raw)
        if k in out:
            raise ServiceError("service.field_key_duplicate", name=k)
        out[k] = v_raw
    return out


def validate_fields_dict(fields: dict[str, Any] | None) -> dict[str, str]:
    """Validate a mapping of fields and return string values keyed by clean keys."""
    if not fields:
        return {}
    return normalize_fields_rows([(str(k), str(v) if v is not None else "") for k, v in fields.items()])


def parse_tags(tags: str | Iterable[str] | None) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        parts = tags.split(",")
    else:
        parts = [str(x) for x in tags]
    out: list[str] = []
    for part in parts:
        p = part.strip()
        if p and p not in out:
            out.append(p)
    return out


def format_tags(tags: Iterable[str] | None) -> str:
    return ",".join(str(x) for x in (tags or []))


# ---------------------------------------------------------------------------
# Queries (read-only, return snapshots)
# ---------------------------------------------------------------------------


def list_platforms(vault: Vault) -> list[tuple[str, int]]:
    """Return sorted `[(platform_name, entry_count), ...]`."""
    plats = _platforms(vault)
    return [(name, len(plats[name].get("entries", []))) for name in sorted(plats.keys())]


def total_counts(vault: Vault) -> tuple[int, int]:
    """Return `(platform_count, total_entry_count)`."""
    plats = _platforms(vault)
    return len(plats), sum(len(body.get("entries", [])) for body in plats.values())


def _entry_search_blob(pname: str, entry: dict[str, Any]) -> str:
    # Intentionally EXCLUDES `password` so substring probing cannot leak password content.
    parts = [
        pname,
        str(entry.get("username", "") or ""),
        str(entry.get("title", "") or ""),
        str(entry.get("url", "") or ""),
        str(entry.get("notes", "") or ""),
        " ".join(str(x) for x in (entry.get("tags") or [])),
        " ".join(f"{k}={v}" for k, v in (entry.get("fields") or {}).items()),
        str(entry.get("id", "") or ""),
    ]
    return " ".join(parts).lower()


def search_entries(
    vault: Vault,
    query: str = "",
    *,
    platform: str | None = None,
    scope: str = "all",
) -> list[tuple[str, dict[str, Any]]]:
    """Case-insensitive substring search returning `[(platform_name, entry_copy)]`.

    `scope="all"` searches all platforms (sorted by platform name); otherwise only
    `platform` is searched. Never matches on the password value.
    """
    plats = _platforms(vault)
    if scope == "all" or not platform:
        names = sorted(plats.keys())
    else:
        pname = platform.strip().lower()
        names = [pname] if pname in plats else []
    q = (query or "").strip().lower()
    out: list[tuple[str, dict[str, Any]]] = []
    for name in names:
        for e in plats[name].get("entries", []):
            if not q or q in _entry_search_blob(name, e):
                out.append((name, copy.deepcopy(e)))
    return out


def find_entry_location(vault: Vault, entry_id: str) -> tuple[str, int] | None:
    """Find `(platform_name, index)` for an exact entry `id` (deterministic)."""
    target = str(entry_id or "")
    if not target:
        return None
    plats = _platforms(vault)
    for pname in sorted(plats.keys()):
        for idx, e in enumerate(plats[pname].get("entries", [])):
            if str(e.get("id", "")) == target:
                return pname, idx
    return None


def get_entry(vault: Vault, entry_id: str) -> tuple[str, dict[str, Any]] | None:
    loc = find_entry_location(vault, entry_id)
    if loc is None:
        return None
    pname, idx = loc
    return pname, copy.deepcopy(_entries(vault, pname)[idx])


# ---------------------------------------------------------------------------
# Pure memory mutators (do not persist; see VaultSession for transactional saves)
# ---------------------------------------------------------------------------


def add_entry(
    vault: Vault,
    platform: str,
    username: str,
    password: str,
    *,
    title: str = "",
    url: str = "",
    tags: str | Iterable[str] | None = None,
    notes: str = "",
    fields: dict[str, Any] | Iterable[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    name = (platform or "").strip().lower()
    if not _is_valid_platform(name):
        raise ServiceError("service.invalid_platform")
    uname = (username or "").strip()
    if not uname:
        raise ServiceError("service.username_required")
    fields_dict = (
        normalize_fields_rows(fields)
        if fields is not None and not isinstance(fields, dict)
        else validate_fields_dict(fields)  # type: ignore[arg-type]
    )
    entry = _normalize_entry(
        {
            "username": uname,
            "password": "" if password is None else str(password),
            "title": title or "",
            "url": url or "",
            "tags": parse_tags(tags),
            "notes": notes or "",
            "fields": fields_dict,
        },
        fresh_id=True,
    )
    _entries(vault, name).append(entry)
    return entry


def update_entry(
    vault: Vault,
    entry_id: str,
    *,
    platform: str | None | object = _UNSET,
    username: Any = _UNSET,
    password: Any = _UNSET,
    title: Any = _UNSET,
    url: Any = _UNSET,
    tags: Any = _UNSET,
    fields: Any = _UNSET,
    notes: Any = _UNSET,
) -> dict[str, Any]:
    """WYSIWYG update: provided fields replace old values (empty string clears).

    `id` and `created_at` are preserved. Moving `platform` relocates the entry and
    removes the source platform if it becomes empty (same rule as CLI delete).
    """
    loc = find_entry_location(vault, entry_id)
    if loc is None:
        raise ServiceError("service.entry_not_found")
    old_pname, old_idx = loc
    old_entry = _entries(vault, old_pname)[old_idx]

    target_pname = old_pname
    if platform is not _UNSET and platform is not None:
        target_pname = str(platform).strip().lower()
        if not _is_valid_platform(target_pname):
            raise ServiceError("service.invalid_platform")

    new_entry = _normalize_entry(old_entry, fresh_id=False)
    new_entry["created_at"] = old_entry.get("created_at") or _now_iso()
    if username is not _UNSET:
        uname = str(username or "").strip()
        if not uname:
            raise ServiceError("service.username_required")
        new_entry["username"] = uname
    if password is not _UNSET:
        new_entry["password"] = "" if password is None else str(password)
    if title is not _UNSET:
        new_entry["title"] = str(title or "")
    if url is not _UNSET:
        new_entry["url"] = str(url or "")
    if tags is not _UNSET:
        new_entry["tags"] = parse_tags(tags)
    if notes is not _UNSET:
        new_entry["notes"] = str(notes or "")
    if fields is not _UNSET:
        if fields is None:
            new_entry["fields"] = {}
        elif isinstance(fields, dict):
            new_entry["fields"] = validate_fields_dict(fields)
        else:
            new_entry["fields"] = normalize_fields_rows(fields)
    new_entry["updated_at"] = _now_iso()

    if target_pname != old_pname:
        old_list = _entries(vault, old_pname)
        old_list.pop(old_idx)
        if not old_list:
            _platforms(vault).pop(old_pname, None)
        _entries(vault, target_pname).append(new_entry)
    else:
        _entries(vault, old_pname)[old_idx] = new_entry
    return new_entry


def delete_entry(vault: Vault, entry_id: str) -> tuple[str, dict[str, Any]]:
    loc = find_entry_location(vault, entry_id)
    if loc is None:
        raise ServiceError("service.entry_not_found")
    pname, idx = loc
    entries = _entries(vault, pname)
    removed = entries.pop(idx)
    if not entries:
        _platforms(vault).pop(pname, None)
    return pname, removed


def rename_platform(vault: Vault, old_name: str, new_name: str) -> str:
    old = (old_name or "").strip().lower()
    new = (new_name or "").strip().lower()
    plats = _platforms(vault)
    if old not in plats:
        raise ServiceError("service.platform_not_found")
    if not _is_valid_platform(new):
        raise ServiceError("service.invalid_platform")
    if new != old and new in plats:
        raise ServiceError("service.platform_exists", name=new)
    if new != old:
        plats[new] = plats.pop(old)
    return new


def delete_platform(vault: Vault, name: str) -> int:
    pname = (name or "").strip().lower()
    plats = _platforms(vault)
    if pname not in plats:
        raise ServiceError("service.platform_not_found")
    count = len(plats[pname].get("entries", []))
    plats.pop(pname)
    return count


def toggle_language(vault: Vault) -> str:
    vault.lang = LANG_ZH if vault.lang == LANG_EN else LANG_EN
    return vault.lang


# ---------------------------------------------------------------------------
# Master password (Scrypt + atomic persistence with key/salt rollback)
# ---------------------------------------------------------------------------


def verify_old_password(vault: Vault, old_password: str, *, sleep_fn: Callable[[float], None] = time.sleep) -> None:
    if not verify_current_password(vault, old_password):
        sleep_fn(_jitter())
        raise ServiceError("service.bad_old_password")


def apply_new_master_password(vault: Vault, new_password: str, *, save: bool = True) -> None:
    if len(new_password) < MIN_MASTER_LEN:
        raise ServiceError("service.password_too_short", n=MIN_MASTER_LEN)
    new_salt = secrets.token_bytes(SALT_LEN)
    new_key = derive_key_scrypt(
        new_password,
        new_salt,
        n=1 << vault._kdf_n_log2,
        r=vault._kdf_r,
        p=vault._kdf_p,
    )
    old_state = (vault._key, vault._salt)
    vault._key, vault._salt = new_key, new_salt
    try:
        if save:
            save_vault(vault)
    except Exception:
        vault._key, vault._salt = old_state
        raise


def change_master_password(
    vault: Vault,
    old_password: str,
    new_password: str,
    *,
    confirm_password: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    save: bool = True,
) -> None:
    """Validate length/match first, then verify old password, then re-key and save."""
    if len(new_password) < MIN_MASTER_LEN:
        raise ServiceError("service.password_too_short", n=MIN_MASTER_LEN)
    if confirm_password is not None and new_password != confirm_password:
        raise ServiceError("service.password_mismatch")
    verify_old_password(vault, old_password, sleep_fn=sleep_fn)
    apply_new_master_password(vault, new_password, save=save)


def verify_lock_password(
    vault: Vault,
    password: str,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """Check master password for unlocking the manual lock screen (with jitter on failure)."""
    if verify_current_password(vault, password):
        return True
    sleep_fn(_jitter())
    return False


# ---------------------------------------------------------------------------
# Import / Export non-interactive helpers
# ---------------------------------------------------------------------------


def parse_import_file(src: Path | str, fmt: str) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    """Parse an import file into `staged` rows WITHOUT touching `vault.data`.

    `fmt` is `"json"`, `"csv"` (vault CSV), or `"browser"` (Firefox/Chrome/Edge CSV).
    """
    path = Path(src).expanduser()
    if fmt == "json":
        return _load_json_staged(path)
    if fmt == "csv":
        return _load_csv_staged(path)
    if fmt == "browser":
        try:
            fmt_obj = _detect_browser_csv(path)
            if fmt_obj is None:
                raise UnknownBrowserCsvError("unrecognized browser CSV header")
            return _load_browser_csv_rows(path, fmt_obj)
        except UnknownBrowserCsvError as exc:
            raise ServiceError("service.browser_unknown") from exc
    raise ValueError(f"unsupported import format: {fmt!r}")


def preview_import(
    vault: Vault,
    staged: list[tuple[str, dict[str, Any]]],
    skipped_invalid: int = 0,
) -> ImportPlan:
    """Classify staged rows into an ImportPlan (never mutates vault entries)."""
    return classify_staged(vault, staged, skipped_invalid)


def commit_import(vault: Vault, plan: ImportPlan, conflict_mode: str = "skip") -> tuple[int, int]:
    """Apply a plan via importers' deepcopy + rollback + single atomic save."""
    return apply_import_plan(vault, plan, conflict_mode)


def export_file(vault: Vault, dest: Path | str, fmt: str, *, overwrite: bool = False) -> Path:
    """Write plaintext JSON or CSV atomically with 0600 permissions."""
    path = Path(dest).expanduser()
    if path.exists() and not overwrite:
        raise ServiceError("service.export_exists", path=str(path))
    if fmt == "json":
        atomic_write(path, vault.to_json())
    elif fmt == "csv":
        atomic_write(path, _csv_bytes(vault))
    else:
        raise ValueError(f"unsupported export format: {fmt!r}")
    return path


# ---------------------------------------------------------------------------
# Transactional session guard (TUI auto-save + external modification protection)
# ---------------------------------------------------------------------------


class VaultSession:
    """Wraps a `Vault` with a re-entrant lock, immediate atomic saves, disk stat
    baseline tracking, and rollback of in-memory data when a save fails.
    """

    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.lock = threading.RLock()
        self.baseline: tuple[int, int] | None = None
        self.refresh_baseline()

    def _stat_sig(self) -> tuple[int, int] | None:
        try:
            if self.vault.path is None:
                return None
            st = os.stat(self.vault.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def refresh_baseline(self) -> None:
        self.baseline = self._stat_sig()

    def external_modified(self) -> bool:
        with self.lock:
            return self._stat_sig() != self.baseline

    def run_write(
        self,
        mutator: Callable[[Vault], T],
        *,
        force: bool = False,
        save: bool = True,
    ) -> T:
        """Run `mutator(vault)` and persist atomically (or raise on external change).

        - Checks external modification BEFORE running `mutator`, so on conflict
          nothing in memory has been altered.
        - Snapshots `data`, `lang`, key/salt/kdf state; any exception in `mutator`
          or `save_vault` restores the snapshot in full.
        """
        with self.lock:
            if save and not force and self.external_modified():
                raise ServiceError("service.external_modified")
            snapshot = copy.deepcopy(self.vault.data)
            old_lang = self.vault.lang
            old_keys = (
                self.vault._key,
                self.vault._salt,
                self.vault._kdf_n_log2,
                self.vault._kdf_r,
                self.vault._kdf_p,
            )
            try:
                result = mutator(self.vault)
                if save:
                    save_vault(self.vault)
            except Exception:
                self.vault.data = snapshot
                self.vault.lang = old_lang
                (
                    self.vault._key,
                    self.vault._salt,
                    self.vault._kdf_n_log2,
                    self.vault._kdf_r,
                    self.vault._kdf_p,
                ) = old_keys
                raise
            if save:
                self.refresh_baseline()
            return result

    def reload_from_disk(self) -> None:
        """Reload vault data from disk using the in-memory key (no password needed).

        Raises `ServiceError("service.reload_decrypt_failed")` if the file cannot
        be decrypted with the current in-memory key (e.g. master password changed
        externally) or is not valid v2 ciphertext.
        """
        with self.lock:
            try:
                if self.vault.path is None or self.vault._key is None:
                    raise ValueError("vault not unlocked or path missing")
                blob = self.vault.path.read_bytes()
                header = unpack_header(blob)
                if header.salt != self.vault._salt:
                    raise ValueError("vault salt changed externally")
                plaintext = decrypt_from_bytes(self.vault._key, blob)
                fresh = Vault.from_json(plaintext)
            except Exception as exc:
                raise ServiceError("service.reload_decrypt_failed") from exc
            self.vault.data = fresh.data
            self.vault.lang = fresh.lang
            self.vault._kdf_n_log2 = header.n_log2
            self.vault._kdf_r = header.r
            self.vault._kdf_p = header.p
            self.refresh_baseline()
