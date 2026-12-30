"""Headless tests for Commit 4 import wizard, path completion and plaintext export."""
from __future__ import annotations

import csv
import json
import os
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from textual.widgets import Button, Checkbox, DataTable, Input, ListView, RadioButton, Static  # noqa: E402

from privacy_vault import service  # noqa: E402
from privacy_vault.storage import create_vault, load_vault  # noqa: E402
from privacy_vault.tui import io_wizard, modals  # noqa: E402

try:  # pragma: no cover - import path varies by runner
    from test_tui_app import TuiTestBase
    from test_tui_forms import wait_until
except ImportError:  # pragma: no cover
    from tests.test_tui_app import TuiTestBase
    from tests.test_tui_forms import wait_until


class ImportWizardTests(TuiTestBase):
    def _make_json_source(self, n_entries: int = 60) -> tuple[Path, list[str]]:
        src_v = create_vault(self.dir / "src.vault", "other-master", lang="zh")
        pwds: list[str] = []
        for i in range(n_entries):
            pwd = f"import-pw-secret-{i:04d}-xyz"
            pwds.append(pwd)
            service.add_entry(src_v, "imported-p", f"imp_user_{i}", pwd, title=f"ImpTitle{i}", url=f"https://example{i}.org")
        src_file = self.dir / "source.json"
        service.export_file(src_v, src_file, "json")
        return src_file, pwds

    async def test_staged_preview_50_rows_no_passwords_and_ctrl_y_commit(self) -> None:
        v = self.make_vault()
        src_file, pwds = self._make_json_source(60)
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None
            before_p_count = len(v.data["platforms"])

            await pilot.press("f5")
            await self.settle(pilot, 4)
            self.assertIsInstance(app.screen, io_wizard.ImportWizardModal)
            m = app.screen
            assert isinstance(m, io_wizard.ImportWizardModal)
            btn_commit = m.query_one("#btn-imp-commit", Button)
            self.assertTrue(btn_commit.disabled)  # disabled before parsing

            # Tab completion in path input completes common prefix and keeps focus in path box
            m.query_one("#imp-path", Input).value = str(self.dir / "source")
            m.query_one("#imp-path", Input).focus()
            await self.settle(pilot, 2)
            await pilot.press("tab")
            await self.settle(pilot, 2)
            self.assertEqual(m.query_one("#imp-path", Input).value, str(src_file))
            self.assertEqual(app.focused.id, "imp-path")  # Tab did NOT move focus away!

            # Parse via Enter in path input
            await pilot.press("enter")
            ok = await wait_until(lambda: m._parsed_ok and not m._busy)
            self.assertTrue(ok)
            await self.settle(pilot, 3)

            # Preview shows at most 50 rows and NEVER any password value in any cell
            table = m.query_one("#preview-table", DataTable)
            self.assertEqual(table.row_count, 50)
            all_cells = "\n".join(str(c) for r in range(table.row_count) for c in table.get_row_at(r))
            for pw in pwds:
                self.assertNotIn(pw, all_cells)
            # Column headers contain NO password column label
            self.assertEqual(len(table.columns), 4)
            self.assertNotIn("密码", m.query_one("#imp-summary", Static).render().__str__())

            # Staged preview did NOT mutate vault memory yet
            self.assertNotIn("imported-p", v.data["platforms"])
            self.assertEqual(len(v.data["platforms"]), before_p_count)

            # Strategy skip default: 60 new rows are all importable -> button enabled
            self.assertFalse(btn_commit.disabled)

            # Press Ctrl+Y while focused inside path Input -> commits import via background worker
            m.query_one("#imp-path", Input).focus()
            await pilot.press("ctrl+y")
            ok2 = await wait_until(lambda: not isinstance(app.screen, io_wizard.ImportWizardModal))
            self.assertTrue(ok2)
            await self.settle(pilot, 4)
            self.assertIs(app.screen, ms)
            self.assertIn("imported-p", v.data["platforms"])
            self.assertEqual(len(v.data["platforms"]["imported-p"]["entries"]), 60)
            self.assertIn("60", app.status_msg)  # status shows counts, not passwords
            self.assertNotIn(pwds[0], app.status_msg)
            # Persisted to encrypted vault on disk
            from_disk = load_vault(v.path, self.PW, sleep_fn=lambda s: None)  # type: ignore[arg-type]
            self.assertEqual(len(from_disk.data["platforms"]["imported-p"]["entries"]), 60)

    async def test_browser_csv_conflicts_strategies_and_unrecognized_header_error(self) -> None:
        v = self.make_vault()
        csv_path = self.dir / "browser.csv"
        # Alice on github has same (platform=domain? browser infers from url host)
        # Build browser CSV where url host maps to existing platform 'github' and same username/url
        # Simpler: create CSV with same username on a domain that maps to github
        csv_path.write_text(
            "url,username,password,name\n"
            "https://github.com,newuser1,brand-new-pw-1,New1\n"
            "https://github.com,newuser2,brand-new-pw-2,New2\n"
            ",incomplete-user,pw,MissingUrl\n",
            encoding="utf-8",
        )
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            await pilot.press("f5")
            await self.settle(pilot, 3)
            m = app.screen
            assert isinstance(m, io_wizard.ImportWizardModal)

            # Select browser CSV format and parse valid browser CSV
            m.query_one("#imp-fmt-browser", RadioButton).value = True
            m.query_one("#imp-path", Input).value = str(csv_path)
            m.query_one("#btn-imp-parse", Button).press()
            ok = await wait_until(lambda: m._parsed_ok and not m._busy)
            self.assertTrue(ok)
            await self.settle(pilot, 3)
            # 1 invalid row skipped (url empty)
            self.assertIn("1", str(m.query_one("#imp-summary", Static).render()))
            self.assertFalse(m.query_one("#btn-imp-commit", Button).disabled)

            # Unrecognized browser CSV header -> error shown, modal stays, nothing committed
            bad_csv = self.dir / "notbrowser.csv"
            bad_csv.write_text("foo,bar\nx,y\n", encoding="utf-8")
            m.query_one("#imp-path", Input).value = str(bad_csv)
            m.query_one("#btn-imp-parse", Button).press()
            ok_err = await wait_until(lambda: not m._busy and not m._parsed_ok)
            self.assertTrue(ok_err)
            await self.settle(pilot, 3)
            self.assertIs(app.screen, m)
            self.assertTrue(str(m.query_one("#imp-error", Static).render()).strip())
            self.assertTrue(m.query_one("#btn-imp-commit", Button).disabled)

    async def test_tilde_expansion_and_no_importable_commit_disabled(self) -> None:
        v = self.make_vault()
        # Export vault itself -> importing exact copy back: every row is duplicate -> 0 importable!
        src = self.dir / "self-copy.json"
        service.export_file(v, src, "json")

        app = self.make_app(v)
        real_expand = __import__("os").path.expanduser
        expand_calls: list[str] = []

        def fake_expand(p: str) -> str:
            expand_calls.append(p)
            if p.startswith("~"):
                return str(self.dir) + p[1:]
            return real_expand(p)

        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            await pilot.press("f5")
            await self.settle(pilot, 3)
            m = app.screen
            assert isinstance(m, io_wizard.ImportWizardModal)
            m.query_one("#imp-path", Input).value = "~/self-copy.json"
            with mock.patch.object(io_wizard.os.path, "expanduser", side_effect=fake_expand):
                m.query_one("#btn-imp-parse", Button).press()
                ok = await wait_until(lambda: m._parsed_ok and not m._busy)
                self.assertTrue(ok)
            await self.settle(pilot, 3)
            self.assertTrue(expand_calls, "expanduser must be called on path (supports ~)")
            # All rows exact duplicates -> nothing importable with skip strategy -> commit disabled
            self.assertTrue(m.query_one("#btn-imp-commit", Button).disabled)


