"""Unit tests for the non-interactive service layer and VaultSession guard.

All vaults live in fresh TemporaryDirectory paths; real clipboard and real user
`.vault` files are never touched.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from privacy_vault import service as s  # noqa: E402
from privacy_vault.storage import create_vault, load_vault, save_vault  # noqa: E402

NO_SLEEP = lambda _s: None  # noqa: E731


class ServiceBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name).resolve()
        real_targets = {(ROOT / ".vault").resolve(), (Path.home() / ".vault").resolve()}
        self.assertNotIn(self.dir, real_targets)
        self._n = 0
        self._cb_patch1 = mock.patch("privacy_vault.clipboard.copy_secret", return_value=True)
        self._cb_patch2 = mock.patch("privacy_vault.clipboard.schedule_clipboard_clear", return_value=True)
        self._cb_patch1.start()
        self._cb_patch2.start()
        self.addCleanup(self._cb_patch1.stop)
        self.addCleanup(self._cb_patch2.stop)

    def make_vault(self, pw: str = "pw", lang: str = "en"):
        self._n += 1
        p = (self.dir / f"s{self._n}.vault").resolve()
        self.assertTrue(str(p).startswith(str(self.dir)))
        self.assertNotIn(p, {(ROOT / ".vault").resolve(), (Path.home() / ".vault").resolve()})
        return create_vault(p, pw, lang=lang)


class FieldValidationTests(ServiceBase):
    def test_key_rules(self) -> None:
        self.assertEqual(s.validate_field_key("  api_key "), "api_key")
        for bad in ("", "   ", "a=b", "x" * 65, "line\nkey"):
            with self.assertRaises(s.ServiceError):
                s.validate_field_key(bad)
        self.assertEqual(s.validate_field_key("x" * 64), "x" * 64)

    def test_rows_blank_skipped_and_value_preserved(self) -> None:
        out = s.normalize_fields_rows([("", ""), ("  ", "  "), ("k1", "  spaced  "), ("k2", "a=b")])
        self.assertEqual(out, {"k1": "  spaced  ", "k2": "a=b"})

    def test_rows_empty_key_and_duplicate_rejected(self) -> None:
        with self.assertRaises(s.ServiceError) as ctx1:
            s.normalize_fields_rows([("", "value")])
        self.assertEqual(ctx1.exception.code, "service.field_key_empty")
        with self.assertRaises(s.ServiceError) as ctx2:
            s.normalize_fields_rows([("dup", "1"), (" dup ", "2")])
        self.assertEqual(ctx2.exception.code, "service.field_key_duplicate")
        self.assertIn("dup", ctx2.exception.message("zh"))
        # Localized messages in both languages must be present
        for code in ("service.field_key_empty", "service.field_key_duplicate"):
            err = s.ServiceError(code, name="x")
            self.assertNotEqual(err.message("en"), err.message("zh"))


class EntryCrudTests(ServiceBase):
    def test_add_and_wysiwyg_update(self) -> None:
        vault = self.make_vault()
        e = s.add_entry(
            vault, "GitHub", " alice ", "  pw with spaces ",
            title="Work", url="https://github.com", tags="dev, ci, dev,,",
            notes="note", fields=[("api_key", "k=1"), ("port", "8080")],
        )
        self.assertIn("github", vault.data["platforms"])
        self.assertEqual(e["username"], "alice")
        self.assertEqual(e["password"], "  pw with spaces ")  # password never stripped
        self.assertEqual(e["tags"], ["dev", "ci"])
        self.assertEqual(e["fields"], {"api_key": "k=1", "port": "8080"})
        self.assertIn("id", e)

        updated = s.update_entry(
            vault, e["id"], title="", url="", password="", notes="n2",
            tags="", fields=[("api_key", "k2")],
        )
        self.assertEqual(updated["title"], "")  # WYSIWYG: empty string clears
        self.assertEqual(updated["password"], "")
        self.assertEqual(updated["tags"], [])
        self.assertEqual(updated["fields"], {"api_key": "k2"})
        self.assertEqual(updated["id"], e["id"])
        self.assertEqual(updated["created_at"], e["created_at"])

    def test_update_validates_before_mutating(self) -> None:
        vault = self.make_vault()
        e = s.add_entry(vault, "github", "alice", "pw")
        with self.assertRaises(s.ServiceError):
            s.update_entry(vault, e["id"], username="   ")
        with self.assertRaises(s.ServiceError):
            s.update_entry(vault, e["id"], fields=[("a=b", "1")])
        with self.assertRaises(s.ServiceError):
            s.update_entry(vault, "nonexistent-id", title="x")
        self.assertEqual(s.get_entry(vault, e["id"])[1]["username"], "alice")

    def test_move_platform_and_delete_empty_platform_cleanup(self) -> None:
        vault = self.make_vault()
        e1 = s.add_entry(vault, "github", "a", "p1")
        s.add_entry(vault, "gitlab", "b", "p2")
        s.update_entry(vault, e1["id"], platform="GitLab")
        self.assertNotIn("github", vault.data["platforms"])
        self.assertEqual(len(vault.data["platforms"]["gitlab"]["entries"]), 2)

        pname, removed = s.delete_entry(vault, e1["id"])
        self.assertEqual((pname, removed["username"]), ("gitlab", "a"))
        s.delete_entry(vault, vault.data["platforms"]["gitlab"]["entries"][0]["id"])
        self.assertNotIn("gitlab", vault.data["platforms"])

    def test_platform_rename_and_delete(self) -> None:
        vault = self.make_vault()
        s.add_entry(vault, "github", "a", "p1")
        s.add_entry(vault, "gitlab", "b", "p2")
        self.assertEqual(s.rename_platform(vault, "GITHUB", "Hub"), "hub")
        self.assertIn("hub", vault.data["platforms"])
        with self.assertRaises(s.ServiceError) as ctx:
            s.rename_platform(vault, "hub", "gitlab")
        self.assertEqual(ctx.exception.code, "service.platform_exists")
        self.assertEqual(s.delete_platform(vault, "hub"), 1)
        self.assertNotIn("hub", vault.data["platforms"])

    def test_toggle_language(self) -> None:
        vault = self.make_vault(lang="en")
        self.assertEqual(s.toggle_language(vault), "zh")
        self.assertEqual(s.toggle_language(vault), "en")


class SearchTests(ServiceBase):
    def test_scope_and_no_password_matching(self) -> None:
        vault = self.make_vault()
        s.add_entry(vault, "github", "alice", "secret-needle", title="work", fields={"token_name": "build"})
        s.add_entry(vault, "gitlab", "bob", "other", title="secret-needle", tags=["deploy"])

        # "secret-needle" appears in entry1's password and entry2's title -> only entry2 matches
        hits = s.search_entries(vault, "secret-needle")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][1]["username"], "bob")
        # "other" appears ONLY in entry2's password -> must NOT match anything
        self.assertEqual(s.search_entries(vault, "other"), [])
        # Matches field values, tags, ids
        self.assertEqual(len(s.search_entries(vault, "build")), 1)
        self.assertEqual(len(s.search_entries(vault, "DEPLOY")), 1)
        eid = vault.data["platforms"]["github"]["entries"][0]["id"]
        self.assertEqual(len(s.search_entries(vault, eid[:10])), 1)
        # Scope
        self.assertEqual(len(s.search_entries(vault, "alice", platform="github", scope="current")), 1)
        self.assertEqual(len(s.search_entries(vault, "alice", platform="gitlab", scope="current")), 0)
        self.assertEqual(len(s.search_entries(vault, "alice", platform="gitlab", scope="all")), 1)


class MasterPasswordServiceTests(ServiceBase):
    def test_change_master_success_and_old_fail_jitter(self) -> None:
        vault = self.make_vault(pw="old-master", lang="zh")
        s.add_entry(vault, "github", "alice", "p")
        save_vault(vault)

        sleeps: list[float] = []
        with self.assertRaises(s.ServiceError) as ctx:
            s.change_master_password(vault, "wrong", "new-master", confirm_password="new-master", sleep_fn=sleeps.append)
        self.assertEqual(ctx.exception.code, "service.bad_old_password")
        self.assertTrue(sleeps and 1.5 <= sleeps[0] <= 2.5)

        with self.assertRaises(s.ServiceError) as c2:
            s.change_master_password(vault, "old-master", "new-master", confirm_password="other", sleep_fn=NO_SLEEP)
        self.assertEqual(c2.exception.code, "service.password_mismatch")
        with self.assertRaises(s.ServiceError) as c3:
            s.change_master_password(vault, "old-master", "x", sleep_fn=NO_SLEEP)
        self.assertEqual(c3.exception.code, "service.password_too_short")

        s.change_master_password(vault, "old-master", "new-master", confirm_password="new-master", sleep_fn=NO_SLEEP)
        self.assertIsNotNone(load_vault(vault.path, "new-master", sleep_fn=NO_SLEEP))
        self.assertIsNone(load_vault(vault.path, "old-master", sleep_fn=NO_SLEEP))

    def test_save_failure_restores_old_key_and_salt(self) -> None:
        vault = self.make_vault(pw="old-master")
        old_key, old_salt = vault._key, vault._salt
        with mock.patch("privacy_vault.service.save_vault", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                s.apply_new_master_password(vault, "brand-new-pw")
        self.assertEqual(vault._key, old_key)
        self.assertEqual(vault._salt, old_salt)
        self.assertIsNotNone(load_vault(vault.path, "old-master", sleep_fn=NO_SLEEP))

    def test_verify_lock_password_jitter(self) -> None:
        vault = self.make_vault(pw="master")
        sleeps: list[float] = []
        self.assertTrue(s.verify_lock_password(vault, "master", sleep_fn=sleeps.append))
        self.assertEqual(sleeps, [])
        self.assertFalse(s.verify_lock_password(vault, "bad", sleep_fn=sleeps.append))
        self.assertEqual(len(sleeps), 1)


class ImportExportServiceTests(ServiceBase):
    def test_parse_preview_commit_and_export(self) -> None:
        vault = self.make_vault()
        s.add_entry(vault, "github", "alice", "old-pw", url="https://github.com")
        save_vault(vault)
        before = json.dumps(vault.data, sort_keys=True)

        src = self.dir / "in.json"
        src.write_text(json.dumps({
            "platforms": {
                "github": {"entries": [
                    {"username": "alice", "password": "new-pw", "url": "https://github.com"},
                    {"username": "alice", "password": "old-pw", "url": "https://github.com"},
                    {"username": "newbie", "password": "np"},
                ]},
                "bad/name": {"entries": [{"username": "x", "password": "y"}]},
            }
        }), encoding="utf-8")

        staged, skipped = s.parse_import_file(src, "json")
        self.assertEqual(skipped, 1)
        self.assertEqual(len(staged), 3)
        plan = s.preview_import(vault, staged, skipped)
        self.assertEqual((len(plan.new_items), plan.dup_count, len(plan.conflicts)), (1, 1, 1))
        # Preview never mutated vault
        self.assertEqual(json.dumps(vault.data, sort_keys=True), before)

        added, updated = s.commit_import(vault, plan, "overwrite")
        self.assertEqual((added, updated), (1, 1))
        loaded = load_vault(vault.path, "pw", sleep_fn=NO_SLEEP)
        assert loaded is not None
        gh_entries = loaded.data["platforms"]["github"]["entries"]
        self.assertEqual(len(gh_entries), 2)
        self.assertEqual(gh_entries[0]["password"], "new-pw")

        # Export 0600 and overwrite protection
        dest = self.dir / "export.json"
        s.export_file(vault, dest, "json")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
        with self.assertRaises(s.ServiceError) as ctx:
            s.export_file(vault, dest, "json", overwrite=False)
        self.assertEqual(ctx.exception.code, "service.export_exists")

        csv_dest = self.dir / "export.csv"
        s.export_file(vault, csv_dest, "csv")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(csv_dest.stat().st_mode), 0o600)
        st2, sk2 = s.parse_import_file(csv_dest, "csv")
        self.assertEqual((len(st2), sk2), (2, 0))

    def test_browser_csv_parse_and_unknown(self) -> None:
        src = self.dir / "ff.csv"
        src.write_text("url,username,password\nhttps://github.com,alice,pw\n,bad,nourl\n", encoding="utf-8")
        staged, skipped = s.parse_import_file(src, "browser")
        self.assertEqual((len(staged), skipped), (1, 1))
        self.assertEqual(staged[0][0], "github")

        bad = self.dir / "other.csv"
        bad.write_text("foo,bar\n1,2\n", encoding="utf-8")
        with self.assertRaises(s.ServiceError) as ctx:
            s.parse_import_file(bad, "browser")
        self.assertEqual(ctx.exception.code, "service.browser_unknown")


class VaultSessionTests(ServiceBase):
    def test_run_write_persists_and_updates_baseline(self) -> None:
        vault = self.make_vault(pw="pw")
        sess = s.VaultSession(vault)
        self.assertFalse(sess.external_modified())
        sess.run_write(lambda v: s.add_entry(v, "github", "alice", "p1"))
        self.assertFalse(sess.external_modified())
        loaded = load_vault(vault.path, "pw", sleep_fn=NO_SLEEP)
        assert loaded is not None
        self.assertEqual(len(loaded.data["platforms"]["github"]["entries"]), 1)

    def test_external_change_blocks_before_mutation_and_force_overrides(self) -> None:
        vault = self.make_vault(pw="pw")
        sess = s.VaultSession(vault)
        # Simulate external writer via an independent instance
        other = load_vault(vault.path, "pw", sleep_fn=NO_SLEEP)
        assert other is not None
        s.add_entry(other, "external", "ext-user", "ext-pw")
        save_vault(other)

        self.assertTrue(sess.external_modified())
        with self.assertRaises(s.ServiceError) as ctx:
            sess.run_write(lambda v: s.add_entry(v, "local", "loc-user", "loc-pw"))
        self.assertEqual(ctx.exception.code, "service.external_modified")
        # Local memory was not mutated on blocked conflict
        self.assertNotIn("local", vault.data["platforms"])

        # Reload from disk using in-memory key (no password prompt needed)
        sess.reload_from_disk()
        self.assertIn("external", vault.data["platforms"])
        self.assertFalse(sess.external_modified())

        # Force override works after external modification
        save_vault(other)  # another external touch
        sess.run_write(lambda v: s.add_entry(v, "local", "loc-user", "loc-pw"), force=True)
        self.assertFalse(sess.external_modified())
        loaded = load_vault(vault.path, "pw", sleep_fn=NO_SLEEP)
        assert loaded is not None
        self.assertIn("local", loaded.data["platforms"])
        self.assertIn("external", loaded.data["platforms"])

    def test_reload_fails_when_external_salt_changed(self) -> None:
        vault = self.make_vault(pw="pw")
        sess = s.VaultSession(vault)
        # Simulate external master password change (new salt/key on disk)
        other = load_vault(vault.path, "pw", sleep_fn=NO_SLEEP)
        assert other is not None
        s.change_master_password(other, "pw", "new-master-pw", sleep_fn=NO_SLEEP)
        with self.assertRaises(s.ServiceError) as ctx:
            sess.reload_from_disk()
        self.assertEqual(ctx.exception.code, "service.reload_decrypt_failed")

    def test_failed_save_rolls_back_memory_and_keeps_baseline(self) -> None:
        vault = self.make_vault(pw="pw")
        sess = s.VaultSession(vault)
        before = json.dumps(vault.data, sort_keys=True)
        with mock.patch("privacy_vault.service.save_vault", side_effect=OSError("io error")):
            with self.assertRaises(OSError):
                sess.run_write(lambda v: s.add_entry(v, "github", "alice", "p1"))
        self.assertEqual(json.dumps(vault.data, sort_keys=True), before)
        self.assertFalse(sess.external_modified())


if __name__ == "__main__":
    unittest.main(verbosity=2)
