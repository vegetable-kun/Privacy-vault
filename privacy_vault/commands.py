"""Interactive menu command handlers (cmd_*)."""
from __future__ import annotations

import secrets
import time
import uuid
from pathlib import Path
from typing import Any

from . import clipboard
from .constants import CLIPBOARD_CLEAR_SECONDS, MIN_MASTER_LEN, RECOMMENDED_MASTER_LEN, SALT_LEN
from .crypto import derive_key_scrypt
from .i18n import LANG_EN, LANG_ZH, _label, t
from .passwords import ask_password_with_generator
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
    _is_valid_platform,
    _jitter,
    _now_iso,
    _platforms,
    atomic_write,
    find_entry_result,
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
    for idx, (name, body) in enumerate(sorted(plats.items()), start=1):
        cnt = len(body.get("entries", []))
        io.println("  " + io.paint_kv(f"{idx}) {name}", f"({cnt})"))
    io.println(t("platform.list_summary", lang=vault.lang, n=len(plats)))


def _print_entry_listing(io: "IO", vault: Vault, name: str, entries: list[dict[str, Any]]) -> None:
    io.println(f"-- {name} ({len(entries)}) --")
    for idx, e in enumerate(entries, start=1):
        io.println(
            "  "
            + io.paint_kv(f"[{idx}]", "id={}".format(e.get("id", "")[:8]))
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


def cmd_show_platform(io: "IO", vault: Vault, name: str | None) -> None:
    plats = _platforms(vault)
    if not plats:
        io.println(t("platform.empty", lang=vault.lang))
        return
    if name is None:
        names = sorted(plats.keys())
        for i, n in enumerate(names, start=1):
            io.println(f"  {i}) {n}")
        choice = io.readline(t("platform.choose_1based", lang=vault.lang)).strip()
        if choice.isdigit() and 1 <= int(choice) <= len(names):
            name = names[int(choice) - 1]
        else:
            candidate = choice.lower()
            if candidate in plats:
                name = candidate
            else:
                io.println(t("platform.not_found", lang=vault.lang))
                return
    name = name.lower()
    if name not in plats:
        io.println(t("platform.not_found", lang=vault.lang))
        return
    entries = plats[name].get("entries", [])
    _print_entry_listing(io, vault, name, entries)


def _prompt_entry_for_vault(io: "IO", vault: Vault, entries: list[dict[str, Any]], prompt: str) -> tuple[int, dict[str, Any]] | None:
    sel = io.readline(prompt).strip()
    res = find_entry_result(entries, sel)
    if res.status == "ok" and res.index is not None and res.entry is not None:
        return res.index, res.entry
    if res.status == "ambiguous":
        io.println(t("entry.ambiguous", lang=vault.lang))
        for num, cand in res.candidates[:20]:
            io.println(
                "  "
                + io.paint_kv(f"[{num + 1}]", f"id={str(cand.get('id', ''))[:8]}")
                + "  "
                + str(cand.get("username", ""))
            )
        io.println(t("entry.ambiguous_hint", lang=vault.lang))
        return None
    io.println(t("entry.not_found", lang=vault.lang))
    return None


def _clean_str_value(raw: str, current: str, *, allow_dash: bool = True) -> str | None:
    """Return new value or None when unchanged (empty input).

    Input `-` clears to "" when allow_dash=True.
    """
    if raw == "":
        return None
    if raw == "-":
        return "" if allow_dash else None
    return raw


def cmd_add_entry(io: "IO", vault: Vault, platform: str | None) -> None:
    name = (platform or io.readline(t("platform.name", lang=vault.lang))).strip().lower()
    if not _is_valid_platform(name):
        io.println(t("platform.invalid", lang=vault.lang))
        return
    if name not in _platforms(vault):
        ans = io.readline(t("platform.create_q", lang=vault.lang, name=name)).strip().lower()
        if ans not in ("y", "yes", t("yes", lang=vault.lang).lower()):
            io.println(t("platform.not_found", lang=vault.lang))
            return
    username = io.readline(t("entry.username", lang=vault.lang)).strip()
    if not username:
        io.println(t("entry.username_required", lang=vault.lang))
        return
    password, _generated = ask_password_with_generator(
        read_secret=lambda p: io.readline(p, secret=True),
        read_line=lambda p: io.readline(p),
        print_line=io.println,
        lang=vault.lang,
        prompt=t("entry.password_gen_hint", lang=vault.lang),
    )

    entry: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "title": "",
        "username": username,
        "password": password,
        "url": "",
        "tags": [],
        "notes": "",
        "fields": {"api_key": ""},
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }
    while True:
        io.println(t("entry.optional_menu", lang=vault.lang))
        choice = io.readline("").strip()
        if choice in ("", "0"):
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
        elif choice == "6":
            kv = io.readline(t("entry.custom_field_prompt", lang=vault.lang))
            parsed = _parse_key_value(kv)
            if parsed is None:
                io.println(t("entry.field_invalid", lang=vault.lang))
                continue
            k, v_ = parsed
            if k == "api_key" and v_ == "":
                entry["fields"].pop("api_key", None)
            else:
                entry["fields"][k] = v_
            io.println(t("entry.field_saved", lang=vault.lang, name=k))
            continue
        elif choice == "7":
            _prompt_delete_custom_field(io, vault, entry)
            continue
        else:
            io.println("?")
            continue
        io.println(t("entry.optional_done", lang=vault.lang))

    if not entry["fields"].get("api_key"):
        entry["fields"].pop("api_key", None)

    _entries(vault, name).append(entry)
    save_vault(vault)
    io.set_status(t("entry.added", lang=vault.lang))


