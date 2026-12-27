"""Import wizard and plaintext export dialogs for Commit 4 (decision 13)."""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any, Callable

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DataTable, Input, Label, RadioButton, RadioSet, Static

from .. import service
from ..i18n import t
from ..importers import _default_export_path
from .modals import BaseModal, ConfirmModal, ExternalConflictModal
from .widgets import PlainLabel, PlainStatic


def complete_path_input(inp: Input, hint_static: Static | None, lang: str) -> None:
    """Tab-completion inside path inputs: expand `~`, complete common prefix.

    Only reads directory entry names; never opens or reads file contents.
    """
    raw = inp.value or ""
    expanded = os.path.expanduser(raw)
    p = Path(expanded) if expanded else Path.cwd()

    if expanded.endswith(os.sep) or (p.exists() and p.is_dir()):
        directory = p
        prefix = ""
        base_str = str(directory)
        if not base_str.endswith(os.sep):
            base_str += os.sep
    else:
        directory = p.parent if str(p.parent) else Path(".")
        prefix = p.name
        base_str = str(directory)
        if not base_str.endswith(os.sep):
            base_str += os.sep

    try:
        entries = sorted(os.listdir(directory))
    except OSError:
        if hint_static is not None:
            hint_static.update(t("tui.io.dir_unreadable", lang=lang))
        return

    matches = [name for name in entries if name.startswith(prefix)]
    if not matches:
        if hint_static is not None:
            hint_static.update(t("tui.io.no_match", lang=lang))
        return

    if len(matches) == 1:
        full = base_str + matches[0]
        try:
            if (Path(base_str) / matches[0]).is_dir():
                full += os.sep
        except OSError:
            pass
        inp.value = full
        inp.cursor_position = len(full)
        if hint_static is not None:
            hint_static.update("")
        return

    common = os.path.commonprefix(matches)
    if len(common) > len(prefix):
        new_val = base_str + common
        inp.value = new_val
        inp.cursor_position = len(new_val)
    if hint_static is not None:
        preview = ", ".join(matches[:5]) + (" ..." if len(matches) > 5 else "")
        hint_static.update(preview)


def _handle_path_tab(screen: BaseModal, event: Any, input_ids: tuple[str, ...], hint_id: str) -> bool:
    if event.key != "tab":
        return False
    focused = screen.app.focused
    if isinstance(focused, Input) and focused.id in input_ids:
        event.stop()
        event.prevent_default()
        lang = screen.app.vault.lang  # type: ignore[attr-defined]
        try:
            hint = screen.query_one(f"#{hint_id}", Static)
        except Exception:
            hint = None
        complete_path_input(focused, hint, lang)
        focused.focus()
        return True
    return False


