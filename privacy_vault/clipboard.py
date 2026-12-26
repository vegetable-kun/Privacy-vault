"""Clipboard integration using external CLI tools (xclip or xsel).

Security invariants:
- Secrets are ALWAYS passed via stdin pipes, never in argv or shell strings.
- Auto-clear only clears the clipboard if its current content still matches the
  exact secret we copied (never clobbers something the user copied afterwards).
- Auto-clear runs in a detached child process (`python -m privacy_vault.clipboard --clean`)
  that reads the expected bytes from its stdin pipe, sleeps, then compares and clears.
- We never touch the real clipboard in tests; tests mock `subprocess`.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .constants import CLIPBOARD_CLEAR_SECONDS

PROJECT_ROOT = Path(__file__).resolve().parent.parent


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
    return _copy_command() is not None and _read_command() is not None


def copy_secret(secret: bytes, timeout: float = 5.0) -> bool:
    """Copy `secret` to clipboard via stdin. Returns True on success."""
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


def schedule_clipboard_clear(
    expected: bytes,
    seconds: float = CLIPBOARD_CLEAR_SECONDS,
) -> bool:
    """Launch detached cleaner process, feed `expected` via its stdin, return immediately."""
    if not expected:
        return False
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "privacy_vault.clipboard", "--clean", str(seconds)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            cwd=str(PROJECT_ROOT),
            env=env,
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