def _parse_key_value(raw: str) -> tuple[str, str] | None:
    """Parse 'key=value' on the first '='. Key must be non-empty and contain no '='."""
    text = raw.strip()
    if not text or "=" not in text:
        return None
    key, val = text.split("=", 1)
    key = key.strip()
    val = val.strip()
    if not key or "=" in key or len(key) > 64 or "\n" in key:
        return None
    return key, val


def _prompt_delete_custom_field(io: "IO", vault: Vault, entry: dict[str, Any]) -> None:
    fields = entry.setdefault("fields", {})
    if not fields:
        io.println(t("entry.no_fields", lang=vault.lang))
        return
    keys = sorted(fields.keys())
    for idx, k in enumerate(keys, start=1):
        io.println(f"  {idx}) {k}")
    sel = io.readline(t("entry.delete_field_prompt", lang=vault.lang)).strip()
    if not sel:
        return
    if sel.isdigit() and 1 <= int(sel) <= len(keys):
        target = keys[int(sel) - 1]
    elif sel in fields:
        target = sel
    else:
        io.println(t("entry.field_missing", lang=vault.lang))
        return
    fields.pop(target, None)
    io.println(t("entry.field_deleted", lang=vault.lang, name=target))


def _apply_update_text(entry: dict[str, Any], key: str, raw: str, *, allow_dash: bool = True) -> None:
    if raw == "":
        return
    if raw == "-":
        entry[key] = "" if allow_dash else entry[key]
        return
    entry[key] = raw