class ImportWizardModal(BaseModal):
    """Staged import wizard: format + path -> parse (thread) -> summary & first-50
    non-secret preview -> conflict strategy -> confirm via button or Ctrl+Y.
    """

    BINDINGS = [
        Binding("ctrl+y", "confirm_import_key", priority=True, show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._staged: list[tuple[str, dict[str, Any]]] = []
        self._skipped = 0
        self._parsed_ok = False
        self._busy = False
        self._preview_table_ready = False

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        with Vertical(classes="modal-box modal-wide"):
            yield PlainStatic(t("tui.imp.title", lang=lang), classes="modal-title")
            with RadioSet(classes="radio-inline", id="imp-fmt"):
                yield RadioButton("JSON", id="imp-fmt-json", value=True)
                yield RadioButton("CSV", id="imp-fmt-csv")
                yield RadioButton(t("tui.imp.fmt_browser", lang=lang), id="imp-fmt-browser")
            with Horizontal(classes="form-row"):
                yield PlainLabel(t("tui.imp.path_label", lang=lang), classes="form-label")
                yield Input(placeholder=t("tui.imp.path_ph", lang=lang), id="imp-path")
                yield Button(t("tui.imp.parse", lang=lang), id="btn-imp-parse", compact=True)
            yield PlainStatic(t("tui.imp.path_tab_hint", lang=lang), id="imp-path-hint", classes="label-line")
            yield PlainStatic("", id="imp-summary", classes="label-line")
            with RadioSet(classes="radio-inline", id="imp-strategy"):
                yield RadioButton(t("tui.imp.st_skip", lang=lang), id="imp-st-skip", value=True)
                yield RadioButton(t("tui.imp.st_overwrite", lang=lang), id="imp-st-overwrite")
                yield RadioButton(t("tui.imp.st_keep", lang=lang), id="imp-st-keep")
            yield PlainStatic(t("tui.imp.preview_caption", lang=lang, n=50), classes="label-line")
            yield DataTable(id="preview-table", cursor_type="row", zebra_stripes=True)
            yield PlainStatic("", id="imp-error", classes="modal-error")
            yield Horizontal(
                Button(t("tui.btn.cancel", lang=lang), id="btn-imp-cancel", compact=True),
                Button(t("tui.imp.commit", lang=lang), id="btn-imp-commit", variant="primary", compact=True, disabled=True),
                classes="button-row",
            )

    def on_mount(self) -> None:
        table = self.query_one("#preview-table", DataTable)
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        table.add_columns(
            t("tui.col.platform", lang=lang),
            t("tui.col.username", lang=lang),
            t("tui.col.title", lang=lang),
            t("tui.col.url", lang=lang),
        )
        self._preview_table_ready = True
        self._refresh_preview_ui()
        self.call_after_refresh(self._refresh_preview_ui)
        self.query_one("#imp-path", Input).focus()

    def _fmt(self) -> str:
        if self.query_one("#imp-fmt-browser", RadioButton).value:
            return "browser"
        if self.query_one("#imp-fmt-csv", RadioButton).value:
            return "csv"
        return "json"

    def _strategy(self) -> str:
        if self.query_one("#imp-st-overwrite", RadioButton).value:
            return "overwrite"
        if self.query_one("#imp-st-keep", RadioButton).value:
            return "keep"
        return "skip"

    def _set_error(self, msg: str) -> None:
        if self.is_mounted:
            self.query_one("#imp-error", Static).update(msg)

    def _refresh_preview_ui(self) -> None:
        if not self.is_mounted:
            return
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        vault = self.app.vault  # type: ignore[attr-defined]
        commit_btn = self.query_one("#btn-imp-commit", Button)
        commit_btn.label = t("tui.imp.commit", lang=lang)
        parse_btn = self.query_one("#btn-imp-parse", Button)
        parse_btn.disabled = self._busy

        if not self._parsed_ok:
            commit_btn.disabled = True
            self.query_one("#imp-summary", Static).update(t("tui.imp.not_parsed", lang=lang))
            return

        plan = service.preview_import(vault, self._staged, self._skipped)
        n_new = len(plan.new_items)
        n_conf = len(plan.conflicts)
        self.query_one("#imp-summary", Static).update(
            t("tui.imp.summary", lang=lang, new=n_new, dup=plan.dup_count, conf=n_conf, skip=plan.skipped_invalid)
        )
        st = self._strategy()
        if st == "overwrite":
            info = t("tui.imp.st_info_overwrite", lang=lang, new=n_new, upd=n_conf)
        elif st == "keep":
            info = t("tui.imp.st_info_keep", lang=lang, add=n_new + n_conf)
        else:
            info = t("tui.imp.st_info_skip", lang=lang, new=n_new)
        summary_text = t("tui.imp.summary", lang=lang, new=n_new, dup=plan.dup_count, conf=n_conf, skip=plan.skipped_invalid)
        self.query_one("#imp-summary", Static).update(summary_text + " | " + info)
        has_importable = (n_new > 0) or (n_conf > 0 and st != "skip")
        commit_btn.disabled = (not has_importable) or self._busy

        # Preview table: first 50 staged entries, NON-SECRET columns only (never password / fields)
        table = self.query_one("#preview-table", DataTable)
        if self._preview_table_ready:
            table.clear()
            for pname, e in self._staged[:50]:
                table.add_row(
                    Text(str(pname)),
                    Text(str(e.get("username", "") or "")[:24]),
                    Text(str(e.get("title", "") or "")[:24]),
                    Text(str(e.get("url", "") or "")[:40]),
                )

    def _parse(self) -> None:
        if self._busy:
            return
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        raw_path = self.query_one("#imp-path", Input).value.strip()
        if not raw_path:
            self._set_error(t("tui.io.path_required", lang=lang))
            return
        path = Path(raw_path).expanduser()
        fmt = self._fmt()

        self._busy = True
        self._parsed_ok = False
        self._set_error("")
        self.query_one("#btn-imp-parse", Button).label = t("tui.imp.parsing", lang=lang)
        self._refresh_preview_ui()
        asyncio.create_task(self._parse_async(path, fmt, lang))

    async def _parse_async(self, path: Path, fmt: str, lang: str) -> None:
        try:
            staged, skipped = await asyncio.to_thread(service.parse_import_file, path, fmt)
        except service.ServiceError as exc:
            if self.is_mounted:
                self._busy = False
                self.query_one("#btn-imp-parse", Button).label = t("tui.imp.parse", lang=lang)
                self._parsed_ok = False
                self._refresh_preview_ui()
                self._set_error(exc.message(lang))
            return
        except Exception as exc:
            if self.is_mounted:
                self._busy = False
                self.query_one("#btn-imp-parse", Button).label = t("tui.imp.parse", lang=lang)
                self._parsed_ok = False
                self._refresh_preview_ui()
                self._set_error(t("tui.imp.parse_fail", lang=lang, err=str(exc)[:120]))
            return

        if not self.is_mounted:
            return
        self._busy = False
        self.query_one("#btn-imp-parse", Button).label = t("tui.imp.parse", lang=lang)
        self._staged = list(staged)
        self._skipped = int(skipped)
        self._parsed_ok = True
        self._set_error("")
        self._refresh_preview_ui()

    def _commit(self, *, force: bool = False) -> None:
        if self._busy or not self._parsed_ok:
            return
        btn = self.query_one("#btn-imp-commit", Button)
        if btn.disabled and not force:
            return
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        strategy = self._strategy()
        session = self.app.session  # type: ignore[attr-defined]
        vault_app = self.app

        self._busy = True
        btn.disabled = True
        self._set_error("")
        self.query_one("#imp-summary", Static).update(t("tui.imp.committing", lang=lang))

        def _blocking() -> tuple[int, int]:
            with session.lock:
                if not force and session.external_modified():
                    raise service.ServiceError("service.external_modified")
                fresh_plan = service.preview_import(session.vault, self._staged, self._skipped)
                return service.commit_import(session.vault, fresh_plan, strategy)

        async def _run() -> None:
            try:
                added, updated = await asyncio.to_thread(_blocking)
            except service.ServiceError as exc:
                if not self.is_mounted:
                    return
                self._busy = False
                self._refresh_preview_ui()
                if exc.code == "service.external_modified":
                    def _choice(ch: Any) -> None:
                        if ch == "reload":
                            vault_app._reload_after_conflict()  # type: ignore[attr-defined]
                            self.call_after_refresh(self._refresh_preview_ui)
                        elif ch == "overwrite":
                            self._commit(force=True)
                    vault_app.show_modal(ExternalConflictModal(), callback=_choice)  # type: ignore[attr-defined]
                else:
                    self._set_error(exc.message(lang))
                return
            except Exception as exc:
                if not self.is_mounted:
                    return
                self._busy = False
                self._refresh_preview_ui()
                self._set_error(str(exc)[:150])
                return

            if not self.is_mounted:
                return
            vault_app.last_saved_at = time.strftime("%H:%M:%S")  # type: ignore[attr-defined]
            vault_app.external_flag = False  # type: ignore[attr-defined]
            ms = vault_app.main_screen  # type: ignore[attr-defined]
            if ms is not None:
                ms.refresh_all()
            self.dismiss((added, updated))

        asyncio.create_task(_run())

    def action_confirm_import_key(self) -> None:
        if not self._busy and self._parsed_ok and not self.query_one("#btn-imp-commit", Button).disabled:
            self._commit()

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        # Recompute summary/preview state when conflict strategy or format toggles
        self._refresh_preview_ui()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "imp-path":
            event.stop()
            self._parse()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "btn-imp-cancel":
            if not self._busy:
                self.dismiss(None)
        elif bid == "btn-imp-parse":
            self._parse()
        elif bid == "btn-imp-commit":
            self._commit()

    def on_key(self, event: Any) -> None:
        if _handle_path_tab(self, event, ("imp-path",), "imp-path-hint"):
            return
        super().on_key(event)


class ExportWizardModal(BaseModal):
    """Plaintext JSON/CSV export with mandatory acknowledgement checkbox and overwrite confirm."""

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self._path_edited = False

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        default_path = _default_export_path("json")
        with Vertical(classes="modal-box modal-wide"):
            yield PlainStatic(t("tui.exp.title", lang=lang), classes="modal-title")
            with RadioSet(classes="radio-inline", id="exp-fmt"):
                yield RadioButton("JSON", id="exp-fmt-json", value=True)
                yield RadioButton("CSV", id="exp-fmt-csv")
            with Horizontal(classes="form-row"):
                yield PlainLabel(t("tui.exp.path_label", lang=lang), classes="form-label")
                yield Input(value=default_path, id="exp-path")
            yield PlainStatic(t("tui.exp.tab_hint", lang=lang), id="exp-path-hint", classes="label-line")
            yield Checkbox(t("tui.exp.ack", lang=lang), value=False, id="exp-ack")
            yield PlainStatic(t("tui.exp.warn", lang=lang), classes="modal-warn")
            yield PlainStatic("", id="exp-error", classes="modal-error")
            yield Horizontal(
                Button(t("tui.btn.cancel", lang=lang), id="btn-exp-cancel", compact=True),
                Button(t("tui.exp.submit", lang=lang), id="btn-exp-submit", variant="primary", compact=True, disabled=True),
                classes="button-row",
            )

    def on_mount(self) -> None:
        self._refresh_submit_state()
        self.call_after_refresh(self._refresh_submit_state)
        self.query_one("#exp-path", Input).focus()

    def _fmt(self) -> str:
        return "csv" if self.query_one("#exp-fmt-csv", RadioButton).value else "json"

    def _refresh_submit_state(self) -> None:
        if not self.is_mounted:
            return
        ack = self.query_one("#exp-ack", Checkbox).value
        has_path = bool(self.query_one("#exp-path", Input).value.strip())
        btn = self.query_one("#btn-exp-submit", Button)
        btn.disabled = (not ack) or (not has_path) or self._busy

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        self._refresh_submit_state()

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        # Update default extension when format changes (keep timestamped default path fresh)
        p = self.query_one("#exp-path", Input)
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        fmt = self._fmt()
        p.value = _default_export_path("csv" if fmt == "csv" else "json")
        self._refresh_submit_state()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "exp-path":
            self._refresh_submit_state()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "exp-path":
            event.stop()
            self._try_export()

    def _set_error(self, msg: str) -> None:
        if self.is_mounted:
            self.query_one("#exp-error", Static).update(msg)

    def _try_export(self) -> None:
        if self._busy:
            return
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        if not self.query_one("#exp-ack", Checkbox).value:
            self._set_error(t("tui.exp.ack_required", lang=lang))
            return
        raw = self.query_one("#exp-path", Input).value.strip()
        if not raw:
            self._set_error(t("tui.io.path_required", lang=lang))
            return
        dest = Path(raw).expanduser()

        # Never overwrite the live encrypted vault file with a plaintext export.
        try:
            vpath = self.app.vault.path  # type: ignore[attr-defined]
            if vpath is not None and dest.resolve() == Path(vpath).resolve():
                self._set_error(t("tui.exp.no_overwrite_vault", lang=lang))
                return
        except OSError:
            pass

        if dest.exists():
            def _confirmed(yes: Any) -> None:
                if yes is True:
                    self._do_export(dest, overwrite=True)

            self.app.show_modal(  # type: ignore[attr-defined]
                ConfirmModal(
                    t("tui.exp.overwrite_title", lang=lang),
                    t("tui.exp.overwrite_body", lang=lang, path=str(dest)),
                ),
                callback=_confirmed,
            )
            return
        self._do_export(dest, overwrite=False)

    def _do_export(self, dest: Path, *, overwrite: bool) -> None:
        fmt = self._fmt()
        session = self.app.session  # type: ignore[attr-defined]
        vault_app = self.app
        self._busy = True
        self._refresh_submit_state()

        def _blocking() -> Path:
            with session.lock:
                return service.export_file(vault_app.vault, dest, fmt, overwrite=overwrite)  # type: ignore[attr-defined]

        async def _run() -> None:
            try:
                out_path = await asyncio.to_thread(_blocking)
            except Exception as exc:
                if not self.is_mounted:
                    return
                self._busy = False
                self._refresh_submit_state()
                self._set_error(str(exc)[:150])
                return
            if not self.is_mounted:
                return
            lang = vault_app.vault.lang  # type: ignore[attr-defined]
            vault_app.set_status(t("tui.exp.done", lang=lang, path=str(out_path)), "success")  # type: ignore[attr-defined]
            self.dismiss(out_path)

        asyncio.create_task(_run())

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "btn-exp-cancel":
            if not self._busy:
                self.dismiss(None)
        elif bid == "btn-exp-submit":
            self._try_export()

    def on_key(self, event: Any) -> None:
        if _handle_path_tab(self, event, ("exp-path",), "exp-path-hint"):
            return
        super().on_key(event)
