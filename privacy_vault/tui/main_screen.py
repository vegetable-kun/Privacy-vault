"""Main three-column workbench screen for the Textual TUI."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, DataTable, Input, ListItem, ListView, Static

from .. import service
from ..i18n import t
from .keymaps import KEYMAP_VIM, footer_hints, mode_badge
from .widgets import DetailPanelView, PlatformItem, PlainLabel, PlainStatic, ellipsize

_PANE_PLATFORM = "platform-list"
_PANE_TABLE = "entries-table"
_PANE_DETAIL = "detail-list"


class MainScreen(Screen):
    def __init__(self) -> None:
        super().__init__()
        self.current_platform: str | None = None  # None = all platforms
        self.search_scope: str = "all"  # "all" | "current" (applies when query non-empty)
        self._row_ids: list[str] = []
        self._row_platforms: list[str] = []
        self._bp: str = "wide"  # "wide" | "narrow" | "tiny"
        self._suppress: bool = False
        self._pending_seq: str = ""
        self._pending_timer: Any = None

    # ------------------------------------------------------------------ layout

    @property
    def detail_view(self) -> DetailPanelView:
        return self.query_one("#detail-pane", DetailPanelView)

    def compose(self) -> ComposeResult:
        app = self.app
        lang = app.vault.lang  # type: ignore[attr-defined]
        with Horizontal(id="topbar"):
            yield PlainStatic("", id="top-summary")
            yield Button(t("tui.cmd.import", lang=lang), id="btn-top-import", compact=True, flat=True, classes="top-optional")
            yield Button(t("tui.cmd.export", lang=lang), id="btn-top-export", compact=True, flat=True, classes="top-optional")
            yield Button(t("tui.btn.lang", lang=lang), id="btn-top-lang", compact=True, flat=True, classes="top-optional")
            yield Button(t("tui.btn.keymap", lang=lang), id="btn-top-keymap", compact=True)
            yield Button("?", id="btn-top-help", compact=True, flat=True)
        with Horizontal(id="workbench"):
            with Vertical(id="left-pane"):
                yield PlainStatic(t("tui.left.title", lang=lang), classes="pane-title", id="left-title")
                yield ListView(id=_PANE_PLATFORM)
            with Vertical(id="mid-pane"):
                with Horizontal(id="search-bar"):
                    yield Input(placeholder=t("tui.search.placeholder", lang=lang), id="search-input")
                    yield Button("", id="btn-scope", compact=True)
                yield DataTable(
                    id=_PANE_TABLE,
                    show_row_labels=False,
                    cursor_type="row",
                    zebra_stripes=True,
                )
                yield PlainStatic("", id="mid-status")
            yield DetailPanelView(id="detail-pane")
        yield PlainStatic("", id="statusbar", classes="info")
        yield PlainStatic("", id="hintbar")

    def on_mount(self) -> None:
        self.update_responsive(force=True)
        self.refresh_all()
        self.query_one(f"#{_PANE_TABLE}", DataTable).focus()

    def on_resize(self, event: Any) -> None:
        self.update_responsive()

    def on_screen_resume(self, event: Any) -> None:
        self.remask_all()
        if self.is_mounted:
            self.refresh_chrome()

    def breakpoint_for_width(self, width: int) -> str:
        if width >= 100:
            return "wide"
        if width >= 72:
            return "narrow"
        return "tiny"

    def update_responsive(self, force: bool = False) -> None:
        w = self.size.width or self.app.size.width
        bp = self.breakpoint_for_width(w)
        wb = self.query_one("#workbench", Horizontal)
        wb.set_class(bp != "wide", "narrow")
        wb.set_class(bp == "tiny", "tiny")
        self.set_class(bp != "wide", "narrow")
        self.set_class(bp == "tiny", "tiny")
        changed = bp != self._bp
        self._bp = bp
        if bp != "wide":
            self.detail_view.remask()
        if force or changed:
            self.refresh_entries(preserve_selection=True)

    # ------------------------------------------------------------- refreshers

    def refresh_all(self, preserve_selection: bool = True) -> None:
        self.refresh_chrome()
        self.refresh_platforms()
        self.refresh_entries(preserve_selection=preserve_selection)

    def refresh_chrome(self) -> None:
        app = self.app
        lang = app.vault.lang  # type: ignore[attr-defined]
        path_str = str(app.vault.path or "")  # type: ignore[attr-defined]
        if len(path_str) > 38:
            path_str = "…" + path_str[-37:]
        p_cnt, e_cnt = service.total_counts(app.vault)  # type: ignore[attr-defined]
        self.query_one("#top-summary", Static).update(
            t("tui.top.summary", lang=lang, path=path_str, p=p_cnt, e=e_cnt)
        )
        self.query_one("#btn-top-lang", Button).label = f"{t('tui.btn.lang', lang=lang)}: {lang.upper()}"
        self.query_one("#btn-top-import", Button).label = f"{t('tui.sc.import', lang=lang)}(F5)"
        self.query_one("#btn-top-export", Button).label = f"{t('tui.sc.export', lang=lang)}(F6)"
        self.query_one("#btn-top-keymap", Button).label = f"{t('tui.btn.keymap', lang=lang)}: {mode_badge(app.keymap_mode, lang)}"  # type: ignore[attr-defined]
        self.query_one("#left-title", Static).update(t("tui.left.title", lang=lang))
        self.query_one("#search-input", Input).placeholder = t("tui.search.placeholder", lang=lang)
        self._refresh_scope_btn()
        self.query_one("#hintbar", Static).update(
            footer_hints(app.keymap_mode, lang, app.ui_phase)  # type: ignore[attr-defined]
        )
        self.render_statusbar()

    def _refresh_scope_btn(self) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        label = t("tui.scope.all", lang=lang) if self.search_scope == "all" else t("tui.scope.current", lang=lang)
        self.query_one("#btn-scope", Button).label = f"{t('tui.scope.prefix', lang=lang)}: {label}"

    def render_statusbar(self) -> None:
        app = self.app
        bar = self.query_one("#statusbar", Static)
        kind = app.status_kind  # type: ignore[attr-defined]
        msg = app.status_msg  # type: ignore[attr-defined]
        lang = app.vault.lang  # type: ignore[attr-defined]
        if not msg:
            parts: list[str] = []
            if self._pending_seq:
                parts.append(f"{t('tui.status.pending_seq', lang=lang)}: {self._pending_seq}")
            else:
                parts.append(
                    t("tui.saved_at", lang=lang, ts=app.last_saved_at)  # type: ignore[attr-defined]
                    if app.last_saved_at  # type: ignore[attr-defined]
                    else t("tui.status.ready", lang=lang)
                )
            if app.external_flag:  # type: ignore[attr-defined]
                parts.append(f"[!] {t('tui.status.external_warn', lang=lang)}")
            msg = "  ·  ".join(parts)
            kind = "warn" if app.external_flag else "info"  # type: ignore[attr-defined]
        if app.clip_remaining > 0:  # type: ignore[attr-defined]
            msg = f"{msg}   [{t('tui.clip_left', lang=lang, n=app.clip_remaining)}]"  # type: ignore[attr-defined]
        bar.update(msg)
        for cls in ("info", "success", "warn", "error"):
            bar.remove_class(cls)
        bar.add_class(kind if kind in ("info", "success", "warn", "error") else "info")

    def remask_all(self) -> None:
        self.detail_view.remask()

    def refresh_platforms(self) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        lv = self.query_one(f"#{_PANE_PLATFORM}", ListView)
        plats = service.list_platforms(self.app.vault)  # type: ignore[attr-defined]
        names = [n for n, _ in plats]
        if self.current_platform not in names:
            self.current_platform = None
        _, total = service.total_counts(self.app.vault)  # type: ignore[attr-defined]
        items: list[PlatformItem] = [
            PlatformItem(None, f"{t('tui.all_platforms', lang=lang)} ({total})")
        ]
        for name, cnt in plats:
            items.append(PlatformItem(name, f"{name} ({cnt})"))
        target_idx = 0 if self.current_platform is None else (names.index(self.current_platform) + 1)

        self._suppress = True
        lv.clear()
        if items:
            lv.extend(items)

        def _restore() -> None:
            if lv.is_mounted and lv.children:
                lv.index = min(target_idx, len(lv.children) - 1)
            self._suppress = False

        lv.call_after_refresh(_restore)

    def refresh_entries(
        self,
        *,
        preserve_selection: bool = True,
        select_entry_id: str | None = None,
    ) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        table = self.query_one(f"#{_PANE_TABLE}", DataTable)
        query = self.query_one("#search-input", Input).value or ""
        query_active = bool(query.strip())

        show_plat_col = False
        if query_active:
            if self.search_scope == "all":
                search_platform = None
                scope = "all"
                show_plat_col = True
            else:
                search_platform = self.current_platform
                scope = "current" if self.current_platform else "all"
                show_plat_col = self.current_platform is None or self._bp == "tiny"
        else:
            search_platform = self.current_platform
            scope = "current" if self.current_platform else "all"
            show_plat_col = self.current_platform is None or self._bp == "tiny"

        rows = service.search_entries(
            self.app.vault,  # type: ignore[attr-defined]
            query,
            platform=search_platform,
            scope=scope,
        )

        prev_id = select_entry_id
        if prev_id is None and preserve_selection:
            prev_id = self.selected_entry_id()

        self._row_ids = [str(e.get("id", "")) for _, e in rows]
        self._row_platforms = [pname for pname, _ in rows]

        self._suppress = True
        table.clear(columns=True)
        if show_plat_col:
            table.add_column(t("tui.col.platform", lang=lang))
        table.add_column(t("tui.col.username", lang=lang))
        table.add_column(t("tui.col.title", lang=lang))
        table.add_column(t("tui.col.url", lang=lang))
        table.add_column(t("tui.col.tags", lang=lang))

        for pname, e in rows:
            cells: list[str] = []
            if show_plat_col:
                cells.append(ellipsize(pname, 12))
            cells.extend([
                ellipsize(str(e.get("username", "") or ""), 20),
                ellipsize(str(e.get("title", "") or ""), 16),
                ellipsize(str(e.get("url", "") or ""), 22),
                ellipsize(", ".join(str(x) for x in (e.get("tags") or [])), 14),
            ])
            table.add_row(*(Text(c) for c in cells))

        target_row = 0
        if prev_id and prev_id in self._row_ids:
            target_row = self._row_ids.index(prev_id)
        if rows:
            table.move_cursor(row=target_row)

        def _done() -> None:
            self._suppress = False
            self.refresh_detail()
            self._update_mid_status(len(rows))

        table.call_after_refresh(_done)
        self.refresh_detail()
        self._update_mid_status(len(rows))

    def _update_mid_status(self, count: int) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        idx = self.table_row_index()
        pos = (idx + 1) if idx is not None and count > 0 else 0
        self.query_one("#mid-status", Static).update(
            t("tui.mid.status", lang=lang, i=pos, n=count)
        )

    # ------------------------------------------------------------ selection

    def table_row_index(self) -> int | None:
        table = self.query_one(f"#{_PANE_TABLE}", DataTable)
        row = table.cursor_row
        if row is None or not (0 <= row < len(self._row_ids)):
            return None
        return int(row)

    def selected_entry_id(self) -> str | None:
        idx = self.table_row_index()
        return self._row_ids[idx] if idx is not None else None

    def selected_entry_with_platform(self) -> tuple[str, dict[str, Any]] | None:
        eid = self.selected_entry_id()
        if not eid:
            return None
        got = service.get_entry(self.app.vault, eid)  # type: ignore[attr-defined]
        return got

    def refresh_detail(self) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        got = self.selected_entry_with_platform()
        if got is None:
            self.detail_view.set_entry(None, self.current_platform or "", lang)
        else:
            pname, entry = got
            self.detail_view.set_entry(entry, pname, lang)

    # ----------------------------------------------------------- event handlers

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self._suppress or event.data_table.id != _PANE_TABLE:
            return
        self.refresh_detail()
        count = len(self._row_ids)
        self._update_mid_status(count)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id != _PANE_TABLE:
            return
        event.stop()
        if self.app.ui_phase >= 3 and self._bp == "wide":
            self._open_edit_for_selection()
        else:
            self.open_detail_modal_for_selection()

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if self._suppress or event.list_view.id != _PANE_PLATFORM:
            return
        item = event.item
        if isinstance(item, PlatformItem):
            if item.platform_name != self.current_platform:
                self.current_platform = item.platform_name
                self.detail_view.remask()
                self.refresh_entries(preserve_selection=False)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id == _PANE_PLATFORM:
            event.stop()
            self.query_one(f"#{_PANE_TABLE}", DataTable).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search-input":
            self.refresh_entries(preserve_selection=False)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search-input":
            event.stop()
            self.query_one(f"#{_PANE_TABLE}", DataTable).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-scope":
            event.stop()
            self.toggle_search_scope()
        elif bid == "btn-top-lang":
            event.stop()
            self.app.toggle_language()  # type: ignore[attr-defined]
        elif bid == "btn-top-import":
            event.stop()
            self.open_import_wizard()
        elif bid == "btn-top-export":
            event.stop()
            self.open_export_dialog()
        elif bid == "btn-top-keymap":
            event.stop()
            self.app.toggle_keymap()  # type: ignore[attr-defined]
        elif bid == "btn-top-help":
            event.stop()
            self.open_help()

    # ------------------------------------------------------------ pane helpers

    def _pane_focusables(self) -> list[Any]:
        out: list[Any] = []
        if self._bp != "tiny":
            out.append(self.query_one(f"#{_PANE_PLATFORM}", ListView))
        out.append(self.query_one(f"#{_PANE_TABLE}", DataTable))
        if self._bp == "wide":
            out.append(self.detail_view.query_one(".detail-list", ListView))
        return out

    @staticmethod
    def _is_within(widget: Any, container: Any) -> bool:
        if widget is container:
            return True
        cur = getattr(widget, "parent", None)
        while cur is not None:
            if cur is container:
                return True
            cur = getattr(cur, "parent", None)
        return False

    def focused_pane_index(self, panes: list[Any] | None = None) -> int:
        panes = panes if panes is not None else self._pane_focusables()
        focused = self.app.focused
        if focused is None:
            return 0
        for i, w in enumerate(panes):
            if self._is_within(focused, w):
                return i
        # Search input counts as belonging to table pane
        try:
            inp = self.query_one("#search-input", Input)
            if self._is_within(focused, inp):
                for i, w in enumerate(panes):
                    if getattr(w, "id", None) == _PANE_TABLE:
                        return i
        except Exception:
            pass
        return 0

    def focus_next_pane(self, reverse: bool = False) -> None:
        panes = self._pane_focusables()
        if not panes:
            return
        idx = self.focused_pane_index(panes)
        step = -1 if reverse else 1
        panes[(idx + step) % len(panes)].focus()

    def _focus_pane_delta(self, delta: int) -> None:
        panes = self._pane_focusables()
        if not panes:
            return
        idx = self.focused_pane_index(panes)
        new_idx = max(0, min(len(panes) - 1, idx + delta))
        panes[new_idx].focus()

    def _move_focused_cursor(self, delta: int) -> None:
        focused = self.app.focused
        if focused is None:
            return
        if self._is_within(focused, self.query_one(f"#{_PANE_PLATFORM}", ListView)):
            lv = self.query_one(f"#{_PANE_PLATFORM}", ListView)
            if delta > 0:
                lv.action_cursor_down()
            else:
                lv.action_cursor_up()
        elif self._is_within(focused, self.query_one(f"#{_PANE_TABLE}", DataTable)):
            table = self.query_one(f"#{_PANE_TABLE}", DataTable)
            if delta > 0:
                table.action_cursor_down()
            else:
                table.action_cursor_up()
        elif self._is_within(focused, self.detail_view):
            self.detail_view.move_cursor(delta)

    def _jump_focused(self, top: bool) -> None:
        focused = self.app.focused
        if focused is None:
            return
        if self._is_within(focused, self.query_one(f"#{_PANE_PLATFORM}", ListView)):
            lv = self.query_one(f"#{_PANE_PLATFORM}", ListView)
            if lv.children:
                lv.index = 0 if top else len(lv.children) - 1
        elif self._is_within(focused, self.query_one(f"#{_PANE_TABLE}", DataTable)):
            table = self.query_one(f"#{_PANE_TABLE}", DataTable)
            if table.row_count:
                table.move_cursor(row=0 if top else table.row_count - 1)
        elif self._is_within(focused, self.detail_view):
            if top:
                self.detail_view.jump_top()
            else:
                self.detail_view.jump_bottom()

    # ------------------------------------------------------------ actions

    def toggle_search_scope(self) -> None:
        self.search_scope = "current" if self.search_scope == "all" else "all"
        self._refresh_scope_btn()
        self.refresh_entries(preserve_selection=True)

    def focus_search(self) -> None:
        inp = self.query_one("#search-input", Input)
        inp.focus()

    def open_detail_modal_for_selection(self) -> None:
        got = self.selected_entry_with_platform()
        if got is None:
            return
        pname, entry = got
        from .modals import DetailModal
        cb = None
        if self.app.ui_phase >= 3 and hasattr(self, "_open_edit_for_id"):
            cb = lambda eid=entry["id"]: getattr(self, "_open_edit_for_id")(eid)
        self.app.show_modal(DetailModal(entry, pname, on_edit=cb))  # type: ignore[attr-defined]

    def open_help(self) -> None:
        from .modals import HelpModal
        self.app.show_modal(HelpModal())  # type: ignore[attr-defined]

    def open_platform_picker(self) -> None:
        from .modals import PlatformPickerModal

        def _picked(res: Any) -> None:
            if isinstance(res, tuple) and len(res) == 2 and res[0] == "ok":
                self.select_platform(res[1])

        self.app.show_modal(PlatformPickerModal(self.current_platform), callback=_picked)  # type: ignore[attr-defined]

    def select_platform(self, platform_name: str | None) -> None:
        self.current_platform = platform_name
        self.refresh_platforms()
        self.refresh_entries(preserve_selection=False)

    # --------------------------------------------------------- phase 3 actions

    def _open_add_form(self, *, preset: dict[str, Any] | None = None) -> None:
        from .forms import EntryFormModal
        modal = EntryFormModal(platform=self.current_platform or "", preset=preset, is_edit=False)
        self.app.show_modal(modal, callback=lambda res: self._after_entry_form(res, None))  # type: ignore[attr-defined]

    def _open_edit_for_selection(self) -> None:
        eid = self.selected_entry_id()
        if eid:
            self._open_edit_for_id(eid)

    def _open_edit_for_id(self, entry_id: str, *, preset: dict[str, Any] | None = None) -> None:
        from .forms import EntryFormModal
        got = service.get_entry(self.app.vault, entry_id)  # type: ignore[attr-defined]
        if got is None and preset is None:
            self.app.set_status(t("service.entry_not_found", lang=self.app.vault.lang), "warn")  # type: ignore[attr-defined]
            return
        pname, entry = got if got is not None else (str((preset or {}).get("platform", "")), preset or {})  # type: ignore[assignment]
        modal = EntryFormModal(entry=entry if got is not None else None, platform=pname, preset=preset if got is None else None, is_edit=True)
        self.app.show_modal(modal, callback=lambda res: self._after_entry_form(res, entry_id))  # type: ignore[attr-defined]

    def _after_entry_form(self, res: Any, entry_id: str | None) -> None:
        if not (isinstance(res, tuple) and len(res) == 2 and res[0] == "save"):
            return
        payload = dict(res[1])
        if entry_id is None:
            def mutator(v: Any) -> dict[str, Any]:
                return service.add_entry(
                    v, payload["platform"], payload["username"], payload["password"],
                    title=payload["title"], url=payload["url"], tags=payload["tags"],
                    notes=payload["notes"], fields=payload["fields"],
                )
        else:
            def mutator(v: Any) -> dict[str, Any]:
                return service.update_entry(
                    v, entry_id, platform=payload["platform"], username=payload["username"],
                    password=payload["password"], title=payload["title"], url=payload["url"],
                    tags=payload["tags"], fields=payload["fields"], notes=payload["notes"],
                )

        def _ok(saved: dict[str, Any]) -> None:
            saved_id = str(saved.get("id", entry_id or ""))
            self.refresh_chrome()
            self.refresh_platforms()
            self.refresh_entries(select_entry_id=saved_id or None)

        def _reopen_on_cancel() -> None:
            # External conflict where user cancelled: bring form back prefilled with their input.
            self.call_after_refresh(lambda: self._reopen_form_preserving(entry_id, payload))

        self.app.run_session_write(mutator, on_success=_ok, on_cancel=_reopen_on_cancel)  # type: ignore[attr-defined]

    def _reopen_form_preserving(self, entry_id: str | None, payload: dict[str, Any]) -> None:
        if entry_id is None:
            self._open_add_form(preset=payload)
        else:
            self._open_edit_for_id(entry_id, preset=payload)  # type: ignore[arg-type]

    def _confirm_delete_selection(self) -> None:
        got = self.selected_entry_with_platform()
        if got is None:
            return
        from .modals import ConfirmModal
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        pname, entry = got
        eid = str(entry.get("id", ""))
        uname = str(entry.get("username", "") or "")
        cnt = next((c for n, c in service.list_platforms(self.app.vault) if n == pname), 0)  # type: ignore[attr-defined]
        body = t("tui.del.body", lang=lang, user=uname, plat=pname)
        if cnt <= 1:
            body += "\n" + t("tui.del.last_in_plat", lang=lang, plat=pname)

        def _confirmed(yes: Any) -> None:
            if yes is True:
                self.app.run_session_write(lambda v: service.delete_entry(v, eid))  # type: ignore[attr-defined]

        self.app.show_modal(ConfirmModal(t("tui.del.title", lang=lang), body), callback=_confirmed)  # type: ignore[attr-defined]

    def open_platform_manager(self) -> None:
        from .forms import PlatformManageModal
        self.app.show_modal(PlatformManageModal(), callback=lambda _r: self.refresh_all())  # type: ignore[attr-defined]

    def open_change_master(self) -> None:
        from .forms import ChangeMasterModal
        self.app.show_modal(ChangeMasterModal(), callback=lambda _r: self.refresh_all())  # type: ignore[attr-defined]

    def open_import_wizard(self) -> None:
        from .io_wizard import ImportWizardModal
        lang = self.app.vault.lang  # type: ignore[attr-defined]

        def _done(res: Any) -> None:
            if isinstance(res, tuple) and len(res) == 2:
                added, updated = res
                self.refresh_all()
                self.app.set_status(t("tui.imp.done", lang=lang, a=added, u=updated), "success")  # type: ignore[attr-defined]

        self.app.show_modal(ImportWizardModal(), callback=_done)  # type: ignore[attr-defined]

    def open_export_dialog(self) -> None:
        from .io_wizard import ExportWizardModal
        self.app.show_modal(ExportWizardModal(), callback=lambda _r: self.refresh_chrome())  # type: ignore[attr-defined]

    def _clear_pending_seq(self) -> None:
        self._pending_seq = ""
        if self._pending_timer is not None:
            try:
                self._pending_timer.stop()
            except Exception:
                pass
            self._pending_timer = None
        if self.is_mounted:
            self.render_statusbar()

    def _set_pending_seq(self, seq: str) -> None:
        self._pending_seq = seq
        if self._pending_timer is not None:
            try:
                self._pending_timer.stop()
            except Exception:
                pass
        self._pending_timer = self.set_timer(0.8, self._clear_pending_seq)
        self.render_statusbar()

    def handle_escape_or_cancel(self) -> None:
        self._clear_pending_seq()
        self.remask_all()
        focused = self.app.focused
        if isinstance(focused, Input) and focused.id == "search-input":
            self.query_one(f"#{_PANE_TABLE}", DataTable).focus()

    # ---------------------------------------------------------------- key handling

    def on_key(self, event: Any) -> None:
        app = self.app
        if getattr(app, "locked", False):
            return
        focused = app.focused
        # Hard rule: text inputs receive ONLY their own typing behavior here.
        if isinstance(focused, Input):
            if event.key == "ctrl+f":
                event.stop()
                event.prevent_default()
                self.toggle_search_scope()
                return
            if focused.id == "search-input" and event.key == "escape":
                event.stop()
                event.prevent_default()
                if focused.value:
                    focused.value = ""  # triggers Changed -> refresh_entries
                self.query_one(f"#{_PANE_TABLE}", DataTable).focus()
            return

        ch = event.character or ""
        key = event.key

        # Sequence completion (Vim gg / dd)
        if self._pending_seq:
            seq = self._pending_seq + ch
            self._clear_pending_seq()
            if app.keymap_mode == KEYMAP_VIM and seq == "gg":
                event.stop()
                event.prevent_default()
                self._jump_focused(True)
                return
            if app.keymap_mode == KEYMAP_VIM and seq == "dd":
                event.stop()
                event.prevent_default()
                self._confirm_delete_selection()
                return
            # Unrecognized continuation: fall through and handle current key normally.

        if key == "f7":
            event.stop()
            event.prevent_default()
            app.toggle_language()  # type: ignore[attr-defined]
            return
        if key == "escape":
            event.stop()
            event.prevent_default()
            self.handle_escape_or_cancel()
            return
        if ch == "?" or key in ("?", "question_mark"):
            event.stop()
            event.prevent_default()
            self.open_help()
            return
        if ch == "/" or key == "slash":
            event.stop()
            event.prevent_default()
            self.focus_search()
            return
        if key == "ctrl+f":
            event.stop()
            event.prevent_default()
            self.toggle_search_scope()
            return
        if key == "tab":
            event.stop()
            event.prevent_default()
            self.focus_next_pane(False)
            return
        if key == "shift+tab":
            event.stop()
            event.prevent_default()
            self.focus_next_pane(True)
            return

        if app.keymap_mode == KEYMAP_VIM:
            if ch == "j":
                event.stop()
                event.prevent_default()
                self._move_focused_cursor(1)
                return
            if ch == "k":
                event.stop()
                event.prevent_default()
                self._move_focused_cursor(-1)
                return
            if ch == "h":
                event.stop()
                event.prevent_default()
                self._focus_pane_delta(-1)
                return
            if ch == "l":
                event.stop()
                event.prevent_default()
                self._focus_pane_delta(1)
                return
            if ch == "g":
                event.stop()
                event.prevent_default()
                self._set_pending_seq("g")
                return
            if ch == "d":
                event.stop()
                event.prevent_default()
                if app.ui_phase >= 3:
                    self._set_pending_seq("d")  # Vim requires dd within 0.8s; never delete on single d
                return
            if ch in ("i", "e") and app.ui_phase >= 3:
                event.stop()
                event.prevent_default()
                self._open_edit_for_selection()
                return
            if ch == "G" or key == "shift+g":
                event.stop()
                event.prevent_default()
                self._jump_focused(False)
                return
            if ch in ("y", "c"):
                event.stop()
                event.prevent_default()
                self._copy_password_selected()
                return
            if ch in ("Y", "C") or key in ("shift+y", "shift+c"):
                event.stop()
                event.prevent_default()
                self._copy_field_selected()
                return
        else:
            if ch == "c" and key != "shift+c":
                event.stop()
                event.prevent_default()
                self._copy_password_selected()
                return
            if ch == "C" or key == "shift+c":
                event.stop()
                event.prevent_default()
                self._copy_field_selected()
                return
            if app.ui_phase >= 3:
                if ch == "d":
                    event.stop()
                    event.prevent_default()
                    self._confirm_delete_selection()
                    return
                if ch == "e":
                    event.stop()
                    event.prevent_default()
                    self._open_edit_for_selection()
                    return

        if app.ui_phase >= 3 and ch == "a":
            event.stop()
            event.prevent_default()
            self._open_add_form()
            return
        if app.ui_phase >= 3 and ch == "m":
            event.stop()
            event.prevent_default()
            self.open_platform_manager()
            return

        if key == "home":
            event.stop()
            event.prevent_default()
            self._jump_focused(True)
            return
        if key == "end":
            event.stop()
            event.prevent_default()
            self._jump_focused(False)
            return

        if key == "space":
            if focused is not None and self._is_within(focused, self.detail_view):
                ok = self.detail_view.toggle_reveal_selected()
            else:
                ok = self.detail_view.toggle_reveal_key("password")
            if ok:
                event.stop()
                event.prevent_default()
            return

        if key == "enter":
            if focused is not None and self._is_within(focused, self.query_one(f"#{_PANE_PLATFORM}", ListView)):
                event.stop()
                event.prevent_default()
                self.query_one(f"#{_PANE_TABLE}", DataTable).focus()
                return
            if focused is not None and self._is_within(focused, self.query_one(f"#{_PANE_TABLE}", DataTable)):
                event.stop()
                event.prevent_default()
                if self.app.ui_phase >= 3 and self._bp == "wide":
                    self._open_edit_for_selection()
                else:
                    self.open_detail_modal_for_selection()
                return

        if ch == "v":
            event.stop()
            event.prevent_default()
            self.open_detail_modal_for_selection()
            return
        if ch == "p":
            event.stop()
            event.prevent_default()
            self.open_platform_picker()
            return
        if ch == "q":
            event.stop()
            event.prevent_default()
            app.exit_clean(0)  # type: ignore[attr-defined]
            return

    def _copy_password_selected(self) -> None:
        got = self.selected_entry_with_platform()
        if got is not None:
            _, entry = got
            self.app.copy_password_for_entry(entry)  # type: ignore[attr-defined]

    def _copy_field_selected(self) -> None:
        item = self.detail_view.selected_item()
        if item is not None:
            self.app.copy_field_value(item.value, item.field_label)  # type: ignore[attr-defined]
