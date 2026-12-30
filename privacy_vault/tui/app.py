"""Textual App shell, persistence session bridge, timers and run_tui entry."""
from __future__ import annotations

import time
from typing import Any, Callable

from textual.app import App
from textual.binding import Binding
from textual.screen import ModalScreen, Screen

from .. import clipboard, service
from ..constants import CLIPBOARD_CLEAR_SECONDS
from ..i18n import t
from ..storage import Vault
from .keymaps import (
    KEYMAP_STANDARD,
    KEYMAP_VIM,
    VALID_KEYMAPS,
    load_keymap_pref,
    mode_badge,
    save_keymap_pref,
)
from .main_screen import MainScreen
from .theme import TUI_CSS
from .themes import (
    DEFAULT_THEME,
    is_valid_theme,
    load_theme_pref,
    next_theme,
    save_theme_pref,
)

UI_PHASE = 4


class VaultApp(App):
    CSS = TUI_CSS
    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [
        Binding("ctrl+q", "app_quit_clean", priority=True, show=False),
        Binding("ctrl+c", "ctrl_c_handler", priority=True, show=False),
        Binding("f8", "f8_toggle_keymap", priority=True, show=False),
        Binding("ctrl+p", "ctrl_p_palette", priority=True, show=False),
        Binding("f4", "f4_master", priority=True, show=False),
        Binding("f9", "f9_lock", priority=True, show=False),
        Binding("f10", "f10_cycle_theme", priority=True, show=False),
        Binding("f5", "f5_import", priority=True, show=False),
        Binding("f6", "f6_export", priority=True, show=False),
    ]

    def __init__(
        self,
        vault: Vault,
        *,
        keymap_mode: str = KEYMAP_STANDARD,
        persist_keymap: bool = True,
        sleep_fn: Callable[[float], None] | None = None,
        theme: str | None = None,
        persist_theme: bool = True,
    ) -> None:
        super().__init__()
        self.vault = vault
        self.session = service.VaultSession(vault)
        self.keymap_mode = keymap_mode if keymap_mode in VALID_KEYMAPS else KEYMAP_STANDARD
        self.persist_keymap = persist_keymap
        self.persist_theme = persist_theme
        # Resolved at mount time (App.theme is a reactive attribute; set it in on_mount).
        self._initial_theme = theme if is_valid_theme(theme) else load_theme_pref(None)
        self.sleep_fn = sleep_fn
        self.ui_phase = UI_PHASE
        self.status_msg = ""
        self.status_kind = "info"
        self._status_gen = 0
        self.last_saved_at = ""
        self.clip_remaining = 0
        self.external_flag = False
        self.locked = False
        self.exit_notice = ""

    @property
    def main_screen(self) -> MainScreen | None:
        for s in reversed(self.screen_stack):
            if isinstance(s, MainScreen):
                return s
        return None

    @property
    def is_main_active(self) -> bool:
        return isinstance(self.screen, MainScreen) and not self.locked

    def compose(self):
        yield from ()

    def on_mount(self) -> None:
        # Built-in Textual themes are registered by App.__init__; apply before the screen mounts.
        self.theme = self._initial_theme
        self.push_screen(MainScreen())
        self.set_interval(1.0, self._tick_second)
        self.set_interval(5.0, self._poll_external)

    # ------------------------------------------------------------- timers

    def _tick_second(self) -> None:
        if self.clip_remaining > 0:
            self.clip_remaining -= 1
            ms = self.main_screen
            if ms is not None:
                ms.render_statusbar()

    def _poll_external(self) -> None:
        try:
            flag = self.session.external_modified()
        except Exception:
            return
        if flag != self.external_flag:
            self.external_flag = flag
            ms = self.main_screen
            if ms is not None:
                ms.render_statusbar()

    # ------------------------------------------------------------- global actions

    def exit_clean(self, code: int = 0) -> None:
        self.exit(result=int(code), return_code=int(code))

    def action_app_quit_clean(self) -> None:
        self.exit_clean(0)

    def action_ctrl_c_handler(self) -> None:
        top = self.screen
        if isinstance(top, MainScreen):
            top.handle_escape_or_cancel()
            return
        handler = getattr(top, "handle_ctrl_c", None)
        if callable(handler):
            handler()
            return
        if isinstance(top, ModalScreen):
            res = top.escape_result() if hasattr(top, "escape_result") else None
            top.dismiss(res)

    def action_f8_toggle_keymap(self) -> None:
        self.toggle_keymap()

    def action_f10_cycle_theme(self) -> None:
        if not self.is_main_active:
            return
        self.cycle_theme()

    def action_ctrl_p_palette(self) -> None:
        if not self.is_main_active:
            return
        from .modals import CommandPaletteModal
        self.show_modal(CommandPaletteModal(), callback=self._after_palette)

    def action_f4_master(self) -> None:
        if self.is_main_active and self.main_screen is not None:
            self.main_screen.open_change_master()

    def action_f9_lock(self) -> None:
        self.lock_vault()

    def action_f5_import(self) -> None:
        if self.is_main_active and self.main_screen is not None:
            self.main_screen.open_import_wizard()

    def action_f6_export(self) -> None:
        if self.is_main_active and self.main_screen is not None:
            self.main_screen.open_export_dialog()

    def lock_vault(self) -> None:
        if self.locked or not self.is_main_active:
            return
        from textual.widgets import Input
        from .lock import LockScreen

        ms = self.main_screen
        if ms is not None:
            ms.remask_all()
            ms._clear_pending_seq()
            try:
                ms.query_one("#search-input", Input).value = ""
            except Exception:
                pass
        self.locked = True
        self.push_screen(LockScreen())

    def _after_palette(self, cmd_id: Any) -> None:
        if cmd_id:
            self.run_palette_command(str(cmd_id))

    # ------------------------------------------------------------- helpers

    def show_modal(self, modal: Screen, callback: Callable[[Any], None] | None = None) -> None:
        ms = self.main_screen
        if ms is not None:
            ms.remask_all()
            ms._clear_pending_seq()

        cb: Any = None
        if callback is not None:
            cb = lambda res: self.call_after_refresh(lambda: callback(res))
        self.push_screen(modal, cb)

    def set_status(self, msg: str, kind: str = "info") -> None:
        self.status_msg = msg
        self.status_kind = kind if kind in ("info", "success", "warn", "error") else "info"
        self._status_gen += 1
        gen = self._status_gen
        ms = self.main_screen
        if ms is not None:
            ms.render_statusbar()
        if kind in ("success", "info"):
            self.set_timer(8.0, lambda: self._expire_status(gen))

    def _expire_status(self, gen: int) -> None:
        if gen == self._status_gen:
            self.status_msg = ""
            self.status_kind = "info"
            ms = self.main_screen
            if ms is not None:
                ms.render_statusbar()

    def run_session_write(
        self,
        mutator: Callable[[Vault], Any],
        *,
        force: bool = False,
        on_success: Callable[[Any], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> bool:
        lang = self.vault.lang
        try:
            result = self.session.run_write(mutator, force=force)
        except service.ServiceError as exc:
            if exc.code == "service.external_modified":
                from .modals import ExternalConflictModal

                def _choice(ch: Any) -> None:
                    if ch == "reload":
                        self._reload_after_conflict()
                    elif ch == "overwrite":
                        self.run_session_write(
                            mutator, force=True, on_success=on_success,
                            on_cancel=on_cancel, on_error=on_error,
                        )
                    elif on_cancel is not None:
                        on_cancel()

                self.show_modal(ExternalConflictModal(), callback=_choice)
                return False
            msg = exc.message(lang)
            self.set_status(msg, "error")
            if on_error is not None:
                on_error(msg)
            return False
        except Exception as exc:
            msg = t("save.fail", lang=lang, err=str(exc))
            self.set_status(msg, "error")
            if on_error is not None:
                on_error(msg)
            return False

        self.last_saved_at = time.strftime("%H:%M:%S")
        self.external_flag = False
        self.set_status(t("tui.saved_at", lang=lang, ts=self.last_saved_at), "success")
        if on_success is not None:
            on_success(result)
        elif self.main_screen is not None:
            self.main_screen.refresh_all()
        return True

    def _reload_after_conflict(self) -> None:
        lang = self.vault.lang
        try:
            self.session.reload_from_disk()
        except service.ServiceError as exc:
            self.exit_notice = exc.message(lang)
            self.exit_clean(2)
            return
        self.external_flag = False
        ms = self.main_screen
        if ms is not None:
            ms.refresh_all()
        self.set_status(t("tui.reloaded_ok", lang=lang), "success")

    # ------------------------------------------------------------- clipboard

    def copy_password_for_entry(self, entry: dict[str, Any] | None) -> bool:
        lang = self.vault.lang
        pwd = str((entry or {}).get("password", "") or "")
        if not pwd:
            self.set_status(t("get.empty_password", lang=lang), "warn")
            return False
        secret_bytes = pwd.encode("utf-8")
        if not clipboard.copy_secret(secret_bytes):
            self.set_status(t("get.clipboard_fail", lang=lang), "error")
            return False
        scheduled = clipboard.schedule_clipboard_clear(secret_bytes, CLIPBOARD_CLEAR_SECONDS)
        if scheduled:
            self.clip_remaining = int(CLIPBOARD_CLEAR_SECONDS)
            self.set_status(
                t("get.copied", lang=lang, n=int(CLIPBOARD_CLEAR_SECONDS)), "success"
            )
        else:
            self.set_status(t("get.copied_no_cleaner", lang=lang), "warn")
        return True

    def copy_field_value(self, value: str, label: str) -> bool:
        lang = self.vault.lang
        val = value or ""
        if not val:
            self.set_status(t("tui.empty_field_copy", lang=lang), "warn")
            return False
        secret_bytes = val.encode("utf-8")
        if not clipboard.copy_secret(secret_bytes):
            self.set_status(t("get.clipboard_fail", lang=lang), "error")
            return False
        scheduled = clipboard.schedule_clipboard_clear(secret_bytes, CLIPBOARD_CLEAR_SECONDS)
        if scheduled:
            self.clip_remaining = int(CLIPBOARD_CLEAR_SECONDS)
            self.set_status(t("tui.field_copied", lang=lang, label=label, n=int(CLIPBOARD_CLEAR_SECONDS)), "success")
        else:
            self.set_status(t("get.copied_no_cleaner", lang=lang), "warn")
        return True

    # ------------------------------------------------------------- language & keymap

    def toggle_language(self) -> None:
        def _ok(_r: Any) -> None:
            ms = self.main_screen
            if ms is not None:
                ms.refresh_all(preserve_selection=True)
            self.set_status(t("tui.lang_switched", lang=self.vault.lang), "success")

        self.run_session_write(lambda v: service.toggle_language(v), on_success=_ok)

    def toggle_keymap(self) -> None:
        self.keymap_mode = KEYMAP_VIM if self.keymap_mode == KEYMAP_STANDARD else KEYMAP_STANDARD
        if self.persist_keymap:
            save_keymap_pref(self.keymap_mode)
        ms = self.main_screen
        if ms is not None:
            ms.refresh_chrome()
        self.set_status(
            t("tui.keymap_changed", lang=self.vault.lang, mode=mode_badge(self.keymap_mode, self.vault.lang)),
            "info",
        )

    # ------------------------------------------------------------- color theme

    def preview_theme(self, name: str) -> bool:
        """Apply a theme live without persisting (used by the picker preview)."""
        if not is_valid_theme(name):
            return False
        self.theme = str(name)
        return True

    def apply_theme(self, name: str, *, persist: bool = True) -> bool:
        """Apply a theme, optionally persist it to ui.json, and report in status bar."""
        if not self.preview_theme(name):
            return False
        if persist and self.persist_theme:
            save_theme_pref(str(name))
        self.set_status(t("tui.theme.changed", lang=self.vault.lang, name=str(name)), "success")
        return True

    def cycle_theme(self) -> str:
        """F10: switch to the next built-in Textual color theme."""
        new_name = next_theme(self.theme or DEFAULT_THEME)
        self.apply_theme(new_name, persist=True)
        return new_name

    def open_theme_picker(self) -> None:
        """Ctrl+P command: list all built-in themes with live preview."""
        if not self.is_main_active:
            return
        from .modals import ThemePickerModal

        original = self.theme or DEFAULT_THEME

        def _done(res: Any) -> None:
            if isinstance(res, tuple) and len(res) == 2 and res[0] == "ok" and is_valid_theme(res[1]):
                self.apply_theme(str(res[1]), persist=True)
            else:
                # Esc / Cancel: undo any live preview and restore the previous theme.
                self.preview_theme(original)

        self.show_modal(ThemePickerModal(original), callback=_done)

    # ------------------------------------------------------------- command palette

    def get_palette_commands(self) -> list[tuple[str, str, str]]:
        lang = self.vault.lang
        entries = [
            ("add", "tui.cmd.add", "add new entry 新增 添加", 3),
            ("edit", "tui.cmd.edit", "edit update 编辑 修改", 3),
            ("delete", "tui.cmd.delete", "delete remove 删除", 3),
            ("plat_manage", "tui.cmd.plat_manage", "rename platform 平台管理 重命名", 3),
            ("master", "tui.cmd.master", "change master password 修改主密码", 3),
            ("lock", "tui.cmd.lock", "lock 锁定", 3),
            ("import", "tui.cmd.import", "import 导入", 4),
            ("export", "tui.cmd.export", "export 导出", 4),
            ("details", "tui.cmd.details", "view detail 查看详情", 2),
            ("search", "tui.cmd.search", "search find 搜索", 2),
            ("scope", "tui.cmd.scope", "search scope 搜索范围", 2),
            ("reveal", "tui.cmd.reveal", "reveal show toggle mask 显示掩码", 2),
            ("copy_pwd", "tui.cmd.copy_pwd", "copy password 复制密码", 2),
            ("copy_field", "tui.cmd.copy_field", "copy field 复制字段", 2),
            ("plat_picker", "tui.cmd.plat_picker", "choose platform 选择平台", 2),
            ("lang", "tui.cmd.lang", "language 切换语言 中文 english", 2),
            ("keymap", "tui.cmd.keymap", "keymap vim standard 键位", 2),
            ("theme", "tui.cmd.theme", "theme color scheme theme 配色 主题 颜色 外观", 2),
            ("help", "tui.cmd.help", "help keys 帮助 快捷键", 2),
            ("quit", "tui.cmd.quit", "quit exit 退出", 2),
        ]
        out: list[tuple[str, str, str]] = []
        for cid, lbl_key, kw, phase in entries:
            if phase <= self.ui_phase:
                out.append((cid, t(lbl_key, lang=lang), kw))
        return out

    def run_palette_command(self, cmd_id: str) -> None:
        ms = self.main_screen
        if ms is None or not self.is_main_active:
            return
        mapping: dict[str, Callable[[], None]] = {
            "details": ms.open_detail_modal_for_selection,
            "search": ms.focus_search,
            "scope": ms.toggle_search_scope,
            "reveal": lambda: ms.detail_view.toggle_reveal_key("password"),
            "copy_pwd": ms._copy_password_selected,
            "copy_field": ms._copy_field_selected,
            "plat_picker": ms.open_platform_picker,
            "lang": self.toggle_language,
            "keymap": self.toggle_keymap,
            "theme": self.open_theme_picker,
            "help": ms.open_help,
            "quit": lambda: self.exit_clean(0),
        }
        if self.ui_phase >= 3:
            mapping.update({
                "add": ms._open_add_form,
                "edit": ms._open_edit_for_selection,
                "delete": ms._confirm_delete_selection,
                "plat_manage": ms.open_platform_manager,
                "master": ms.open_change_master,
                "lock": self.lock_vault,
            })
        if self.ui_phase >= 4:
            mapping.update({
                "import": ms.open_import_wizard,
                "export": ms.open_export_dialog,
            })
        fn = mapping.get(cmd_id)
        if fn is not None:
            self.call_after_refresh(fn)


def run_tui(
    vault: Vault,
    *,
    keymap: str | None = None,
    persist_keymap: bool = True,
    sleep_fn: Callable[[float], None] | None = None,
    theme: str | None = None,
    persist_theme: bool = True,
) -> int:
    """Run the full-screen Textual TUI for an already-unlocked vault and return exit code."""
    from ..constants import EXIT_BANNER

    mode = load_keymap_pref(keymap)
    resolved_theme = load_theme_pref(theme)
    app = VaultApp(
        vault,
        keymap_mode=mode,
        persist_keymap=persist_keymap,
        sleep_fn=sleep_fn,
        theme=resolved_theme,
        persist_theme=persist_theme,
    )
    result = app.run()
    rc = result if isinstance(result, int) else 0
    if app.exit_notice:
        import sys
        print(app.exit_notice, file=sys.stderr)
    # Printed after app.run() returns so the alternate screen is already closed
    # and this lands on the user's normal terminal as the final line.
    print(EXIT_BANNER)
    return rc
