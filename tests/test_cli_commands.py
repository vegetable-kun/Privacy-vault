"""CLI, IO, selector, get-secret/clipboard and master-password policy tests (Commit 3).

Clipboard calls are 100% mocked; tests NEVER touch the real X11 clipboard.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import vault as v  # noqa: E402
from privacy_vault import cli  # noqa: E402
from privacy_vault import clipboard as cb  # noqa: E402
from privacy_vault import commands as c  # noqa: E402
from privacy_vault import storage as st  # noqa: E402
from privacy_vault.constants import APP_VERSION  # noqa: E402
from privacy_vault.i18n import detect_startup_lang  # noqa: E402
from privacy_vault.io import IO  # noqa: E402
from privacy_vault.storage import find_entry_result, load_vault  # noqa: E402

# GitHub Actions Windows runners pipe stdout using the ANSI code page (cp1252);
# this suite prints Chinese UI text directly, so switch captured stdio to UTF-8.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError, AttributeError):
            pass

NO_SLEEP = lambda _: None  # noqa: E731


class FakeIO(v.IO):
    def __init__(self, inputs: list[str], color: bool = False) -> None:
        super().__init__(force_color=color)
        self._inputs = list(inputs)
        self.buf = io.StringIO()
        self.prompts: list[str] = []

    def readline(self, prompt: str = "", secret: bool = False) -> str:  # type: ignore[override]
        self.prompts.append(prompt)
        self.buf.write(prompt)
        if not self._inputs:
            self.buf.write("\n")
            return ""
        val = self._inputs.pop(0)
        self.buf.write((val + "\n") if not secret else "<hidden>\n")
        return val

    def println(self, msg: str = "") -> None:
        self.buf.write(msg + "\n")

    def flush_last_highlighted(self) -> None:
        if self.last_msg:
            self.buf.write(self.last_msg + "\n")
            self.last_msg = ""

    def text(self) -> str:
        return self.buf.getvalue()


def seed_entries() -> list[dict]:
    return [
        {"id": "aaaa1111-0000-0000-0000-000000000001", "username": "alice-work", "password": "pw-a",
         "title": "A1", "url": "u1", "tags": ["t"], "notes": "n", "fields": {"api_key": "k1"},
         "created_at": "2025-01-01", "updated_at": "2025-01-01"},
        {"id": "aaaa2222-0000-0000-0000-000000000002", "username": "alice-home", "password": "pw-b",
         "title": "A2", "url": "u2", "tags": [], "notes": "", "fields": {},
         "created_at": "2025-01-01", "updated_at": "2025-01-01"},
        {"id": "bbbb3333-0000-0000-0000-000000000003", "username": "bob", "password": "pw-c",
         "title": "B", "url": "u3", "tags": [], "notes": "", "fields": {},
         "created_at": "2025-01-01", "updated_at": "2025-01-01"},
    ]


class BaseTemp(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def make_vault(self, name: str = "test.vault", pw: str = "pw") -> v.Vault:
        p = self.dir / name
        self.assertTrue(str(p).startswith(str(self.dir)))
        assert str(p) != str(Path.home() / ".vault")
        return v.create_vault(p, pw, lang="zh")


class SelectorTests(BaseTemp):
    def test_priority_exact_id_then_prefix_then_index_then_username(self) -> None:
        entries = seed_entries()
        r1 = find_entry_result(entries, "aaaa1111-0000-0000-0000-000000000001")
        self.assertEqual((r1.status, r1.index), ("ok", 0))
        # Full id wins even if it looks like digits? Test numeric index:
        r2 = find_entry_result(entries, "2")
        self.assertEqual((r2.status, r2.index, r2.entry["username"]), ("ok", 1, "alice-home"))
        # 1-based, never 0-based: "0" is out of range (not entry 0)
        r0 = find_entry_result(entries, "0")
        self.assertEqual(r0.status, "none")
        r3 = find_entry_result(entries, "bbbb3333")
        self.assertEqual((r3.status, r3.index), ("ok", 2))
        # Prefix >=4 that matches two IDs -> ambiguous, never first
        rp = find_entry_result(entries, "aaaa")
        self.assertEqual(rp.status, "ambiguous")
        self.assertEqual(len(rp.candidates), 2)
        self.assertIsNone(st._find_entry(entries, "aaaa"))
        # Prefix <4 chars ("aa") not treated as id prefix
        rshort = find_entry_result(entries, "aa")
        self.assertEqual(rshort.status, "none")
        # Username fragment case-insensitive: unique and ambiguous
        self.assertEqual(find_entry_result(entries, "BOB").index, 2)
        ral = find_entry_result(entries, "alice")
        self.assertEqual(ral.status, "ambiguous")
        self.assertEqual(len(ral.candidates), 2)

    def test_command_uses_1based_index_and_lists_candidates_on_ambiguity(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": seed_entries()}
        # Ambiguous prefix: nothing modified
        before = json.dumps(vault.data, sort_keys=True)
        io1 = FakeIO(["github", "aaaa"])
        c.cmd_update_entry(io1, vault)
        self.assertEqual(json.dumps(vault.data, sort_keys=True), before)
        self.assertIn("匹配到多条", io1.text())
        self.assertIn("[1]", io1.text())
        self.assertIn("[2]", io1.text())
        self.assertIn("alice-home", io1.text())

        # 1-based index 2 -> modifies alice-home
        io2 = FakeIO(["github", "2", "3", "RenamedHome", "0"])
        c.cmd_update_entry(io2, vault)
        self.assertEqual(vault.data["platforms"]["github"]["entries"][1]["title"], "RenamedHome")
        self.assertEqual(vault.data["platforms"]["github"]["entries"][0]["title"], "A1")

    def test_show_and_list_display_1based_numbers(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["alpha"] = {"entries": []}
        vault.data["platforms"]["beta"] = {"entries": seed_entries()[:2]}
        io1 = FakeIO(["2"])  # choose platform #2 = beta
        c.cmd_show_platform(io1, vault, None)
        out = io1.text()
        self.assertIn("[1]", out)
        self.assertIn("[2]", out)
        self.assertNotIn("[0]", out)
        self.assertEqual(io1.last_msg, "")

        io2 = FakeIO([])
        c.cmd_list_platforms(io2, vault)
        self.assertIn("1) alpha", io2.text())
        self.assertIn("2) beta", io2.text())
        self.assertEqual(io2.last_msg, "")


class UpdateClearTests(BaseTemp):
    def test_dash_clears_and_empty_keeps(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": seed_entries()[:1]}
        # title keep (""), url clear ("-"), api_key clear ("-"), tags clear ("-"), notes clear ("-"), password clear ("-")
        io1 = FakeIO([
            "github", "1",
            "3", "",
            "4", "-",
            "5", "-",
            "6", "-",
            "7", "-",
            "2", "-",
            "1", "-",  # username '-' must be refused
            "0",
        ])
        c.cmd_update_entry(io1, vault)
        e = vault.data["platforms"]["github"]["entries"][0]
        self.assertEqual(e["title"], "A1")
        self.assertEqual(e["url"], "")
        self.assertNotIn("api_key", e["fields"])
        self.assertEqual(e["tags"], [])
        self.assertEqual(e["notes"], "")
        self.assertEqual(e["password"], "")
        self.assertEqual(e["username"], "alice-work")
        self.assertIn("账号不能为空", io1.text())


class GetSecretAndClipboardTests(BaseTemp):
    def test_choice_zero_or_enter_prints_no_secret(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": seed_entries()[:1]}
        for ch in ("0", "", "x"):
            io1 = FakeIO(["github", "1", ch])
            with mock.patch("privacy_vault.clipboard.copy_secret") as m_copy:
                c.cmd_get_secret(io1, vault)
                m_copy.assert_not_called()
            self.assertNotIn("pw-a", io1.text())
            self.assertEqual(io1.last_msg, "")

    def test_print_option_honest_prompt_and_no_gold_status(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": seed_entries()[:1]}
        io1 = FakeIO(["github", "1", "1"], color=True)
        with mock.patch("privacy_vault.clipboard.copy_secret") as m_copy:
            c.cmd_get_secret(io1, vault)
            m_copy.assert_not_called()
        out = io1.text()
        self.assertIn("pw-a", out)
        self.assertIn("k1", out)
        self.assertIn("滚屏", out)
        self.assertIn("Ctrl+L", out)
        # Only the option menu mentions 30s; the post-print reminder itself makes no time promise.
        self.assertEqual(out.count("30 秒"), 1)
        last_line = out.rstrip("\n").splitlines()[-1]
        self.assertIn("滚屏", last_line)
        self.assertNotIn("30", last_line)
        self.assertEqual(io1.last_msg, "")
        # No standalone gold status line (paint_kv value styling is expected).
        standalone_gold_before = [ln for ln in io1.text().splitlines() if ln.startswith("\033[33;1m")]
        self.assertEqual(standalone_gold_before, [])
        io1.flush_last_highlighted()
        standalone_gold_after = [ln for ln in io1.text().splitlines() if ln.startswith("\033[33;1m")]
        self.assertEqual(standalone_gold_after, [])

    def test_clipboard_option_passes_secret_only_via_stdin_and_schedules_cleaner(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": seed_entries()[:1]}
        secret = "pw-a"

        fake_proc = mock.MagicMock()
        fake_proc.stdin = mock.MagicMock()

        with mock.patch("privacy_vault.clipboard._is_windows", return_value=False), \
             mock.patch("privacy_vault.clipboard._copy_command", return_value=["xclip", "-selection", "clipboard"]), \
             mock.patch("privacy_vault.clipboard._read_command", return_value=["xclip", "-selection", "clipboard", "-o"]), \
             mock.patch("privacy_vault.clipboard.subprocess.run") as m_run, \
             mock.patch("privacy_vault.clipboard.subprocess.Popen", return_value=fake_proc) as m_popen:
            io1 = FakeIO(["github", "1", "2"])
            c.cmd_get_secret(io1, vault)

        # 1) xclip copy via subprocess.run: secret ONLY in input= kwarg, NEVER in argv
        self.assertEqual(m_run.call_count, 1)
        run_args, run_kwargs = m_run.call_args
        cmd_list = run_args[0]
        self.assertEqual(cmd_list, ["xclip", "-selection", "clipboard"])
        self.assertFalse(any(secret in str(a) for a in cmd_list), "secret leaked into argv!")
        self.assertEqual(run_kwargs["input"], secret.encode("utf-8"))
        self.assertTrue(run_kwargs.get("check"))

        # 2) Detached cleaner Popen: argv contains NO secret either
        pop_args, pop_kwargs = m_popen.call_args
        popen_cmd = pop_args[0]
        self.assertFalse(any(secret in str(a) for a in popen_cmd), "secret leaked into cleaner argv!")
        self.assertIn("privacy_vault.clipboard", " ".join(popen_cmd))
        self.assertIn("--clean", popen_cmd)
        self.assertTrue(pop_kwargs.get("start_new_session"))
        fake_proc.stdin.write.assert_called_once_with(secret.encode("utf-8"))
        fake_proc.stdin.close.assert_called_once()

        self.assertIn("已复制密码到剪贴板", io1.last_msg)
        self.assertNotIn(secret, io1.text())

    def test_clipboard_failure_does_not_print_password_or_schedule_cleaner(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": seed_entries()[:1]}
        with mock.patch("privacy_vault.clipboard._is_windows", return_value=False), \
             mock.patch("privacy_vault.clipboard._copy_command", return_value=None), \
             mock.patch("privacy_vault.clipboard.subprocess.run") as m_run, \
             mock.patch("privacy_vault.clipboard.subprocess.Popen") as m_popen:
            io1 = FakeIO(["github", "1", "2"])
            c.cmd_get_secret(io1, vault)
        m_run.assert_not_called()
        m_popen.assert_not_called()
        self.assertIn("复制到剪贴板失败", io1.text())
        self.assertNotIn("pw-a", io1.text())
        self.assertEqual(io1.last_msg, "")

    def test_cleaner_only_clears_when_content_unchanged(self) -> None:
        with mock.patch("privacy_vault.clipboard._is_windows", return_value=False), \
             mock.patch("privacy_vault.clipboard._read_command", return_value=["xsel", "--clipboard", "--output"]), \
             mock.patch("privacy_vault.clipboard._copy_command", return_value=["xsel", "--clipboard", "--input"]):
            # Same content -> clears
            with mock.patch("privacy_vault.clipboard.subprocess.run") as m_run:
                m_run.side_effect = [
                    subprocess.CompletedProcess(args=[], returncode=0, stdout=b"expected-pw"),
                    subprocess.CompletedProcess(args=[], returncode=0, stdout=b""),
                ]
                ok = cb.clear_clipboard_if_unchanged(b"expected-pw")
                self.assertTrue(ok)
                self.assertEqual(m_run.call_count, 2)
                self.assertEqual(m_run.call_args_list[1].kwargs["input"], b"")

            # Different content (user copied something else meanwhile) -> DOES NOT clear
            with mock.patch("privacy_vault.clipboard.subprocess.run") as m_run:
                m_run.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout=b"other-stuff")
                ok2 = cb.clear_clipboard_if_unchanged(b"expected-pw")
                self.assertFalse(ok2)
                self.assertEqual(m_run.call_count, 1)  # only the read call, no write

    def test_run_cleaner_sleeps_and_clears(self) -> None:
        sleeps: list[float] = []
        with mock.patch("privacy_vault.clipboard.time.sleep", side_effect=sleeps.append), \
             mock.patch("privacy_vault.clipboard.clear_clipboard_if_unchanged", return_value=True) as m_clear:
            ok = cb.run_cleaner(30, b"pw")
        self.assertTrue(ok)
        self.assertEqual(sleeps, [30])
        m_clear.assert_called_once_with(b"pw")

    def test_xsel_fallback_and_missing_tool(self) -> None:
        with mock.patch("privacy_vault.clipboard.shutil.which", side_effect=lambda n: "/usr/bin/xsel" if n == "xsel" else None):
            self.assertEqual(cb._copy_command(), ["xsel", "--clipboard", "--input"])
            self.assertEqual(cb._read_command(), ["xsel", "--clipboard", "--output"])
        with mock.patch("privacy_vault.clipboard.shutil.which", return_value=None):
            self.assertIsNone(cb._copy_command())
            self.assertIsNone(cb._read_command())


class IOAndReplTests(BaseTemp):
    def test_println_never_sets_last_msg_and_color_detection(self) -> None:
        real_io = IO(force_color=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            real_io.println("普通报错")
            real_io.set_status("操作成功")
            real_io.flush_last_highlighted()
        text = out.getvalue()
        self.assertEqual(text, "普通报错\n操作成功\n")
        self.assertNotIn("\033[", text)
        self.assertEqual(real_io.paint_kv("k", "v"), "k: v")

        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}, clear=True):
            self.assertFalse(IO().color_enabled)
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(IO(force_color=False).color_enabled, False)
            self.assertEqual(IO(force_color=True).color_enabled, True)

    @unittest.skipIf(os.name == "nt", "POSIX termios raw mode test")
    def test_raw_mode_q_only_quits_when_buffer_empty(self) -> None:
        def run_with_bytes(byte_chunks: list[bytes]) -> str:
            stdin_mock = mock.MagicMock()
            stdin_mock.fileno.return_value = 10
            out = io.StringIO()
            with mock.patch.object(sys, "stdin", stdin_mock), \
                 mock.patch("privacy_vault.io.termios.tcgetattr", return_value=["old"]), \
                 mock.patch("privacy_vault.io.tty.setraw"), \
                 mock.patch("privacy_vault.io.termios.tcsetattr") as m_restore, \
                 mock.patch("privacy_vault.io.os.read", side_effect=byte_chunks), \
                 contextlib.redirect_stdout(out):
                choice = IO().read_menu_choice()
                m_restore.assert_called()
                return choice

        self.assertEqual(run_with_bytes([b"q"]), "q")
        self.assertEqual(run_with_bytes([b"1", b"q", b"\r"]), "1")
        self.assertEqual(run_with_bytes([b"\r"]), "")
        self.assertEqual(run_with_bytes([b"2", b"\x7f", b"3", b"\n"]), "3")

    def test_non_tty_eof_quits_cleanly(self) -> None:
        with mock.patch.object(sys, "stdin", io.StringIO("")):
            self.assertEqual(IO().read_menu_choice(), "q")
        with mock.patch.object(sys, "stdin", io.StringIO("\n")):
            self.assertEqual(IO().read_menu_choice(), "")

    def test_repl_empty_enter_does_not_quit_and_status_printed_once(self) -> None:
        vault = self.make_vault()
        fake = FakeIO([])
        choices = iter(["", "", "0"])
        with mock.patch.object(fake, "read_menu_choice", side_effect=lambda: next(choices)):
            with self.assertRaises(SystemExit) as ctx:
                cli.run_repl(vault, io_obj=fake)
        self.assertEqual(ctx.exception.code, 0)
        out = fake.text()
        # Menu printed once for each of 3 iterations; goodbye appears exactly once
        self.assertEqual(out.count(v.STRINGS["zh"]["goodbye"]), 1)
        self.assertEqual(out.count(v.STRINGS["zh"]["save.ok"]), 1)

    def test_cli_exit_prints_repo_banner_as_last_line(self) -> None:
        from privacy_vault.constants import EXIT_BANNER

        expected = "项目https://github.com/vegetable-kun/Privacy-vault 关注谢谢瞄^_^"
        self.assertEqual(EXIT_BANNER, expected)
        for lang in ("zh", "en"):
            for choice in ("0", "q", "quit"):
                vault = self.make_vault(name=f"exit-{lang}-{choice}.vault")
                vault.lang = lang
                fake = FakeIO([])
                with mock.patch.object(fake, "read_menu_choice", return_value=choice):
                    with self.assertRaises(SystemExit) as ctx:
                        cli.run_repl(vault, io_obj=fake)
                self.assertEqual(ctx.exception.code, 0)
                lines = [ln for ln in fake.text().splitlines() if ln.strip()]
                self.assertEqual(lines[-1], expected)
                self.assertEqual(fake.text().count(expected), 1)

    def test_tui_run_prints_repo_banner_to_restored_terminal(self) -> None:
        from privacy_vault.tui import app as tui_app

        vault = self.make_vault()
        with tempfile.TemporaryDirectory() as cfg_dir:
            for rc_want in (0, 2):
                fake_app = mock.MagicMock()
                fake_app.run.return_value = rc_want
                fake_app.exit_notice = ""
                buf = io.StringIO()
                with mock.patch.object(tui_app, "VaultApp", return_value=fake_app), \
                        mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_dir}), \
                        contextlib.redirect_stdout(buf):
                    rc_got = tui_app.run_tui(vault, persist_keymap=False)
                self.assertEqual(rc_got, rc_want)
                lines = buf.getvalue().splitlines()
                self.assertEqual(lines[-1], "项目https://github.com/vegetable-kun/Privacy-vault 关注谢谢瞄^_^")
                self.assertEqual(buf.getvalue().count("https://github.com/vegetable-kun/Privacy-vault"), 1)

    def test_query_commands_print_exactly_once(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": seed_entries()[:1]}
        io_search = FakeIO(["alice-work"], color=True)
        c.cmd_search(io_search, vault)
        io_search.flush_last_highlighted()
        self.assertEqual(io_search.text().count("id=aaaa1111"), 1)
        self.assertEqual(io_search.text().count("pw-a"), 0)
        self.assertEqual(io_search.last_msg, "")

        io_show = FakeIO([])
        c.cmd_show_platform(io_show, vault, "github")
        io_show.flush_last_highlighted()
        self.assertEqual(io_show.text().count("alice-work"), 1)


class CliStartupAndPasswordTests(BaseTemp):
    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.object(cli, "_is_interactive_tty", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_help_has_no_init_and_documents_vault_path_env(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            cli.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        text = out.getvalue()
        self.assertIn("--migrate", text)
        self.assertIn("--lang", text)
        self.assertIn("VAULT_PATH", text)
        self.assertIn("--vault", text)
        self.assertNotIn("--init", text)

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx2:
            cli.main(["--init"])
        self.assertEqual(ctx2.exception.code, 2)

    def test_version_flag_prints_app_version(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            cli.main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"Privacy Vault {APP_VERSION}")

    def test_self_test_returns_ok_without_touching_vault_or_prompting(self) -> None:
        out = io.StringIO()
        missing = self.dir / "does-not-exist.vault"
        with mock.patch.dict(os.environ, {"VAULT_PATH": str(missing)}), \
             mock.patch("getpass.getpass", side_effect=AssertionError("must not prompt")), \
             mock.patch("builtins.input", side_effect=AssertionError("must not prompt")), \
             contextlib.redirect_stdout(out):
            rc = cli.main(["--self-test"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        lines = [ln for ln in text.splitlines() if ln.strip()]
        self.assertEqual(lines[-1], "OK")
        self.assertTrue(any("crypto" in ln for ln in lines))
        self.assertTrue(any("tui" in ln for ln in lines))
        self.assertNotIn("SELF-TEST FAILED", text)
        self.assertFalse(missing.exists())

    def test_self_test_failure_prints_reason_and_returns_1(self) -> None:
        out = io.StringIO()
        with mock.patch("privacy_vault.crypto.encrypt_to_bytes", side_effect=RuntimeError("boom")), \
             contextlib.redirect_stdout(out):
            rc = cli.main(["--self-test"])
        self.assertEqual(rc, 1)
        self.assertIn("SELF-TEST FAILED", out.getvalue())
        self.assertIn("boom", out.getvalue())

    def test_default_path_env_priority(self) -> None:
        target = self.dir / "env.vault"
        with mock.patch.dict(os.environ, {"VAULT_PATH": str(target)}, clear=True):
            self.assertEqual(cli._default_vault_path(), target)
        # On Windows Path.home() needs USERPROFILE (or HOMEDRIVE+HOMEPATH) to exist.
        keep = {
            k: os.environ[k]
            for k in ("USERPROFILE", "HOMEDRIVE", "HOMEPATH", "SYSTEMROOT")
            if k in os.environ
        }
        with mock.patch.dict(os.environ, keep, clear=True):
            self.assertEqual(cli._default_vault_path(), Path.home() / ".vault")

    def test_first_time_init_enters_repl_and_saves_0600(self) -> None:
        target = self.dir / "brand-new.vault"
        with mock.patch("builtins.input", return_value="y"), \
             mock.patch("getpass.getpass", side_effect=["ab", "ab"]), \
             mock.patch.object(cli, "run_repl") as m_repl, \
             contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["--vault", str(target), "--lang", "zh"])
        self.assertEqual(rc, 0)
        m_repl.assert_called_once()
        vault_arg = m_repl.call_args.args[0]
        self.assertEqual(vault_arg.path, target)
        if os.name != "nt":  # Windows has no POSIX mode bits
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(target.read_bytes()[4], 2)

    def test_min_password_2_and_weak_warning_below_12(self) -> None:
        # 1-char rejected; 2-char accepted with exactly one weak_warn
        answers = iter(["x", "ab", "ab"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pw = cli._prompt_new_password("zh", lambda p: next(answers))
        self.assertEqual(pw, "ab")
        self.assertEqual(out.getvalue().count("警告：主密码长度不足 12 位"), 1)

        # >=12 chars: no weak warning
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            pw2 = cli._prompt_new_password("zh", lambda p: "longpassword123")
        self.assertEqual(pw2, "longpassword123")
        self.assertNotIn("警告", out2.getvalue())

        # Mismatch re-prompts
        seq = iter(["goodpass123", "differentpass", "ab", "ab"])
        out3 = io.StringIO()
        with contextlib.redirect_stdout(out3):
            pw3 = cli._prompt_new_password("zh", lambda p: next(seq))
        self.assertEqual(pw3, "ab")
        self.assertIn("两次密码不一致", out3.getvalue())

    def test_change_password_weak_warn_and_old_password_verify(self) -> None:
        vault = self.make_vault(pw="old-master")
        assert vault.path is not None
        io_bad = FakeIO(["not-the-old-pw"])
        with mock.patch("privacy_vault.commands.time.sleep", return_value=None):
            c.cmd_change_password(io_bad, vault)
        self.assertIsNotNone(load_vault(vault.path, "old-master", sleep_fn=NO_SLEEP))

        io_ok = FakeIO(["old-master", "xy", "xy"])
        with mock.patch("privacy_vault.commands.time.sleep", return_value=None):
            c.cmd_change_password(io_ok, vault)
        self.assertEqual(io_ok.text().count("警告：主密码长度不足"), 1)
        self.assertEqual(io_ok.last_msg, "主密码已修改。")
        self.assertIsNotNone(load_vault(vault.path, "xy", sleep_fn=NO_SLEEP))
        self.assertIsNone(load_vault(vault.path, "old-master", sleep_fn=NO_SLEEP))

    def test_unlock_three_attempts_and_jittered_sleep(self) -> None:
        target = self.dir / "u.vault"
        v.create_vault(target, "correct-pw", lang="zh")
        with mock.patch("getpass.getpass", side_effect=["bad1", "bad2", "correct-pw"]), \
             mock.patch("privacy_vault.storage.time.sleep") as m_sleep, \
             mock.patch.object(cli, "run_repl") as m_repl, \
             contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["--vault", str(target)])
        self.assertEqual(rc, 0)
        m_repl.assert_called_once()
        self.assertEqual(m_sleep.call_count, 2)
        for call in m_sleep.call_args_list:
            val = call.args[0]
            self.assertTrue(1.5 <= val <= 2.5, f"jitter out of range: {val}")

        # 3 wrong attempts -> exit code 2, REPL never entered
        with mock.patch("getpass.getpass", side_effect=["bad1", "bad2", "bad3"]) as m_gp, \
             mock.patch("privacy_vault.storage.time.sleep"), \
             mock.patch.object(cli, "run_repl") as m_repl2, \
             contextlib.redirect_stdout(io.StringIO()):
            rc2 = cli.main(["--vault", str(target)])
        self.assertEqual(rc2, 2)
        self.assertEqual(m_gp.call_count, 3)
        m_repl2.assert_not_called()

    def test_detect_startup_lang(self) -> None:
        self.assertEqual(detect_startup_lang(environ={"LANG": "zh_CN.UTF-8"}), "zh")
        self.assertEqual(detect_startup_lang(environ={"LANG": "zh_TW.UTF-8"}), "zh")
        self.assertEqual(detect_startup_lang(environ={"LANG": "C.UTF-8"}), "en")
        self.assertEqual(detect_startup_lang(environ={"LANG": "en_US.UTF-8"}), "en")
        self.assertEqual(detect_startup_lang(environ={}), "en")
        self.assertEqual(detect_startup_lang(environ={"LC_ALL": "en_US.UTF-8", "LANG": "zh_CN.UTF-8"}), "en")
        self.assertEqual(detect_startup_lang(cli_lang="en", environ={"LANG": "zh_CN.UTF-8"}), "en")


if __name__ == "__main__":
    unittest.main(verbosity=2)
