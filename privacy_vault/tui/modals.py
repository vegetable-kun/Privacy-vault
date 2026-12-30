"""Modal screens for the TUI (Commit 2 core set; extended by later commits)."""
from __future__ import annotations

from typing import Any, Callable

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, ListItem, ListView, Static

from .. import service
from ..i18n import t
from .keymaps import help_lines, mode_badge
from .themes import available_themes
from .widgets import DetailItem, DetailPanelView, PlatformItem, PlainLabel, PlainStatic


class BaseModal(ModalScreen):
    """Base modal screen with explicit Esc-to-cancel behavior."""

    def escape_result(self) -> Any:
        return None

    def on_key(self, event: Any) -> None:
        if event.key == "escape":
            event.stop()
            event.prevent_default()
            self.dismiss(self.escape_result())


def _modal_title(text: str) -> Static:
    return PlainStatic(text, classes="modal-title")


def _button_row(*buttons: Button) -> Horizontal:
    return Horizontal(*buttons, classes="button-row")


class ConfirmModal(BaseModal):
    """Boolean confirmation dialog. Safe default focus is the Cancel button."""

    def __init__(
        self,
        title: str,
        body: str,
        *,
        confirm_label: str | None = None,
        cancel_label: str | None = None,
        danger: bool = True,
    ) -> None:
        super().__init__()
        self._title = title
        self._body = body
        self._confirm_label = confirm_label
        self._cancel_label = cancel_label
        self._danger = danger

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        cl = self._confirm_label or t("tui.btn.confirm", lang=lang)
        xl = self._cancel_label or t("tui.btn.cancel", lang=lang)
        with Vertical(classes="modal-box"):
            yield _modal_title(self._title)
            yield PlainStatic(self._body, classes="modal-body")
            yield _button_row(
                Button(xl, id="btn-cancel", compact=True),
                Button(cl, id="btn-confirm", variant="error" if self._danger else "primary", compact=True),
            )

    def escape_result(self) -> bool:
        return False

    def on_mount(self) -> None:
        self.query_one("#btn-cancel", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "btn-confirm")

    def on_key(self, event: Any) -> None:
        if event.key == "escape":
            event.stop()
            event.prevent_default()
            self.dismiss(False)
            return
        if isinstance(self.app.focused, Input):
            return
        ch = (event.character or "").lower()
        if ch == "y":
            event.stop()
            self.dismiss(True)
        elif ch == "n":
            event.stop()
            self.dismiss(False)


