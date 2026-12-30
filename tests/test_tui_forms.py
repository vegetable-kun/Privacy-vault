"""Headless tests for Commit 3 forms, generator, platform manager, master password and lock screen."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from textual.widgets import Button, Input, ListView, RadioButton, Static  # noqa: E402

from privacy_vault import service  # noqa: E402
from privacy_vault.storage import load_vault, save_vault  # noqa: E402
from privacy_vault.tui import forms, modals  # noqa: E402
from privacy_vault.tui.lock import LockScreen  # noqa: E402

try:  # works both under `unittest discover -s tests` and `unittest tests.test_tui_forms`
    from test_tui_app import TuiTestBase  # type: ignore
except ImportError:  # pragma: no cover
    from tests.test_tui_app import TuiTestBase  # type: ignore


async def wait_until(pred, timeout_s: float = 3.0, step: float = 0.03) -> bool:
    import asyncio
    import time
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if pred():
            return True
        await asyncio.sleep(step)
    return bool(pred())


class EntryFormAndGeneratorTests(TuiTestBase):
    async def test_add_form_validation_password_spaces_fields_and_autosave(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None
            table = ms.query_one("#entries-table")  # non-focus dependency check

            await pilot.press("a")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, forms.EntryFormModal)
            modal = app.screen
            assert isinstance(modal, forms.EntryFormModal)

            pw_inp = modal.query_one("#form-password", Input)
            self.assertTrue(pw_inp.password)  # masked by default in form

            # Invalid empty platform -> stays open with inline error
            modal.query_one("#form-platform", Input).value = ""
            modal.query_one("#form-username", Input).value = "myuser"
            modal.query_one("#btn-form-save", Button).press()
            await self.settle(pilot, 2)
            self.assertIs(app.screen, modal)
            self.assertTrue(str(modal.query_one("#form-error", Static).render()).strip())

            # Whitespace-only username -> stays open
            modal.query_one("#form-platform", Input).value = "docker"
            modal.query_one("#form-username", Input).value = "   "
            modal.query_one("#btn-form-save", Button).press()
            await self.settle(pilot, 2)
            self.assertIs(app.screen, modal)

            # Valid username, password with leading/trailing spaces (NEVER stripped)
            modal.query_one("#form-username", Input).value = "  myuser  "
            pw_inp.value = "  pass with spaces  "
            # F3 toggles mask, blur re-masks automatically
            pw_inp.focus()
            await self.settle(pilot, 2)
            await pilot.press("f3")
            await self.settle(pilot, 2)
            self.assertFalse(pw_inp.password)
            modal.query_one("#form-title", Input).focus()
            await self.settle(pilot, 2)
            self.assertTrue(pw_inp.password)

            # Duplicate custom field keys rejected inline without closing form or saving
            modal.query_one("#btn-field-add", Button).press()
            await self.settle(pilot, 3)
            modal.query_one("#btn-field-add", Button).press()
            await self.settle(pilot, 3)
            rows = modal._field_rows_containers()
            self.assertEqual(len(rows), 2)
            rows[0].query(".field-key").first(Input).value = "api"
            rows[0].query(".field-val").first(Input).value = "v1"
            rows[1].query(".field-key").first(Input).value = "api"
            rows[1].query(".field-val").first(Input).value = "v2"
            modal.query_one("#btn-form-save", Button).press()
            await self.settle(pilot, 2)
            self.assertIs(app.screen, modal)
            self.assertTrue(str(modal.query_one("#form-error", Static).render()).strip())
            self.assertNotIn("docker", v.data["platforms"])

            # Fix duplicate -> second key 'note', add a 3rd fully-blank row (ignored)
            rows[1].query(".field-key").first(Input).value = "note"
            rows[1].query(".field-val").first(Input).value = "hello"
            modal.query_one("#btn-field-add", Button).press()
            await self.settle(pilot, 2)
            modal.query_one("#btn-form-save", Button).press()
            await self.settle(pilot, 4)

            self.assertIs(app.screen, ms)  # closed and back to main screen
            self.assertIn("docker", v.data["platforms"])
            saved = v.data["platforms"]["docker"]["entries"][0]
            self.assertEqual(saved["username"], "myuser")  # trimmed
            self.assertEqual(saved["password"], "  pass with spaces  ")  # verbatim spaces kept
            self.assertEqual(saved["fields"], {"api": "v1", "note": "hello"})
            # Persisted to disk atomically with 0600
            from_disk = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            self.assertEqual(from_disk.data["platforms"]["docker"]["entries"][0]["password"], "  pass with spaces  ")
            self.assertTrue(app.last_saved_at)

    async def test_edit_form_wysiwyg_clears_move_platform_and_f2_generator(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None
            _, orig = service.get_entry(v, ms.selected_entry_id())  # type: ignore[assignment]
            orig_id = orig["id"]
            orig_created = orig["created_at"]

            # Wide screen Enter opens edit form (not read-only detail modal)
            ms.query_one("#entries-table").focus()
            await pilot.press("enter")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, forms.EntryFormModal)
            modal = app.screen
            assert isinstance(modal, forms.EntryFormModal)
            self.assertEqual(modal.query_one("#form-password", Input).value, "pw-secret-alpha-111")

            # WYSIWYG: clear title -> empty; move platform to gitlab; delete one field row
            modal.query_one("#form-title", Input).value = ""
            modal.query_one("#form-platform", Input).value = "gitlab"
            del_btns = list(modal.query(".field-del"))
            self.assertTrue(del_btns)
            del_btns[0].press()  # remove first custom field row
            await self.settle(pilot, 2)

            # F2 opens generator even while form input is focused
            modal.query_one("#form-username", Input).focus()
            await pilot.press("f2")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, forms.GeneratorModal)
            gen = app.screen
            assert isinstance(gen, forms.GeneratorModal)

            gen.query_one("#gen-len", Input).value = "30"
            await self.settle(pilot, 2)
            gen.query_one("#gen-mode-3", RadioButton).value = True
            await self.settle(pilot, 3)
            cand1 = gen._candidate
            self.assertEqual(len(cand1), 30)
            self.assertTrue(cand1.isalpha())

            gen.query_one("#btn-gen-again", Button).press()
            await self.settle(pilot, 2)
            cand2 = gen._candidate
            self.assertEqual(len(cand2), 30)
            self.assertNotEqual(cand1, cand2)

            gen.query_one("#btn-gen-use", Button).press()
            await self.settle(pilot, 3)
            self.assertIs(app.screen, modal)
            self.assertEqual(modal.query_one("#form-password", Input).value, cand2)

            modal.query_one("#btn-form-save", Button).press()
            await self.settle(pilot, 5)
            self.assertIs(app.screen, ms)

            # Verify update preserved id/created_at, moved platform and cleared fields on disk
            self.assertIn("github", v.data["platforms"])
            self.assertEqual(len(v.data["platforms"]["github"]["entries"]), 1)  # alice moved out
            gl_entries = v.data["platforms"]["gitlab"]["entries"]
            moved = next(e for e in gl_entries if e["id"] == orig_id)
            self.assertEqual(moved["created_at"], orig_created)
            self.assertEqual(moved["title"], "")
            self.assertEqual(moved["password"], cand2)
            # First field row (sorted fields: api_key then region) was deleted -> only 'region' remains
            self.assertEqual(moved["fields"], {"region": "cn"})

    async def test_external_conflict_cancel_reopens_form_with_user_input(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            await pilot.press("a")
            await self.settle(pilot, 3)
            modal = app.screen
            assert isinstance(modal, forms.EntryFormModal)
            modal.query_one("#form-platform", Input).value = "newplat"
            modal.query_one("#form-username", Input).value = "preserved-user"
            modal.query_one("#form-password", Input).value = "preserved-pw"

            # External process writes disk
            other = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            service.add_entry(other, "otherp", "otheruser", "otherpw")
            save_vault(other)

            modal.query_one("#btn-form-save", Button).press()
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ExternalConflictModal)

            # Choose Cancel -> user's form re-opens with typed values intact
            app.screen.query_one("#btn-conflict-cancel", Button).press()
            await self.settle(pilot, 5)
            self.assertIsInstance(app.screen, forms.EntryFormModal)
            m2 = app.screen
            self.assertEqual(m2.query_one("#form-username", Input).value, "preserved-user")
            self.assertEqual(m2.query_one("#form-password", Input).value, "preserved-pw")
            self.assertEqual(m2.query_one("#form-platform", Input).value, "newplat")

    async def test_delete_confirmation_cancel_default_vim_dd_and_last_platform_removal(self) -> None:
        v = self.make_vault()
        app = self.make_app(v, keymap="standard")
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            # Select gitlab (1 entry) -> press d -> ConfirmModal with Cancel focused
            ms.select_platform("gitlab")
            await self.settle(pilot, 3)
            ms.query_one("#entries-table").focus()
            await pilot.press("d")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ConfirmModal)
            cm = app.screen
            self.assertEqual(app.focused.id, "btn-cancel")
            self.assertIn("gitlab", str(cm.query(".modal-body").first(Static).render()))
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertIn("gitlab", v.data["platforms"])

            # Confirm delete -> last entry removes platform on disk too
            await pilot.press("d")
            await self.settle(pilot, 2)
            app.screen.query_one("#btn-confirm", Button).press()
            await self.settle(pilot, 4)
            self.assertNotIn("gitlab", v.data["platforms"])
            from_disk = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            self.assertNotIn("gitlab", from_disk.data["platforms"])

            # Vim mode: single 'd' does NOT open modal; Esc clears pending; 'dd' opens modal
            app.toggle_keymap()
            await self.settle(pilot, 2)
            self.assertEqual(app.keymap_mode, "vim")
            ms.select_platform("github")
            await self.settle(pilot, 3)
            ms.query_one("#entries-table").focus()
            await pilot.press("d")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)
            self.assertEqual(ms._pending_seq, "d")
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertEqual(ms._pending_seq, "")

            await pilot.press("d", "d")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ConfirmModal)
            await pilot.press("n")  # 'n' cancels confirmation safely
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)
            self.assertEqual(len(v.data["platforms"]["github"]["entries"]), 2)

    async def test_platform_manage_rename_duplicate_error_and_delete_confirm(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            await pilot.press("m")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, forms.PlatformManageModal)
            pm = app.screen
            assert isinstance(pm, forms.PlatformManageModal)
            lv = pm.query_one("#pm-list", ListView)
            await self.settle(pilot, 2)

            # Platforms sorted: github (0), gitlab (1). Rename github -> gh-work
            lv.index = 0
            await self.settle(pilot, 2)
            pm.query_one("#pm-rename-input", Input).value = "gh-work"
            pm.query_one("#btn-pm-rename", Button).press()
            await self.settle(pilot, 4)
            self.assertIn("gh-work", v.data["platforms"])
            self.assertNotIn("github", v.data["platforms"])

            # Duplicate rename gh-work -> gitlab rejected inline in modal
            lv.index = 0  # gh-work now index 0 (gh-work < gitlab)
            await self.settle(pilot, 2)
            pm.query_one("#pm-rename-input", Input).value = "gitlab"
            pm.query_one("#btn-pm-rename", Button).press()
            await self.settle(pilot, 4)
            self.assertIs(app.screen, pm)
            self.assertTrue(str(pm.query_one("#pm-error", Static).render()).strip())
            self.assertIn("gh-work", v.data["platforms"])

            # Delete gitlab -> confirmation modal -> Esc keeps; again -> confirm removes
            lv.index = 1
            await self.settle(pilot, 3)
            pm.query_one("#btn-pm-delete", Button).press()
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ConfirmModal)
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, pm)
            self.assertIn("gitlab", v.data["platforms"])

            pm.query_one("#btn-pm-delete", Button).press()
            await self.settle(pilot, 2)
            app.screen.query_one("#btn-confirm", Button).press()
            await self.settle(pilot, 4)
            self.assertNotIn("gitlab", v.data["platforms"])
            self.assertIs(app.screen, pm)


class MasterPasswordAndLockTests(TuiTestBase):
    async def test_change_master_password_wrong_old_jitter_and_real_reencrypt(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        sleeps: list[float] = []
        app.sleep_fn = lambda s: sleeps.append(s)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            await pilot.press("f4")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, forms.ChangeMasterModal)
            mp = app.screen
            assert isinstance(mp, forms.ChangeMasterModal)

            # Wrong old password -> async worker failure jitter (1.5..2.5s via injected sleep) and stays open
            mp.query_one("#mp-old", Input).value = "wrong-old"
            mp.query_one("#mp-new", Input).value = "brand-new-master"
            mp.query_one("#mp-confirm", Input).value = "brand-new-master"
            mp.query_one("#btn-mp-ok", Button).press()
            # Let Button.Pressed reach _submit, then wait for the background worker
            # to finish and show the error (do not predicate on `_busy is False` alone:
            # it is already False before the queued press message is dispatched).
            ok_wait = await wait_until(
                lambda: mp._busy is False and bool(str(mp.query_one("#mp-error", Static).render()).strip())
            )
            self.assertTrue(ok_wait)
            await self.settle(pilot, 2)
            self.assertIs(app.screen, mp)
            self.assertTrue(str(mp.query_one("#mp-error", Static).render()).strip())
            self.assertEqual(len(sleeps), 1)
            self.assertTrue(1.5 <= sleeps[0] <= 2.5)
            # Disk still decrypts with old password
            load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]

            # Mismatch new vs confirm -> rejected immediately
            mp.query_one("#mp-confirm", Input).value = "different"
            mp.query_one("#btn-mp-ok", Button).press()
            await self.settle(pilot, 2)
            self.assertIs(app.screen, mp)
            self.assertFalse(mp._busy)

            # F2 -> generator adopt fills BOTH new and confirm boxes
            mp.query_one("#mp-new", Input).focus()
            await pilot.press("f2")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, forms.GeneratorModal)
            gen = app.screen
            assert isinstance(gen, forms.GeneratorModal)
            cand = gen._candidate
            gen.query_one("#btn-gen-use", Button).press()
            await self.settle(pilot, 3)
            self.assertIs(app.screen, mp)
            self.assertEqual(mp.query_one("#mp-new", Input).value, cand)
            self.assertEqual(mp.query_one("#mp-confirm", Input).value, cand)

            # Correct old password -> background worker re-encrypts and saves atomically
            mp.query_one("#mp-old", Input).value = self.PW
            mp.query_one("#btn-mp-ok", Button).press()
            done = await wait_until(lambda: isinstance(app.screen, type(ms)), timeout_s=4.0)
            self.assertTrue(done)
            self.assertIs(app.screen, ms)

            # Old password no longer decrypts disk file; new master password decrypts everything
            self.assertIsNone(load_vault(v.path, self.PW, sleep_fn=lambda s: None))  # type: ignore[arg-type]
            reopened = load_vault(v.path, cand, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            self.assertIn("github", reopened.data["platforms"])
            self.assertEqual(
                reopened.data["platforms"]["github"]["entries"][0]["password"],
                "pw-secret-alpha-111",
            )

    async def test_lock_screen_blocks_escape_q_ctrl_c_removes_plaintext_and_3_fail_exit_2(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        sleeps: list[float] = []
        app.sleep_fn = lambda s: sleeps.append(s)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            # Make plaintext visible & search non-empty before locking
            ms.detail_view.toggle_reveal_key("password")
            await self.settle(pilot, 2)
            self.assertTrue(ms.detail_view.is_revealed("password"))

            await pilot.press("f9")
            await self.settle(pilot, 3)
            self.assertTrue(app.locked)
            self.assertIsInstance(app.screen, LockScreen)
            ls = app.screen
            self.assertFalse(ms.detail_view.is_revealed("password"))  # plaintext withdrawn

            # Esc, q, Ctrl+C cannot unlock or dismiss lock screen
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ls)
            await pilot.press("q")  # types into password Input instead of quitting
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ls)
            self.assertTrue(app.is_running)
            self.assertEqual(ls.query_one("#lock-input", Input).value, "q")
            await pilot.press("ctrl+c")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ls)
            self.assertTrue(app.locked)

            # Three wrong attempts -> jitter sleeps on 1st and 2nd -> exit with code 2
            for i in (1, 2):
                ls.query_one("#lock-input", Input).value = f"wrong-{i}"
                ls.query_one("#lock-input", Input).focus()
                await pilot.press("enter")
                ok_wait = await wait_until(lambda: ls._busy is False and ls.is_mounted)
                self.assertTrue(ok_wait)
                self.assertIs(app.screen, ls)
                self.assertTrue(str(ls.query_one("#lock-error", Static).render()).strip())

            self.assertEqual(len(sleeps), 2)
            self.assertTrue(all(1.5 <= s <= 2.5 for s in sleeps))

            ls.query_one("#lock-input", Input).value = "wrong-3"
            ls.query_one("#lock-input", Input).focus()
            await pilot.press("enter")
            stopped = await wait_until(lambda: not app.is_running, timeout_s=4.0)
            self.assertTrue(stopped)
            self.assertEqual(app.return_code, 2)
            self.assertTrue(app.exit_notice)

    async def test_lock_screen_successful_unlock_and_ctrl_q_quit(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        app.sleep_fn = lambda s: None
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            app.lock_vault()
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, LockScreen)
            ls = app.screen
            assert isinstance(ls, LockScreen)

            ls.query_one("#lock-input", Input).value = self.PW
            ls.query_one("#lock-input", Input).focus()
            await pilot.press("enter")
            ok = await wait_until(lambda: not app.locked and isinstance(app.screen, type(ms)))
            self.assertTrue(ok)
            self.assertFalse(app.locked)
            self.assertIs(app.screen, ms)
            self.assertFalse(ms.detail_view.is_revealed("password"))

            # Ctrl+Q from locked screen always quits cleanly with 0
            app.lock_vault()
            await self.settle(pilot, 3)
            self.assertTrue(app.locked)
            await pilot.press("ctrl+q")
            stopped = await wait_until(lambda: not app.is_running)
            self.assertTrue(stopped)
            self.assertEqual(app.return_code, 0)


class ModalLayoutBoundsTests(TuiTestBase):
    async def test_fixed_modal_buttons_never_clipped_at_120x32_and_100x28(self) -> None:
        v = self.make_vault()
        for w, h in ((120, 32), (100, 28)):
            for make in (
                lambda: modals.HelpModal(),
                lambda: modals.DetailModal(None, "github"),
                lambda: forms.EntryFormModal(),
                lambda: forms.GeneratorModal(),
                lambda: forms.ChangeMasterModal(),
                lambda: forms.PlatformManageModal(),
                lambda: modals.ExternalConflictModal(),
                lambda: modals.ConfirmModal("t", "body"),
            ):
                app = self.make_app(v)
                async with app.run_test(size=(w, h)) as pilot:
                    m = make()
                    app.show_modal(m)
                    await self.settle(pilot, 5)
                    box = m.query_one(".modal-box")
                    bx_right = box.region.x + box.region.width
                    by_bottom = box.region.y + box.region.height
                    # Footer action bar (direct child Horizontal of modal-box) always fully visible
                    for bar in [c for c in box.children if c.has_class("button-row")]:
                        r = bar.region
                        self.assertGreaterEqual(r.y, 0)
                        self.assertLessEqual(r.y + r.height, h, msg=f"{w}x{h} {type(m).__name__} bar out of screen")
                        self.assertLessEqual(r.y + r.height, by_bottom)
                        self.assertLessEqual(r.x + r.width, bx_right)
                    # Password row buttons must sit inside horizontal content width (no sideways scroll)
                    if isinstance(m, forms.EntryFormModal):
                        fs_right = m.query_one(".form-scroll").content_region.x + m.query_one(".form-scroll").content_region.width
                        self.assertLessEqual(m.query_one("#btn-form-gen", Button).region.x + m.query_one("#btn-form-gen", Button).region.width, fs_right)


if __name__ == "__main__":
    unittest.main()
