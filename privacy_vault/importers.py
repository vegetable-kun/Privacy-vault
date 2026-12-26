"""JSON / CSV / browser CSV import and export helpers."""
from __future__ import annotations

import csv
import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .i18n import t
from .storage import _entries, _is_valid_platform, _now_iso, _platforms, save_vault

def _export_csv(path: Path, vault: Vault) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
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
                    ";".join(f"{k}={v}" for k, v in e.get("fields", {}).items()),
                ])


def _import_json(io: "IO", vault: Vault, src: Path, dry: bool) -> None:
    obj = json.loads(src.read_text("utf-8"))
    plats = obj.get("platforms", obj)
    n = 0
    for name, body in plats.items():
        if not _is_valid_platform(name):
            continue
        entries = _entries(vault, name)
        for e in body.get("entries", []):
            entries.append(_normalize_entry(e))
            n += 1
    if dry:
        io.println(t("io.import_dryrun", lang=vault.lang, n=n))
        return
    save_vault(vault)
    io.println(t("io.imported", lang=vault.lang, n=n))


def _import_csv(io: "IO", vault: Vault, src: Path, dry: bool) -> None:
    n = 0
    with src.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("platform") or "").strip().lower()
            if not _is_valid_platform(name):
                continue
            fields = {}
            for kv in (row.get("fields") or "").split(";"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    fields[k.strip()] = v
            entry = _normalize_entry({
                "username": row.get("username", ""),
                "password": row.get("password", ""),
                "title": row.get("title", ""),
                "url": row.get("url", ""),
                "tags": [x for x in (row.get("tags") or "").split(";") if x],
                "notes": row.get("notes", ""),
                "fields": fields,
            })
            _entries(vault, name).append(entry)
            n += 1
    if dry:
        io.println(t("io.import_dryrun", lang=vault.lang, n=n))
        return
    save_vault(vault)
    io.println(t("io.imported", lang=vault.lang, n=n))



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
    """Identify the browser format by reading only the header row of `src`.

    Chrome/Edge exports must have a `name` column; Firefox must NOT. Both have
    `url`, `username`, `password`. The `name`-presence test is what tells them
    apart. Extra columns are tolerated.
    """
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


def _import_browser_csv(io: "IO", vault: Vault, src: Path) -> None:
    fmt = _detect_browser_csv(src)
    if fmt is None:
        io.println(t("browser.unknown", lang=vault.lang))
        io.println(t("browser.hint", lang=vault.lang))
        return
    io.println(t("browser.detect", lang=vault.lang, name=fmt.name))
    # First pass: stage entries in memory without touching the vault.
    staged: list[tuple[str, dict[str, Any]]] = []
    with src.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            url = (row.get(fmt.url_col) or "").strip()
            username = (row.get(fmt.user_col) or "").strip()
            password = row.get(fmt.pwd_col) or ""
            if not url or not username:
                continue  # skip incomplete rows
            platform = _platform_name_from_url(url)
            entry = _normalize_entry({
                "title": (row.get(fmt.title_col) or "").strip() if fmt.title_col else "",
                "username": username,
                "password": password,
                "url": url,
                "tags": [],
                "notes": f"imported from {fmt.name}",
                "fields": {},
            })
            staged.append((platform, entry))
    n = len(staged)
    if n == 0:
        io.println(t("io.import_dryrun", lang=vault.lang, n=0))
        return
    # Default behavior: dry-run; require explicit "yes" to commit.
    io.println(t("io.import_dryrun", lang=vault.lang, n=n))
    confirm = io.readline(
        t("browser.confirm_apply", lang=vault.lang, n=n)
    ).strip().lower()
    if confirm != "yes":
        io.println("-")
        return
    # Second pass: actually attach staged entries to the vault.
    for platform, entry in staged:
        _entries(vault, platform).append(entry)
    save_vault(vault)
    io.println(t("io.imported", lang=vault.lang, n=n))


def _platform_name_from_url(url: str) -> str:
    """Derive a short platform name from a URL's host.

    Examples:
      https://www.github.com/login   -> "github"
      https://gitlab.example.co.uk/  -> "example"
      https://github.com             -> "github"
      not_a_url                       -> "not_a_url"
    """
    from urllib.parse import urlparse
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return url
    if not host:
        return url
    parts = host.split(".")
    # Strip leading "www." for cleaner grouping.
    if parts[0] == "www" and len(parts) >= 2:
        parts = parts[1:]
    if len(parts) <= 2:
        return parts[0]
    # Treat 2-label TLDs like co.uk / com.au by dropping the last two labels.
    if len(parts[-2]) <= 3 and parts[-1] in {"uk", "au", "jp", "br", "nz", "za", "in"}:
        return parts[-3]
    return parts[-2]


def _normalize_entry(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": e.get("id") or str(uuid.uuid4()),
        "title": e.get("title", ""),
        "username": e.get("username", ""),
        "password": e.get("password", ""),
        "url": e.get("url", ""),
        "tags": list(e.get("tags", [])),
        "notes": e.get("notes", ""),
        "fields": dict(e.get("fields", {})),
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
