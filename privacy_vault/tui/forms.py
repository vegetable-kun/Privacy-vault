"""Form modals for Commit 3: entry editor (WYSIWYG), password generator,
master-password change (Scrypt in thread) and platform management.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Label, ListView, RadioButton, RadioSet, Static

from .. import service
from ..constants import MIN_MASTER_LEN
from ..i18n import t
from ..passwords import GEN_DEFAULT_LEN, GEN_MAX_LEN, GEN_MIN_LEN, generate_password
from .modals import BaseModal, ConfirmModal, ExternalConflictModal
from .widgets import PlatformItem, PlainLabel, PlainStatic

_FORM_ID_COUNTER = 0


class GeneratorModal(BaseModal):
    """Password generator settings + candidate preview with regenerate / adopt."""

    def __init__(self) -> None:
        super().__init__()
        self._candidate: str = ""

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        with Vertical(classes="modal-box modal-wide"):
            yield PlainStatic(t("tui.gen.title", lang=lang), classes="modal-title")
            with Horizontal(classes="form-row"):
                yield PlainLabel(t("tui.gen.len_label", lang=lang), classes="form-label")
                yield Input(value=str(GEN_DEFAULT_LEN), type="integer", id="gen-len")
            with RadioSet(id="gen-modes"):
                yield RadioButton(t("tui.gen.mode1", lang=lang), id="gen-mode-1", value=True)
                yield RadioButton(t("tui.gen.mode2", lang=lang), id="gen-mode-2")
                yield RadioButton(t("tui.gen.mode3", lang=lang), id="gen-mode-3")
            yield PlainStatic(t("tui.gen.candidate_label", lang=lang), classes="label-line")
            yield PlainStatic("", id="gen-candidate", classes="modal-body")
            yield PlainStatic(t("tui.gen.hint", lang=lang), classes="modal-warn")
            yield Horizontal(
                Button(t("tui.gen.cancel", lang=lang), id="btn-gen-cancel", compact=True),
                Button(t("tui.gen.again", lang=lang), id="btn-gen-again", compact=True),
                Button(t("tui.gen.use", lang=lang), id="btn-gen-use", variant="primary", compact=True),
                classes="button-row",
            )

    def on_mount(self) -> None:
        self._regenerate()
        self.query_one("#gen-len", Input).focus()

    def _current_mode(self) -> str:
        for mid, code in (("#gen-mode-1", "1"), ("#gen-mode-2", "2"), ("#gen-mode-3", "3")):
            if self.query_one(mid, RadioButton).value:
                return code
        return "1"

    def _regenerate(self) -> None:
        inp = self.query_one("#gen-len", Input)
        raw = (inp.value or "").strip()
        try:
            n = int(raw)
        except ValueError:
            n = GEN_DEFAULT_LEN
        n = max(GEN_MIN_LEN, min(GEN_MAX_LEN, n))
        inp.value = str(n)
        self._candidate = generate_password(n, self._current_mode())
        self.query_one("#gen-candidate", Static).update(self._candidate)

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        self._regenerate()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "gen-len":
            event.stop()
            self._regenerate()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "gen-len":
            raw = (event.value or "").strip()
            if raw.isdigit() and GEN_MIN_LEN <= int(raw) <= GEN_MAX_LEN:
                self._regenerate()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "btn-gen-again":
            self._regenerate()
        elif bid == "btn-gen-use":
            self.dismiss(self._candidate)
        elif bid == "btn-gen-cancel":
            self.dismiss(None)

    def on_key(self, event: Any) -> None:
        if event.key == "f5":
            event.stop()
            event.prevent_default()
            self._regenerate()
            return
        super().on_key(event)


class EntryFormModal(BaseModal):
    """What-you-see-is-what-you-get add/edit entry form.

    - Prefilled values are edited directly; clearing a field clears it (no `-` syntax).
    - Username must be non-blank (trimmed); password may be empty and is NEVER stripped.
    - `fields` rows: `[key Input] [value Input] [delete button]`; validated with
      `service.normalize_fields_rows` before closing; on validation error stays open.
    - Dismisses with `("save", payload)` or `None` (cancel / Esc).
    """

    def __init__(
        self,
        *,
        entry: dict[str, Any] | None = None,
        platform: str = "",
        preset: dict[str, Any] | None = None,
        is_edit: bool | None = None,
    ) -> None:
        super().__init__()
        src: dict[str, Any] = {}
        if entry is not None:
            src.update(entry)
        elif preset is not None:
            src.update(preset)
        if entry is None and preset is not None and platform == "":
            platform = str(src.get("platform", "") or "")
        if not platform:
            platform = str(src.get("platform", "") or "")
        self._is_edit = (entry is not None) if is_edit is None else is_edit
        self._init_platform = str(platform or src.get("platform", "") or "")
        self._init_username = str(src.get("username", "") or "")
        self._init_password = src.get("password", "") if src.get("password") is not None else ""
        self._init_password = str(self._init_password)
        self._init_title = str(src.get("title", "") or "")
        self._init_url = str(src.get("url", "") or "")
        tags_val = src.get("tags", "")
        self._init_tags = tags_val if isinstance(tags_val, str) else service.format_tags(tags_val)
        self._init_notes = str(src.get("notes", "") or "")
        fval = src.get("fields") or {}
        self._init_fields: list[tuple[str, str]] = (
            [(str(k), str(v)) for k, v in fval.items()] if isinstance(fval, dict) else []
        )

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        title_text = t("tui.form.edit_title", lang=lang) if self._is_edit else t("tui.form.add_title", lang=lang)
        with Vertical(classes="modal-box modal-wide form-box"):
            yield PlainStatic(title_text, classes="modal-title")
            with VerticalScroll(classes="form-scroll"):
                with Horizontal(classes="form-row"):
                    yield PlainLabel(t("tui.form.platform", lang=lang), classes="form-label")
                    yield Input(value=self._init_platform, id="form-platform")
                with Horizontal(classes="form-row"):
                    yield PlainLabel(t("tui.form.username", lang=lang), classes="form-label")
                    yield Input(value=self._init_username, id="form-username")
                with Horizontal(classes="form-row"):
                    yield PlainLabel(t("tui.form.password", lang=lang), classes="form-label")
                    yield Input(value=self._init_password, password=True, id="form-password")
                    yield Button("F3", id="btn-form-pwd-vis", compact=True)
                    yield Button("F2 " + t("tui.sc.gen", lang=lang), id="btn-form-gen", compact=True)
                with Horizontal(classes="form-row"):
                    yield PlainLabel(t("tui.form.title", lang=lang), classes="form-label")
                    yield Input(value=self._init_title, id="form-title")
                with Horizontal(classes="form-row"):
                    yield PlainLabel(t("tui.form.url", lang=lang), classes="form-label")
                    yield Input(value=self._init_url, id="form-url")
                with Horizontal(classes="form-row"):
                    yield PlainLabel(t("tui.form.tags", lang=lang), classes="form-label")
                    yield Input(value=self._init_tags, id="form-tags")
                with Horizontal(classes="form-row"):
                    yield PlainLabel(t("tui.form.notes", lang=lang), classes="form-label")
                    yield Input(value=self._init_notes, id="form-notes")

                with Horizontal(classes="button-row fields-head"):
                    yield PlainLabel(t("tui.form.fields_label", lang=lang), classes="form-label")
                    yield Button(t("tui.form.add_field", lang=lang), id="btn-field-add", compact=True)
                yield Vertical(id="fields-container")
                yield PlainStatic(t("tui.form.hint", lang=lang), classes="modal-warn")
            yield PlainStatic("", id="form-error", classes="modal-error")
            yield Horizontal(
                Button(t("tui.btn.cancel", lang=lang), id="btn-form-cancel", compact=True),
                Button(t("tui.form.save", lang=lang), id="btn-form-save", variant="primary", compact=True),
                classes="button-row",
            )

    def on_mount(self) -> None:
        for k, v in self._init_fields:
            self._add_field_row(k, v)
        self.query_one("#form-username", Input).focus()

    def _field_rows_containers(self) -> list[Any]:
        return list(self.query("#fields-container .field-row"))

    def _add_field_row(self, k: str = "", v: str = "") -> Any:
        global _FORM_ID_COUNTER
        _FORM_ID_COUNTER += 1
        idx = _FORM_ID_COUNTER
        row = Horizontal(
            Input(value=k, placeholder=t("tui.form.field_key_ph", lang=self.app.vault.lang), classes="field-key", id=f"fkey-{idx}"),  # type: ignore[attr-defined]
            Input(value=v, placeholder=t("tui.form.field_val_ph", lang=self.app.vault.lang), classes="field-val", id=f"fval-{idx}"),  # type: ignore[attr-defined]
            Button("✕", classes="field-del", id=f"fdel-{idx}", compact=True),
            classes="field-row",
        )
        self.query_one("#fields-container", Vertical).mount(row)
        return row

    def _focus_row_key(self, row: Any) -> None:
        try:
            if self.is_mounted and row.is_mounted:
                row.query(".field-key").first(Input).focus()
        except Exception:
            pass

    def _toggle_pwd_mask(self) -> None:
        inp = self.query_one("#form-password", Input)
        inp.password = not inp.password

    def on_input_blurred(self, event: Input.Blurred) -> None:
        if event.input.id == "form-password":
            # Micro-default: password input auto re-masks when focus leaves it.
            event.input.password = True

    def _set_error(self, msg: str) -> None:
        if self.is_mounted:
            self.query_one("#form-error", Static).update(msg)

    def _collect_rows(self) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = []
        for container in self._field_rows_containers():
            k_inp = container.query(".field-key").first(Input)
            v_inp = container.query(".field-val").first(Input)
            rows.append((k_inp.value, v_inp.value))
        return rows

    def _validate_payload(self) -> dict[str, Any]:
        platform = self.query_one("#form-platform", Input).value.strip().lower()
        username = self.query_one("#form-username", Input).value.strip()
        password = self.query_one("#form-password", Input).value  # NEVER strip password
        if not service._is_valid_platform(platform):
            raise service.ServiceError("service.invalid_platform")
        if not username:
            raise service.ServiceError("service.username_required")
        fields_dict = service.normalize_fields_rows(self._collect_rows())
        return {
            "platform": platform,
            "username": username,
            "password": password,
            "title": self.query_one("#form-title", Input).value.strip(),
            "url": self.query_one("#form-url", Input).value.strip(),
            "tags": service.parse_tags(self.query_one("#form-tags", Input).value),
            "notes": self.query_one("#form-notes", Input).value,
            "fields": fields_dict,
        }

    def _submit(self) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        try:
            payload = self._validate_payload()
        except service.ServiceError as exc:
            self._set_error(exc.message(lang))
            return
        self.dismiss(("save", payload))

    def open_generator(self) -> None:
        def _adopt(cand: Any) -> None:
            if isinstance(cand, str) and cand:
                self.query_one("#form-password", Input).value = cand

        self.app.show_modal(GeneratorModal(), callback=_adopt)  # type: ignore[attr-defined]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "btn-form-save":
            self._submit()
        elif bid == "btn-form-cancel":
            self.dismiss(None)
        elif bid == "btn-form-pwd-vis":
            self._toggle_pwd_mask()
        elif bid == "btn-form-gen":
            self.open_generator()
        elif bid == "btn-field-add":
            row = self._add_field_row("", "")
            self.call_after_refresh(lambda: self._focus_row_key(row))
        elif "field-del" in bid or event.button.has_class("field-del"):
            parent = event.button.parent
            if parent is not None:
                parent.remove()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._submit()

    def on_key(self, event: Any) -> None:
        if event.key == "f2":
            event.stop()
            event.prevent_default()
            self.open_generator()
            return
        if event.key == "f3":
            event.stop()
            event.prevent_default()
            self._toggle_pwd_mask()
            return
        if event.key == "ctrl+s":
            event.stop()
            event.prevent_default()
            self._submit()
            return
        super().on_key(event)


class ChangeMasterModal(BaseModal):
    """Change master password dialog (runs Scrypt + jitter sleep in worker thread)."""

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self._done = False

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        with Vertical(classes="modal-box modal-wide"):
            yield PlainStatic(t("tui.mp.title", lang=lang), classes="modal-title")
            with Horizontal(classes="form-row"):
                yield PlainLabel(t("tui.mp.old", lang=lang), classes="form-label")
                yield Input(password=True, id="mp-old")
            with Horizontal(classes="form-row"):
                yield PlainLabel(t("tui.mp.new", lang=lang), classes="form-label")
                yield Input(password=True, id="mp-new")
            with Horizontal(classes="form-row"):
                yield PlainLabel(t("tui.mp.confirm", lang=lang), classes="form-label")
                yield Input(password=True, id="mp-confirm")
            with Horizontal(classes="tools-row"):
                yield Button(t("tui.mp.toggle_vis", lang=lang), id="btn-mp-vis", compact=True)
                yield Button("F2 " + t("tui.sc.gen", lang=lang), id="btn-mp-gen", compact=True)
            yield PlainStatic(t("tui.mp.hint", lang=lang, n=MIN_MASTER_LEN), classes="modal-warn")
            yield PlainStatic("", id="mp-status")
            yield PlainStatic("", id="mp-error", classes="modal-error")
            yield Horizontal(
                Button(t("tui.btn.cancel", lang=lang), id="btn-mp-cancel", compact=True),
                Button(t("tui.mp.submit", lang=lang), id="btn-mp-ok", variant="primary", compact=True),
                classes="button-row",
            )

    def on_mount(self) -> None:
        self.query_one("#mp-old", Input).focus()

    def _toggle_vis(self) -> None:
        cur = self.query_one("#mp-old", Input).password
        for mid in ("#mp-old", "#mp-new", "#mp-confirm"):
            self.query_one(mid, Input).password = not cur

    def _fill_generated(self, cand: Any) -> None:
        if isinstance(cand, str) and cand:
            # Adopted generated password fills BOTH new and confirm fields (no re-typing).
            self.query_one("#mp-new", Input).value = cand
            self.query_one("#mp-confirm", Input).value = cand

    def _set_error(self, msg: str) -> None:
        if self.is_mounted and not self._done:
            self.query_one("#mp-error", Static).update(msg)

    def _set_status(self, msg: str) -> None:
        if self.is_mounted and not self._done:
            self.query_one("#mp-status", Static).update(msg)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "btn-mp-cancel":
            if not self._busy:
                self.dismiss(False)
        elif bid == "btn-mp-ok":
            self._submit(force=False)
        elif bid == "btn-mp-vis":
            self._toggle_vis()
        elif bid == "btn-mp-gen":
            self.app.show_modal(GeneratorModal(), callback=self._fill_generated)  # type: ignore[attr-defined]

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._submit(force=False)

    def on_key(self, event: Any) -> None:
        if event.key == "f2":
            event.stop()
            event.prevent_default()
            self.app.show_modal(GeneratorModal(), callback=self._fill_generated)  # type: ignore[attr-defined]
            return
        if event.key == "escape" and self._busy:
            event.stop()
            event.prevent_default()
            return
        super().on_key(event)

    def _submit(self, *, force: bool) -> None:
        if self._busy or self._done:
            return
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        old = self.query_one("#mp-old", Input).value
        new = self.query_one("#mp-new", Input).value
        conf = self.query_one("#mp-confirm", Input).value

        # Fast local validation before spawning thread
        if len(new) < MIN_MASTER_LEN:
            self._set_error(service.ServiceError("service.password_too_short", n=MIN_MASTER_LEN).message(lang))
            return
        if new != conf:
            self._set_error(service.ServiceError("service.password_mismatch").message(lang))
            return

        self._busy = True
        self.query_one("#btn-mp-ok", Button).disabled = True
        self._set_error("")
        self._set_status(t("tui.mp.working", lang=lang))

        sleep_fn = self.app.sleep_fn or time.sleep  # type: ignore[attr-defined]
        session = self.app.session  # type: ignore[attr-defined]
        vault_app = self.app

        def _blocking() -> None:
            session.run_write(
                lambda v: service.change_master_password(
                    v, old, new, confirm_password=conf, sleep_fn=sleep_fn, save=False
                ),
                force=force,
            )

        asyncio.create_task(self._run_async(_blocking, lang))

    async def _run_async(self, fn: Callable[[], None], lang: str) -> None:
        try:
            await asyncio.to_thread(fn)
        except service.ServiceError as exc:
            if self._done or not self.is_mounted:
                return
            self._busy = False
            self.query_one("#btn-mp-ok", Button).disabled = False
            self._set_status("")
            if exc.code == "service.external_modified":
                def _choice(ch: Any) -> None:
                    if ch == "reload":
                        self.app._reload_after_conflict()  # type: ignore[attr-defined]
                    elif ch == "overwrite":
                        self._submit(force=True)
                self.app.show_modal(ExternalConflictModal(), callback=_choice)  # type: ignore[attr-defined]
            else:
                self._set_error(exc.message(lang))
            return
        except Exception as exc:
            if self._done or not self.is_mounted:
                return
            self._busy = False
            self.query_one("#btn-mp-ok", Button).disabled = False
            self._set_status("")
            self._set_error(str(exc))
            return

        if self._done or not self.is_mounted:
            return
        self._done = True
        vault_app = self.app
        vault_app.last_saved_at = time.strftime("%H:%M:%S")  # type: ignore[attr-defined]
        vault_app.external_flag = False  # type: ignore[attr-defined]
        ms = vault_app.main_screen  # type: ignore[attr-defined]
        if ms is not None:
            ms.refresh_all()
        vault_app.set_status(t("tui.mp.changed_ok", lang=lang), "success")  # type: ignore[attr-defined]
        self.dismiss(True)


class PlatformManageModal(BaseModal):
    """Rename or delete platforms with confirmation and inline errors."""

    def __init__(self) -> None:
        super().__init__()

    def compose(self) -> ComposeResult:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        with Vertical(classes="modal-box modal-wide"):
            yield PlainStatic(t("tui.pm.title", lang=lang), classes="modal-title")
            yield ListView(id="pm-list")
            with Horizontal(classes="form-row"):
                yield PlainLabel(t("tui.pm.new_name", lang=lang), classes="form-label")
                yield Input(id="pm-rename-input")
            yield PlainStatic("", id="pm-error", classes="modal-error")
            yield Horizontal(
                Button(t("tui.pm.rename", lang=lang), id="btn-pm-rename", variant="primary", compact=True),
                Button(t("tui.pm.delete", lang=lang), id="btn-pm-delete", variant="error", compact=True),
                Button(t("tui.btn.close", lang=lang), id="btn-pm-close", compact=True),
                classes="button-row",
            )

    def on_mount(self) -> None:
        self._reload_platforms()

    def _selected_platform(self) -> str | None:
        lv = self.query_one("#pm-list", ListView)
        if lv.index is None:
            return None
        idx = lv.index
        if 0 <= idx < len(lv.children):
            ch = lv.children[idx]
            if isinstance(ch, PlatformItem):
                return ch.platform_name
        return None

    def _reload_platforms(self, prefer: str | None = None) -> None:
        lv = self.query_one("#pm-list", ListView)
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        plats = service.list_platforms(self.app.vault)  # type: ignore[attr-defined]
        prev = prefer if prefer is not None else self._selected_platform()
        names = [n for n, _ in plats]
        items = [PlatformItem(n, f"{n} ({c})") for n, c in plats]
        lv.clear()
        if items:
            lv.extend(items)
        target = names.index(prev) if (prev and prev in names) else 0

        def _restore() -> None:
            if lv.is_mounted and lv.children:
                lv.index = min(target, len(lv.children) - 1)

        lv.call_after_refresh(_restore)
        self.query_one("#pm-rename-input", Input).value = prev or ""
        has = bool(plats)
        self.query_one("#btn-pm-rename", Button).disabled = not has
        self.query_one("#btn-pm-delete", Button).disabled = not has

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if event.list_view.id == "pm-list" and isinstance(event.item, PlatformItem):
            self.query_one("#pm-rename-input", Input).value = event.item.platform_name or ""

    def _show_err(self, msg: str) -> None:
        if self.is_mounted:
            self.query_one("#pm-error", Static).update(msg)

    def _do_rename(self) -> None:
        old = self._selected_platform()
        new = self.query_one("#pm-rename-input", Input).value
        if not old:
            self._show_err(t("tui.pm.select_first", lang=self.app.vault.lang))  # type: ignore[attr-defined]
            return

        def _ok(new_name: Any) -> None:
            ms = self.app.main_screen  # type: ignore[attr-defined]
            if ms is not None:
                ms.refresh_all()
            self._reload_platforms(prefer=str(new_name))

        self.app.run_session_write(  # type: ignore[attr-defined]
            lambda v: service.rename_platform(v, old, new),
            on_success=_ok,
            on_error=self._show_err,
        )

    def _do_delete(self) -> None:
        lang = self.app.vault.lang  # type: ignore[attr-defined]
        target = self._selected_platform()
        if not target:
            self._show_err(t("tui.pm.select_first", lang=lang))  # type: ignore[attr-defined]
            return
        cnt = next((c for n, c in service.list_platforms(self.app.vault) if n == target), 0)  # type: ignore[attr-defined]
        body = t("tui.pm.delete_body", lang=lang, name=target, n=cnt)

        def _confirmed(yes: Any) -> None:
            if not yes:
                return

            def _ok(_r: Any) -> None:
                ms = self.app.main_screen  # type: ignore[attr-defined]
                if ms is not None:
                    ms.refresh_all()
                self._reload_platforms()

            self.app.run_session_write(  # type: ignore[attr-defined]
                lambda v: service.delete_platform(v, target),
                on_success=_ok,
                on_error=self._show_err,
            )

        self.app.show_modal(ConfirmModal(t("tui.pm.delete_title", lang=lang), body), callback=_confirmed)  # type: ignore[attr-defined]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "btn-pm-rename":
            self._do_rename()
        elif bid == "btn-pm-delete":
            self._do_delete()
        elif bid == "btn-pm-close":
            self.dismiss(None)
