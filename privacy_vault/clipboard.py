"""Clipboard integration.

- Linux / other POSIX: external CLI tools (xclip or xsel) driven through
  subprocess pipes.
- Windows: stdlib-only Win32 clipboard API via ``ctypes`` (CF_UNICODETEXT).

Security invariants (all platforms):
- Secrets are ALWAYS passed via stdin pipes / process memory, never in argv or
  shell strings.
- Auto-clear only clears the clipboard if its current content still matches the
  exact secret we copied (never clobbers something the user copied afterwards).
- Auto-clear runs in a detached child process: on POSIX via
  ``python -m privacy_vault.clipboard --clean``; in a frozen executable via
  ``<exe> --clipboard-clean`` (hidden flag handled by cli.main). The child
  reads the expected bytes from its stdin pipe, sleeps, then compares/clears.
- We never touch the real clipboard in tests; tests mock ``subprocess`` and the
  Win32 API wrappers.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .constants import CLIPBOARD_CLEAR_SECONDS

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Win32 constants
_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002


def _is_windows() -> bool:
    return os.name == "nt"


def _copy_command() -> list[str] | None:
    if shutil.which("xclip"):
        return ["xclip", "-selection", "clipboard"]
    if shutil.which("xsel"):
        return ["xsel", "--clipboard", "--input"]
    return None


def _read_command() -> list[str] | None:
    if shutil.which("xclip"):
        return ["xclip", "-selection", "clipboard", "-o"]
    if shutil.which("xsel"):
        return ["xsel", "--clipboard", "--output"]
    return None


def has_clipboard_tool() -> bool:
    if _is_windows():
        return True
    return _copy_command() is not None and _read_command() is not None


# ---------------------------------------------------------------------------
# Windows Win32 clipboard backend (ctypes only, no third-party dependencies)
# ---------------------------------------------------------------------------


def _win_apis():
    """Load user32/kernel32 with explicit prototypes (64-bit handle safe)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    return ctypes, user32, kernel32


def _win_open_clipboard(user32: Any, retries: int = 10, delay: float = 0.02) -> bool:
    """OpenClipboard can transiently fail if another app holds it; retry shortly."""
    for attempt in range(retries):
        if user32.OpenClipboard(None):
            return True
        if attempt + 1 < retries:
            time.sleep(delay)
    return False


def _win_set_text(text: str) -> bool:
    """Write ``text`` as CF_UNICODETEXT to the Windows clipboard."""
    try:
        ctypes, user32, kernel32 = _win_apis()
    except Exception:
        return False
    data = text.encode("utf-16-le") + b"\x00\x00"
    if not _win_open_clipboard(user32):
        return False
    owned: Any = None
    try:
        owned = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(data))
        if not owned:
            return False
        ptr = kernel32.GlobalLock(owned)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(owned)
        if not user32.EmptyClipboard():
            return False
        if not user32.SetClipboardData(_CF_UNICODETEXT, owned):
            return False
        owned = None  # memory ownership transferred to the system
        return True
    finally:
        if owned:
            kernel32.GlobalFree(owned)
        user32.CloseClipboard()


def _win_get_text() -> bytes | None:
    """Read CF_UNICODETEXT from the Windows clipboard as UTF-8 bytes."""
    try:
        ctypes, user32, kernel32 = _win_apis()
    except Exception:
        return None
    if not _win_open_clipboard(user32):
        return None
    try:
        if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
            return None
        handle = user32.GetClipboardData(_CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            text = ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
        return text.encode("utf-8")
    finally:
        user32.CloseClipboard()


# ---------------------------------------------------------------------------
# Public API (shared by POSIX + Windows)
# ---------------------------------------------------------------------------


def copy_secret(secret: bytes, timeout: float = 5.0) -> bool:
    """Copy `secret` to clipboard. Returns True on success."""
    if _is_windows():
        if not secret:
            return False
        return _win_set_text(secret.decode("utf-8", errors="replace"))
    cmd = _copy_command()
    if cmd is None or not secret:
        return False
    try:
        subprocess.run(
            cmd,
            input=secret,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=True,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def read_clipboard(timeout: float = 5.0) -> bytes | None:
    if _is_windows():
        return _win_get_text()
    cmd = _read_command()
    if cmd is None:
        return None
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=True,
        )
        return proc.stdout
    except (OSError, subprocess.SubprocessError):
        return None


def clear_clipboard_if_unchanged(expected: bytes) -> bool:
    """Overwrite clipboard with empty string ONLY if it equals `expected`."""
    if _is_windows():
        current = _win_get_text()
        if current is not None and current == expected:
            return _win_set_text("")
        return False
    current = read_clipboard()
    if current is not None and current == expected:
        cmd = _copy_command()
        if cmd is None:
            return False
        try:
            subprocess.run(
                cmd,
                input=b"",
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
                check=True,
            )
            return True
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def _cleaner_command(seconds: float) -> list[str]:
    """Command line used to spawn the detached clearing helper."""
    if getattr(sys, "frozen", False):
        # Frozen exe (PyInstaller onefile): re-launch the same exe with the
        # hidden `--clipboard-clean` flag handled early in cli.main().
        return [sys.executable, "--clipboard-clean", str(seconds)]
    return [sys.executable, "-m", "privacy_vault.clipboard", "--clean", str(seconds)]


def schedule_clipboard_clear(
    expected: bytes,
    seconds: float = CLIPBOARD_CLEAR_SECONDS,
) -> bool:
    """Launch detached cleaner process, feed `expected` via its stdin, return immediately."""
    if not expected:
        return False
    frozen = bool(getattr(sys, "frozen", False))
    env = dict(os.environ)
    if not frozen:
        env["PYTHONPATH"] = str(PROJECT_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    popen_kwargs: dict[str, Any] = {}
    if _is_windows():
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            _cleaner_command(seconds),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=None if frozen else str(PROJECT_ROOT),
            env=env,
            **popen_kwargs,
        )
        try:
            assert proc.stdin is not None
            proc.stdin.write(expected)
            proc.stdin.flush()
        finally:
            if proc.stdin is not None:
                proc.stdin.close()
        return True
    except (OSError, subprocess.SubprocessError, BrokenPipeError, ValueError):
        return False


def run_cleaner(seconds: float, expected: bytes) -> bool:
    time.sleep(max(0.0, seconds))
    if not expected:
        return False
    return clear_clipboard_if_unchanged(expected)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="privacy_vault.clipboard")
    parser.add_argument("--clean", type=float, metavar="SECONDS", help="Sleep then clear clipboard if unchanged")
    args = parser.parse_args(argv)
    if args.clean is None:
        parser.error("only --clean SECONDS is supported")
    expected = sys.stdin.buffer.read()
    return 0 if run_cleaner(args.clean, expected) else 1


if __name__ == "__main__":
    raise SystemExit(_main())
