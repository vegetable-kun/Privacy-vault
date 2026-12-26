"""Custom fields editing and password generator tests (Commit 4)."""
from __future__ import annotations

import contextlib
import io
import string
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
from privacy_vault import commands as c  # noqa: E402
from privacy_vault import passwords as pwgen  # noqa: E402


class FakeIO(v.IO):
    def __init__(self, inputs: list[str]) -> None:
        super().__init__(force_color=False)
        self._inputs = list(inputs)
        self.buf = io.StringIO()

    def readline(self, prompt: str = "", secret: bool = False) -> str:  # type: ignore[override]
        self.buf.write(prompt)
        if not self._inputs:
            self.buf.write("\n")
            return ""
        val = self._inputs.pop(0)
        self.buf.write(("<hidden>" if secret else val) + "\n")
        return val

    def println(self, msg: str = "") -> None:
        self.buf.write(msg + "\n")

    def text(self) -> str:
        return self.buf.getvalue()


class GeneratorTests(unittest.TestCase):
    def test_lengths_bounds_and_modes(self) -> None:
        for mode in ("1", "2", "3"):
            for length in (8, 20, 64, 128):
                p = pwgen.generate_password(length, mode)
                self.assertEqual(len(p), length)
                self.assertIn(string.ascii_lowercase[0], string.ascii_lowercase)
                # Categories guaranteed:
                has_low = any(ch in string.ascii_lowercase for ch in p)
                has_up = any(ch in string.ascii_uppercase for ch in p)
                has_dig = any(ch in string.digits for ch in p)
                has_sym = any(ch in string.punctuation for ch in p)
                self.assertTrue(has_low and has_up)
                if mode in ("1", "2"):
                    self.assertTrue(has_dig, f"mode {mode} missing digit in {p}")
                else:
                    self.assertFalse(has_dig, f"mode 3 must have no digits: {p}")
                if mode == "1":
                    self.assertTrue(has_sym, f"mode 1 missing symbol: {p}")
                else:
                    self.assertFalse(has_sym, f"mode {mode} must have no symbols: {p}")

    def test_invalid_params_raise_value_error(self) -> None:
        for bad_len in (0, 7, 129, -1, True, 20.5):
            with self.assertRaises(ValueError):
                pwgen.generate_password(bad_len, "1")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            pwgen.generate_password(20, "9")

    def test_random_source_is_secrets_and_uniqueness(self) -> None:
        with mock.patch("privacy_vault.passwords.secrets.choice", wraps=lambda pool: pool[0]) as m_choice:
            p = pwgen.generate_password(20, "2")
            self.assertEqual(m_choice.call_count, 20)
            # Mode 2 mandatory picks are pool[0] of (_LOW, _UP, _DIGITS) = ('a', 'A', '0');
            # remaining 17 chars pick pool[0] of concatenated alphabet = 'a'.
            # Shuffle order is intentionally random, so assert the multiset:
            self.assertEqual(sorted(p), sorted("a" * 18 + "A" + "0"))
        # Real randomness produces distinct values in a row
        vals = {pwgen.generate_password(20, "1") for _ in range(50)}
        self.assertEqual(len(vals), 50)

    def test_subflow_default_settings_r_regenerates_and_cancel(self) -> None:
        seq = iter([
            "",        # default length 20
            "",        # default mode 1
            "r",       # regenerate
            "x",       # other key -> back to manual
            "gen",     # type gen again at password prompt
            "abc",     # invalid length
            "9",       # out of range -> retry settings
            "16",      # valid length 16
            "4",       # invalid mode -> retry mode
            "3",       # letters only mode 3
            "nope",    # back to manual
        ])
        printed: list[str] = []
        pw_reads = iter(["gen", "gen", "manual-pw"])
        secret_reads = lambda prompt: next(pw_reads)
        line_reads = lambda prompt: next(seq)
        val, was_gen = pwgen.ask_password_with_generator(
            read_secret=secret_reads,
            read_line=line_reads,
            print_line=printed.append,
            lang="zh",
            prompt="pw: ",
        )
        self.assertEqual((val, was_gen), ("manual-pw", False))
        candidates = [ln for ln in printed if "生成的候选密码" in ln]
        self.assertEqual(len(candidates), 3)
        # First two (r-regenerated) have default length 20 and mode 1 symbols possible
        pw_a = candidates[0].split("：", 1)[1]
        pw_b = candidates[1].split("：", 1)[1]
        self.assertEqual((len(pw_a), len(pw_b)), (20, 20))
        self.assertNotEqual(pw_a, pw_b)


