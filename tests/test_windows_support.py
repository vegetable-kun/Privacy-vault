"""Unit tests for Windows compatibility paths (Win32/OS APIs are mocked)."""
from __future__ import annotations

import io as std_io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from privacy_vault import clipboard as cb  # noqa: E402
from privacy_vault import cli  # noqa: E402
from privacy_vault import io as io_mod  # noqa: E402
from privacy_vault.constants import APP_VERSION  # noqa: E402
from privacy_vault.tui import prefs  # noqa: E402


class WindowsClipboardDispatchTests(unittest.TestCase):
    def test_windows_copy_read_clear_use_win32_wrappers(self) -> None:
        secret = "秘密-pw".encode("utf-8")
        with mock.patch("privacy_vault.clipboard._is_windows", return_value=True), \
             mock.patch("privacy_vault.clipboard._win_set_text", return_value=True) as m_set, \
             mock.patch("privacy_vault.clipboard._win_get_text", return_value=secret) as m_get:
            self.assertTrue(cb.copy_secret(secret))
            m_set.assert_called_once_with("秘密-pw")
            self.assertEqual(cb.read_clipboard(), secret)
            self.assertTrue(cb.clear_clipboard_if_unchanged(secret))
            self.assertEqual(m_set.call_args_list[-1], mock.call(""))
            # Different clipboard content -> never cleared.
            m_set.reset_mock()
            m_get.return_value = b"user-copied-something-else"
            self.assertFalse(cb.clear_clipboard_if_unchanged(b"secret"))
            m_set.assert_not_called()
            self.assertTrue(cb.has_clipboard_tool())

    def test_windows_empty_secret_not_copied(self) -> None:
        with mock.patch("privacy_vault.clipboard._is_windows", return_value=True), \
             mock.patch("privacy_vault.clipboard._win_set_text") as m_set:
            self.assertFalse(cb.copy_secret(b""))
            m_set.assert_not_called()

    def test_windows_cleaner_command_frozen_uses_hidden_flag(self) -> None:
        with mock.patch.object(sys, "frozen", True, create=True):
            cmd = cb._cleaner_command(30)
        self.assertEqual(cmd, [sys.executable, "--clipboard-clean", "30"])

    def test_cleaner_command_non_frozen_uses_module(self) -> None:
        self.assertEqual(
            cb._cleaner_command(30),
            [sys.executable, "-m", "privacy_vault.clipboard", "--clean", "30"],
        )

    def test_schedule_clear_windows_frozen_popen_no_window(self) -> None:
        fake_proc = mock.MagicMock()
        fake_proc.stdin = mock.MagicMock()
        with mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch("privacy_vault.clipboard._is_windows", return_value=True), \
             mock.patch("privacy_vault.clipboard.subprocess.Popen", return_value=fake_proc) as m_popen, \
             mock.patch("privacy_vault.clipboard.subprocess.CREATE_NO_WINDOW", 0x08000000, create=True):
            ok = cb.schedule_clipboard_clear(b"pw-secret", 30)
        self.assertTrue(ok)
        args, kwargs = m_popen.call_args
        self.assertEqual(args[0], [sys.executable, "--clipboard-clean", "30"])
        self.assertNotIn("start_new_session", kwargs)
        self.assertEqual(kwargs.get("creationflags"), 0x08000000)
        self.assertIsNone(kwargs.get("cwd"))
        fake_proc.stdin.write.assert_called_once_with(b"pw-secret")
        fake_proc.stdin.close.assert_called_once()

    def test_clipboard_clean_flag_dispatches_to_runner(self) -> None:
        stdin = mock.MagicMock()
        stdin.buffer = std_io.BytesIO(b"expected-pw")
        with mock.patch.object(sys, "stdin", stdin), \
             mock.patch("privacy_vault.clipboard.run_cleaner", return_value=True) as m_run:
            rc = cli.main(["--clipboard-clean", "30"])
        self.assertEqual(rc, 0)
        m_run.assert_called_once_with(30.0, b"expected-pw")
        with mock.patch.object(sys, "stdin", stdin):
            self.assertEqual(cli.main(["--clipboard-clean", "notnum"]), 2)
            self.assertEqual(cli.main(["--clipboard-clean"]), 2)
            self.assertEqual(cli.main(["--clipboard-clean", "1", "extra"]), 2)


