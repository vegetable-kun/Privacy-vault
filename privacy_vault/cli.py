"""Menu registry, REPL loop and CLI entry point."""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .commands import (
    cmd_add_entry,
    cmd_change_password,
    cmd_delete_entry,
    cmd_get_secret,
    cmd_import_export,
    cmd_language,
    cmd_list_platforms,
    cmd_rename_platform,
    cmd_search,
    cmd_show_platform,
    cmd_update_entry,
)
from .constants import DEFAULT_VAULT_NAME, MIN_MASTER_LEN, SALT_LEN
from .crypto import derive_key
from .i18n import LANG_EN, STRINGS, t
from .io import IO
from .storage import Vault, load_vault, save_vault

@dataclass
class Command:
    """Registry entry for a single menu item.

    `label_key` is the i18n key for the menu row (e.g. 'menu.add').
    `handler` is the cmd_* function to invoke.
    `fmt` maps placeholder names -> callables taking `vault` to produce the
    replacement text. Use this for menu rows whose template needs runtime data
    (e.g. the current language token in '12) Language (current: {lang})').
    `pre_arg` is an optional positional argument prepended to (io, vault) when
    invoking the handler; used for `cmd_show_platform(io, vault, name)` and
    `cmd_add_entry(io, vault, platform)` whose third arg is `None` to mean
    'ask the user'.
    """
    label_key: str
    handler: Callable[..., None]
    fmt: dict[str, Callable[[Vault], str]] = field(default_factory=dict)
    pre_arg: Callable[[], Any] | None = None




COMMANDS: list[Command] = [
    Command("menu.list_platforms", cmd_list_platforms),
    Command("menu.show_platform", cmd_show_platform, pre_arg=lambda: None),
    Command("menu.add", cmd_add_entry, pre_arg=lambda: None),
    Command("menu.update", cmd_update_entry),
    Command("menu.delete", cmd_delete_entry),
    Command("menu.get", cmd_get_secret),
    Command("menu.search", cmd_search),
    Command("menu.rename_platform", cmd_rename_platform),
    Command("menu.change_pwd", cmd_change_password),
    Command("menu.io", cmd_import_export),
    Command(
        "menu.lang",
        cmd_language,
        fmt={"lang": lambda v: v.lang},
    ),
]


def _print_menu(vault: Vault) -> None:
    out = sys.stdout
    out.write(t("menu.title", lang=vault.lang) + "\n")
    for idx, cmd in enumerate(COMMANDS, 1):
        line = t(cmd.label_key, lang=vault.lang)
        if cmd.fmt:
            line = line.format(**{k: fn(vault) for k, fn in cmd.fmt.items()})
        out.write(line + "\n")
    out.write(t("menu.quit", lang=vault.lang) + "\n")
    out.write(t("menu.prompt", lang=vault.lang))
    out.flush()


def _invoke(cmd: Command, io: IO, vault: Vault) -> None:
    if cmd.pre_arg is not None:
        cmd.handler(io, vault, cmd.pre_arg())
    else:
        cmd.handler(io, vault)


def run_repl(vault: Vault) -> None:
    io = IO()
    # Build a dispatch map: choice string -> Command. Index 0 is reserved for
    # 'quit', indices 1..N map to COMMANDS in order.
    dispatch: dict[str, Command] = {str(i): cmd for i, cmd in enumerate(COMMANDS, 1)}
    interrupt_count = 0
    while True:
        io.flush_last_highlighted()
        _print_menu(vault)
        choice = io.read_menu_choice()
        if choice in ("", "0", "q", "quit"):
            _save_and_quit(io, vault)
            return
        if choice == "\x03":  # Ctrl+C surfaced via raw mode
            interrupt_count += 1
            if interrupt_count == 1:
                io.println(t("interrupt.warn", lang=vault.lang))
                continue
            _save_and_quit(io, vault)
            return
        interrupt_count = 0
        cmd = dispatch.get(choice)
        if cmd is None:
            io.println("?")
            continue
        try:
            _invoke(cmd, io, vault)
        except (KeyboardInterrupt, EOFError):
            interrupt_count += 1
            if interrupt_count == 1:
                io.println(t("interrupt.warn", lang=vault.lang))
                continue
            io.println("")
            _save_and_quit(io, vault)
            return
        except Exception as exc:
            io.println(t("err.generic", lang=vault.lang, err=exc))


def _save_and_quit(io: IO, vault: Vault) -> None:
    try:
        save_vault(vault)
        io.println(t("save.ok", lang=vault.lang))
    except Exception as exc:
        io.println(t("save.fail", lang=vault.lang, err=exc))
    io.println(t("goodbye", lang=vault.lang))
    sys.exit(0)



def _default_vault_path() -> Path:
    return Path.home() / DEFAULT_VAULT_NAME


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=t("title"))
    parser.add_argument("--vault", help="path to vault file")
    parser.add_argument("--init", action="store_true", help="initialize a new vault if missing")
    args = parser.parse_args(argv)

    path = Path(args.vault).expanduser() if args.vault else _default_vault_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.exists():
        ans = input(t("init.create", path=str(path))).strip().lower()
        if ans != "y":
            print(t("err.generic", err="aborted"))
            return 1
        password = _prompt_new_password()
        salt = secrets.token_bytes(SALT_LEN)
        key = derive_key(password, salt, KDF_ITERATIONS)
        vault = Vault(data={"platforms": {}}, lang=LANG_EN, path=path, _key=key, _salt=salt)
        save_vault(vault)
        print(t("init.created"))
        return 0

    password = getpass.getpass(t("unlock.prompt"))
    vault = load_vault(path, password)
    if vault is None:
        print(t("unlock.fail"))
        return 2
    vault.path = path
    salt, _nonce, _iters = _unpack_header(path.read_bytes())
    vault._key = derive_key(password, salt, _iters)
    vault._salt = salt

    run_repl(vault)
    return 0


def _prompt_new_password() -> str:
    while True:
        pwd = getpass.getpass(t("init.master_prompt", n=MIN_MASTER_LEN))
        if len(pwd) < MIN_MASTER_LEN:
            print(t("init.short", n=MIN_MASTER_LEN))
            continue
        pwd2 = getpass.getpass(t("init.master_confirm"))
        if pwd != pwd2:
            print(t("init.mismatch"))
            continue
        return pwd