def cmd_update_entry(io: "IO", vault: Vault) -> None:
    name = io.readline(t("platform.name", lang=vault.lang)).strip().lower()
    if name not in _platforms(vault):
        io.println(t("platform.not_found", lang=vault.lang))
        return
    entries = _entries(vault, name)
    found = _prompt_entry_for_vault(io, vault, entries, t("entry.idx_1based", lang=vault.lang))
    if not found:
        return
    _, entry = found

    while True:
        io.println(t("entry.update_menu_v2", lang=vault.lang))
        choice = io.readline("").strip()
        if choice in ("", "0"):
            break
        if choice == "1":
            new_val = io.readline(
                t("entry.update_prompt_v2", lang=vault.lang, label="username", cur=entry.get("username", ""))
            ).strip()
            if new_val == "-":
                io.println(t("entry.username_keep_nonempty", lang=vault.lang))
            else:
                _apply_update_text(entry, "username", new_val)
        elif choice == "2":
            new_val, _gen = ask_password_with_generator(
                read_secret=lambda p: io.readline(p, secret=True),
                read_line=lambda p: io.readline(p),
                print_line=io.println,
                lang=vault.lang,
                prompt=t("entry.update_password_gen_hint", lang=vault.lang),
            )
            _apply_update_text(entry, "password", new_val)
        elif choice == "3":
            new_val = io.readline(
                t("entry.update_prompt_v2", lang=vault.lang, label="title", cur=entry.get("title", ""))
            ).strip()
            _apply_update_text(entry, "title", new_val)
        elif choice == "4":
            new_val = io.readline(
                t("entry.update_prompt_v2", lang=vault.lang, label="url", cur=entry.get("url", ""))
            ).strip()
            _apply_update_text(entry, "url", new_val)
        elif choice == "5":
            fields = entry.setdefault("fields", {})
            cur = str(fields.get("api_key", ""))
            new_val = io.readline(
                t("entry.update_prompt_v2", lang=vault.lang, label="API_KEY", cur=cur)
            ).strip()
            if new_val == "-":
                fields.pop("api_key", None)
            elif new_val != "":
                fields["api_key"] = new_val
        elif choice == "6":
            cur = ",".join(entry.get("tags", []))
            new_val = io.readline(
                t("entry.update_prompt_v2", lang=vault.lang, label="tags", cur=cur)
            ).strip()
            if new_val == "-":
                entry["tags"] = []
            elif new_val != "":
                entry["tags"] = [x.strip() for x in new_val.split(",") if x.strip()]
        elif choice == "7":
            new_val = io.readline(
                t("entry.update_prompt_v2", lang=vault.lang, label="notes", cur=entry.get("notes", ""))
            ).strip()
            _apply_update_text(entry, "notes", new_val)
        elif choice == "8":
            kv = io.readline(t("entry.custom_field_prompt", lang=vault.lang))
            parsed = _parse_key_value(kv)
            if parsed is None:
                io.println(t("entry.field_invalid", lang=vault.lang))
                continue
            k, v_ = parsed
            entry.setdefault("fields", {})[k] = v_
            io.println(t("entry.field_saved", lang=vault.lang, name=k))
            continue
        elif choice == "9":
            _prompt_delete_custom_field(io, vault, entry)
            continue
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
    entries = _entries(vault, name)
    found = _prompt_entry_for_vault(io, vault, entries, t("entry.idx_1based", lang=vault.lang))
    if not found:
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
    found = _prompt_entry_for_vault(io, vault, plats[name].get("entries", []), t("get.entry_1based", lang=vault.lang))
    if not found:
        return
    _, entry = found

    choice = io.readline(t("get.action_menu", lang=vault.lang)).strip().lower()
    if choice == "1":
        io.println("  " + io.paint_kv(_label("user", vault.lang), str(entry.get("username", ""))))
        io.println("  " + io.paint_kv(_label("password", vault.lang), str(entry.get("password", ""))))
        if entry.get("fields"):
            for k, v in entry["fields"].items():
                io.println("  " + io.paint_kv(f"field[{k}]", str(v)))
        io.println(t("get.printed_honest", lang=vault.lang))
        return
    if choice == "2":
        pwd = str(entry.get("password", ""))
        if not pwd:
            io.println(t("get.empty_password", lang=vault.lang))
            return
        secret_bytes = pwd.encode("utf-8")
        if not clipboard.copy_secret(secret_bytes):
            io.println(t("get.clipboard_fail", lang=vault.lang))
            return
        scheduled = clipboard.schedule_clipboard_clear(secret_bytes, CLIPBOARD_CLEAR_SECONDS)
        if scheduled:
            io.set_status(t("get.copied", lang=vault.lang, n=int(CLIPBOARD_CLEAR_SECONDS)))
        else:
            io.println(t("get.copied_no_cleaner", lang=vault.lang))
        return
    # 0 / empty / anything else: return without displaying secret
    return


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
    if len(new) < RECOMMENDED_MASTER_LEN:
        io.println(
            t("init.weak_warn", lang=vault.lang, n=RECOMMENDED_MASTER_LEN, min=MIN_MASTER_LEN)
        )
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


def _export_with_confirm(io: "IO", vault: Vault, path_in: str, write_fn) -> None:
    dest = Path(path_in)
    if dest.exists():
        ans = io.readline(t("io.overwrite_q", lang=vault.lang, path=path_in)).strip().lower()
        if ans not in ("y", "yes"):
            io.println(t("io.export_cancelled", lang=vault.lang))
            return
    io.println(t("io.export_warn", lang=vault.lang))
    try:
        write_fn(dest)
    except OSError as exc:
        io.println(t("save.fail", lang=vault.lang, err=exc))
        return
    io.set_status(t("io.exported", lang=vault.lang, path=path_in))


def cmd_import_export(io: "IO", vault: Vault) -> None:
    io.println(t("io.menu", lang=vault.lang))
    choice = io.readline(t("io.choice", lang=vault.lang)).strip().lower()
    if choice == "a":
        path = _default_export_path("json")
        path_in = io.readline(t("io.export_path", lang=vault.lang, default=path)).strip() or path
        _export_with_confirm(io, vault, path_in, lambda dest: atomic_write(dest, vault.to_json()))
    elif choice == "b":
        path = _default_export_path("csv")
        path_in = io.readline(t("io.export_path", lang=vault.lang, default=path)).strip() or path
        _export_with_confirm(io, vault, path_in, lambda dest: _export_csv(dest, vault))
    elif choice == "c":
        src = Path(io.readline(t("io.import_path", lang=vault.lang)).strip())
        _import_json(io, vault, src, dry=False)
    elif choice == "d":
        src = Path(io.readline(t("io.import_path", lang=vault.lang)).strip())
        _import_csv(io, vault, src, dry=False)
    elif choice == "f":
        src = Path(io.readline(t("io.import_path", lang=vault.lang)).strip())
        _import_browser_csv(io, vault, src)
    else:
        return


def cmd_language(io: "IO", vault: Vault) -> None:
    new_lang = LANG_ZH if vault.lang == LANG_EN else LANG_EN
    vault.lang = new_lang
    save_vault(vault)
    io.set_status(t("lang.switched", lang=vault.lang))