class ExportWizardTests(TuiTestBase):
    async def test_export_requires_ack_0600_and_overwrite_confirm_and_vault_self_protect(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None

            await pilot.press("f6")
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, io_wizard.ExportWizardModal)
            m = app.screen
            assert isinstance(m, io_wizard.ExportWizardModal)

            # Default path in user home, never inside repo dir
            default_p = Path(m.query_one("#exp-path", Input).value)
            self.assertEqual(default_p.parent, Path.home())
            self.assertFalse(str(default_p).startswith(str(ROOT) + "/"))

            btn = m.query_one("#btn-exp-submit", Button)
            self.assertTrue(btn.disabled)  # disabled until ack checkbox ticked

            dest = self.dir / "exports" / "out.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            m.query_one("#exp-path", Input).value = str(dest)
            await self.settle(pilot, 2)
            self.assertTrue(btn.disabled)
            # Even if invoked programmatically without ack, refuses and writes nothing
            m._try_export()
            await self.settle(pilot, 2)
            self.assertFalse(dest.exists())
            self.assertTrue(str(m.query_one("#exp-error", Static).render()).strip())

            # Tick acknowledgement -> button enabled -> click exports atomically with 0600
            m.query_one("#exp-ack", Checkbox).value = True
            await self.settle(pilot, 2)
            self.assertFalse(btn.disabled)
            btn.press()
            ok = await wait_until(lambda: not isinstance(app.screen, io_wizard.ExportWizardModal))
            self.assertTrue(ok)
            await self.settle(pilot, 3)
            self.assertTrue(dest.exists())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
            data = json.loads(dest.read_text("utf-8"))
            self.assertIn("platforms", data)
            self.assertNotIn("pw-secret-alpha-111", app.status_msg)  # status never leaks password

            # Self-overwrite protection: exporting over vault.path itself refused
            vault_bytes_before = v.path.read_bytes()  # type: ignore[union-attr]
            await pilot.press("f6")
            await self.settle(pilot, 3)
            m2 = app.screen
            assert isinstance(m2, io_wizard.ExportWizardModal)
            m2.query_one("#exp-ack", Checkbox).value = True
            m2.query_one("#exp-path", Input).value = str(v.path)
            await self.settle(pilot, 2)
            m2.query_one("#btn-exp-submit", Button).press()
            await self.settle(pilot, 3)
            self.assertIs(app.screen, m2)
            self.assertTrue(str(m2.query_one("#exp-error", Static).render()).strip())
            self.assertEqual(v.path.read_bytes(), vault_bytes_before)  # vault untouched!  # type: ignore[union-attr]

            # Existing file -> overwrite confirmation modal; Esc cancels leaving old bytes intact
            m2.query_one("#exp-path", Input).value = str(dest)
            await self.settle(pilot, 2)
            dest_before = dest.read_bytes()
            m2.query_one("#btn-exp-submit", Button).press()
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ConfirmModal)
            await pilot.press("escape")
            await self.settle(pilot, 3)
            self.assertIs(app.screen, m2)
            self.assertEqual(dest.read_bytes(), dest_before)

            # Confirm overwrite works; CSV format radio updates extension to .csv
            m2.query_one("#exp-fmt-csv", RadioButton).value = True
            await self.settle(pilot, 2)
            self.assertTrue(m2.query_one("#exp-path", Input).value.endswith(".csv"))
            csv_dest = self.dir / "out.csv"
            csv_dest.write_text("OLD", encoding="utf-8")
            m2.query_one("#exp-path", Input).value = str(csv_dest)
            m2.query_one("#btn-exp-submit", Button).press()
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, modals.ConfirmModal)
            app.screen.query_one("#btn-confirm", Button).press()

            # NOTE: while the confirm dialog is on top, app.screen is ConfirmModal
            # (not ExportWizardModal), so wait for the main screen again AND the
            # exported file to change; otherwise this races the to_thread export on
            # slower schedulers (notably Windows runners).
            def _export_finished() -> bool:
                if app.screen is not ms:
                    return False
                try:
                    return csv_dest.read_text("utf-8") != "OLD"
                except OSError:
                    return False

            ok2 = await wait_until(_export_finished, timeout_s=4.0)
            self.assertTrue(ok2)
            await self.settle(pilot, 2)
            self.assertNotEqual(csv_dest.read_text("utf-8"), "OLD")
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(csv_dest.stat().st_mode), 0o600)

    async def test_import_and_export_buttons_reachable_via_topbar_and_palette(self) -> None:
        v = self.make_vault()
        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot)
            ms = app.main_screen
            assert ms is not None
            ms.refresh_chrome()
            # Topbar import button opens wizard
            ms.query_one("#btn-top-import", Button).press()
            await self.settle(pilot, 3)
            self.assertIsInstance(app.screen, io_wizard.ImportWizardModal)
            await pilot.press("escape")
            await self.settle(pilot, 2)
            self.assertIs(app.screen, ms)

            # Palette includes import & export commands in phase 4 and dispatches them
            cmds = dict((cid, title) for cid, title, _ in app.get_palette_commands())
            self.assertIn("import", cmds)
            self.assertIn("export", cmds)
            app.run_palette_command("export")
            await self.settle(pilot, 4)
            self.assertIsInstance(app.screen, io_wizard.ExportWizardModal)




