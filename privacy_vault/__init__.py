"""Privacy Vault: local encrypted credential manager (v2 format)."""
from __future__ import annotations

from .cli import main, run_repl
from .constants import MIN_MASTER_LEN, SCRYPT_N
from .io import IO
from .passwords import generate_password
from .storage import Vault, create_vault, load_vault, save_vault

__all__ = [
    "IO",
    "MIN_MASTER_LEN",
    "SCRYPT_N",
    "Vault",
    "create_vault",
    "generate_password",
    "load_vault",
    "main",
    "run_repl",
    "save_vault",
]
