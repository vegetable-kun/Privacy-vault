"""Terminal IO abstraction (TTY raw mode, hidden input, ANSI styling)."""
from __future__ import annotations

import getpass
import os
import sys
import termios
import tty

class IO:
    ANSI_GOLD = "\033[33;1m"
    ANSI_CYAN = "\033[36;1m"
    ANSI_RESET = "\033[0m"

    def __init__(self) -> None:
        self.last_msg: str = ""

    def readline(self, prompt: str = "", secret: bool = False) -> str:
        if prompt:
            sys.stdout.write(prompt)
            sys.stdout.flush()
        if secret:
            return getpass.getpass("")
        return sys.stdin.readline().rstrip("\n")

    def read_menu_choice(self) -> str:
        """Read one menu selection.

        - 'q' (or 'Q') returns immediately with "q" (single-key quit).
        - '\\x03' returns with "\\x03" so the caller can implement a two-strike
          interrupt confirmation flow.
        - '\\x04' returns with "q" (Ctrl-D still quits immediately).
        - Other input still requires Enter to submit.
        """
        fd = sys.stdin.fileno()
        try:
            old = termios.tcgetattr(fd)
        except termios.error:
            return self.readline("")
        tty.setraw(fd)
        try:
            buf = bytearray()
            while True:
                ch = os.read(fd, 1)
                if ch in (b"q", b"Q"):
                    sys.stdout.write("q\r\n")
                    sys.stdout.flush()
                    return "q"
                if ch == b"\x03":
                    sys.stdout.write("^C\r\n")
                    sys.stdout.flush()
                    return "\x03"
                if ch == b"\x04":
                    return "q"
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
                if ch:
                    buf.append(ch[0])
                    sys.stdout.write(ch.decode("utf-8", errors="replace"))
                    sys.stdout.flush()
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)

    def println(self, msg: str = "") -> None:
        print(msg)
        if msg:
            self.last_msg = msg

    def set_status(self, msg: str) -> None:
        """Stage a status message; printed in gold on the next loop iteration.

        Use this for action results ('Entry added.',', 'Language updated', ...) so
        they appear exactly once — highlighted — on the line above the next menu,
        rather than being printed twice (once plain, once highlighted).
        """
        self.last_msg = msg

    def flush_last_highlighted(self) -> None:
        """Print the last non-empty output line in gold, then clear it."""
        if self.last_msg:
            sys.stdout.write(f"{self.ANSI_GOLD}{self.last_msg}{self.ANSI_RESET}\n")
            sys.stdout.flush()
            self.last_msg = ""

    def paint_kv(self, key: str, value: str) -> str:
        """Render 'key: value' with key in cyan and value in gold."""
        return f"{self.ANSI_CYAN}{key}{self.ANSI_RESET}: {self.ANSI_GOLD}{value}{self.ANSI_RESET}"

    def clear_last_msg(self) -> None:
        """Forget any pending 'last message' so it won't be highlighted next loop."""
        self.last_msg = ""
