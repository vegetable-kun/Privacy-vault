"""Manual lock screen overlay (F9) with password gate and 3-attempt exit."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Button, Input, Static

from .. import service
from ..constants import MAX_UNLOCK_ATTEMPTS
from ..i18n import t
from .widgets import PlainLabel, PlainStatic


class LockScreen(Screen):
    """Opaque lock overlay: Esc / q / Ctrl+C cannot dismiss it; Ctrl+Q quits app.

    Password verification runs Scrypt + jitter sleep inside `asyncio.to_thread`.
    """

    def __init__(self) -> None:
        super().__init__()
        self._attempts = 0
        self._busy = False

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        with Vertical(classes="lock-box"):
            yield PlainStatic(t("tui.lock.title", lang=lang), classes="modal-title")
            yield PlainStatic(t("tui.lock.subtitle", lang=lang), classes="modal-body")
            yield Input(placeholder=t("tui.lock.input_ph", lang=lang), password=True, id="lock-input")
            yield PlainStatic("", id="lock-error", classes="modal-error")
            yield Button(t("tui.lock.unlock_btn", lang=lang), id="btn-lock-unlock", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#lock-input", Input).focus()

    def handle_ctrl_c(self) -> None:
        """Ctrl+C intentionally does nothing while locked."""
        return

    def on_key(self, event: Any) -> None:
        if event.key in ("escape", "f9"):
            event.stop()
            event.prevent_default()
            return

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-lock-unlock":
            event.stop()
            self._submit()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "lock-input":
            event.stop()
            self._submit()

    def _submit(self) -> None:
        if self._busy or self.app.locked is False:  # type: ignore[attr-defined]
            return
        pwd = self.query_one("#lock-input", Input).value
        self._busy = True
        self.query_one("#lock-input", Input).disabled = True
        self.query_one("#btn-lock-unlock", Button).disabled = True
        self.query_one("#lock-error", Static).update("")
        asyncio.create_task(self._verify_async(pwd))

    async def _verify_async(self, pwd: str) -> None:
        vault_app = self.app
        lang = vault_app.vault.lang  # type: ignore[attr-defined]
        sleep_fn = vault_app.sleep_fn or time.sleep  # type: ignore[attr-defined]
        try:
            ok = await asyncio.to_thread(
                service.verify_lock_password, vault_app.vault, pwd, sleep_fn=sleep_fn  # type: ignore[attr-defined]
            )
        except Exception:
            ok = False

        if not self.is_mounted or not vault_app.is_running:
            return

        if ok:
            vault_app.locked = False  # type: ignore[attr-defined]
            self.app.pop_screen()
            ms = vault_app.main_screen  # type: ignore[attr-defined]
            if ms is not None:
                ms.refresh_all()
            vault_app.set_status(t("tui.lock.unlocked_ok", lang=lang), "success")  # type: ignore[attr-defined]
            return

        self._attempts += 1
        remaining = MAX_UNLOCK_ATTEMPTS - self._attempts
        if remaining <= 0:
            vault_app.exit_notice = t("tui.lock.fail_exit", lang=lang)  # type: ignore[attr-defined]
            vault_app.exit_clean(2)  # type: ignore[attr-defined]
            return

        self._busy = False
        inp = self.query_one("#lock-input", Input)
        inp.disabled = False
        inp.value = ""
        btn = self.query_one("#btn-lock-unlock", Button)
        btn.disabled = False
        self.query_one("#lock-error", Static).update(t("tui.lock.wrong_pass", lang=lang, left=remaining))
        inp.focus()
