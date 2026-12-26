"""Interactive menu command handlers (cmd_*)."""
from __future__ import annotations

import hmac
import secrets
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from .constants import MIN_MASTER_LEN, SALT_LEN
from .crypto import derive_key_scrypt
from .i18n import LANG_EN, LANG_ZH, _label, t
from .importers import (
    _default_export_path,
    _export_csv,
    _import_browser_csv,
    _import_csv,
    _import_json,
)
from .storage import (
    Vault,
    _entries,
    _find_entry,
    _is_valid_platform,
    _jitter,
    _now_iso,
    _platforms,
    save_vault,
    verify_current_password,
)

def cmd_list_platforms(io: "IO", vault: Vault) -> None:
    plats = _platforms(vault)
    if not plats:
        io.println(t("platform.empty", lang=vault.lang))
        return
    io.println("")
    io.println(t("menu.list_platforms", lang=vault.lang))
    last_label = ""
    for i, (name, body) in enumerate(sorted(plats.items())):
        last_label = name
        cnt = len(body.get("entries", []))
        io.println("  " + io.paint_kv(f"{i:>3}) {name}", f"({cnt})"))
    if last_label:
        io.set_status(t("platform.list_tail", lang=vault.lang, name=last_label))


def cmd_show_platform(io: "IO", vault: Vault, name: str | None) -> None:
    plats = _platforms(vault)
    if not plats:
        io.println(t("platform.empty", lang=vault.lang))
        io.clear_last_msg()
        return
    if name is None:
        names = sorted(plats.keys())
        for i, n in enumerate(names):
            io.println(f"  {i}) {n}")
        choice = io.readline(t("platform.choose", lang=vault.lang))
        try:
            name = names[int(choice)]
        except (ValueError, IndexError):
            io.println(t("platform.not_found", lang=vault.lang))
            return
    name = name.lower()
    if name not in plats:
        io.println(t("platform.not_found", lang=vault.lang))
        return
    body = plats[name]
    entries = body.get("entries", [])
    io.println(f"-- {name} ({len(entries)}) --")
    for i, e in enumerate(entries):
        io.println(
            "  "
            + io.paint_kv("[{}]".format(i), "id={}".format(e.get("id", "")[:8]))
            + "  "
            + io.paint_kv(_label("user", vault.lang), str(e.get("username", "")))
            + "  "
            + io.paint_kv(_label("title", vault.lang), str(e.get("title", "")))
            + "  "
            + io.paint_kv(_label("url", vault.lang), str(e.get("url", "")))
        )
        if e.get("tags"):
            io.println("      " + io.paint_kv(_label("tags", vault.lang), ",".join(e["tags"])))
        if e.get("fields"):
            for k, v_ in e["fields"].items():
                io.println("      " + io.paint_kv(_label(k, vault.lang), str(v_)))
        if e.get("notes"):
            io.println("      " + io.paint_kv(_label("notes", vault.lang), str(e["notes"])))
    io.clear_last_msg()


