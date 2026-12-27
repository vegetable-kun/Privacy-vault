"""JSON / CSV / browser CSV import and export helpers.

Import model (unified for JSON, CSV and browser CSV):
  1. Parse into an in-memory `staged` list — NEVER touch `vault.data` while parsing
     or previewing (dry-run can never leak into auto-save on quit).
  2. Classify against both existing vault entries and other staged rows:
     - exact duplicate (platform, username, url, password) -> skipped as duplicate
     - same (platform, username, url) with different password -> conflict
     - otherwise -> new
  3. Always print an automatic dry-run summary; ask conflict policy when conflicts
     exist; require exact `yes` to commit.
  4. Apply on a deep-copied snapshot and call `save_vault` once; on write failure
     roll back `vault.data` so memory and disk stay identical.
"""
from __future__ import annotations

import copy
import csv
import io as _string_io
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .i18n import t
from .storage import Vault, _is_valid_platform, _now_iso, _platforms, atomic_write, save_vault


def _serialize_fields(fields: dict[str, Any]) -> str:
    return json.dumps(fields or {}, ensure_ascii=False, sort_keys=True)


def _parse_csv_fields_cell(cell: str) -> dict[str, str]:
    """Read `fields` as JSON object (v2 export format), falling back to legacy k=v;k2=v2."""
    text = (cell or "").strip()
    if not text:
        return {}
    try:
        obj = json.loads(text)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        return {str(k): (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in obj.items()}
    out: dict[str, str] = {}
    for kv in text.split(";"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            k = k.strip()
            if k:
                out[k] = v
    return out


def _csv_bytes(vault: Vault) -> bytes:
    buf = _string_io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["platform", "username", "password", "title", "url", "tags", "notes", "fields"])
    for name, body in _platforms(vault).items():
        for e in body.get("entries", []):
            w.writerow([
                name,
                e.get("username", ""),
                e.get("password", ""),
                e.get("title", ""),
                e.get("url", ""),
                ";".join(e.get("tags", [])),
                e.get("notes", ""),
                _serialize_fields(e.get("fields", {})),
            ])
    return buf.getvalue().encode("utf-8")


def _export_csv(path: Path, vault: Vault) -> None:
    """Write plaintext CSV atomically with 0600 permissions."""
    atomic_write(path, _csv_bytes(vault))


@dataclass
class ImportPlan:
    new_items: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    conflicts: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    dup_count: int = 0
    skipped_invalid: int = 0


def _key3(platform: str, entry: dict[str, Any]) -> tuple[str, str, str]:
    return (platform.lower(), str(entry.get("username", "")), str(entry.get("url", "")))


def classify_staged(
    vault: Vault,
    staged: list[tuple[str, dict[str, Any]]],
    skipped_invalid: int = 0,
) -> ImportPlan:
    passwords_seen: dict[tuple[str, str, str], set[str]] = {}
    for pname, body in _platforms(vault).items():
        for e in body.get("entries", []):
            k3 = _key3(pname.lower(), e)
            passwords_seen.setdefault(k3, set()).add(str(e.get("password", "")))

    plan = ImportPlan(skipped_invalid=skipped_invalid)
    for platform, raw_entry in staged:
        entry = _normalize_entry(raw_entry, fresh_id=True)
        k3 = _key3(platform, entry)
        pwd = str(entry.get("password", ""))
        known_pwds = passwords_seen.get(k3, set())
        if pwd in known_pwds:
            plan.dup_count += 1
        elif known_pwds:
            plan.conflicts.append((platform, entry))
            passwords_seen.setdefault(k3, set()).add(pwd)
        else:
            plan.new_items.append((platform, entry))
            passwords_seen.setdefault(k3, set()).add(pwd)
    return plan


def apply_import_plan(vault: Vault, plan: ImportPlan, conflict_mode: str) -> tuple[int, int]:
    """Apply on deepcopy and save once; rollback memory on any failure.

    Returns (added_count, updated_password_count).
    """
    original_data = copy.deepcopy(vault.data)
    added = 0
    updated = 0
    now = _now_iso()
    try:
        for platform, entry in plan.new_items:
            clean = copy.deepcopy(entry)
            clean["created_at"] = clean.get("created_at") or now
            clean["updated_at"] = now
            _entries_of(vault, platform).append(clean)
            added += 1
        if conflict_mode == "keep":
            for platform, entry in plan.conflicts:
                clean = copy.deepcopy(entry)
                clean["updated_at"] = now
                _entries_of(vault, platform).append(clean)
                added += 1
        elif conflict_mode == "overwrite":
            # Deduplicate staged conflict rows by (platform, username, url):
            # last password in import wins, and summary counts distinct vault
            # logical entries updated rather than number of input rows.
            final_pw_by_key: dict[tuple[str, str, str], str] = {}
            for platform, entry in plan.conflicts:
                final_pw_by_key[_key3(platform, entry)] = str(entry.get("password", ""))
            for k3, new_pw in final_pw_by_key.items():
                matched_here = False
                for pname, body in _platforms(vault).items():
                    for e in body.get("entries", []):
                        if _key3(pname, e) == k3:
                            e["password"] = new_pw
                            e["updated_at"] = now
                            matched_here = True
                if matched_here:
                    updated += 1
        save_vault(vault)
    except Exception:
        vault.data = original_data
        raise
    return added, updated


def run_staged_import(
    io: "IO",
    vault: Vault,
    staged: list[tuple[str, dict[str, Any]]],
    skipped_invalid: int = 0,
    *,
    dry: bool = False,
) -> bool:
    """Shared preview + conflict policy + `yes` confirmation flow."""
    plan = classify_staged(vault, staged, skipped_invalid=skipped_invalid)
    n_new, n_dup, n_conf = len(plan.new_items), plan.dup_count, len(plan.conflicts)
    io.println(
        t("io.import_dryrun_v2", lang=vault.lang, new=n_new, dup=n_dup, conflict=n_conf)
    )
    if plan.skipped_invalid:
        io.println(t("io.import_skipped_invalid", lang=vault.lang, skipped=plan.skipped_invalid))

    if dry:
        return False

    if n_new == 0 and n_conf == 0:
        io.println(t("io.import_nothing_new", lang=vault.lang))
        return False

    conflict_mode = "skip"
    if n_conf > 0:
        raw_mode = io.readline(t("io.conflict_choice", lang=vault.lang)).strip() or "1"
        conflict_mode = {"1": "skip", "2": "overwrite", "3": "keep"}.get(raw_mode, "skip")
        if raw_mode not in ("1", "2", "3"):
            io.println(t("io.conflict_default_skip", lang=vault.lang))

    confirm = io.readline(t("io.confirm_import", lang=vault.lang)).strip()
    if confirm != "yes":
        io.println(t("io.import_cancelled", lang=vault.lang))
        return False

    try:
        added, updated = apply_import_plan(vault, plan, conflict_mode)
    except Exception as exc:
        io.println(t("save.fail", lang=vault.lang, err=exc))
        return False

    io.set_status(t("io.import_done", lang=vault.lang, added=added, updated=updated))
    return True


def _entries_of(vault: Vault, platform: str) -> list[dict[str, Any]]:
    from .storage import _entries
    return _entries(vault, platform)


def _load_json_staged(src: Path) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    obj = json.loads(src.read_text("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("JSON root must be an object")
    plats = obj.get("platforms", obj)
    if not isinstance(plats, dict):
        raise ValueError("JSON platforms must be an object")
    staged: list[tuple[str, dict[str, Any]]] = []
    skipped = 0
    for name, body in plats.items():
        pname = str(name).strip().lower()
        if not _is_valid_platform(pname) or not isinstance(body, dict):
            skipped += len(body.get("entries", [])) if isinstance(body, dict) else 1
            continue
        rows = body.get("entries", [])
        if not isinstance(rows, list):
            continue
        for e in rows:
            if not isinstance(e, dict):
                skipped += 1
                continue
            staged.append((pname, e))
    return staged, skipped


def _load_csv_staged(src: Path) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    staged: list[tuple[str, dict[str, Any]]] = []
    skipped = 0
    with src.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("platform") or "").strip().lower()
            if not _is_valid_platform(name):
                skipped += 1
                continue
            tags_raw = row.get("tags") or ""
            try:
                parsed_tags = json.loads(tags_raw) if tags_raw.strip().startswith("[") else None
            except ValueError:
                parsed_tags = None
            tags = (
                [str(x) for x in parsed_tags]
                if isinstance(parsed_tags, list)
                else [x for x in tags_raw.split(";") if x]
            )
            staged.append((name, {
                "username": row.get("username", "") or "",
                "password": row.get("password", "") or "",
                "title": row.get("title", "") or "",
                "url": row.get("url", "") or "",
                "tags": tags,
                "notes": row.get("notes", "") or "",
                "fields": _parse_csv_fields_cell(row.get("fields") or ""),
            }))
    return staged, skipped


def _import_json(io: "IO", vault: Vault, src: Path, dry: bool = False) -> None:
    try:
        staged, skipped = _load_json_staged(src)
    except (OSError, ValueError) as exc:
        io.println(t("io.import_parse_fail", lang=vault.lang, err=exc))
        return
    run_staged_import(io, vault, staged, skipped, dry=dry)


def _import_csv(io: "IO", vault: Vault, src: Path, dry: bool = False) -> None:
    try:
        staged, skipped = _load_csv_staged(src)
    except OSError as exc:
        io.println(t("io.import_parse_fail", lang=vault.lang, err=exc))
        return
    run_staged_import(io, vault, staged, skipped, dry=dry)


@dataclass(frozen=True)
class BrowserFormat:
    name: str           # "firefox" / "chrome/edge"
    url_col: str
    user_col: str
    pwd_col: str
    title_col: str | None = None


_BROWSER_FORMATS: list[BrowserFormat] = [
    BrowserFormat(name="firefox", url_col="url", user_col="username", pwd_col="password"),
    BrowserFormat(name="chrome/edge", url_col="url", user_col="username", pwd_col="password", title_col="name"),
]


def _detect_browser_csv(src: Path) -> BrowserFormat | None:
    """Identify browser CSV format from header row only (non-mutating)."""
    with src.open("r", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader, [])
    cols = frozenset(c.strip().lower() for c in header if c.strip())
    required = {"url", "username", "password"}
    if not required.issubset(cols):
        return None
    if "name" in cols:
        return BrowserFormat(
            name="chrome/edge", url_col="url", user_col="username", pwd_col="password", title_col="name",
        )
    return BrowserFormat(name="firefox", url_col="url", user_col="username", pwd_col="password")


class UnknownBrowserCsvError(ValueError):
    """Raised when a CSV file does not match known Firefox/Chrome/Edge headers."""


def _load_browser_csv_rows(src: Path, fmt: BrowserFormat) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    """Pure parse of a browser CSV into staged rows (never touches vault state)."""
    staged: list[tuple[str, dict[str, Any]]] = []
    skipped = 0
    with src.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            url = (row.get(fmt.url_col) or "").strip()
            username = (row.get(fmt.user_col) or "").strip()
            password = row.get(fmt.pwd_col) or ""
            if not url or not username:
                skipped += 1
                continue
            platform = _platform_name_from_url(url).strip().lower()
            if not _is_valid_platform(platform):
                skipped += 1
                continue
            staged.append((platform, {
                "title": (row.get(fmt.title_col) or "").strip() if fmt.title_col else "",
                "username": username,
                "password": password,
                "url": url,
                "tags": [],
                "notes": f"imported from {fmt.name}",
                "fields": {},
            }))
    return staged, skipped


def _import_browser_csv(io: "IO", vault: Vault, src: Path, dry: bool = False) -> None:
    try:
        fmt = _detect_browser_csv(src)
    except OSError as exc:
        io.println(t("io.import_parse_fail", lang=vault.lang, err=exc))
        return
    if fmt is None:
        io.println(t("browser.unknown", lang=vault.lang))
        io.println(t("browser.hint", lang=vault.lang))
        return
    io.println(t("browser.detect", lang=vault.lang, name=fmt.name))
    try:
        staged, skipped = _load_browser_csv_rows(src, fmt)
    except (OSError, ValueError) as exc:
        io.println(t("io.import_parse_fail", lang=vault.lang, err=exc))
        return
    run_staged_import(io, vault, staged, skipped, dry=dry)


def _platform_name_from_url(url: str) -> str:
    """Derive a short platform name from a URL's host."""
    from urllib.parse import urlparse
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return url
    if not host:
        return url
    parts = host.split(".")
    if parts[0] == "www" and len(parts) >= 2:
        parts = parts[1:]
    if len(parts) <= 2:
        return parts[0]
    if len(parts[-2]) <= 3 and parts[-1] in {"uk", "au", "jp", "br", "nz", "za", "in"}:
        return parts[-3]
    return parts[-2]


def _normalize_entry(e: dict[str, Any], fresh_id: bool = False) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()) if fresh_id else (e.get("id") or str(uuid.uuid4())),
        "title": str(e.get("title", "") or ""),
        "username": str(e.get("username", "") or ""),
        "password": str(e.get("password", "") or ""),
        "url": str(e.get("url", "") or ""),
        "tags": list(e.get("tags", []) or []),
        "notes": str(e.get("notes", "") or ""),
        "fields": dict(e.get("fields", {}) or {}),
        "created_at": e.get("created_at") or _now_iso(),
        "updated_at": _now_iso(),
    }


def _parse_fields(line: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for kv in line.split(","):
        if "=" in kv:
            k, v = kv.split("=", 1)
            k = k.strip()
            if k:
                out[k] = v
    return out


def _fields_summary(fields: dict[str, str]) -> str:
    return ",".join(f"{k}=***" for k in fields)


def _default_export_path(ext: str) -> str:
    ts = time.strftime("%Y%m%d-%H%M%S")
    return str(Path.home() / f"vault-export-{ts}.{ext}")
