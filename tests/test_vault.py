"""Vault and REPL regression tests (v2) + full-suite runner.

Run full suite either via:
    .venv/bin/python -m unittest discover -s tests -v
or (legacy compatibility):
    .venv/bin/python tests/test_vault.py
"""
from __future__ import annotations

import io
import itertools
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import vault as v  # noqa: E402

NO_SLEEP = lambda _: None  # noqa: E731


class FakeIO(v.IO):
    """Scripted IO; captures both println and menu output into one buffer."""

    def __init__(self, inputs: list[str], color: bool = False) -> None:
        super().__init__(force_color=color)
        self._inputs = list(inputs)
        self._buf = io.StringIO()
        self.prompts: list[str] = []

    def readline(self, prompt: str = "", secret: bool = False) -> str:  # type: ignore[override]
        self.prompts.append(prompt)
        self._buf.write(prompt)
        if not self._inputs:
            self._buf.write("\n")
            return ""
        val = self._inputs.pop(0)
        self._buf.write(("*\n" if secret else val + "\n"))
        return val

    def println(self, msg: str = "") -> None:
        self._buf.write(msg + "\n")

    def flush_last_highlighted(self) -> None:
        if self.last_msg:
            if self.color_enabled:
                self._buf.write(f"{self.ANSI_GOLD}{self.last_msg}{self.ANSI_RESET}\n")
            else:
                self._buf.write(f"{self.last_msg}\n")
            self.last_msg = ""

    def paint_kv(self, key: str, value: str) -> str:
        if not self.color_enabled:
            return f"{key}: {value}"
        return f"{self.ANSI_CYAN}{key}{self.ANSI_RESET}: {self.ANSI_GOLD}{value}{self.ANSI_RESET}"

    def output(self) -> str:
        return self._buf.getvalue()


class VaultTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self._name_counter = itertools.count(1)

    def make_vault(self, password: str = "pw", lang: str = "zh") -> v.Vault:
        path = self.tmp_dir / f"v{next(self._name_counter)}.vault"
        self.assertTrue(str(path).startswith(str(self.tmp_dir)))
        return v.create_vault(path, password, lang=lang)



class EndToEndTests(VaultTestCase):
    def test_init_unlock_roundtrip(self) -> None:
        vlt = self.make_vault("correct horse battery staple", lang="en")
        assert vlt.path is not None
        loaded = v.load_vault(vlt.path, "correct horse battery staple", sleep_fn=NO_SLEEP)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.lang, "en")
        self.assertIn("platforms", loaded.data)

    def test_wrong_password(self) -> None:
        vlt = self.make_vault("right")
        assert vlt.path is not None
        self.assertIsNone(v.load_vault(vlt.path, "wrong", sleep_fn=NO_SLEEP))

    def test_min_master_len_is_two(self) -> None:
        self.assertEqual(v.MIN_MASTER_LEN, 2)


