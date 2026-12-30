"""Tests for TUI color themes: registry, persistence, F10 picker, palette, CLI --theme."""
from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from textual.widgets import ListView  # noqa: E402

from privacy_vault import cli  # noqa: E402
from privacy_vault.storage import create_vault, save_vault  # noqa: E402
from privacy_vault.tui import app as tui_app  # noqa: E402
from privacy_vault.tui import modals  # noqa: E402
from privacy_vault.tui.app import VaultApp  # noqa: E402
from privacy_vault.tui.keymaps import keymap_config_path  # noqa: E402
from privacy_vault.tui.prefs import ui_config_path  # noqa: E402
from privacy_vault.tui.themes import (  # noqa: E402
    DEFAULT_THEME,
    THEME_ORDER,
    available_themes,
    load_theme_pref,
    save_theme_pref,
)

try:  # works both under `unittest discover -s tests` and `unittest tests.test_themes`
    from test_tui_app import TuiTestBase  # type: ignore
except ImportError:  # pragma: no cover
    from tests.test_tui_app import TuiTestBase  # type: ignore


class ThemeRegistryTests(unittest.TestCase):
    def test_all_builtin_themes_exposed_default_first_ansi_last(self) -> None:
        from textual.theme import BUILTIN_THEMES

        themes = available_themes()
        self.assertEqual(set(themes), set(BUILTIN_THEMES.keys()))
        self.assertEqual(len(themes), 21)
        self.assertEqual(themes[0], DEFAULT_THEME)
        self.assertEqual(themes[0], "textual-dark")
        self.assertEqual(themes[1], "textual-light")
        self.assertEqual(set(themes[-2:]), {"ansi-dark", "ansi-light"})
        self.assertEqual(THEME_ORDER, tuple(themes))

    def test_pref_roundtrip_and_invalid_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": d}):
                self.assertEqual(load_theme_pref(), DEFAULT_THEME)
                save_theme_pref("dracula")
                self.assertEqual(load_theme_pref(), "dracula")
                self.assertEqual(load_theme_pref("nord"), "nord")  # valid CLI override wins
                self.assertEqual(load_theme_pref("bogus"), "dracula")  # invalid override -> stored pref
                save_theme_pref("not-a-theme")  # ignored
                self.assertEqual(load_theme_pref(), "dracula")
                ui_config_path().write_text("{bad json", encoding="utf-8")
                self.assertEqual(load_theme_pref(), DEFAULT_THEME)
                self.assertEqual(ui_config_path(), keymap_config_path())


