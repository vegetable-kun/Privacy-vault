"""Standard / Vim keymap definitions, hints and non-secret UI keymap preference.

Only the selected keymap name is stored in `~/.config/privacy-vault/ui.json`
(or `$XDG_CONFIG_HOME/privacy-vault/ui.json`), mode 0600, outside the repo and
never touching vault files.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from ..i18n import t
from ..storage import atomic_write

KEYMAP_STANDARD = "standard"
KEYMAP_VIM = "vim"
VALID_KEYMAPS = (KEYMAP_STANDARD, KEYMAP_VIM)


def keymap_config_path() -> Path:
    xdg = (os.environ.get("XDG_CONFIG_HOME") or "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return base / "privacy-vault" / "ui.json"


def load_keymap_pref(cli_override: str | None = None) -> str:
    if cli_override in VALID_KEYMAPS:
        return str(cli_override)
    path = keymap_config_path()
    try:
        if path.exists():
            obj = json.loads(path.read_text("utf-8"))
            if isinstance(obj, dict) and obj.get("keymap") in VALID_KEYMAPS:
                return str(obj["keymap"])
    except (OSError, ValueError):
        pass
    return KEYMAP_STANDARD


def save_keymap_pref(mode: str) -> None:
    if mode not in VALID_KEYMAPS:
        return
    try:
        atomic_write(keymap_config_path(), json.dumps({"keymap": mode}).encode("utf-8"))
    except OSError:
        # Keymap memory is a convenience; never fail UI because config dir is read-only.
        pass


@dataclass(frozen=True)
class ShortcutInfo:
    action: str
    phase: int
    key_std: str
    key_vim: str
    label_key: str
    desc_key: str


# Ordered table used for the bottom hint bar (curated subset) and `?` help modal.
SHORTCUTS: tuple[ShortcutInfo, ...] = (
    ShortcutInfo("focus", 2, "Tab", "Tab, h/l", "tui.sc.focus", "tui.scd.focus"),
    ShortcutInfo("move", 2, "↑/↓", "j/k", "tui.sc.move", "tui.scd.move"),
    ShortcutInfo("jump", 2, "Home/End", "gg, G", "tui.sc.jump", "tui.scd.jump"),
    ShortcutInfo("search", 2, "/", "/", "tui.sc.search", "tui.scd.search"),
    ShortcutInfo("scope", 2, "Ctrl+F", "Ctrl+F", "tui.sc.scope", "tui.scd.scope"),
    ShortcutInfo("reveal", 2, "Space", "Space", "tui.sc.reveal", "tui.scd.reveal"),
    ShortcutInfo("copy_pwd", 2, "c", "y, c", "tui.sc.copy_pwd", "tui.scd.copy_pwd"),
    ShortcutInfo("copy_field", 2, "Shift+C", "Y, C", "tui.sc.copy_field", "tui.scd.copy_field"),
    ShortcutInfo("details", 2, "v", "v", "tui.sc.details", "tui.scd.details"),
    ShortcutInfo("plat_picker", 2, "p", "p", "tui.sc.plat_picker", "tui.scd.plat_picker"),
    ShortcutInfo("add", 3, "a", "a", "tui.sc.add", "tui.scd.add"),
    ShortcutInfo("edit", 3, "e, Enter", "i, e", "tui.sc.edit", "tui.scd.edit"),
    ShortcutInfo("delete", 3, "d", "dd", "tui.sc.delete", "tui.scd.delete"),
    ShortcutInfo("plat_manage", 3, "m", "m", "tui.sc.plat_manage", "tui.scd.plat_manage"),
    ShortcutInfo("gen", 3, "F2", "F2", "tui.sc.gen", "tui.scd.gen"),
    ShortcutInfo("pwd_vis", 3, "F3", "F3", "tui.sc.pwd_vis", "tui.scd.pwd_vis"),
    ShortcutInfo("master", 3, "F4", "F4", "tui.sc.master", "tui.scd.master"),
    ShortcutInfo("lock", 3, "F9", "F9", "tui.sc.lock", "tui.scd.lock"),
    ShortcutInfo("import", 4, "F5", "F5", "tui.sc.import", "tui.scd.import"),
    ShortcutInfo("export", 4, "F6", "F6", "tui.sc.export", "tui.scd.export"),
    ShortcutInfo("lang", 2, "F7", "F7", "tui.sc.lang", "tui.scd.lang"),
    ShortcutInfo("keymap", 2, "F8", "F8", "tui.sc.keymap", "tui.scd.keymap"),
    ShortcutInfo("help", 2, "?", "?", "tui.sc.help", "tui.scd.help"),
    ShortcutInfo("palette", 2, "Ctrl+P", "Ctrl+P", "tui.sc.palette", "tui.scd.palette"),
    ShortcutInfo("quit", 2, "q, Ctrl+Q", "q, Ctrl+Q", "tui.sc.quit", "tui.scd.quit"),
)

_FOOTER_ACTIONS = (
    "focus", "search", "reveal", "copy_pwd", "add", "edit", "import", "export", "keymap", "help",
)


def mode_badge(mode: str, lang: str) -> str:
    return t("tui.km.standard_short", lang=lang) if mode == KEYMAP_STANDARD else t("tui.km.vim_short", lang=lang)


def footer_hints(mode: str, lang: str, phase: int) -> str:
    parts: list[str] = []
    for sc in SHORTCUTS:
        if sc.action not in _FOOTER_ACTIONS or sc.phase > phase:
            continue
        key = sc.key_std if mode == KEYMAP_STANDARD else sc.key_vim
        short_key = key.split(",")[0].strip()
        label = t(sc.label_key, lang=lang)
        parts.append(f"[{short_key}]{label}")
    return "  ".join(parts)


def help_lines(mode: str, lang: str, phase: int) -> list[str]:
    lines: list[str] = []
    for sc in SHORTCUTS:
        if sc.phase > phase:
            continue
        key = sc.key_std if mode == KEYMAP_STANDARD else sc.key_vim
        lines.append(f"  {key:<18} {t(sc.desc_key, lang=lang)}")
    return lines
