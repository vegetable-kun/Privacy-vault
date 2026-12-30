"""Terminal IO abstraction (TTY raw mode, hidden input, ANSI styling)."""
from __future__ import annotations

import getpass
import os
import sys

try:  # POSIX-only modules; absent on Windows (falls back to plain readline).
    import termios
    import tty
except ImportError:  # pragma: no cover - exercised on Windows
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]


def _detect_color(force_color: bool | None = None) -> bool:
    """ANSI is enabled only when stdout is a TTY and NO_COLOR is unset (unless forced)."""
    if force_color is not None:
        return force_color
    if os.environ.get("NO_COLOR") is not None:
        return False
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False


class IO:
    ANSI_GOLD = "\033[33;1m"
    ANSI_CYAN = "\033[36;1m"
    ANSI_RESET = "\033[0m"

    def __init__(self, force_color: bool | None = None) -> None:
        self.last_msg: str = ""
        self.color_enabled: bool = _detect_color(force_color)

    def readline(self, prompt: str = "", secret: bool = False) -> str:
        if prompt:
            sys.stdout.write(prompt)
            sys.stdout.flush()
        if secret:
            return getpass.getpass("")
        return sys.stdin.readline().rstrip("\r\n")

    def read_menu_choice(self) -> str:
        """Read one menu selection.

        - 'q' (or 'Q') quits immediately ONLY when the input buffer is empty
          (typing '1q' never quits by accident).
        - Empty Enter returns "" (caller re-prints the menu, does NOT quit).
        - EOF (Ctrl-D or stdin EOF in non-TTY) returns "q" so non-interactive
          pipes terminate cleanly.
        - '\\x03' returns with "\\x03" so the caller can implement a two-strike
          interrupt confirmation flow.
        """
        if termios is None or tty is None:
            return self._read_menu_choice_line()
        try:
            fd = sys.stdin.fileno()
            old = termios.tcgetattr(fd)
        except (termios.error, ValueError, OSError, AttributeError):
            return self._read_menu_choice_line()

        tty.setraw(fd)
        try:
            buf = bytearray()
            while True:
                ch = os.read(fd, 1)
                if ch in (b"q", b"Q"):
                    if not buf:
                        sys.stdout.write("q\r\n")
                        sys.stdout.flush()
                        return "q"
                    sys.stdout.write("\a")
                    sys.stdout.flush()
                    continue
                if ch == b"\x03":
                    sys.stdout.write("^C\r\n")
                    sys.stdout.flush()
                    return "\x03"
                if ch == b"\x04":
                    if not buf:
                        sys.stdout.write("\r\n")
                        sys.stdout.flush()
                        return "q"
                    continue
                if ch in (b"\r", b"\n"):
                    sys.stdout.write("\r\n")
                    sys.stdout.flush()
                    return buf.decode("utf-8", errors="replace").strip()
                if ch in (b"\x7f", b"\b"):
                    if buf:
                        buf.pop()
                        sys.stdout.write("\b \b")
                        sys.stdout.flush()
                    continue
                if ch and 32 <= ch[0] < 127:
                    buf.append(ch[0])
                    sys.stdout.write(chr(ch[0]))
                    sys.stdout.flush()
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)

    @staticmethod
    def _read_menu_choice_line() -> str:
        """Plain line-based fallback (non-TTY, or Windows without termios)."""
        try:
            line = sys.stdin.readline()
        except KeyboardInterrupt:
            return "\x03"
        if line == "":
            return "q"
        return line.strip()

    def println(self, msg: str = "") -> None:
        """Print immediately, once. Never touches last_msg (no surprise gold replay)."""
        sys.stdout.write(msg + "\n")
        sys.stdout.flush()

    def set_status(self, msg: str) -> None:
        """Stage a status message; printed in gold on the next loop iteration."""
        self.last_msg = msg

    def flush_last_highlighted(self) -> None:
        """Print the staged status message once (gold if color enabled), then clear."""
        if self.last_msg:
            if self.color_enabled:
                sys.stdout.write(f"{self.ANSI_GOLD}{self.last_msg}{self.ANSI_RESET}\n")
            else:
                sys.stdout.write(f"{self.last_msg}\n")
            sys.stdout.flush()
            self.last_msg = ""

    def paint_kv(self, key: str, value: str) -> str:
        """Render 'key: value' with key in cyan and value in gold (plain if non-TTY/NO_COLOR)."""
        if not self.color_enabled:
            return f"{key}: {value}"
        return f"{self.ANSI_CYAN}{key}{self.ANSI_RESET}: {self.ANSI_GOLD}{value}{self.ANSI_RESET}"

    def clear_last_msg(self) -> None:
        """Forget any pending staged status message."""
        self.last_msg = ""
