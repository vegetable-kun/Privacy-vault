"""Password generator (stdlib `secrets` only) and interactive generator flow."""
from __future__ import annotations

import secrets
import string
from typing import Callable

from .i18n import t

GEN_MIN_LEN = 8
GEN_MAX_LEN = 128
GEN_DEFAULT_LEN = 20

_LOW = string.ascii_lowercase
_UP = string.ascii_uppercase
_DIGITS = string.digits
_SYMBOLS = string.punctuation

# Category pools per mode; one character from each pool is guaranteed.
_MODE_POOLS: dict[str, tuple[str, ...]] = {
    "1": (_LOW, _UP, _DIGITS, _SYMBOLS),  # letters + digits + symbols
    "2": (_LOW, _UP, _DIGITS),            # letters + digits only
    "3": (_LOW, _UP),                     # letters only
}


def generate_password(length: int = GEN_DEFAULT_LEN, mode: str = "1") -> str:
    """Generate a cryptographically random password with guaranteed categories."""
    if mode not in _MODE_POOLS:
        raise ValueError(f"unsupported password mode: {mode!r}")
    if isinstance(length, bool) or not isinstance(length, int) or not (GEN_MIN_LEN <= length <= GEN_MAX_LEN):
        raise ValueError(f"length must be an integer in {GEN_MIN_LEN}..{GEN_MAX_LEN}")
    pools = _MODE_POOLS[mode]
    alphabet = "".join(pools)
    chars = [secrets.choice(pool) for pool in pools]
    chars.extend(secrets.choice(alphabet) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def _run_generator_subflow(
    read_line: Callable[[str], str],
    print_line: Callable[[str], None],
    lang: str,
) -> str | None:
    """Interactive settings + candidate loop.

    Returns accepted password on 'y', or None when user wants manual entry.
    'r' regenerates immediately with the same length and mode.
    """
    while True:  # settings loop
        len_raw = read_line(
            t("gen.length_q", lang=lang, default=GEN_DEFAULT_LEN, min=GEN_MIN_LEN, max=GEN_MAX_LEN)
        ).strip()
        if len_raw == "":
            length = GEN_DEFAULT_LEN
        elif len_raw.isdigit() and GEN_MIN_LEN <= int(len_raw) <= GEN_MAX_LEN:
            length = int(len_raw)
        else:
            print_line(t("gen.bad_length", lang=lang, min=GEN_MIN_LEN, max=GEN_MAX_LEN))
            continue

        while True:
            mode = read_line(t("gen.mode_q", lang=lang)).strip() or "1"
            if mode in ("1", "2", "3"):
                break
            print_line(t("gen.bad_mode", lang=lang))

        while True:  # candidate loop for these settings
            candidate = generate_password(length, mode)
            print_line(t("gen.candidate", lang=lang, pwd=candidate))
            action = read_line(t("gen.action_q", lang=lang)).strip().lower()
            if action in ("y", "yes"):
                return candidate
            if action == "r":
                continue  # new candidate, same length & mode
            return None   # any other input -> back to manual password entry


def ask_password_with_generator(
    *,
    read_secret: Callable[[str], str],
    read_line: Callable[[str], str],
    print_line: Callable[[str], None],
    lang: str,
    prompt: str,
) -> tuple[str, bool]:
    """Prompt for a password; returns (password, was_generated_via_gen).

    Typing `gen` launches the generator; pressing any non-`y`/`r` key in the
    generator returns to this manual password prompt.
    """
    while True:
        raw = read_secret(prompt)
        if raw.strip().lower() != "gen":
            return raw, False
        candidate = _run_generator_subflow(read_line, print_line, lang)
        if candidate is not None:
            return candidate, True
        print_line(t("gen.back_manual", lang=lang))
