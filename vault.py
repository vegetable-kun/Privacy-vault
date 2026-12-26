#!/usr/bin/env python3
"""Entry point for the local encrypted credential manager.

Run directly: `python3 vault.py [--vault PATH]`.
This file also re-exports the package API for backward compatibility with
existing imports (`import vault as v`).
"""
from __future__ import annotations

import sys

from privacy_vault import cli as _cli
from privacy_vault import commands as _commands
from privacy_vault import crypto as _crypto
from privacy_vault import i18n as _i18n
from privacy_vault import importers as _importers
from privacy_vault import io as _io_mod
from privacy_vault import storage as _storage
from privacy_vault.cli import main, run_repl

for _mod in (_cli, _commands, _crypto, _i18n, _importers, _io_mod, _storage):
    for _name in dir(_mod):
        if not _name.startswith("__") and _name not in globals():
            globals()[_name] = getattr(_mod, _name)
del _mod, _name

if __name__ == "__main__":
    sys.exit(main())
