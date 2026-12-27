"""Reusable TUI widgets (platform items and detail field panel with masking)."""
from __future__ import annotations

from typing import Any

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Label, ListItem, ListView, Static

from ..i18n import _label, t

MASK_TEXT = "••••••••"  # Fixed length: never leaks password length via mask width


class PlainStatic(Static):
    """Static that NEVER parses Rich/Textual markup (safe for passwords, paths, '[Tab]' hints)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("markup", False)
        super().__init__(*args, **kwargs)


class PlainLabel(Label):
    """Label that NEVER parses markup (safe for user titles/usernames/field keys)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("markup", False)
        super().__init__(*args, **kwargs)


def ellipsize(text: str, max_len: int) -> str:
    s = (text or "").replace("\n", " ").replace("\r", " ")
    if len(s) <= max_len:
        return s
    if max_len <= 1:
        return "…"
    return s[: max_len - 1] + "…"


class PlatformItem(ListItem):
    """A row in the platform sidebar; `platform_name=None` means 'All platforms'."""

    def __init__(self, platform_name: str | None, label_text: str) -> None:
        self.platform_name = platform_name
        super().__init__(PlainLabel(label_text))


class DetailItem(ListItem):
    """One label-value row in the detail view."""

    def __init__(self, row_key: str, field_label: str, value: str, *, secret: bool) -> None:
        self.row_key = row_key
        self.field_label = field_label
        self.value = value
        self.secret = secret
        self._lbl = Label("", markup=False)
        self.text_str = ""
        super().__init__(self._lbl)

    def render_text(self, lang: str, *, revealed: bool) -> str:
        if self.secret:
            if self.value == "":
                shown = t("tui.empty_val", lang=lang)
            elif revealed:
                shown = self.value
            else:
                shown = MASK_TEXT
        else:
            shown = self.value if self.value != "" else t("tui.empty_val", lang=lang)
        return f"{self.field_label}: {shown}"

    def update_render(self, lang: str, *, revealed: bool) -> None:
        self.text_str = self.render_text(lang, revealed=revealed)
        self._lbl.update(self.text_str)


class DetailPanelView(Vertical):
    """Focusable list of detail fields with automatic re-masking.

    Shared by the main screen's right pane and the standalone DetailModal so the
    masking / reveal / clipboard rules live in exactly one place.
    """

    def __init__(self, *, id: str | None = None, show_footer: bool = True) -> None:
        super().__init__(id=id)
        self._entry: dict[str, Any] | None = None
        self._platform: str = ""
        self._lang: str = "en"
        self._revealed_item: DetailItem | None = None
        self._show_footer = show_footer

    def compose(self) -> ComposeResult:
        yield Static("", classes="detail-header")
        yield ListView(id=None, classes="detail-list")
        if self._show_footer:
            yield Static("", classes="detail-footer")

    def on_mount(self) -> None:
        self._refresh_footer()

    def _lv(self) -> ListView:
        return self.query_one(".detail-list", ListView)

    def _refresh_footer(self) -> None:
        if self._show_footer and self.is_mounted:
            try:
                self.query_one(".detail-footer", Static).update(
                    t("tui.detail.footer_hint", lang=self._lang)
                )
            except Exception:
                pass

    def set_entry(self, entry: dict[str, Any] | None, platform: str, lang: str) -> None:
        self._entry = entry
        self._platform = platform
        self._lang = lang
        self._revealed_item = None  # Always re-mask on entry rebuild
        lv = self._lv()
        prev_row_key = None
        prev_item = lv.highlighted_child
        if isinstance(prev_item, DetailItem):
            prev_row_key = prev_item.row_key

        self.query_one(".detail-header", Static).update(
            t("tui.detail.title_fmt", lang=lang, plat=platform or "-")
        )
        self._refresh_footer()
        if not entry:
            lv.clear()
            return

        rows: list[tuple[str, str, str, bool]] = [
            ("username", _label("user", lang), str(entry.get("username", "") or ""), False),
            ("password", _label("password", lang), str(entry.get("password", "") or ""), True),
            ("title", _label("title", lang), str(entry.get("title", "") or ""), False),
            ("url", _label("url", lang), str(entry.get("url", "") or ""), False),
            ("tags", _label("tags", lang), ", ".join(str(x) for x in (entry.get("tags") or [])), False),
            ("notes", _label("notes", lang), str(entry.get("notes", "") or ""), False),
        ]
        fields = entry.get("fields") or {}
        for k in sorted(fields.keys(), key=str):
            rows.append((f"field:{k}", str(k), str(fields[k] if fields[k] is not None else ""), True))
        rows.append(("id", "id", str(entry.get("id", "") or ""), False))
        rows.append(("updated_at", t("tui.detail.updated_at", lang=lang), str(entry.get("updated_at", "") or ""), False))

        items: list[DetailItem] = []
        for rkey, lbl, val, secret in rows:
            it = DetailItem(rkey, lbl, val, secret=secret)
            it.update_render(lang, revealed=False)
            items.append(it)
        lv.clear()
        lv.extend(items)
        target_idx = 0
        if prev_row_key is not None:
            for i, it in enumerate(items):
                if it.row_key == prev_row_key:
                    target_idx = i
                    break

        def _restore_index() -> None:
            if lv.is_mounted and lv.children:
                lv.index = min(target_idx, len(lv.children) - 1)

        lv.call_after_refresh(_restore_index)

    def remask(self) -> None:
        self._revealed_item = None
        self.refresh_labels()

    def refresh_labels(self) -> None:
        lv = self._lv()
        for child in lv.children:
            if isinstance(child, DetailItem):
                child.update_render(self._lang, revealed=(child is self._revealed_item))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if event.list_view is not self._lv():
            return
        item = event.item
        if isinstance(item, DetailItem) and item is not self._revealed_item:
            # Cursor moved to another row -> re-mask immediately.
            if self._revealed_item is not None:
                self._revealed_item = None
                self.refresh_labels()

    def selected_item(self) -> DetailItem | None:
        item = self._lv().highlighted_child
        return item if isinstance(item, DetailItem) else None

    def toggle_reveal_selected(self) -> bool:
        item = self.selected_item()
        if item is None or not item.secret or item.value == "":
            return False
        self._revealed_item = None if self._revealed_item is item else item
        self.refresh_labels()
        return True

    def toggle_reveal_key(self, row_key: str) -> bool:
        lv = self._lv()
        for idx, child in enumerate(lv.children):
            if isinstance(child, DetailItem) and child.row_key == row_key:
                if child.value == "":
                    return False
                self._revealed_item = None if self._revealed_item is child else child
                lv.index = idx
                self.refresh_labels()
                return True
        return False

    def is_revealed(self, row_key: str) -> bool:
        item = self._revealed_item
        return item is not None and item.row_key == row_key

    def displayed_label_text(self, row_key: str) -> str:
        item = self.get_item_by_key(row_key)
        return item.text_str if item is not None else ""

    def get_item_by_key(self, row_key: str) -> DetailItem | None:
        for child in self._lv().children:
            if isinstance(child, DetailItem) and child.row_key == row_key:
                return child
        return None

    def focus_list(self) -> None:
        self._lv().focus()

    def move_cursor(self, delta: int) -> None:
        lv = self._lv()
        if delta < 0:
            lv.action_cursor_up()
        elif delta > 0:
            lv.action_cursor_down()

    def jump_top(self) -> None:
        lv = self._lv()
        if lv.children:
            lv.index = 0

    def jump_bottom(self) -> None:
        lv = self._lv()
        if lv.children:
            lv.index = len(lv.children) - 1