def cmd_add_entry(io: "IO", vault: Vault, platform: str | None) -> None:
    name = (platform or io.readline(t("platform.name", lang=vault.lang))).strip().lower()
    if not _is_valid_platform(name):
        io.println(t("platform.invalid", lang=vault.lang))
        return
    if name not in _platforms(vault):
        ans = io.readline(t("platform.create_q", lang=vault.lang, name=name)).strip().lower()
        if ans != t("yes", lang=vault.lang):
            io.println(t("platform.not_found", lang=vault.lang))
            return
    username = io.readline(t("entry.username", lang=vault.lang)).strip()
    if not username:
        io.println(t("entry.username_required", lang=vault.lang))
        return
    password = io.readline(t("entry.password", lang=vault.lang), secret=True)

    # Optional fields via sub-menu. Empty input (= pressing Enter) finishes.
    entry: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "title": "",
        "username": username,
        "password": password,
        "url": "",
        "tags": [],
        "notes": "",
        "fields": {"api_key": ""},  # reserved; will be removed if left blank
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }
    while True:
        io.println(t("entry.optional_menu", lang=vault.lang))
        choice = io.readline("").strip()
        if choice == "":
            break
        if choice == "1":
            entry["title"] = io.readline(
                t("entry.optional_menu_cur", lang=vault.lang, field=t("entry.title", lang=vault.lang).rstrip("：: "), label="title")
            ).strip()
        elif choice == "2":
            entry["url"] = io.readline(
                t("entry.optional_menu_cur", lang=vault.lang, field=t("entry.url", lang=vault.lang).rstrip("：: "), label="url")
            ).strip()
        elif choice == "3":
            entry["fields"]["api_key"] = io.readline(
                t("entry.optional_menu_cur", lang=vault.lang, field="API_KEY", label="api_key")
            ).strip()
        elif choice == "4":
            tags_line = io.readline(
                t("entry.optional_menu_cur", lang=vault.lang, field=t("entry.tags", lang=vault.lang).rstrip("：: "), label="tags")
            ).strip()
            entry["tags"] = [x.strip() for x in tags_line.split(",") if x.strip()]
        elif choice == "5":
            entry["notes"] = io.readline(
                t("entry.optional_menu_cur", lang=vault.lang, field=t("entry.notes", lang=vault.lang).rstrip("：: "), label="notes")
            ).strip()
        else:
            io.println("?")
        io.println(t("entry.optional_done", lang=vault.lang))

    if not entry["fields"].get("api_key"):
        entry["fields"].pop("api_key", None)

    _entries(vault, name).append(entry)
    save_vault(vault)
    io.set_status(t("entry.added", lang=vault.lang))


def cmd_update_entry(io: "IO", vault: Vault) -> None:
    name = io.readline(t("platform.name", lang=vault.lang)).strip().lower()
    if name not in _platforms(vault):
        io.println(t("platform.not_found", lang=vault.lang))
        return
    sel = io.readline(t("entry.idx", lang=vault.lang)).strip()
    entries = _entries(vault, name)
    found = _find_entry(entries, sel)
    if not found:
        io.println(t("entry.not_found", lang=vault.lang))
        return
    idx, entry = found

    while True:
        io.println(t("entry.update_menu", lang=vault.lang))
        choice = io.readline("").strip()
        if choice == "":
            break
        if choice == "1":
            new_val = io.readline(
                t("entry.update_prompt", lang=vault.lang, label="username", cur=entry.get("username", ""))
            ).strip()
            if new_val:
                entry["username"] = new_val
        elif choice == "2":
            new_val = io.readline(t("entry.password", lang=vault.lang), secret=True)
            if new_val:
                entry["password"] = new_val
        elif choice == "3":
            new_val = io.readline(
                t("entry.update_prompt", lang=vault.lang, label="title", cur=entry.get("title", ""))
            ).strip()
            entry["title"] = new_val
        elif choice == "4":
            new_val = io.readline(
                t("entry.update_prompt", lang=vault.lang, label="url", cur=entry.get("url", ""))
            ).strip()
            entry["url"] = new_val
        elif choice == "5":
            new_val = io.readline(
                t("entry.update_prompt", lang=vault.lang, label="API_KEY", cur=entry.get("fields", {}).get("api_key", ""))
            ).strip()
            entry.setdefault("fields", {})["api_key"] = new_val
        elif choice == "6":
            cur = ",".join(entry.get("tags", []))
            new_val = io.readline(
                t("entry.update_prompt", lang=vault.lang, label="tags", cur=cur)
            ).strip()
            if new_val:
                entry["tags"] = [x.strip() for x in new_val.split(",") if x.strip()]
        elif choice == "7":
            new_val = io.readline(
                t("entry.update_prompt", lang=vault.lang, label="notes", cur=entry.get("notes", ""))
            ).strip()
            entry["notes"] = new_val
        else:
            io.println("?")
            continue
        io.println(t("entry.optional_done", lang=vault.lang))

    entry["updated_at"] = _now_iso()
    save_vault(vault)
    io.set_status(t("entry.updated", lang=vault.lang))