class ReplTests(VaultTestCase):
    def test_add_then_get_flow(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        inputs = [
            "github", "y", "alice", "s3cret",
            "1", "work",
            "2", "https://github.com",
            "3", "ghp_xxx",
            "4", "code,ci",
            "5", "primary account",
            "",
        ]
        fake = FakeIO(inputs)
        v.cmd_add_entry(fake, vault, None)
        self.assertIn("github", v._platforms(vault))
        entries = v._platforms(vault)["github"]["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["username"], "alice")
        self.assertEqual(entries[0]["title"], "work")
        self.assertEqual(entries[0]["url"], "https://github.com")
        self.assertEqual(entries[0]["tags"], ["code", "ci"])
        self.assertEqual(entries[0]["notes"], "primary account")
        self.assertEqual(entries[0]["fields"]["api_key"], "ghp_xxx")

    def test_add_entry_empty_finishes(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        fake = FakeIO(["github", "y", "alice", "s3cret", ""])
        v.cmd_add_entry(fake, vault, None)
        e = v._platforms(vault)["github"]["entries"][0]
        self.assertEqual(e["username"], "alice")
        self.assertEqual(e["title"], "")
        self.assertEqual(e["url"], "")
        self.assertEqual(e["notes"], "")
        self.assertEqual(e["tags"], [])
        self.assertNotIn("api_key", e["fields"])

    def test_language_persists(self) -> None:
        vlt = self.make_vault("pw", lang="en")
        assert vlt.path is not None
        loaded = v.load_vault(vlt.path, "pw", sleep_fn=NO_SLEEP)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        loaded.lang = "zh"
        v.save_vault(loaded)
        again = v.load_vault(vlt.path, "pw", sleep_fn=NO_SLEEP)
        assert again is not None
        self.assertEqual(again.lang, "zh")

    def test_language_toggle_no_prompt(self) -> None:
        vault = self.make_vault("pw", lang="en")
        fake = FakeIO([])
        v.cmd_language(fake, vault)
        self.assertEqual(vault.lang, "zh")
        self.assertEqual(fake.output().count("lang.choose"), 0)
        v.cmd_language(fake, vault)
        self.assertEqual(vault.lang, "en")

    def test_quit_keys(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        fake = FakeIO([])
        with self.assertRaises(SystemExit):
            v._save_and_quit(fake, vault)

    def test_menu_prompt_text(self) -> None:
        self.assertEqual(v.STRINGS["en"]["menu.prompt"], "Enter number: ")
        self.assertEqual(v.STRINGS["zh"]["menu.prompt"], "请输出数字：")

    def test_menu_title(self) -> None:
        self.assertEqual(v.STRINGS["zh"]["menu.title"], "==== 密钥库菜单 ====")
        self.assertEqual(v.STRINGS["en"]["menu.title"], "==== Secrets Vault Menu ====")

    def test_last_msg_highlight(self) -> None:
        fake = FakeIO([], color=True)
        fake.println("Entry added.")
        self.assertEqual(fake.last_msg, "")
        fake.flush_last_highlighted()
        self.assertEqual(fake.output().count("Entry added."), 1)
        self.assertNotIn(v.IO.ANSI_GOLD, fake.output())
        fake.set_status("Status OK")
        fake.flush_last_highlighted()
        self.assertIn(v.IO.ANSI_GOLD, fake.output())
        self.assertEqual(fake.output().count("Status OK"), 1)
        self.assertEqual(fake.last_msg, "")

    def test_update_entry_submenu(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        v._platforms(vault)["github"] = {"entries": [
            {"id": "abc", "username": "alice", "password": "s3cret",
             "title": "old", "url": "", "tags": [], "notes": "",
             "fields": {}, "created_at": "", "updated_at": ""}
        ]}
        inputs = ["github", "1", "1", "alice2", "3", "new title", "7", "updated", ""]
        fake = FakeIO(inputs)
        v.cmd_update_entry(fake, vault)
        e = v._platforms(vault)["github"]["entries"][0]
        self.assertEqual(e["username"], "alice2")
        self.assertEqual(e["title"], "new title")
        self.assertEqual(e["notes"], "updated")
        self.assertEqual(e["password"], "s3cret")

    def test_paint_kv(self) -> None:
        fake = FakeIO([], color=True)
        line = fake.paint_kv("user", "alice")
        self.assertIn(v.IO.ANSI_CYAN, line)
        self.assertIn(v.IO.ANSI_GOLD, line)

    def test_show_platform_uses_paint_kv(self) -> None:
        vault = self.make_vault("pw", lang="en")
        v._platforms(vault)["github"] = {"entries": [
            {"id": "abcdef1234", "username": "alice", "password": "x",
             "url": "https://x", "title": "t", "tags": ["a"],
             "notes": "n", "fields": {"api_key": "k"},
             "created_at": "", "updated_at": ""}
        ]}
        fake = FakeIO([], color=True)
        v.cmd_show_platform(fake, vault, "github")
        out = fake.output()
        self.assertIn(v.IO.ANSI_CYAN, out)
        self.assertIn(v.IO.ANSI_GOLD, out)

    def test_label_zh(self) -> None:
        self.assertEqual(v._label("user", "zh"), "账号")
        self.assertEqual(v._label("title", "zh"), "标题")
        self.assertEqual(v._label("url", "zh"), "网址")
        self.assertEqual(v._label("tags", "zh"), "标签")
        self.assertEqual(v._label("notes", "zh"), "备注")
        self.assertEqual(v._label("user", "en"), "user")

    def test_show_platform_zh_labels(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        v._platforms(vault)["github"] = {"entries": [
            {"id": "abc", "username": "alice", "password": "x",
             "url": "https://x", "title": "t", "tags": ["a"],
             "notes": "n", "fields": {"api_key": "k"},
             "created_at": "", "updated_at": ""}
        ]}
        fake = FakeIO([])
        v.cmd_show_platform(fake, vault, "github")
        out = fake.output()
        for label in ("账号", "标题", "网址", "标签", "备注"):
            self.assertIn(label, out)

    def test_list_platforms_no_highlight(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        v._platforms(vault)["a"] = {"entries": []}
        v._platforms(vault)["b"] = {"entries": []}
        fake = FakeIO([])
        v.cmd_list_platforms(fake, vault)
        self.assertEqual(fake.last_msg, "")
        self.assertIn("共 2 个平台", fake.output())

    def test_show_platform_no_highlight(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        v._platforms(vault)["github"] = {"entries": [
            {"id": "a", "username": "u", "password": "p", "url": "",
             "title": "", "tags": [], "notes": "", "fields": {},
             "created_at": "", "updated_at": ""}
        ]}
        fake = FakeIO([])
        v.cmd_show_platform(fake, vault, "github")
        self.assertEqual(fake.last_msg, "")

    def test_search_no_highlight(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        v._platforms(vault)["github"] = {"entries": [
            {"id": "a", "username": "alice", "password": "p", "url": "",
             "title": "", "tags": [], "notes": "", "fields": {},
             "created_at": "", "updated_at": ""}
        ]}
        fake = FakeIO(["alice"])
        v.cmd_search(fake, vault)
        self.assertEqual(fake.last_msg, "")

    def test_set_status_no_double_print(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        v._platforms(vault)["github"] = {"entries": [
            {"id": "a", "username": "u", "password": "p", "url": "",
             "title": "", "tags": [], "notes": "", "fields": {},
             "created_at": "", "updated_at": ""}
        ]}
        fake = FakeIO(["github", "1", "7", "changed note", ""])
        v.cmd_update_entry(fake, vault)
        self.assertEqual(fake.output().count("条目已更新"), 0)
        self.assertEqual(fake.last_msg, "条目已更新。")
        fake.flush_last_highlighted()
        self.assertEqual(fake.output().count("条目已更新。"), 1)
        self.assertEqual(fake.last_msg, "")

    def test_interrupt_warn_string(self) -> None:
        self.assertIn("再按一次", v.STRINGS["zh"]["interrupt.warn"])
        self.assertIn("Ctrl+C", v.STRINGS["en"]["interrupt.warn"])

    def test_menu_renumbered(self) -> None:
        self.assertIn("11) 切换语言", v.STRINGS["zh"]["menu.lang"])
        self.assertNotIn("save_quit", v.STRINGS["zh"])

    def test_commands_registry_well_formed(self) -> None:
        for cmd in v.COMMANDS:
            self.assertIn(cmd.label_key, v.STRINGS["en"], f"missing en key: {cmd.label_key}")
            self.assertIn(cmd.label_key, v.STRINGS["zh"], f"missing zh key: {cmd.label_key}")
            self.assertTrue(callable(cmd.handler), f"handler not callable: {cmd}")

    def test_commands_registry_unique_labels(self) -> None:
        labels = [c.label_key for c in v.COMMANDS]
        self.assertEqual(len(labels), len(set(labels)))

    def test_print_menu_uses_commands(self) -> None:
        vault = self.make_vault("pw", lang="zh")
        buf = io.StringIO()
        saved = sys.stdout
        sys.stdout = buf
        try:
            v._print_menu(vault)
        finally:
            sys.stdout = saved
        rendered = buf.getvalue()
        self.assertIn("1) 列出所有平台", rendered)
        self.assertIn("11) 切换语言", rendered)


class BrowserCsvImportTests(VaultTestCase):
    def test_detect_firefox(self) -> None:
        src = self.tmp_dir / "firefox.csv"
        src.write_text(
            "url,username,password,httpRealm,formActionOrigin,guid\n"
            "https://github.com,alice,s3cret,,,abc\n",
            encoding="utf-8",
        )
        fmt = v._detect_browser_csv(src)
        self.assertIsNotNone(fmt)
        assert fmt is not None
        self.assertEqual(fmt.name, "firefox")

    def test_detect_chrome(self) -> None:
        src = self.tmp_dir / "chrome.csv"
        src.write_text(
            "name,url,username,password,note\n"
            "GitHub,https://github.com,alice,s3cret,\n",
            encoding="utf-8",
        )
        fmt = v._detect_browser_csv(src)
        self.assertIsNotNone(fmt)
        assert fmt is not None
        self.assertEqual(fmt.name, "chrome/edge")
        self.assertEqual(fmt.title_col, "name")

    def test_detect_unknown(self) -> None:
        src = self.tmp_dir / "unknown.csv"
        src.write_text("foo,bar,baz\n1,2,3\n", encoding="utf-8")
        self.assertIsNone(v._detect_browser_csv(src))

    def test_import_browser_dry_run_then_commit(self) -> None:
        vault = self.make_vault("pw", lang="en")
        src = self.tmp_dir / "ff.csv"
        src.write_text(
            "url,username,password\n"
            "https://www.github.com/login,alice,s3cret\n"
            "https://gitlab.example.co.uk,u2,p2\n",
            encoding="utf-8",
        )
        before = vault.data.copy()
        v._import_browser_csv(FakeIO(["no"]), vault, src)
        self.assertEqual(v._platforms(vault), {})
        self.assertEqual(vault.data["platforms"], {})
        v._import_browser_csv(FakeIO([]), vault, src, dry=True)
        self.assertEqual(v._platforms(vault), {})
        v._import_browser_csv(FakeIO(["yes"]), vault, src)
        plats = v._platforms(vault)
        self.assertIn("github", plats)
        self.assertIn("example", plats)
        self.assertEqual(plats["github"]["entries"][0]["username"], "alice")

    def test_import_skips_incomplete_rows(self) -> None:
        vault = self.make_vault("pw", lang="en")
        src = self.tmp_dir / "ff.csv"
        src.write_text(
            "url,username,password\n"
            "https://github.com,alice,s3cret\n"
            ",emptyuser,emptyurl\n"
            "https://gitlab.com,,nopwd\n",
            encoding="utf-8",
        )
        v._import_browser_csv(FakeIO(["yes"]), vault, src)
        total = sum(len(b["entries"]) for b in v._platforms(vault).values())
        self.assertEqual(total, 1)


if __name__ == "__main__":
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite()
    for mod_name in ("test_crypto_format", "test_migration", "test_import_export", "test_cli_commands", "test_passwords_and_fields", "test_service", "test_tui_app", "test_tui_forms", "test_tui_io", "test_vault"):
        suite.addTests(loader.loadTestsFromName(mod_name))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
