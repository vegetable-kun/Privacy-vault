"""Non-secret UI preferences persisted in ``ui.json`` (keymap, color theme).

Location:
- If ``XDG_CONFIG_HOME`` is set: ``$XDG_CONFIG_HOME/privacy-vault/ui.json``
  (works on every platform and keeps tests isolated).
- Else on Windows: ``%APPDATA%/privacy-vault/ui.json`` (fallback
  ``~/AppData/Roaming/privacy-vault/ui.json``).
- Else: ``~/.config/privacy-vault/ui.json``.

The file only stores non-secret UI choices; it is written atomically and
never contains passwords or keys. Write failures are ignored so a read-only
config directory never breaks the UI.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..storage import atomic_write

UI_CONFIG_DIRNAME = "privacy-vault"
UI_CONFIG_FILENAME = "ui.json"


def _is_windows() -> bool:
    return os.name == "nt"


def ui_config_path() -> Path:
    xdg = (os.environ.get("XDG_CONFIG_HOME") or "").strip()
    if xdg:
        base = Path(xdg).expanduser()
    elif _is_windows():
        appdata = (os.environ.get("APPDATA") or "").strip()
        base = Path(appdata).expanduser() if appdata else (Path.home() / "AppData" / "Roaming")
    else:
        base = Path.home() / ".config"
    return base / UI_CONFIG_DIRNAME / UI_CONFIG_FILENAME


def load_ui_prefs() -> dict[str, Any]:
    """Return the parsed ui.json mapping, or ``{}`` if missing/invalid."""
    path = ui_config_path()
    try:
        if path.exists():
            obj = json.loads(path.read_text("utf-8"))
            if isinstance(obj, dict):
                return obj
    except (OSError, ValueError):
        pass
    return {}


def set_ui_pref(key: str, value: str) -> None:
    """Merge ``{key: value}`` into ui.json and persist atomically.

    Existing unrelated preference keys (e.g. keymap while saving theme) are
    preserved. Errors are swallowed: UI preferences are a convenience.
    """
    prefs = load_ui_prefs()
    prefs[str(key)] = str(value)
    try:
        atomic_write(
            ui_config_path(),
            json.dumps(prefs, ensure_ascii=False, sort_keys=True).encode("utf-8"),
        )
    except OSError:
        pass