def cmd_delete_entry(io: "IO", vault: Vault) -> None:
    name = io.readline(t("platform.name", lang=vault.lang)).strip().lower()
    if name not in _platforms(vault):
        io.println(t("platform.not_found", lang=vault.lang))
        return
    sel = io.readline(t("entry.idx", lang=vault.lang)).strip()
    entries = _entries(vault, name)
    found = _find_entry(entries, sel)
    if not found:
        io.println(t("entry.not_found", lang=vault.lang))
        return
    idx, entry = found
    confirm = io.readline(t("entry.confirm_delete", lang=vault.lang, title=entry.get("username", "?"))).strip()
    if confirm != "yes":
        io.println("-")
        return
    entries.pop(idx)
    if not entries:
        _platforms(vault).pop(name, None)
    save_vault(vault)
    io.set_status(t("entry.deleted", lang=vault.lang))


def cmd_get_secret(io: "IO", vault: Vault) -> None:
    plats = _platforms(vault)
    name = io.readline(t("get.platform", lang=vault.lang)).strip().lower()
    if name not in plats:
        io.println(t("platform.not_found", lang=vault.lang))
        return
    sel = io.readline(t("get.entry", lang=vault.lang)).strip()
    found = _find_entry(plats[name]["entries"], sel)
    if not found:
        io.println(t("get.not_found", lang=vault.lang))
        return
    _, entry = found
    io.println("  " + io.paint_kv(_label("user", vault.lang), str(entry.get("username", ""))))
    io.println("  " + io.paint_kv(_label("password", vault.lang), str(entry.get("password", ""))))
    if entry.get("fields"):
        for k, v in entry["fields"].items():
            io.println("  " + io.paint_kv(f"field[{k}]", str(v)))
    io.println(t("get.printed", lang=vault.lang))
    _remind_clipboard_clear()
    io.clear_last_msg()


def cmd_search(io: "IO", vault: Vault) -> None:
    q = io.readline(t("search.prompt", lang=vault.lang)).strip().lower()
    if not q:
        io.println(t("search.empty", lang=vault.lang))
        return
    matches: list[tuple[str, dict[str, Any]]] = []
    for name, body in _platforms(vault).items():
        for e in body.get("entries", []):
            blob = " ".join(
                [
                    name,
                    e.get("username", ""),
                    e.get("title", ""),
                    e.get("url", ""),
                    e.get("notes", ""),
                    " ".join(e.get("tags", [])),
                    " ".join(f"{k}={v}" for k, v in e.get("fields", {}).items()),
                ]
            ).lower()
            if q in blob:
                matches.append((name, e))
    if not matches:
        io.println(t("search.empty", lang=vault.lang))
        io.clear_last_msg()
        return
    io.println(t("search.results", lang=vault.lang, n=len(matches)))
    for name, e in matches:
        io.println(
            "  "
            + io.paint_kv(f"[{name}]", "id={}".format(e.get("id", "")[:8]))
            + "  "
            + io.paint_kv(_label("user", vault.lang), str(e.get("username", "")))
            + "  "
            + io.paint_kv(_label("title", vault.lang), str(e.get("title", "")))
        )
    io.clear_last_msg()


