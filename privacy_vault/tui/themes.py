"""Built-in Textual color themes exposed by the Privacy Vault TUI.

All 21 themes shipped with Textual (``textual.theme.BUILTIN_THEMES``) are
available.  ``textual-dark`` stays the default so upgrading does not change
the historical look of the TUI.

The selected theme name is a non-secret UI preference persisted in ``ui.json``
(see :mod:`privacy_vault.tui.prefs`), next to the keymap preference.
"""
from __future__ import annotations

from textual.theme import BUILTIN_THEMES

from .prefs import load_ui_prefs, set_ui_pref

DEFAULT_THEME = "textual-dark"
THEME_PREF_KEY = "theme"


def available_themes() -> list[str]:
    """Return all selectable theme names in display/cycle order.

    ``textual-dark`` first, then ``textual-light``, then the remaining
    non-ANSI themes alphabetically, and finally the two terminal-palette
    themes (``ansi-dark`` / ``ansi-light``) whose look depends on the terminal.
    """
    preferred = [DEFAULT_THEME, "textual-light"]
    names = list(BUILTIN_THEMES.keys())
    ordered = [n for n in preferred if n in BUILTIN_THEMES]
    ordered.extend(sorted(n for n in names if n not in ordered and not n.startswith("ansi-")))
    ordered.extend(sorted(n for n in names if n not in ordered and n.startswith("ansi-")))
    return ordered


THEME_ORDER: tuple[str, ...] = tuple(available_themes())


def is_valid_theme(name: str | None) -> bool:
    return isinstance(name, str) and name in BUILTIN_THEMES


def load_theme_pref(cli_override: str | None = None) -> str:
    """Resolve the startup theme: valid CLI override > ui.json > default."""
    if is_valid_theme(cli_override):
        return str(cli_override)
    pref = load_ui_prefs().get(THEME_PREF_KEY)
    if is_valid_theme(pref):
        return str(pref)
    return DEFAULT_THEME


def save_theme_pref(name: str) -> None:
    """Persist a valid theme name to ui.json (other preferences preserved)."""
    if is_valid_theme(name):
        set_ui_pref(THEME_PREF_KEY, name)


def next_theme(current: str) -> str:
    """Return the next theme in cycle order (wraps; unknown -> default)."""
    try:
        idx = THEME_ORDER.index(current)
    except ValueError:
        return DEFAULT_THEME
    return THEME_ORDER[(idx + 1) % len(THEME_ORDER)]
