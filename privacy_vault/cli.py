"""Menu registry, REPL loop and CLI entry point."""
from __future__ import annotations

import argparse
import getpass
import os
import shlex
import sys
import time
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
from .constants import (
    APP_VERSION,
    DEFAULT_VAULT_NAME,
    EXIT_BANNER,
    LEGACY_VERSION,
    MAX_UNLOCK_ATTEMPTS,
    MIN_MASTER_LEN,
    RECOMMENDED_MASTER_LEN,
    SCRYPT_N_LOG2,
    SCRYPT_P,
    SCRYPT_R,
    V1_REQUIRED_EXIT_CODE,
    VAULT_PATH_ENV,
    VERSION,
)
from .i18n import LANG_EN, SUPPORTED_LANGS, STRINGS, detect_startup_lang, t
from .passwords import ask_password_with_generator
from .io import IO
from .legacy_v1 import unpack_header_v1  # noqa: F401  (re-exported for diagnostics/tests)
from .migration import MigrationError, migrate_v1_to_v2, read_v1_plaintext, summarize_vault
from .storage import (
    LegacyVaultError,
    Vault,
    _jitter,
    create_vault,
    load_vault,
    peek_file_version,
    save_vault,
)


@dataclass
class Command:
    """Registry entry for a single menu item."""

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


def run_repl(vault: Vault, io_obj: IO | None = None) -> None:
    io = io_obj or IO()
    dispatch: dict[str, Command] = {str(i): cmd for i, cmd in enumerate(COMMANDS, 1)}
    interrupt_count = 0
    while True:
        io.flush_last_highlighted()
        _print_menu(vault)
        choice = io.read_menu_choice()
        if choice == "":
            # Empty Enter never quits; simply re-display the menu.
            interrupt_count = 0
            continue
        if choice in ("0", "q", "quit"):
            _save_and_quit(io, vault)
            return
        if choice == "\x03":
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
    io.clear_last_msg()
    try:
        save_vault(vault)
        io.println(t("save.ok", lang=vault.lang))
    except Exception as exc:
        io.println(t("save.fail", lang=vault.lang, err=exc))
    io.println(t("goodbye", lang=vault.lang))
    io.println(EXIT_BANNER)
    sys.exit(0)


