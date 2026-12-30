"""Headless TUI tests (Textual App.run_test) plus CLI routing tests.

Every vault is synthesized in a fresh TemporaryDirectory; real `.vault`,
user config directory and real clipboard subprocesses are never touched.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from textual.widgets import Button, DataTable, Input, ListView, Static  # noqa: E402

from privacy_vault import cli, service, storage  # noqa: E402
from privacy_vault.i18n import STRINGS  # noqa: E402
from privacy_vault.storage import create_vault, load_vault, save_vault  # noqa: E402
from privacy_vault.tui import modals  # noqa: E402
from privacy_vault.tui.app import VaultApp  # noqa: E402
from privacy_vault.tui.keymaps import keymap_config_path, load_keymap_pref  # noqa: E402
from privacy_vault.tui.main_screen import MainScreen  # noqa: E402
from privacy_vault.tui.widgets import MASK_TEXT, DetailItem, PlatformItem  # noqa: E402


class TuiTestBase(unittest.IsolatedAsyncioTestCase):
    PW = "master-pw"

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addAsyncCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name).resolve()

        self._real_vault_resolved = (ROOT / ".vault").resolve()
        self._home_vault_resolved = (Path.home() / ".vault").resolve()

        # Route all config writes into temp dir; forbid real clipboard subprocesses.
        self._env_patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.dir)}, clear=False)
        self._env_patcher.start()
        self.addCleanup(self._env_patcher.stop)

        p_copy = mock.patch("privacy_vault.clipboard.copy_secret", return_value=True)
        p_sched = mock.patch("privacy_vault.clipboard.schedule_clipboard_clear", return_value=True)
        p_run = mock.patch(
            "privacy_vault.clipboard.subprocess.run",
            side_effect=AssertionError("real clipboard subprocess forbidden in tests"),
        )
        p_popen = mock.patch(
            "privacy_vault.clipboard.subprocess.Popen",
            side_effect=AssertionError("real clipboard Popen forbidden in tests"),
        )
        self.copy_mock = p_copy.start()
        self.sched_mock = p_sched.start()
        p_run.start()
        p_popen.start()
        # addCleanup must receive the patcher.stop bound methods (not mock.stop).
        for patcher in (p_copy, p_sched, p_run, p_popen):
            self.addCleanup(patcher.stop)

    def make_vault(self, name: str = "v.vault", *, with_data: bool = True):
        path = (self.dir / name).resolve()
        assert path.is_relative_to(self.dir)
        assert path != self._real_vault_resolved and path != self._home_vault_resolved
        v = create_vault(path, self.PW, lang="zh")
        if with_data:
            service.add_entry(
                v, "github", "alice-work", "pw-secret-alpha-111",
                title="Work Repo", url="https://github.com",
                tags=["dev", "work"], fields={"api_key": "apikey-999-secret", "region": "cn"},
            )
            service.add_entry(v, "github", "bob-home", "pw-secret-beta-222")
            service.add_entry(v, "gitlab", "ci-bot", "pw-secret-ci-333", fields={"token": "gl-token-xyz"})
            save_vault(v)
        return v

    def make_app(self, vault, *, keymap: str = "standard", persist: bool = False) -> VaultApp:
        return VaultApp(
            vault,
            keymap_mode=keymap,
            persist_keymap=persist,
            sleep_fn=lambda _s: None,
        )

    async def settle(self, pilot, rounds: int = 4) -> None:
        for _ in range(rounds):
            await pilot.pause()


class MainScreenHeadlessTests(TuiTestBase):
    async def test_wide_three_columns_masking_and_no_id_or_password_in_table(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            self.assertIsInstance(app.screen, MainScreen)
            ms = app.screen
            self.assertEqual(ms._bp, "wide")
            self.assertNotEqual(ms.detail_view.styles.display, "none")
            self.assertNotEqual(ms.query_one("#left-pane").styles.display, "none")

            table = ms.query_one("#entries-table", DataTable)
            self.assertEqual(table.row_count, 3)
            # Table cells must not contain any password, field secret or entry id
            cells_all = []
            for r in range(table.row_count):
                for cell in table.get_row_at(r):
                    cells_all.append(str(cell))
            joined = "\n".join(cells_all)
            for secret in ("pw-secret-alpha-111", "pw-secret-beta-222", "apikey-999-secret", "gl-token-xyz"):
                self.assertNotIn(secret, joined)
            for _, e in service.search_entries(v):
                self.assertNotIn(e["id"], joined)

            # Detail shows username plain, password and custom fields masked (fixed mask, no length leak)
            pw_text = ms.detail_view.displayed_label_text("password")
            self.assertIn(MASK_TEXT, pw_text)
            self.assertNotIn("pw-secret-alpha-111", pw_text)
            self.assertIn("api_key", ms.detail_view.displayed_label_text("field:api_key"))
            self.assertNotIn("apikey-999-secret", ms.detail_view.displayed_label_text("field:api_key"))
            self.assertIn("alice-work", ms.detail_view.displayed_label_text("username"))
            self.assertIn(service.get_entry(v, ms.selected_entry_id())[1]["id"], ms.detail_view.displayed_label_text("id"))  # type: ignore[index]

    async def test_space_reveal_and_automatic_remask_triggers(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            # Space outside detail reveals password row
            await pilot.press("space")
            await self.settle(pilot)
            self.assertTrue(ms.detail_view.is_revealed("password"))
            self.assertIn("pw-secret-alpha-111", ms.detail_view.displayed_label_text("password"))

            # Moving table cursor re-masks
            table = ms.query_one("#entries-table", DataTable)
            table.focus()
            await pilot.press("down")
            await self.settle(pilot)
            self.assertFalse(ms.detail_view.is_revealed("password"))
            self.assertNotIn("pw-secret-alpha-111", ms.detail_view.displayed_label_text("password"))

            # Inside detail list: username (idx 0) -> down to password (idx 1) -> Space reveals -> up remasks
            dv_lv = ms.detail_view.query_one(".detail-list", ListView)
            dv_lv.focus()
            await self.settle(pilot, 2)
            dv_lv.index = 0
            await self.settle(pilot, 2)
            await pilot.press("down")
            await self.settle(pilot, 2)
            await pilot.press("space")
            await self.settle(pilot)
            self.assertTrue(ms.detail_view.is_revealed("password"))
            await pilot.press("down")  # move off password -> mask immediately
            await self.settle(pilot, 2)
            self.assertFalse(ms.detail_view.is_revealed("password"))

            # Reveal again, then open Help modal -> modal opening must remask underlying pane
            ms.detail_view.toggle_reveal_key("password")
            await self.settle(pilot, 2)
            self.assertTrue(ms.detail_view.is_revealed("password"))
            table.focus()
            await pilot.press("v")
            await self.settle(pilot)
            self.assertIsInstance(app.screen, modals.DetailModal)
            self.assertFalse(ms.detail_view.is_revealed("password"))
            # Inside DetailModal password is also masked by default; Esc closes modal
            dmodal = app.screen
            assert isinstance(dmodal, modals.DetailModal)
            self.assertIn(MASK_TEXT, dmodal.detail_view.displayed_label_text("password"))
            await pilot.press("escape")
            await self.settle(pilot)
            self.assertIs(app.screen, ms)
            self.assertFalse(ms.detail_view.is_revealed("password"))

    async def test_keymap_switch_vim_navigation_gg_G_and_pref_file_0600(self) -> None:
        v = self.make_vault()
        app = self.make_app(v, persist=True)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None
            table = ms.query_one("#entries-table", DataTable)
            table.focus()

            # Standard mode: 'j' doesn't move cursor down (only DataTable's native bindings; 'j' unbound)
            table.move_cursor(row=0)
            await pilot.press("j")
            await self.settle(pilot, 2)
            self.assertEqual(table.cursor_row, 0)

            # F8 switches to Vim and saves only keymap to XDG config (0600)
            await pilot.press("f8")
            await self.settle(pilot, 2)
            self.assertEqual(app.keymap_mode, "vim")
            cfg = keymap_config_path()
            self.assertTrue(str(cfg).startswith(str(self.dir)))
            self.assertTrue(cfg.exists())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(cfg.stat().st_mode), 0o600)
            self.assertEqual(json.loads(cfg.read_text("utf-8")), {"keymap": "vim"})
            self.assertEqual(load_keymap_pref(), "vim")

            # Vim j/k navigation on table
            await pilot.press("j")
            await self.settle(pilot, 2)
            self.assertEqual(table.cursor_row, 1)
            await pilot.press("j")
            await self.settle(pilot, 2)
            self.assertEqual(table.cursor_row, 2)
            await pilot.press("k")
            await self.settle(pilot, 2)
            self.assertEqual(table.cursor_row, 1)
            await pilot.press("G")
            await self.settle(pilot, 2)
            self.assertEqual(table.cursor_row, 2)
            await pilot.press("g", "g")
            await self.settle(pilot, 2)
            self.assertEqual(table.cursor_row, 0)

            # h focuses left platform list, l returns to table
            await pilot.press("h")
            await self.settle(pilot, 2)
            self.assertEqual(app.focused.id, "platform-list")
            await pilot.press("l")
            await self.settle(pilot, 2)
            self.assertEqual(app.focused.id, "entries-table")

            # Tab cycles panes
            await pilot.press("tab")
            await self.settle(pilot, 2)
            self.assertTrue(ms._is_within(app.focused, ms.detail_view))

    async def test_search_input_isolation_and_instant_filter_and_scope_and_ctrl_f(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            # Select 'github' in platform list first (via platform picker logic)
            ms.select_platform("github")
            await self.settle(pilot)
            table = ms.query_one("#entries-table", DataTable)
            self.assertEqual(table.row_count, 2)

            # Focus search, type letters that are ALSO shortcut keys -> only typing happens
            await pilot.press("/")
            await self.settle(pilot, 2)
            self.assertEqual(app.focused.id, "search-input")
            before_platforms = service.list_platforms(v)
            for key in ("a", "q", "j", "k", "h", "l", "v", "p"):
                await pilot.press(key)
            await self.settle(pilot, 2)
            inp = ms.query_one("#search-input", Input)
            self.assertEqual(inp.value, "aqjkhlvp")
            self.assertIs(app.screen, ms)  # no modal opened
            self.assertEqual(service.list_platforms(v), before_platforms)  # no delete/rename/etc.

            # Real search: query 'alice' doesn't match bob, global scope finds across all platforms
            ms.select_platform(None)
            inp.value = ""
            await pilot.press("escape")
            await self.settle(pilot, 2)
            await pilot.press("/", "a", "l", "i", "c", "e")
            await self.settle(pilot, 2)
            self.assertEqual(table.row_count, 1)  # only alice-work (bob-home doesn't match alice)
            self.assertEqual(ms.search_scope, "all")

            # Ctrl+F while typing in search input toggles scope to current platform (github)
            await pilot.press("ctrl+f")
            await self.settle(pilot, 2)
            self.assertEqual(ms.search_scope, "current")

            # Password substring is NEVER searchable
            inp.value = "pw-secret"
            await self.settle(pilot, 2)
            self.assertEqual(table.row_count, 0)

            # Escape in search box clears query and returns focus to table
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertEqual(inp.value, "")
            self.assertEqual(app.focused.id, "entries-table")

    async def test_clipboard_copy_without_revealing_and_status_has_no_secret(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            # 'c' copies selected entry password via stdin helper and schedules clear
            await pilot.press("c")
            await self.settle(pilot, 2)
            self.assertTrue(self.copy_mock.called)
            copied_bytes = self.copy_mock.call_args[0][0]
            self.assertEqual(copied_bytes, b"pw-secret-alpha-111")
            self.assertTrue(self.sched_mock.called)
            self.assertGreater(app.clip_remaining, 0)
            self.assertNotIn("pw-secret-alpha-111", app.status_msg)
            status_rendered = str(ms.query_one("#statusbar", Static).render())
            self.assertNotIn("pw-secret-alpha-111", status_rendered)

            # Copy custom field value directly from detail panel without revealing it on screen
            dv_lv = ms.detail_view.query_one(".detail-list", ListView)
            dv_lv.focus()
            for i, ch in enumerate(dv_lv.children):
                if isinstance(ch, DetailItem) and ch.row_key == "field:api_key":
                    dv_lv.index = i
                    break
            await self.settle(pilot, 2)
            await pilot.press("C")
            await self.settle(pilot, 2)
            self.assertEqual(self.copy_mock.call_args[0][0], b"apikey-999-secret")
            # Still masked on screen!
            self.assertNotIn("apikey-999-secret", ms.detail_view.displayed_label_text("field:api_key"))

    async def test_responsive_breakpoints_and_picker_cancel_semantics(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            await pilot.resize_terminal(85, 30)
            await self.settle(pilot, 4)
            self.assertEqual(ms._bp, "narrow")
            self.assertEqual(ms.detail_view.styles.display, "none")

            # Narrow mode: Enter opens detail modal
            ms.query_one("#entries-table", DataTable).focus()
            await pilot.press("enter")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.DetailModal)
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)

            await pilot.resize_terminal(60, 26)
            await self.settle(pilot, 4)
            self.assertEqual(ms._bp, "tiny")
            self.assertEqual(ms.query_one("#left-pane").styles.display, "none")

            # Platform picker: cancel keeps current platform unchanged
            ms.select_platform("gitlab")
            await self.settle(pilot)
            await pilot.press("p")
            await self.settle(pilot, 2)
            self.assertIsInstance(app.screen, modals.PlatformPickerModal)
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)
            self.assertEqual(ms.current_platform, "gitlab")

            # Platform picker: selecting index 0 ('All platforms') sets current_platform=None
            await pilot.press("p")
            await self.settle(pilot, 3)
            picker = app.screen
            assert isinstance(picker, modals.PlatformPickerModal)
            lv = picker.query_one("#picker-list", ListView)
            lv.index = 0
            await pilot.click("#btn-picker-ok")
            await self.settle(pilot, 3)
            self.assertIs(app.screen, ms)
            self.assertIsNone(ms.current_platform)

            # Back to wide restores 3 columns
            await pilot.resize_terminal(120, 32)
            await self.settle(pilot, 4)
            self.assertEqual(ms._bp, "wide")
            self.assertNotEqual(ms.detail_view.styles.display, "none")

    async def test_help_modal_switches_keymap_and_language_live(self) -> None:
        v = self.make_vault()
        app = self.make_app(v, persist=False)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            await pilot.press("?")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.HelpModal)
            htext = str(app.screen.query_one("#help-text", Static).render())
            self.assertIn("Tab", htext)
            self.assertIn("j/k", htext) if app.keymap_mode == "vim" else self.assertNotIn("j/k", htext)

            # Click keymap toggle inside help -> help updates to Vim bindings immediately
            await pilot.click("#btn-help-km")
            await self.settle(pilot, 3)
            self.assertEqual(app.keymap_mode, "vim")
            htext2 = str(app.screen.query_one("#help-text", Static).render())
            self.assertIn("j/k", htext2)
            self.assertIn("gg, G", htext2)

            # Click language toggle inside help -> vault.lang changes and persisted to disk
            old_lang = v.lang
            await pilot.click("#btn-help-lang")
            await self.settle(pilot, 4)
            self.assertNotEqual(v.lang, old_lang)
            reloaded = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            self.assertEqual(reloaded.lang, v.lang)
            # Underlying main screen chrome was also refreshed while modal was open
            self.assertIn("Privacy Vault", str(ms.query_one("#top-summary", Static).render()))

            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)

    async def test_command_palette_filters_and_executes_language_command(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            old_lang = v.lang
            await pilot.press("ctrl+p")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.CommandPaletteModal)
            pal = app.screen
            for ch in "lang":
                await pilot.press(ch)
            await self.settle(pilot, 3)
            self.assertTrue(pal._visible)
            self.assertTrue(any(cid == "lang" for cid, _, _ in pal._visible))
            # Move highlight to the exact 'lang' entry and run via Enter in input
            lv = pal.query_one("#palette-list", ListView)
            target_idx = next(i for i, row in enumerate(pal._visible) if row[0] == "lang")
            lv.index = target_idx
            await pilot.pause()
            await pilot.press("enter")
            await self.settle(pilot, 5)
            self.assertIs(app.screen, app.main_screen)
            self.assertNotEqual(v.lang, old_lang)

    async def test_external_modification_detection_and_three_way_conflict_modal(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            # External writer adds an entry and saves -> session baseline differs
            other = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            service.add_entry(other, "externalp", "ext-user", "ext-pw")
            save_vault(other)
            app._poll_external()
            self.assertTrue(app.external_flag)
            self.assertIn("[!]", str(ms.query_one("#statusbar", Static).render()))

            # Trigger a local write (toggle language F7) -> must block BEFORE mutating and pop 3-way modal
            lang_before = v.lang
            await pilot.press("f7")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ExternalConflictModal)
            self.assertEqual(v.lang, lang_before)  # local memory untouched before choice

            # Choose "Reload disk version": disk content loaded, local language unchanged, external entry present
            await pilot.click("#btn-conflict-reload")
            await self.settle(pilot, 5)
            self.assertIs(app.screen, ms)
            self.assertEqual(v.lang, lang_before)
            self.assertIn("externalp", v.data["platforms"])
            self.assertFalse(app.session.external_modified())

            # Second external modification -> choose "Overwrite with mine": our mutation wins and saves
            other2 = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            service.add_entry(other2, "externalq", "ext-user2", "ext-pw2")
            save_vault(other2)
            await pilot.press("f7")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ExternalConflictModal)
            await pilot.click("#btn-conflict-overwrite")
            await self.settle(pilot, 5)
            self.assertIs(app.screen, ms)
            self.assertNotEqual(v.lang, lang_before)
            self.assertNotIn("externalq", v.data["platforms"])
            from_disk = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            self.assertEqual(from_disk.lang, v.lang)
            self.assertNotIn("externalq", from_disk.data["platforms"])
            self.assertTrue(app.last_saved_at)

    async def test_ctrl_c_and_ctrl_q_global_safety(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None
            # Ctrl+C never kills the app: on main screen it just re-masks / blurs search
            ms.detail_view.toggle_reveal_key("password")
            await pilot.press("ctrl+c")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)
            self.assertFalse(ms.detail_view.is_revealed("password"))

            # Open help, Ctrl+C closes modal instead of quitting app
            await pilot.press("?")
            await self.settle(pilot, 2)
            self.assertIsInstance(app.screen, modals.HelpModal)
            await pilot.press("ctrl+c")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)

            # Ctrl+Q quits cleanly with code 0
            await pilot.press("ctrl+q")
            await self.settle(pilot, 3)
            self.assertFalse(app.is_running)

    def test_i18n_key_sets_identical_and_tui_keys_exist(self) -> None:
        self.assertEqual(set(STRINGS["en"]), set(STRINGS["zh"]))
        import re
        used = set()
        for p in (ROOT / "privacy_vault" / "tui").glob("*.py"):
            used.update(re.findall(r'["\'](tui\.[a-zA-Z0-9_.]+)["\']', p.read_text("utf-8")))
        missing = sorted(k for k in used if k not in STRINGS["en"])
        self.assertEqual(missing, [])


class CliRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name).resolve()
        self.vpath = (self.dir / "cli-v.vault").resolve()
        self.vault = create_vault(self.vpath, "pw", lang="zh")
        save_vault(self.vault)

    def test_default_tty_routes_to_tui_non_tty_routes_to_repl(self) -> None:
        fake_runner = mock.Mock(return_value=7)
        with mock.patch.object(cli, "_is_interactive_tty", return_value=True), \
             mock.patch.object(cli, "_import_tui_runner", return_value=fake_runner), \
             mock.patch.object(cli, "run_repl") as m_repl, \
             mock.patch("getpass.getpass", return_value="pw"):
            rc = cli.main(["--vault", str(self.vpath)])
        self.assertEqual(rc, 7)
        fake_runner.assert_called_once()
        self.assertIsNone(fake_runner.call_args.kwargs.get("keymap"))
        m_repl.assert_not_called()

        fake_runner2 = mock.Mock(return_value=0)
        with mock.patch.object(cli, "_is_interactive_tty", return_value=False), \
             mock.patch.object(cli, "_import_tui_runner", return_value=fake_runner2), \
             mock.patch.object(cli, "run_repl") as m_repl2, \
             mock.patch("getpass.getpass", return_value="pw"):
            rc = cli.main(["--vault", str(self.vpath)])
        self.assertEqual(rc, 0)
        m_repl2.assert_called_once()
        fake_runner2.assert_not_called()

    def test_cli_flag_forces_repl_even_on_tty(self) -> None:
        fake_runner = mock.Mock(return_value=0)
        with mock.patch.object(cli, "_is_interactive_tty", return_value=True), \
             mock.patch.object(cli, "_import_tui_runner", return_value=fake_runner) as m_import, \
             mock.patch.object(cli, "run_repl") as m_repl, \
             mock.patch("getpass.getpass", return_value="pw"):
            rc = cli.main(["--cli", "--vault", str(self.vpath)])
        self.assertEqual(rc, 0)
        m_repl.assert_called_once()
        fake_runner.assert_not_called()
        m_import.assert_not_called()  # textual never even imported under --cli

    def test_tui_flag_non_tty_returns_2_and_missing_dep_explicit_returns_1_default_falls_back(self) -> None:
        # --tui on non-TTY -> exit 2
        with mock.patch.object(cli, "_is_interactive_tty", return_value=False), \
             mock.patch.object(cli, "_import_tui_runner") as m_import, \
             mock.patch.object(cli, "run_repl") as m_repl, \
             mock.patch("getpass.getpass", return_value="pw"):
            buf = StringIO()
            with redirect_stderr(buf):
                rc = cli.main(["--tui", "--vault", str(self.vpath)])
            self.assertEqual(rc, 2)
            self.assertIn("--tui", buf.getvalue())
            m_import.assert_not_called()
            m_repl.assert_not_called()

        # --tui on TTY with missing textual -> exit 1, no REPL
        with mock.patch.object(cli, "_is_interactive_tty", return_value=True), \
             mock.patch.object(cli, "_import_tui_runner", side_effect=ImportError("No module named 'textual'")), \
             mock.patch.object(cli, "run_repl") as m_repl, \
             mock.patch("getpass.getpass", return_value="pw"):
            buf = StringIO()
            with redirect_stderr(buf):
                rc = cli.main(["--tui", "--vault", str(self.vpath)])
            self.assertEqual(rc, 1)
            self.assertIn("requirements.txt", buf.getvalue())
            m_repl.assert_not_called()

        # default on TTY with missing textual -> falls back to line REPL
        with mock.patch.object(cli, "_is_interactive_tty", return_value=True), \
             mock.patch.object(cli, "_import_tui_runner", side_effect=ImportError("No module named 'textual'")), \
             mock.patch.object(cli, "run_repl") as m_repl, \
             mock.patch("getpass.getpass", return_value="pw"):
            buf = StringIO()
            with redirect_stderr(buf):
                rc = cli.main(["--vault", str(self.vpath)])
            self.assertEqual(rc, 0)
            self.assertIn("Textual", buf.getvalue())
            m_repl.assert_called_once()

    def test_conflicting_flags_and_keymap_passthrough(self) -> None:
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as ctx:
            cli.main(["--cli", "--tui", "--vault", str(self.vpath)])
        self.assertEqual(ctx.exception.code, 2)

        fake_runner = mock.Mock(return_value=0)
        with mock.patch.object(cli, "_is_interactive_tty", return_value=True), \
             mock.patch.object(cli, "_import_tui_runner", return_value=fake_runner), \
             mock.patch("getpass.getpass", return_value="pw"):
            rc = cli.main(["--tui", "--keymap", "vim", "--vault", str(self.vpath)])
        self.assertEqual(rc, 0)
        self.assertEqual(fake_runner.call_args.kwargs.get("keymap"), "vim")


if __name__ == "__main__":
    unittest.main()