def cmd_rename_platform(io: "IO", vault: Vault) -> None:
    plats = _platforms(vault)
    name = io.readline(t("platform.name", lang=vault.lang)).strip().lower()
    if name not in plats:
        io.println(t("platform.not_found", lang=vault.lang))
        return
    action = io.readline("  r) rename  d) delete  b) back: ").strip().lower()
    if action == "r":
        new_name = io.readline("  new name: ").strip().lower()
        if not _is_valid_platform(new_name):
            io.println(t("platform.invalid", lang=vault.lang))
            return
        if new_name in plats:
            io.println(t("err.platform_invalid", lang=vault.lang))
            return
        plats[new_name] = plats.pop(name)
        save_vault(vault)
        io.set_status(t("platform.renamed", lang=vault.lang))
    elif action == "d":
        confirm = io.readline(f"  delete platform '{name}'? type 'yes': ").strip()
        if confirm == "yes":
            plats.pop(name, None)
            save_vault(vault)
            io.set_status(t("platform.deleted", lang=vault.lang))


def cmd_change_password(io: "IO", vault: Vault) -> None:
    old = io.readline(t("pwd.change_old", lang=vault.lang), secret=True)
    if not verify_current_password(vault, old):
        time.sleep(_jitter())
        io.println(t("unlock.fail", lang=vault.lang))
        return
    while True:
        new = io.readline(t("pwd.change_new", lang=vault.lang, n=MIN_MASTER_LEN), secret=True)
        if len(new) < MIN_MASTER_LEN:
            io.println(t("init.short", lang=vault.lang, n=MIN_MASTER_LEN))
            continue
        confirm = io.readline(t("pwd.change_confirm", lang=vault.lang), secret=True)
        if new != confirm:
            io.println(t("init.mismatch", lang=vault.lang))
            continue
        break
    new_salt = secrets.token_bytes(SALT_LEN)
    new_key = derive_key_scrypt(
        new, new_salt, n=1 << vault._kdf_n_log2, r=vault._kdf_r, p=vault._kdf_p
    )
    old_state = (vault._key, vault._salt)
    vault._key, vault._salt = new_key, new_salt
    try:
        save_vault(vault)
    except Exception:
        vault._key, vault._salt = old_state
        raise
    io.set_status(t("pwd.changed", lang=vault.lang))


def cmd_import_export(io: "IO", vault: Vault) -> None:
    io.println(t("io.menu", lang=vault.lang))
    choice = io.readline(t("io.choice", lang=vault.lang)).strip().lower()
    if choice == "a":
        path = _default_export_path("json")
        path_in = io.readline(t("io.export_path", lang=vault.lang, default=path)).strip() or path
        io.println(t("io.export_warn", lang=vault.lang))
        atomic_write(Path(path_in), vault.to_json())
    elif choice == "b":
        path = _default_export_path("csv")
        path_in = io.readline(t("io.export_path", lang=vault.lang, default=path)).strip() or path
        io.println(t("io.export_warn", lang=vault.lang))
        _export_csv(Path(path_in), vault)
    elif choice == "c":
        src = Path(io.readline(t("io.import_path", lang=vault.lang)).strip())
        dry = io.readline(t("io.dryrun_q", lang=vault.lang)).strip().lower() != "n"
        _import_json(io, vault, src, dry)
    elif choice == "d":
        src = Path(io.readline(t("io.import_path", lang=vault.lang)).strip())
        dry = io.readline(t("io.dryrun_q", lang=vault.lang)).strip().lower() != "n"
        _import_csv(io, vault, src, dry)
    elif choice == "f":
        src = Path(io.readline(t("io.import_path", lang=vault.lang)).strip())
        _import_browser_csv(io, vault, src)
    else:
        return


def cmd_language(io: "IO", vault: Vault) -> None:
    new_lang = LANG_ZH if vault.lang == LANG_EN else LANG_EN
    vault.lang = new_lang
    save_vault(vault)
    io.set_status(t("lang.switched", lang=vault.lang).format(lang=new_lang))



def _remind_clipboard_clear() -> None:
    """Print reminder to clear terminal; we do NOT touch the system clipboard."""
    try:
        sys.stdout.write(f"\n*** {t('get.printed', lang=LANG_EN)} ***\n")
        sys.stdout.flush()
    except Exception:
        pass
