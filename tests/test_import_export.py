"""Import / export data-safety tests (Commit 3)."""
from __future__ import annotations

import csv
import io
import json
import os
import stat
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
from privacy_vault import commands as c  # noqa: E402
from privacy_vault import importers as imp  # noqa: E402
from privacy_vault.storage import load_vault, save_vault  # noqa: E402

NO_SLEEP = lambda _: None  # noqa: E731


class FakeIO(v.IO):
    def __init__(self, inputs: list[str], color: bool = False) -> None:
        super().__init__(force_color=color)
        self._inputs = list(inputs)
        self.buf = io.StringIO()
        self.prompts: list[str] = []

    def readline(self, prompt: str = "", secret: bool = False) -> str:  # type: ignore[override]
        self.prompts.append(prompt)
        if not self._inputs:
            return ""
        return self._inputs.pop(0)

    def println(self, msg: str = "") -> None:
        self.buf.write(msg + "\n")

    def flush_last_highlighted(self) -> None:
        if self.last_msg:
            self.buf.write(self.last_msg + "\n")
            self.last_msg = ""

    def text(self) -> str:
        return self.buf.getvalue()


def make_entry(username: str, password: str, url: str = "https://github.com", **extra) -> dict:
    base = {
        "id": extra.get("id") or f"id-{username}-{password}",
        "title": extra.get("title", "T"),
        "username": username,
        "password": password,
        "url": url,
        "tags": extra.get("tags", ["tag1"]),
        "notes": extra.get("notes", "keep-me"),
        "fields": extra.get("fields", {"api_key": "ak-1"}),
        "created_at": extra.get("created_at", "2025-01-01T00:00:00+0000"),
        "updated_at": extra.get("updated_at", "2025-01-01T00:00:00+0000"),
    }
    return base


class ImportExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def new_vault(self, path_name: str = "v.vault", pw: str = "master-pw") -> v.Vault:
        path = self.dir / path_name
        self.assertTrue(str(path).startswith(str(self.dir)))
        return v.create_vault(path, pw, lang="zh")

    def test_json_dryrun_does_not_mutate_memory_or_disk_even_after_save(self) -> None:
        vault = self.new_vault()
        assert vault.path is not None
        disk_before = vault.path.read_bytes()
        src = self.dir / "in.json"
        src.write_text(json.dumps({"platforms": {"github": {"entries": [make_entry("alice", "p1")]}}}), encoding="utf-8")

        io1 = FakeIO([])
        imp._import_json(io1, vault, src, dry=True)
        self.assertEqual(vault.data["platforms"], {})
        self.assertIn("将新增 1 条", io1.text())

        # Simulate user quitting (auto-save re-encrypts with a fresh nonce; plaintext must still be empty).
        save_vault(vault)
        reloaded = load_vault(vault.path, "master-pw", sleep_fn=NO_SLEEP)
        assert reloaded is not None
        self.assertEqual(reloaded.data["platforms"], {})

    def test_csv_dryrun_does_not_mutate_memory(self) -> None:
        vault = self.new_vault()
        src = self.dir / "in.csv"
        src.write_text(
            "platform,username,password,title,url,tags,notes,fields\n"
            "github,alice,p1,T,https://github.com,t1,note,\"{\"\"k\"\":\"\"v\"\"}\"\n"
            "../bad,evil,p2,,,,,\n",
            encoding="utf-8",
        )
        before = json.dumps(vault.data, sort_keys=True)
        io1 = FakeIO([])
        imp._import_csv(io1, vault, src, dry=True)
        self.assertEqual(json.dumps(vault.data, sort_keys=True), before)
        self.assertIn("将新增 1 条", io1.text())
        self.assertIn("跳过 1 行", io1.text())

    def test_menu_json_import_has_no_separate_dryrun_question(self) -> None:
        vault = self.new_vault()
        src = self.dir / "in.json"
        src.write_text(json.dumps({"platforms": {"github": {"entries": [make_entry("alice", "p1")]}}}), encoding="utf-8")
        io1 = FakeIO(["c", str(src), "yes"])
        c.cmd_import_export(io1, vault)
        self.assertEqual(len(vault.data["platforms"]["github"]["entries"]), 1)
        # Inputs consumed must be exactly [menu, path, yes]; no dryrun question.
        self.assertEqual(io1.prompts, [io1.prompts[0], io1.prompts[1], io1.prompts[2]])
        self.assertEqual(len(io1.prompts), 3)
        self.assertFalse(any("试运行" in p for p in io1.prompts))
        self.assertIn("导入完成", io1.last_msg)
        self.assertNotIn("导入完成", io1.text())  # staged only; highlighted once on next loop

    def test_cancel_leaves_memory_and_disk_untouched(self) -> None:
        vault = self.new_vault()
        vault.data["platforms"]["github"] = {"entries": [make_entry("alice", "oldpw")]}
        save_vault(vault)
        assert vault.path is not None
        before_bytes = vault.path.read_bytes()
        before_mem = json.loads(json.dumps(vault.data))

        src = self.dir / "in.json"
        src.write_text(json.dumps({"platforms": {"github": {"entries": [make_entry("bob", "p2")]}}}), encoding="utf-8")
        for confirm in ("", "no", "y"):
            io1 = FakeIO(confirm and ["no"] or [""])
            self.assertFalse(imp.run_staged_import(io1, vault, [("github", make_entry("bob", "p2"))]))
            self.assertEqual(vault.data, before_mem)
            self.assertEqual(vault.path.read_bytes(), before_bytes)

    def test_dedup_and_conflict_three_modes(self) -> None:
        def seeded() -> v.Vault:
            vault = self.new_vault(f"v-{len(list(self.dir.iterdir()))}.vault")
            vault.data["platforms"]["github"] = {"entries": [make_entry("alice", "oldpw")]}
            save_vault(vault)
            return vault

        staged = [
            ("github", make_entry("alice", "oldpw")),       # exact duplicate of existing
            ("github", make_entry("alice", "oldpw")),       # repeated duplicate inside file
            ("github", make_entry("alice", "newpw1")),      # conflict 1
            ("github", make_entry("alice", "newpw2")),      # conflict 2
            ("gitlab", make_entry("bob", "pw-bob", "https://gitlab.com")),  # pure new
        ]

        # Mode 1: skip conflicts
        v1 = seeded()
        io1 = FakeIO(["1", "yes"])
        self.assertTrue(imp.run_staged_import(io1, v1, staged, skipped_invalid=0))
        entries = v1.data["platforms"]["github"]["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["password"], "oldpw")
        self.assertEqual(len(v1.data["platforms"]["gitlab"]["entries"]), 1)
        self.assertIn("跳过完全重复 2 条，密码冲突 2 条", io1.text())

        # Mode 2: overwrite only password + updated_at; keep id, created_at, tags, notes
        v2 = seeded()
        orig_entry = v2.data["platforms"]["github"]["entries"][0]
        orig_id, orig_created = orig_entry["id"], orig_entry["created_at"]
        io2 = FakeIO(["2", "yes"])
        self.assertTrue(imp.run_staged_import(io2, v2, staged))
        g_entries = v2.data["platforms"]["github"]["entries"]
        self.assertEqual(len(g_entries), 1)
        self.assertEqual(g_entries[0]["password"], "newpw2")
        self.assertEqual(g_entries[0]["id"], orig_id)
        self.assertEqual(g_entries[0]["created_at"], orig_created)
        self.assertEqual(g_entries[0]["tags"], ["tag1"])
        self.assertEqual(g_entries[0]["notes"], "keep-me")
        self.assertIn("导入完成：新增 1 条，更新密码 1 条。", io2.last_msg)

        # Mode 3: keep both
        v3 = seeded()
        io3 = FakeIO(["3", "yes"])
        self.assertTrue(imp.run_staged_import(io3, v3, staged))
        g3 = v3.data["platforms"]["github"]["entries"]
        self.assertEqual(len(g3), 3)
        self.assertEqual({e["password"] for e in g3}, {"oldpw", "newpw1", "newpw2"})
        ids = [e["id"] for e in g3]
        self.assertEqual(len(set(ids)), 3, "imported entries must receive distinct fresh ids")

    def test_conflict_mode_invalid_input_defaults_to_safe_skip(self) -> None:
        vault = self.new_vault()
        vault.data["platforms"]["github"] = {"entries": [make_entry("alice", "oldpw")]}
        io1 = FakeIO(["bogus", "yes"])
        imp.run_staged_import(io1, vault, [("github", make_entry("alice", "evil"))])
        self.assertEqual(vault.data["platforms"]["github"]["entries"][0]["password"], "oldpw")
        self.assertIn("默认按跳过冲突", io1.text())

    def test_save_failure_rolls_back_memory_and_disk(self) -> None:
        vault = self.new_vault()
        vault.data["platforms"]["github"] = {"entries": [make_entry("alice", "oldpw")]}
        save_vault(vault)
        assert vault.path is not None
        before_disk = vault.path.read_bytes()
        before_mem = json.loads(json.dumps(vault.data))
        io1 = FakeIO(["yes"])
        with mock.patch("privacy_vault.importers.save_vault", side_effect=OSError("disk full")):
            ok = imp.run_staged_import(io1, vault, [("gitlab", make_entry("bob", "p2"))])
        self.assertFalse(ok)
        self.assertEqual(vault.data, before_mem)
        self.assertEqual(vault.path.read_bytes(), before_disk)
        self.assertIn("保存失败", io1.text())

    def test_csv_export_is_0600_and_roundtrips_json_fields(self) -> None:
        vault = self.new_vault()
        fields = {"api_key": "key,with,comma", "complex": "a=b; 中文 \"q\""}
        vault.data["platforms"]["github"] = {
            "entries": [make_entry("alice", "p@ss", fields=fields, tags=["t1", "t2"])]
        }
        dest = self.dir / "export.csv"
        dest.write_text("OLD", encoding="utf-8")
        # Test overwrite cancel first
        io_cancel = FakeIO(["b", str(dest), "n"])
        c.cmd_import_export(io_cancel, vault)
        self.assertEqual(dest.read_text(encoding="utf-8"), "OLD")
        # Then confirm overwrite with y
        io_ok = FakeIO(["b", str(dest), "y"])
        c.cmd_import_export(io_ok, vault)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
        self.assertIn("已导出到", io_ok.last_msg)
        self.assertEqual(io_ok.text().count("已导出到"), 0)  # set_status only

        raw_csv = dest.read_text(encoding="utf-8")
        row = next(csv.DictReader(io.StringIO(raw_csv)))
        parsed = json.loads(row["fields"])
        self.assertEqual(parsed, fields)

        # Now import CSV into a fresh vault
        v2 = self.new_vault("v2.vault")
        io_imp = FakeIO(["d", str(dest), "yes"])
        c.cmd_import_export(io_imp, v2)
        e2 = v2.data["platforms"]["github"]["entries"][0]
        self.assertEqual(e2["fields"], fields)
        self.assertEqual(e2["password"], "p@ss")
        self.assertEqual(e2["tags"], ["t1", "t2"])

    def test_csv_legacy_semicolon_fields_still_imported(self) -> None:
        vault = self.new_vault()
        src = self.dir / "legacy.csv"
        src.write_text(
            "platform,username,password,title,url,tags,notes,fields\n"
            "github,bob,pw,,https://github.com,a;b,n,api_key=ak123;extra=x=y\n",
            encoding="utf-8",
        )
        imp._import_csv(FakeIO(["yes"]), vault, src)
        e = vault.data["platforms"]["github"]["entries"][0]
        self.assertEqual(e["fields"], {"api_key": "ak123", "extra": "x=y"})
        self.assertEqual(e["tags"], ["a", "b"])

    def test_json_export_is_0600_and_confirms_overwrite(self) -> None:
        vault = self.new_vault()
        dest = self.dir / "out.json"
        io1 = FakeIO(["a", str(dest)])
        c.cmd_import_export(io1, vault)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
        self.assertTrue(json.loads(dest.read_text(encoding="utf-8"))["platforms"] == {})
        self.assertIn("已导出到", io1.last_msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