def _default_vault_path() -> Path:
    env_path = (os.environ.get(VAULT_PATH_ENV) or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / DEFAULT_VAULT_NAME


def _entry_script_path() -> str:
    return str(Path(__file__).resolve().parent.parent / "vault.py")


def _cli_command_for(path: Path, extra: str = "") -> str:
    base = f"{shlex.quote(sys.executable)} {shlex.quote(_entry_script_path())} --vault {shlex.quote(str(path))}"
    return f"{base} {extra}".strip()


def _prompt_new_password(
    lang: str,
    password_reader: Callable[[str], str],
    line_reader: Callable[[str], str] | None = None,
) -> str:
    line_fn = line_reader or input
    while True:
        pwd, generated = ask_password_with_generator(
            read_secret=password_reader,
            read_line=line_fn,
            print_line=print,
            lang=lang,
            prompt=t("init.master_prompt", lang=lang, n=MIN_MASTER_LEN),
        )
        if len(pwd) < MIN_MASTER_LEN:
            print(t("init.short", lang=lang, n=MIN_MASTER_LEN))
            continue
        if generated:
            # Candidate was already displayed once and explicitly accepted with 'y';
            # do not force retyping a random password.
            if len(pwd) < RECOMMENDED_MASTER_LEN:
                print(t("init.weak_warn", lang=lang, n=RECOMMENDED_MASTER_LEN, min=MIN_MASTER_LEN))
            return pwd
        pwd2 = password_reader(t("init.master_confirm", lang=lang))
        if pwd != pwd2:
            print(t("init.mismatch", lang=lang))
            continue
        if len(pwd) < RECOMMENDED_MASTER_LEN:
            print(t("init.weak_warn", lang=lang, n=RECOMMENDED_MASTER_LEN, min=MIN_MASTER_LEN))
        return pwd


def _run_migrate_cli(
    path: Path,
    lang: str,
    *,
    password_reader: Callable[[str], str] | None = None,
    input_fn: Callable[[str], str] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> int:
    reader = password_reader or getpass.getpass
    in_fn = input_fn or input

    if not path.exists():
        print(t("migrate.missing", lang=lang, path=str(path)))
        return 1
    try:
        ver = peek_file_version(path)
    except ValueError as exc:
        print(t("migrate.bad_file", lang=lang, err=exc))
        return 2
    if ver == VERSION:
        print(t("migrate.already_v2", lang=lang))
        return 0
    if ver != LEGACY_VERSION:
        print(t("migrate.not_v1", lang=lang, ver=ver))
        return 2

    print(t("migrate.title", lang=lang))
    pt: bytes | None = None
    pwd = ""
    for attempt in range(MAX_UNLOCK_ATTEMPTS):
        pwd = reader(t("unlock.prompt", lang=lang))
        try:
            pt = read_v1_plaintext(path, pwd)
            break
        except ValueError:
            if attempt + 1 < MAX_UNLOCK_ATTEMPTS:
                print(t("unlock.fail", lang=lang))
                sleep_fn(_jitter())
            else:
                print(t("unlock.fail", lang=lang))
                return 2
    if pt is None:
        return 2

    v_obj = Vault.from_json(pt)
    p_cnt, e_cnt = summarize_vault(v_obj)
    print(
        t(
            "migrate.preview",
            lang=lang,
            n_log2=SCRYPT_N_LOG2,
            r=SCRYPT_R,
            p=SCRYPT_P,
            platforms=p_cnt,
            entries=e_cnt,
            path=str(path),
        )
    )
    try:
        confirm = in_fn(t("migrate.confirm", lang=lang)).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        confirm = ""
    if confirm != "yes":
        print(t("migrate.cancelled", lang=lang))
        return 1

    try:
        result = migrate_v1_to_v2(path, pwd, expected_plaintext=pt, sleep_fn=sleep_fn)
    except (MigrationError, OSError, ValueError) as exc:
        print(t("migrate.failed", lang=lang, err=exc), file=sys.stderr)
        return 4

    print(
        t(
            "migrate.success",
            lang=lang,
            backup=str(result.backup_path),
            platforms=result.platforms,
            entries=result.entries,
            cmd=_cli_command_for(path),
        )
    )
    return 0


def _is_interactive_tty() -> bool:
    """True when both stdin and stdout are attached to an interactive terminal."""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def _import_tui_runner():
    """Lazy-import TUI so `--cli` and headless usage never require Textual installed."""
    from .tui import run_tui
    return run_tui


def _launch_tui(
    vault: Vault,
    *,
    keymap: str | None,
    theme: str | None = None,
    explicit: bool,
    lang: str,
) -> int | None:
    """Run TUI; return exit code, or None to fall back to line REPL (default mode only)."""
    try:
        runner = _import_tui_runner()
    except ImportError as exc:
        if explicit:
            print(t("tui.err.missing_dep", lang=lang, err=exc), file=sys.stderr)
            return 1
        print(t("tui.warn.fallback_cli", lang=lang), file=sys.stderr)
        return None
    return int(runner(vault, keymap=keymap, theme=theme))


def _post_unlock_interface(vault: Vault, args: argparse.Namespace, lang: str) -> int:
    if args.cli:
        run_repl(vault)
        return 0
    if args.tui:
        if not _is_interactive_tty():
            print(t("tui.err.non_tty", lang=lang), file=sys.stderr)
            return 2
        rc = _launch_tui(vault, keymap=args.keymap, theme=args.theme, explicit=True, lang=lang)
        return int(rc) if rc is not None else 1
    # Default: TUI on interactive terminals, line REPL otherwise (or when textual missing).
    if _is_interactive_tty():
        rc = _launch_tui(vault, keymap=args.keymap, theme=args.theme, explicit=False, lang=lang)
        if rc is not None:
            return rc
    run_repl(vault)
    return 0


def _configure_std_streams() -> None:
    """Make stdio UTF-8 safe for Chinese UI text on Windows.

    Real Windows consoles already use UTF-8 (WindowsConsoleIO) and are left
    untouched; redirected/piped output falls back to the ANSI codepage (e.g.
    cp1252/cp936) and would raise UnicodeEncodeError, so reconfigure it to
    UTF-8 with replacement instead of crashing.
    """
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        enc = (getattr(stream, "encoding", "") or "").lower().replace("-", "").replace("_", "")
        if enc == "utf8":
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError, AttributeError):
            pass


def _maybe_run_clipboard_cleaner(argv: list[str] | None) -> int | None:
    """Hidden ``--clipboard-clean SECONDS`` entry used by the frozen exe cleaner.

    The detached cleaner child re-launches the same executable with this flag,
    reads the expected secret from stdin, sleeps, then clears the clipboard only
    if it still holds that exact secret. Returns None when not in cleaner mode.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "--clipboard-clean":
        return None
    if len(args) != 2:
        return 2
    try:
        seconds = float(args[1])
    except ValueError:
        return 2
    from .clipboard import run_cleaner

    expected = sys.stdin.buffer.read()
    return 0 if run_cleaner(seconds, expected) else 1


def _run_self_test() -> int:
    """Offline environment/bundle self-test (never touches any vault file).

    Verifies that cryptography and the full Textual TUI are importable and
    functional (important for the frozen Windows exe), then prints OK.
    """
    lines: list[str] = []
    try:
        import platform

        lines.append(f"python: {platform.python_version()}")

        import cryptography

        lines.append(f"cryptography: {getattr(cryptography, '__version__', 'unknown')}")

        from .constants import KEY_LEN
        from .crypto import decrypt_from_bytes, encrypt_to_bytes

        key = b"\x2a" * KEY_LEN
        payload = b"privacy-vault-self-test"
        blob = encrypt_to_bytes(key, payload)
        if decrypt_from_bytes(key, blob) != payload:
            raise RuntimeError("crypto roundtrip mismatch")
        lines.append("crypto: AES-256-GCM roundtrip OK")

        import textual

        lines.append(f"textual: {getattr(textual, '__version__', 'unknown')}")
        from .tui import modals as _tui_modals  # noqa: F401
        from .tui.app import VaultApp as _VaultApp  # noqa: F401
        from .tui.themes import DEFAULT_THEME, available_themes

        themes = available_themes()
        if DEFAULT_THEME not in themes or len(themes) != 21:
            raise RuntimeError(f"unexpected theme registry: {len(themes)} themes")
        lines.append(f"tui: OK ({len(themes)} themes)")
    except Exception as exc:  # noqa: BLE001 - self-test must report any failure
        for line in lines:
            print(line)
        print(f"SELF-TEST FAILED: {type(exc).__name__}: {exc}")
        return 1
    for line in lines:
        print(line)
    print("OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_std_streams()
    cleaner_rc = _maybe_run_clipboard_cleaner(argv)
    if cleaner_rc is not None:
        return cleaner_rc
    pre_lang = detect_startup_lang()
    epilog = (
        "Vault path priority / 路径优先级: --vault > VAULT_PATH env > ~/.vault\n\n"
        "Examples / 示例:\n"
        "  .venv/bin/python vault.py --vault ./.vault\n"
        "  .venv/bin/python vault.py --vault ./.vault --migrate\n"
        "  VAULT_PATH=/path/to/.vault .venv/bin/python -m privacy_vault\n"
    )
    parser = argparse.ArgumentParser(
        description=t("title", lang=pre_lang),
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"Privacy Vault {APP_VERSION}")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="run an offline self-test (crypto + TUI imports) and exit without touching any vault",
    )
    parser.add_argument("--vault", help="path to vault file (overrides VAULT_PATH and ~/.vault)")
    parser.add_argument("--migrate", action="store_true", help="explicitly migrate a v1 vault to v2 (never run implicitly)")
    parser.add_argument("--lang", choices=list(SUPPORTED_LANGS), default=None, help="startup language override (zh/en)")
    parser.add_argument("--cli", action="store_true", help="force legacy line-by-line interactive CLI (never TUI)")
    parser.add_argument("--tui", action="store_true", help="force full-screen TUI (requires an interactive terminal and textual)")
    parser.add_argument("--keymap", choices=["standard", "vim"], default=None, help="initial TUI keymap profile (default: remembered choice or standard)")
    parser.add_argument(
        "--theme",
        default=None,
        metavar="NAME",
        help="initial TUI color theme (a built-in Textual theme name, e.g. dracula, nord, textual-light; ignored with --cli)",
    )
    args = parser.parse_args(argv)
    if args.self_test:
        return _run_self_test()
    if args.cli and args.tui:
        parser.error("--cli and --tui are mutually exclusive")

    lang = detect_startup_lang(args.lang)
    path = Path(args.vault).expanduser() if args.vault else _default_vault_path()

    if args.migrate:
        return _run_migrate_cli(path, lang)

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        ans = input(t("init.create", lang=lang, path=str(path))).strip().lower()
        if ans != t("yes", lang=lang) and ans != "y":
            print(t("err.generic", lang=lang, err="aborted"))
            return 1
        password = _prompt_new_password(lang, getpass.getpass)
        vault = create_vault(path, password, lang=lang)
        print(t("init.created", lang=lang))
        return _post_unlock_interface(vault, args, lang)

    try:
        ver = peek_file_version(path)
    except ValueError as exc:
        print(t("migrate.bad_file", lang=lang, err=exc))
        return 2
    if ver == LEGACY_VERSION:
        print(t("v1.migrate_required", lang=lang, cmd=_cli_command_for(path, "--migrate")))
        return V1_REQUIRED_EXIT_CODE

    vault: Vault | None = None
    for attempt in range(MAX_UNLOCK_ATTEMPTS):
        password = getpass.getpass(t("unlock.prompt", lang=lang))
        try:
            vault = load_vault(path, password)
        except (LegacyVaultError, ValueError):
            vault = None
        if vault is not None:
            break
        print(t("unlock.fail", lang=lang))
    if vault is None:
        return 2

    return _post_unlock_interface(vault, args, lang)
