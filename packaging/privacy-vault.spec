# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: single-file console exe with the full Textual TUI (Windows).

Build (on Windows, from the repo root):
    pyinstaller packaging/privacy-vault.spec --noconfirm

Output: dist/PrivacyVault.exe (console subsystem so the TUI can take over the terminal).
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - SPECPATH is injected by PyInstaller
ICON_PATH = ROOT / "packaging" / "privacy-vault.ico"
VERSION_FILE = ROOT / "packaging" / "version_info.txt"

hiddenimports = (
    collect_submodules("privacy_vault")
    + collect_submodules("textual")
    + collect_submodules("cryptography")
)
datas = collect_data_files("textual")

a = Analysis(
    [str(ROOT / "vault.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "unittest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

# Windows-only version resource (icon works cross-platform).
exe_options = {}
if sys.platform == "win32":
    exe_options["version"] = str(VERSION_FILE)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PrivacyVault",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # TUI needs a real console; do NOT use --windowed / --noconsole
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH),
    **exe_options,
)