class WindowsConfigPathTests(unittest.TestCase):
    def test_appdata_path_when_windows_and_no_xdg(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"APPDATA": d}, clear=True), \
                 mock.patch.object(prefs, "_is_windows", return_value=True):
                p = prefs.ui_config_path()
            self.assertEqual(p, Path(d) / "privacy-vault" / "ui.json")

    def test_xdg_takes_precedence_on_windows_for_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"APPDATA": "/nope", "XDG_CONFIG_HOME": d}, clear=True), \
                 mock.patch.object(prefs, "_is_windows", return_value=True):
                p = prefs.ui_config_path()
            self.assertEqual(p, Path(d) / "privacy-vault" / "ui.json")


class StdStreamEncodingTests(unittest.TestCase):
    def test_cp1252_stdout_is_reconfigured_to_utf8_for_chinese_text(self) -> None:
        raw = std_io.BytesIO()
        stream = std_io.TextIOWrapper(raw, encoding="cp1252")
        with mock.patch.object(sys, "stdout", stream):
            cli._configure_std_streams()
            self.assertEqual(stream.encoding.lower().replace("-", "").replace("_", ""), "utf8")
            stream.write("中文")
            stream.flush()
        self.assertIn("中文".encode("utf-8"), raw.getvalue())

    def test_utf8_stdout_is_left_untouched(self) -> None:
        class Utf8Stream:
            encoding = "utf-8"

            def reconfigure(self, **_kw):
                raise AssertionError("utf-8 stream must not be reconfigured")

        with mock.patch.object(sys, "stdout", Utf8Stream()):
            cli._configure_std_streams()


class IoFallbackTests(unittest.TestCase):
    def test_read_menu_choice_line_fallback_without_termios(self) -> None:
        with mock.patch.object(io_mod, "termios", None), mock.patch.object(io_mod, "tty", None), \
             mock.patch.object(sys, "stdin", std_io.StringIO("3\n")):
            self.assertEqual(io_mod.IO().read_menu_choice(), "3")
        with mock.patch.object(io_mod, "termios", None), mock.patch.object(io_mod, "tty", None), \
             mock.patch.object(sys, "stdin", std_io.StringIO("")):
            self.assertEqual(io_mod.IO().read_menu_choice(), "q")
        with mock.patch.object(io_mod, "termios", None), mock.patch.object(io_mod, "tty", None), \
             mock.patch.object(sys, "stdin", std_io.StringIO("1q\n")):
            self.assertEqual(io_mod.IO().read_menu_choice(), "1q")


class PackagingAssetTests(unittest.TestCase):
    def test_windows_version_resource_matches_app_version(self) -> None:
        version_file = ROOT / "packaging" / "version_info.txt"
        self.assertTrue(version_file.is_file())
        text = version_file.read_text(encoding="utf-8")
        major, minor, patch = (int(part) for part in APP_VERSION.split("."))
        self.assertIn(f"filevers=({major}, {minor}, {patch}, 0)", text)
        self.assertIn(f"prodvers=({major}, {minor}, {patch}, 0)", text)
        self.assertIn(f"u'{APP_VERSION}'", text)
        self.assertIn("u'Privacy Vault'", text)
        self.assertIn("u'PrivacyVault.exe'", text)

    def test_windows_icon_exists_and_is_multi_size_ico(self) -> None:
        icon = ROOT / "packaging" / "privacy-vault.ico"
        self.assertTrue(icon.is_file())
        blob = icon.read_bytes()
        self.assertGreater(len(blob), 1024)
        self.assertEqual(blob[:4], b"\x00\x00\x01\x00")  # ICO header
        count = int.from_bytes(blob[4:6], "little")
        self.assertGreaterEqual(count, 5)
        sizes = set()
        for i in range(count):
            entry = blob[6 + i * 16 : 6 + (i + 1) * 16]
            self.assertEqual(len(entry), 16)
            w = entry[0] or 256  # 0 encodes 256 px
            sizes.add(w)
        self.assertTrue({16, 32, 48, 256}.issubset(sizes), sizes)
        self.assertTrue((ROOT / "packaging" / "icon.png").is_file())

    def test_spec_and_build_requirements_reference_assets(self) -> None:
        spec = (ROOT / "packaging" / "privacy-vault.spec").read_text(encoding="utf-8")
        self.assertIn("privacy-vault.ico", spec)
        self.assertIn("version_info.txt", spec)
        req = (ROOT / "requirements-build.txt").read_text(encoding="utf-8")
        self.assertRegex(req, r"(?im)^pyinstaller==\d+(\.\d+)+")


if __name__ == "__main__":
    unittest.main()