class PlainMarkupSafetyTests(TuiTestBase):
    async def test_generator_candidate_brackets_and_random_passwords_render_exactly(self) -> None:
        from textual.widgets import Static as TStatic

        from privacy_vault.passwords import generate_password as real_gen
        from privacy_vault.tui.forms import GeneratorModal

        adversarial = [
            "pw[!+Fs>b]xyz",
            "a[bold]b[/bold]c",
            "[foo value]secret-token",
            "x[/]y[unclosed",
            "pass[1]word[=]",
            "[[[[]]]]abc",
        ]
        randoms = [real_gen(20, "1") for _ in range(200)]
        seq = (adversarial + randoms) * 3

        v = self.make_vault()
        app = self.make_app(v)
        seen: set[str] = set()
        with mock.patch("privacy_vault.tui.forms.generate_password", side_effect=list(seq)) as gen_mock:
            async with app.run_test(size=(120, 34)) as pilot:
                await self.settle(pilot)
                m = GeneratorModal()
                app.show_modal(m, callback=lambda _r: None)
                await self.settle(pilot, 4)
                self.assertIsInstance(app.screen, GeneratorModal)
                for _ in range(8 + len(adversarial) + len(randoms)):
                    prev_calls = gen_mock.call_count
                    m._regenerate()
                    self.assertGreater(gen_mock.call_count, prev_calls)
                    seen.add(m._candidate)
                    shown = str(m.query_one("#gen-candidate", TStatic).render())
                    self.assertEqual(shown, m._candidate)
                self.assertTrue(set(adversarial).issubset(seen), "all adversarial strings must be rendered")
                # Cancel cleanly
                await pilot.press("escape")
                await self.settle(pilot, 3)
                self.assertIs(app.screen, app.main_screen)

    async def test_user_brackets_in_platform_fields_table_detail_footer_status_and_preview(self) -> None:
        from textual.widgets import Label as TLabel, Static as TStatic

        v = self.make_vault(with_data=False)
        pw = "Pw[bold]Secret[/bold]99!"
        service.add_entry(
            v, "web[prod]", "alice[ops]", pw,
            title="[prod] Web [1]", url="https://example.com/[a]", tags=["[dev]"],
            fields={"k[1]": "v[red]x[/red]"},
        )
        from privacy_vault.storage import save_vault
        save_vault(v)

        src_v = create_vault(self.dir / "src2.vault", "src-master-2", lang="zh")
        service.add_entry(src_v, "plat[1]", "u1", "pw1", title="[t] x", url="https://x.test")
        src_file = self.dir / "bracket-import.json"
        service.export_file(src_v, src_file, "json")

        app = self.make_app(v)
        async with app.run_test(size=(120, 34)) as pilot:
            await self.settle(pilot, 4)
            ms = app.main_screen
            assert ms is not None

            # 1. Footer hintbar shows literal bracketed keys, not swallowed tags
            hint_text = str(ms.query_one("#hintbar", TStatic).render())
            for token in ("[Tab]", "[/]", "[Space]", "[c]", "[F5]", "[F6]", "[F8]"):
                self.assertIn(token, hint_text)

            # 2. Platform sidebar label literal
            plat_labels: list[str] = []
            for item in ms.query_one("#platform-list", ListView).children:
                lbl = item.query_one(TLabel)
                if "web[prod]" in str(lbl.render()):
                    plat_labels.append(str(lbl.render()))
            self.assertTrue(any("web[prod]" in t and "(1)" in t for t in plat_labels), plat_labels)

            # 3. Entries DataTable cells contain exact bracket strings
            table = ms.query_one("#entries-table", DataTable)
            cells = [str(c) for r in range(table.row_count) for c in table.get_row_at(r)]
            self.assertTrue(any("web[prod]" in c for c in cells), cells)
            self.assertTrue(any("alice[ops]" in c for c in cells), cells)
            self.assertTrue(any("[prod] Web [1]" in c for c in cells), cells)
            self.assertTrue(any("[dev]" in c for c in cells), cells)

            # 4. Detail labels render literally (masked password) and reveal shows exact password
            u_item = ms.detail_view.get_item_by_key("username")
            assert u_item is not None
            self.assertIn("alice[ops]", str(u_item._lbl.render()))
            ms.detail_view.toggle_reveal_key("password")
            p_item = ms.detail_view.get_item_by_key("password")
            assert p_item is not None
            self.assertIn(pw, str(p_item._lbl.render()))
            # Re-mask and verify SVG no longer leaks password even though password has markup chars
            ms.remask_all()
            await self.settle(pilot, 3)
            svg = app.export_screenshot()
            self.assertNotIn("Secret", svg)

            # 5. Statusbar with bracketed path renders literally
            app.set_status("已导出 /tmp/[a]/file.json", "success")
            self.assertIn("/tmp/[a]/file.json", str(ms.query_one("#statusbar", TStatic).render()))

            # 6. Import preview DataTable cells with brackets render literally and no password column
            await pilot.press("f5")
            await self.settle(pilot, 3)
            m = app.screen
            assert isinstance(m, io_wizard.ImportWizardModal)
            m.query_one("#imp-path", Input).value = str(src_file)
            m.query_one("#btn-imp-parse", Button).press()
            ok = await wait_until(lambda: m._parsed_ok and not m._busy)
            self.assertTrue(ok)
            await self.settle(pilot, 3)
            pt = m.query_one("#preview-table", DataTable)
            self.assertEqual(str(pt.get_cell_at((0, 0))), "plat[1]")
            self.assertEqual(str(pt.get_cell_at((0, 2))), "[t] x")


if __name__ == "__main__":
    unittest.main()