class DetailModal(BaseModal):
    """Standalone detail popup (used on narrow screens or via `v`)."""

    def __init__(
        self,
        entry: dict[str, Any] | None,
        platform: str,
        *,
        on_edit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._entry = entry
        self._platform = platform
        self._on_edit = on_edit
        self.detail_view = DetailPanelView(id="modal-detail-view", show_footer=True)

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        self.detail_view.add_class("modal-detail-panel")
        buttons = [
            Button(t("tui.btn.copy_pwd", lang=lang), id="btn-modal-copy-pwd", compact=True),
            Button(t("tui.btn.copy_field", lang=lang), id="btn-modal-copy-field", compact=True),
        ]
        if self._on_edit is not None:
            buttons.append(Button(t("tui.btn.edit", lang=lang), id="btn-modal-edit", compact=True))
        buttons.append(Button(t("tui.btn.close", lang=lang), id="btn-modal-close", compact=True))
        with Vertical(classes="modal-box modal-wide"):
            yield _modal_title(t("tui.detail.modal_title", lang=lang))
            yield self.detail_view
            yield _button_row(*buttons)

    def on_mount(self) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        self.detail_view.set_entry(self._entry, self._platform, lang)
        self.call_after_refresh(self.detail_view.focus_list)

    def _do_copy_password(self) -> None:
        if self._entry is not None:
            self.app.copy_password_for_entry(self._entry)  # type: ignore[attr-defined]

    def _do_copy_field(self) -> None:
        item = self.detail_view.selected_item()
        if item is not None:
            self.app.copy_field_value(item.value, item.field_label)  # type: ignore[attr-defined]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "btn-modal-close":
            self.dismiss(None)
        elif bid == "btn-modal-copy-pwd":
            self._do_copy_password()
        elif bid == "btn-modal-copy-field":
            self._do_copy_field()
        elif bid == "btn-modal-edit":
            cb = self._on_edit
            self.dismiss(None)
            if cb is not None:
                self.app.call_after_refresh(cb)  # type: ignore[attr-defined]

    def on_key(self, event: Any) -> None:
        if event.key == "escape":
            event.stop()
            event.prevent_default()
            self.dismiss(None)
            return
        ch = event.character or ""
        if event.key == "space":
            event.stop()
            event.prevent_default()
            self.detail_view.toggle_reveal_selected()
        elif ch == "c" and event.key != "shift+c":
            event.stop()
            self._do_copy_password()
        elif ch in ("C", "Y", "y") or event.key in ("shift+c", "shift+y"):
            event.stop()
            self._do_copy_field()


class PlatformPickerModal(BaseModal):
    """Pick a platform (or All platforms) from a list."""

    def __init__(self, current: str | None = None) -> None:
        super().__init__()
        self._current = current
        self._options: list[str | None] = [None]

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        vault = self.app.vault  # type: ignore[attr-defined]
        plats = service.list_platforms(vault)
        _, total = service.total_counts(vault)
        self._options = [None] + [name for name, _ in plats]
        items: list[PlatformItem] = [PlatformItem(None, f"{t('tui.all_platforms', lang=lang)} ({total})")]
        for name, cnt in plats:
            items.append(PlatformItem(name, f"{name} ({cnt})"))
        pre_idx = 0
        if self._current in self._options:
            pre_idx = self._options.index(self._current)
        lv = ListView(*items, id="picker-list")
        with Vertical(classes="modal-box"):
            yield _modal_title(t("tui.picker.title", lang=lang))
            yield lv
            yield _button_row(
                Button(t("tui.btn.cancel", lang=lang), id="btn-picker-cancel", compact=True),
                Button(t("tui.btn.select", lang=lang), id="btn-picker-ok", variant="primary", compact=True),
            )
        self._pre_idx = pre_idx

    def on_mount(self) -> None:
        lv = self.query_one("#picker-list", ListView)

        def _set() -> None:
            if lv.children:
                lv.index = min(self._pre_idx, len(lv.children) - 1)
                lv.focus()

        lv.call_after_refresh(_set)

    def _choose_current(self) -> None:
        lv = self.query_one("#picker-list", ListView)
        idx = lv.index
        if idx is None:
            idx = 0
        choice = self._options[idx] if (0 <= idx < len(self._options)) else None
        self.dismiss(("ok", choice))

    def escape_result(self) -> Any:
        return ("cancel",)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id == "picker-list":
            event.stop()
            idx = event.index if event.index is not None else 0
            choice = self._options[idx] if (0 <= idx < len(self._options)) else None
            self.dismiss(("ok", choice))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "btn-picker-ok":
            self._choose_current()
        else:
            self.dismiss(("cancel",))


class ThemePickerModal(BaseModal):
    """Pick one of the built-in Textual color themes with live preview."""

    def __init__(self, current: str | None = None) -> None:
        super().__init__()
        self._current = current
        self._themes = available_themes()

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        items = [ListItem(PlainLabel(name)) for name in self._themes]
        with Vertical(classes="modal-box"):
            yield _modal_title(t("tui.theme.title", lang=lang))
            yield ListView(*items, id="theme-list")
            yield PlainStatic(t("tui.theme.hint", lang=lang), classes="modal-warn")
            yield _button_row(
                Button(t("tui.btn.cancel", lang=lang), id="btn-theme-cancel", compact=True),
                Button(t("tui.btn.apply", lang=lang), id="btn-theme-ok", variant="primary", compact=True),
            )

    def on_mount(self) -> None:
        lv = self.query_one("#theme-list", ListView)
        try:
            idx = self._themes.index(self._current) if self._current in self._themes else 0
        except ValueError:
            idx = 0

        def _set() -> None:
            if lv.children:
                lv.index = min(idx, len(lv.children) - 1)
                lv.focus()

        lv.call_after_refresh(_set)

    def _selected_key(self) -> str | None:
        lv = self.query_one("#theme-list", ListView)
        idx = lv.index
        if idx is None or not (0 <= idx < len(self._themes)):
            return None
        return self._themes[idx]

    def escape_result(self) -> Any:
        return ("cancel", None)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if event.list_view.id != "theme-list":
            return
        idx = event.list_view.index
        if idx is not None and 0 <= idx < len(self._themes):
            preview = getattr(self.app, "preview_theme", None)
            if callable(preview):
                preview(self._themes[idx])

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id != "theme-list":
            return
        event.stop()
        key = self._selected_key()
        if key is not None:
            self.dismiss(("ok", key))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "btn-theme-ok":
            key = self._selected_key()
            if key is not None:
                self.dismiss(("ok", key))
        else:
            self.dismiss(("cancel", None))


class HelpModal(BaseModal):
    """Keybinding reference that always matches the active keymap and language."""

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        with Vertical(classes="modal-box modal-wide"):
            yield _modal_title(t("tui.help.title", lang=lang, mode=mode_badge(self.app.keymap_mode, lang)))  # type: ignore[attr-defined]
            with VerticalScroll(id="help-scroll"):
                yield PlainStatic("", id="help-text", classes="modal-body")
            yield PlainStatic(t("tui.help.safety_note", lang=lang), classes="modal-warn")
            yield _button_row(
                Button(t("tui.help.btn_lang", lang=lang), id="btn-help-lang", compact=True),
                Button(t("tui.help.btn_km", lang=lang), id="btn-help-km", compact=True),
                Button(t("tui.btn.close", lang=lang), id="btn-help-close", variant="primary", compact=True),
            )

    def on_mount(self) -> None:
        self.refresh_help()

    def refresh_help(self) -> None:
        app = self.app
        lang = app.vault.lang  # type: ignore[attr-defined]
        self.query_one(".modal-title", Static).update(
            t("tui.help.title", lang=lang, mode=mode_badge(app.keymap_mode, lang))  # type: ignore[attr-defined]
        )
        text = "\n".join(help_lines(app.keymap_mode, lang, app.ui_phase))  # type: ignore[attr-defined]
        self.query_one("#help-text", Static).update(text)
        self.query_one("#btn-help-lang", Button).label = t("tui.help.btn_lang", lang=lang)
        self.query_one("#btn-help-km", Button).label = t("tui.help.btn_km", lang=lang)
        self.query_one("#btn-help-close", Button).label = t("tui.btn.close", lang=lang)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "btn-help-close":
            self.dismiss(None)
        elif bid == "btn-help-lang":
            self.app.toggle_language()  # type: ignore[attr-defined]
            self.refresh_help()
        elif bid == "btn-help-km":
            self.app.toggle_keymap()  # type: ignore[attr-defined]
            self.refresh_help()


class ExternalConflictModal(BaseModal):
    """3-way conflict resolution: reload from disk / overwrite / cancel."""

    def escape_result(self) -> str:
        return "cancel"

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        with Vertical(classes="modal-box modal-wide"):
            yield _modal_title(t("tui.conflict.title", lang=lang))
            yield PlainStatic(t("tui.conflict.body", lang=lang), classes="modal-body")
            yield _button_row(
                Button(t("tui.conflict.cancel", lang=lang), id="btn-conflict-cancel", compact=True),
                Button(t("tui.conflict.overwrite", lang=lang), id="btn-conflict-overwrite", variant="error", compact=True),
                Button(t("tui.conflict.reload", lang=lang), id="btn-conflict-reload", variant="primary", compact=True),
            )

    def on_mount(self) -> None:
        self.query_one("#btn-conflict-cancel", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        mapping = {
            "btn-conflict-reload": "reload",
            "btn-conflict-overwrite": "overwrite",
            "btn-conflict-cancel": "cancel",
        }
        self.dismiss(mapping.get(event.button.id or "", "cancel"))

    def on_key(self, event: Any) -> None:
        if event.key == "escape":
            event.stop()
            event.prevent_default()
            self.dismiss("cancel")


class _PaletteItem(ListItem):
    pass


class CommandPaletteModal(BaseModal):
    """Bilingual command palette filtering `app.get_palette_commands()`."""

    def __init__(self) -> None:
        super().__init__()
        self._all: list[tuple[str, str, str]] = []  # (cmd_id, title, search_blob)
        self._visible: list[tuple[str, str, str]] = []

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        for cid, title, keywords in self.app.get_palette_commands():  # type: ignore[attr-defined]
            self._all.append((cid, title, f"{title} {keywords} {cid}".lower()))
        self._visible = list(self._all)
        items = [_PaletteItem(PlainLabel(title)) for _, title, _ in self._visible]
        with Vertical(classes="modal-box modal-wide"):
            yield _modal_title(t("tui.palette.title", lang=lang))
            yield Input(placeholder=t("tui.palette.placeholder", lang=lang), id="palette-input")
            yield ListView(*items, id="palette-list")
            yield PlainStatic(t("tui.palette.hint", lang=lang), classes="modal-warn")

    def on_mount(self) -> None:
        lv = self.query_one("#palette-list", ListView)
        lv.call_after_refresh(lambda: self._safe_select(0))
        self.query_one("#palette-input", Input).focus()

    def _safe_select(self, idx: int) -> None:
        lv = self.query_one("#palette-list", ListView)
        if lv.children:
            lv.index = min(idx, len(lv.children) - 1)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "palette-input":
            return
        q = (event.value or "").strip().lower()
        self._visible = [row for row in self._all if not q or q in row[2]]
        lv = self.query_one("#palette-list", ListView)
        items = [_PaletteItem(PlainLabel(title)) for _, title, _ in self._visible]
        lv.clear()
        if items:
            lv.extend(items)
        lv.call_after_refresh(lambda: self._safe_select(0))

    def _run_index(self, idx: int) -> None:
        if not self._visible:
            return
        idx = max(0, min(idx, len(self._visible) - 1))
        cid = self._visible[idx][0]
        self.dismiss(cid)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        lv = self.query_one("#palette-list", ListView)
        self._run_index(lv.index if lv.index is not None else 0)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        event.stop()
        self._run_index(event.index if event.index is not None else 0)