class MasterPasswordGeneratorTests(unittest.TestCase):
    def test_gen_master_password_accepted_once_and_shown_once(self) -> None:
        # reader only called once for secret prompt (not retyped twice)
        reader = mock.Mock(return_value="gen")
        line_seq = iter(["24", "1", "y"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            res = cli._prompt_new_password("zh", reader, line_reader=lambda p: next(line_seq))
        self.assertEqual(len(res), 24)
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(out.getvalue().count(res), 1)
        self.assertIn("生成的候选密码", out.getvalue())


class CustomFieldsMenuTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "fields.vault"

    def make_vault(self) -> v.Vault:
        return v.create_vault(self.path, "pw", lang="zh")

    def test_add_entry_with_custom_fields_and_validation(self) -> None:
        vault = self.make_vault()
        io1 = FakeIO([
            "github", "y", "alice", "p@ss",
            "6", "=nokey",          # invalid empty key -> rejected
            "6", "noequals",        # invalid missing '=' -> rejected
            "6", "token=value=with=equals",  # value can contain '='
            "6", "region = cn-north",
            "6", "emptykey=",       # custom field with empty value allowed (only api_key auto-pruned)
            "",
        ])
        c.cmd_add_entry(io1, vault, None)
        e = vault.data["platforms"]["github"]["entries"][0]
        self.assertEqual(e["fields"]["token"], "value=with=equals")
        self.assertEqual(e["fields"]["region"], "cn-north")
        self.assertEqual(e["fields"]["emptykey"], "")
        self.assertNotIn("api_key", e["fields"])
        self.assertEqual(io1.text().count("自定义字段格式无效"), 2)

    def test_update_add_modify_and_delete_custom_fields(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": [{
            "id": "id-1", "username": "u", "password": "p", "title": "", "url": "",
            "tags": [], "notes": "", "fields": {"alpha": "1", "beta": "2"},
            "created_at": "", "updated_at": "",
        }]}
        # Modify alpha, add gamma, delete via numeric selector (sorted keys: alpha, beta, gamma -> delete 2 = beta)
        io1 = FakeIO([
            "github", "1",
            "8", "alpha=updated",
            "8", "gamma=g3",
            "9", "2",           # sorted keys after above: alpha, beta, gamma -> #2 is beta
            "9", "nonexistent", # prints not found, nothing deleted
            "",
        ])
        c.cmd_update_entry(io1, vault)
        e = vault.data["platforms"]["github"]["entries"][0]
        self.assertEqual(e["fields"], {"alpha": "updated", "gamma": "g3"})
        self.assertIn("未找到该自定义字段", io1.text())

    def test_update_entry_gen_password(self) -> None:
        vault = self.make_vault()
        vault.data["platforms"]["github"] = {"entries": [{
            "id": "id-1", "username": "u", "password": "oldpw", "title": "", "url": "",
            "tags": [], "notes": "", "fields": {},
            "created_at": "", "updated_at": "",
        }]}
        io1 = FakeIO([
            "github", "1",
            "2", "gen", "30", "2", "y",   # generate 30-char letters+digits password
            "",
        ])
        c.cmd_update_entry(io1, vault)
        new_pw = vault.data["platforms"]["github"]["entries"][0]["password"]
        self.assertNotEqual(new_pw, "oldpw")
        self.assertEqual(len(new_pw), 30)
        self.assertTrue(new_pw.isalnum())

    def test_add_entry_gen_password(self) -> None:
        vault = self.make_vault()
        io1 = FakeIO([
            "github", "y", "bob", "gen",
            "",       # default length 20
            "2",      # letters+digits
            "y",      # accept
            "",
        ])
        c.cmd_add_entry(io1, vault, None)
        e = vault.data["platforms"]["github"]["entries"][0]
        self.assertEqual(len(e["password"]), 20)
        self.assertTrue(e["password"].isalnum())

    def test_readme_has_no_stale_claims_and_menu_11_matches(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("totp_secret", readme)
        self.assertNotIn("模糊搜索", readme)
        self.assertNotIn("12) 切换语言", readme)
        self.assertIn("11) 切换语言", readme)
        self.assertIn("关键字子串搜索", readme)
        self.assertIn("gen", readme)
        self.assertIn("xclip", readme)
        self.assertIn("0600", readme)


if __name__ == "__main__":
    unittest.main(verbosity=2)
