#!/usr/bin/env python3
"""Entry point for the local encrypted credential manager.

Run via the project virtualenv, e.g.:
    .venv/bin/python vault.py --vault ./.vault

Also re-exports the package API for backward-compatible `import vault as v`.
"""
from __future__ import annotations

import sys

try:
    from privacy_vault import cli as _cli
    from privacy_vault import commands as _commands
    from privacy_vault import crypto as _crypto
    from privacy_vault import i18n as _i18n
    from privacy_vault import importers as _importers
    from privacy_vault import io as _io_mod
    from privacy_vault import legacy_v1 as _legacy_v1
    from privacy_vault import migration as _migration
    from privacy_vault import passwords as _passwords
    from privacy_vault import clipboard as _clipboard
    from privacy_vault import storage as _storage
    from privacy_vault.cli import main, run_repl
except ImportError as _exc:
    if __name__ == "__main__" and "cryptography" in (_exc.name or ""):
        sys.stderr.write(
            "缺少依赖 cryptography（本程序基于 OpenSSL 的 AES-GCM 与 Scrypt）。\n"
            "请在项目目录执行：\n"
            "  /usr/bin/python3 -m venv .venv\n"
            "  .venv/bin/python -m pip install -r requirements.txt\n"
            "然后用 .venv/bin/python vault.py ... 启动。\n\n"
            "Missing dependency 'cryptography'. Create .venv with Python 3.10+, "
            "install requirements.txt into it, and run with .venv/bin/python.\n"
        )
        raise SystemExit(1) from None
    raise

for _mod in (_cli, _commands, _crypto, _i18n, _importers, _io_mod, _legacy_v1, _migration, _passwords, _clipboard, _storage):
    for _name in dir(_mod):
        if not _name.startswith("__") and _name not in globals():
            globals()[_name] = getattr(_mod, _name)
del _mod, _name

if __name__ == "__main__":
    sys.exit(main())