class ThemeTuiTests(TuiTestBase):
    async def test_f10_opens_picker_enter_persists_merges_with_keymap(self) -> None:
        v = self.make_vault()
        app = VaultApp(
            v,
            keymap_mode="standard",
            persist_keymap=True,
            theme=None,
            persist_theme=True,
            sleep_fn=lambda _s: None,
        )
        themes = available_themes()
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            self.assertEqual(app.theme, "textual-dark")
            self.assertEqual(app.current_theme.name, "textual-dark")

            # F8 saves keymap into ui.json first.
            await pilot.press("f8")
            await self.settle(pilot, 2)
            self.assertEqual(app.keymap_mode, "vim")
            self.assertEqual(json.loads(keymap_config_path().read_text("utf-8")), {"keymap": "vim"})

            # F10 opens the picker instead of cycling; nothing changes until a choice is made.
            await pilot.press("f10")
            await self.settle(pilot, 4)
            self.assertIsInstance(app.screen, modals.ThemePickerModal)
            self.assertEqual(app.theme, "textual-dark")
            self.assertEqual(json.loads(keymap_config_path().read_text("utf-8")), {"keymap": "vim"})

            # Highlighting another theme only previews it (still not persisted).
            await pilot.press("down")
            await self.settle(pilot, 2)
            self.assertEqual(app.theme, themes[1])
            self.assertEqual(json.loads(keymap_config_path().read_text("utf-8")), {"keymap": "vim"})

            # Enter applies and persists WITHOUT clobbering keymap.
            await pilot.press("enter")
            await self.settle(pilot, 4)
            self.assertIs(app.screen, app.main_screen)
            self.assertEqual(app.theme, themes[1])
            self.assertEqual(app.current_theme.name, themes[1])
            self.assertIn(themes[1], app.status_msg)
            cfg = keymap_config_path()
            self.assertTrue(str(cfg).startswith(str(self.dir)))
            self.assertEqual(
                json.loads(cfg.read_text("utf-8")),
                {"keymap": "vim", "theme": themes[1]},
            )
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(cfg.stat().st_mode), 0o600)
            self.assertEqual(load_theme_pref(), themes[1])

            # Next restart picks up the persisted theme.
            app2 = VaultApp(v, keymap_mode="standard", persist_keymap=False, sleep_fn=lambda _s: None)
            async with app2.run_test(size=(120, 32)) as pilot2:
                await self.settle(pilot2)
                self.assertEqual(app2.theme, themes[1])

    async def test_f10_picker_escape_reverts_and_f10_ignored_while_picker_open(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        themes = available_themes()
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            await pilot.press("f10")
            await self.settle(pilot, 4)
            self.assertIsInstance(app.screen, modals.ThemePickerModal)
            picker = app.screen
            theme_list = picker.query_one("#theme-list", ListView)
            self.assertEqual(theme_list.index, 0)

            # Down -> live preview only; F10 while picker is open is ignored.
            await pilot.press("down")
            await self.settle(pilot, 2)
            self.assertEqual(theme_list.index, 1)
            self.assertEqual(app.theme, themes[1])
            self.assertEqual(app.current_theme.name, themes[1])
            self.assertFalse(keymap_config_path().exists())
            await pilot.press("f10")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, picker)
            self.assertEqual(theme_list.index, 1)

            # Escape reverts the preview, returns to the main screen, persists nothing.
            await pilot.press("escape")
            await self.settle(pilot, 4)
            self.assertIs(app.screen, ms)
            self.assertEqual(app.theme, "textual-dark")
            self.assertFalse(keymap_config_path().exists())

    async def test_theme_picker_live_preview_escape_reverts_enter_applies(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        themes = available_themes()
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            # Command palette exposes "theme" and opens the picker modal.
            cmds = {cid for cid, _title, _kw in app.get_palette_commands()}
            self.assertIn("theme", cmds)
            await pilot.press("ctrl+p")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.CommandPaletteModal)
            pal = app.screen
            for ch in "theme":
                await pilot.press(ch)
            await self.settle(pilot, 3)
            self.assertTrue(any(cid == "theme" for cid, _, _ in pal._visible))
            lv = pal.query_one("#palette-list", ListView)
            lv.index = next(i for i, row in enumerate(pal._visible) if row[0] == "theme")
            await pilot.pause()
            await pilot.press("enter")
            await self.settle(pilot, 6)
            self.assertIsInstance(app.screen, modals.ThemePickerModal)
            picker = app.screen
            theme_list = picker.query_one("#theme-list", ListView)

            # Move highlight down -> live preview only, nothing persisted yet.
            await pilot.press("down")
            await self.settle(pilot, 2)
            self.assertEqual(theme_list.index, 1)
            self.assertEqual(app.theme, themes[1])
            self.assertEqual(app.current_theme.name, themes[1])
            self.assertFalse(keymap_config_path().exists())

            # Escape reverts the preview and persists nothing.
            await pilot.press("escape")
            await self.settle(pilot, 4)
            self.assertIs(app.screen, ms)
            self.assertEqual(app.theme, "textual-dark")
            self.assertFalse(keymap_config_path().exists())

            # Reopen picker (direct API call), move down twice, Enter applies + persists.
            app.call_after_refresh(app.open_theme_picker)
            await self.settle(pilot, 4)
            self.assertIsInstance(app.screen, modals.ThemePickerModal)
            await pilot.press("down")
            await self.settle(pilot, 2)
            await pilot.press("down")
            await self.settle(pilot, 2)
            self.assertEqual(app.theme, themes[2])
            await pilot.press("enter")
            await self.settle(pilot, 5)
            self.assertIs(app.screen, ms)
            self.assertEqual(app.theme, themes[2])
            self.assertEqual(
                json.loads(keymap_config_path().read_text("utf-8")),
                {"theme": themes[2]},
            )

    async def test_f10_ignored_while_modal_open(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 32)) as pilot:
            await self.settle(pilot)
            await pilot.press("?")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.HelpModal)
            before = app.theme
            await pilot.press("f10")
            await self.settle(pilot, 2)
            self.assertEqual(app.theme, before)
            self.assertIsInstance(app.screen, modals.HelpModal)


class ThemeCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name).resolve()
        self.vpath = self.dir / "theme-cli.vault"
        v = create_vault(self.vpath, "pw", lang="zh")
        save_vault(v)

    def test_theme_flag_passthrough_to_tui_runner(self) -> None:
        fake_runner = mock.Mock(return_value=0)
        with mock.patch.object(cli, "_is_interactive_tty", return_value=True), \
             mock.patch.object(cli, "_import_tui_runner", return_value=fake_runner), \
             mock.patch("getpass.getpass", return_value="pw"):
            rc = cli.main(["--tui", "--keymap", "vim", "--theme", "dracula", "--vault", str(self.vpath)])
        self.assertEqual(rc, 0)
        self.assertEqual(fake_runner.call_args.kwargs.get("theme"), "dracula")
        self.assertEqual(fake_runner.call_args.kwargs.get("keymap"), "vim")

    def test_run_tui_resolves_theme_from_pref_and_cli_override(self) -> None:
        v = create_vault(self.dir / "r.vault", "pw", lang="zh")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.dir)}):
            save_theme_pref("gruvbox")
            for override, expected in ((None, "gruvbox"), ("nord", "nord"), ("bogus", "gruvbox")):
                with mock.patch.object(tui_app, "VaultApp") as m_cls, \
                     contextlib.redirect_stdout(io.StringIO()):
                    m_cls.return_value.run.return_value = 0
                    m_cls.return_value.exit_notice = ""
                    rc = tui_app.run_tui(v, persist_keymap=False, theme=override)
                    self.assertEqual(rc, 0)
                    self.assertEqual(m_cls.call_args.kwargs.get("theme"), expected)


if __name__ == "__main__":
    unittest.main()
