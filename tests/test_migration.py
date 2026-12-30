"""Legacy v1 isolation and explicit v1 -> v2 migration tests (synthetic data only)."""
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

from privacy_vault import cli  # noqa: E402
from privacy_vault import legacy_v1 as legacy  # noqa: E402
from privacy_vault import migration as m  # noqa: E402
from privacy_vault import storage as s  # noqa: E402
import _legacy_fixture as fx  # noqa: E402

# GitHub Actions Windows runners pipe stdout using the ANSI code page (cp1252);
# migration CLI tests print Chinese text directly, so switch stdio to UTF-8.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError, AttributeError):
            pass


def _sample_plaintext() -> bytes:
    obj = {
        "lang": "zh",
        "platforms": {
            "github": {
                "entries": [
                    {"id": "e1", "username": "alice", "password": "p@ss-1", "title": "work",
                     "url": "https://github.com", "tags": ["dev"], "notes": "n", "fields": {"api_key": "k"}}
                ]
            },
            "aws": {
                "entries": [
                    {"id": "e2", "username": "bob", "password": "p@ss-2", "title": "",
                     "url": "", "tags": [], "notes": "", "fields": {}}
                ]
            },
        },
    }
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


class LegacyV1Tests(unittest.TestCase):
    def test_golden_vector_decrypts_exactly(self) -> None:
        blob = bytes.fromhex(fx.GOLDEN_V1_BLOB_HEX)
        h = legacy.unpack_header_v1(blob)
        self.assertEqual(h.iters, 600_000)
        key = legacy.derive_legacy_key(fx.GOLDEN_V1_PASSWORD, h.salt, h.iters)
        self.assertEqual(legacy.decrypt_v1_blob(key, blob), fx.GOLDEN_V1_PT)

    def test_test_fixture_encryptor_matches_original_golden(self) -> None:
        blob = fx.encrypt_v1_fixture(
            fx.GOLDEN_V1_PASSWORD,
            fx.GOLDEN_V1_PT,
            salt=bytes.fromhex(fx.GOLDEN_V1_SALT_HEX),
            nonce=bytes.fromhex(fx.GOLDEN_V1_NONCE_HEX),
        )
        self.assertEqual(blob.hex(), fx.GOLDEN_V1_BLOB_HEX)

    def test_production_legacy_module_has_no_encrypt(self) -> None:
        self.assertFalse(hasattr(legacy, "encrypt_to_bytes"))
        self.assertFalse(hasattr(legacy._LegacyV1Gcm, "encrypt"))

    def test_tamper_rejected(self) -> None:
        blob = bytearray(bytes.fromhex(fx.GOLDEN_V1_BLOB_HEX))
        blob[-1] ^= 0x01
        h = legacy.unpack_header_v1(bytes(blob))
        key = legacy.derive_legacy_key(fx.GOLDEN_V1_PASSWORD, h.salt, h.iters)
        with self.assertRaises(ValueError):
            legacy.decrypt_v1_blob(key, bytes(blob))

    def test_header_dos_bounds_rejected_fast(self) -> None:
        blob = bytearray(bytes.fromhex(fx.GOLDEN_V1_BLOB_HEX))
        # iters u32 big-endian at offset 5..8
        blob[5:9] = (0xFFFFFFFF).to_bytes(4, "big")
        with self.assertRaises(ValueError):
            legacy.unpack_header_v1(bytes(blob))

    def test_header_length_fields_validated(self) -> None:
        blob = bytearray(bytes.fromhex(fx.GOLDEN_V1_BLOB_HEX))
        blob[11] = 15  # salt_len byte after magic(4)+ver(1)+iters(4)+kdf_id(1)=10? Verify index explicitly below.
        # Compute exact offset from packer: magic 4 + ver 1 + iters 4 + kdf_id 1 = 10 -> salt_len at 10.
        orig = bytes.fromhex(fx.GOLDEN_V1_BLOB_HEX)
        buf = bytearray(orig)
        buf[10] = 17  # salt_len != 16
        with self.assertRaises(ValueError):
            legacy.unpack_header_v1(bytes(buf))


class MigrationCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.vault_path = self.dir / "my.vault"
        self.password = "migration-test-pw"
        self.plaintext = _sample_plaintext()
        self.blob = fx.encrypt_v1_fixture(self.password, self.plaintext)
        self.vault_path.write_bytes(self.blob)
        os.chmod(self.vault_path, 0o600)

    def test_successful_migration_preserves_data_and_backup(self) -> None:
        res = m.migrate_v1_to_v2(self.vault_path, self.password, sleep_fn=lambda _: None)
        self.assertTrue(res.backup_path.exists())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(res.backup_path.stat().st_mode), 0o600)
        self.assertEqual(res.backup_path.read_bytes(), self.blob)
        self.assertTrue(res.backup_path.name.endswith(".vault"))
        self.assertEqual((res.platforms, res.entries), (2, 2))

        self.assertEqual(self.vault_path.read_bytes()[4], 2)  # now v2
        self.assertNotEqual(self.vault_path.read_bytes(), self.blob)
        loaded = s.load_vault(self.vault_path, self.password, sleep_fn=lambda _: None)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.lang, "zh")
        self.assertEqual(loaded.data, Vault_data(self.plaintext))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.vault_path.stat().st_mode), 0o600)

    def test_backup_name_is_gitignored(self) -> None:
        res = m.migrate_v1_to_v2(self.vault_path, self.password, sleep_fn=lambda _: None)
        # Backup inside project dir check via git check-ignore on filename pattern:
        proc = subprocess.run(
            ["git", "check-ignore", "-q", res.backup_path.name],
            cwd=str(ROOT),
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"{res.backup_path.name} not ignored by git")
        proc2 = subprocess.run(
            ["git", "check-ignore", "-q", ".vault.v1.bak-12345"],
            cwd=str(ROOT),
            check=False,
        )
        self.assertEqual(proc2.returncode, 0)

    def test_never_overwrites_existing_backup_name(self) -> None:
        b1 = m.create_encrypted_backup(self.vault_path, self.blob, timestamp="20261226-120000")
        b2 = m.create_encrypted_backup(self.vault_path, self.blob, timestamp="20261226-120000")
        self.assertNotEqual(b1, b2)
        self.assertTrue(b1.exists() and b2.exists())

    def test_rollback_when_post_write_verification_fails(self) -> None:
        with mock.patch("privacy_vault.migration.load_vault", return_value=None):
            with self.assertRaises(m.MigrationError):
                m.migrate_v1_to_v2(self.vault_path, self.password, sleep_fn=lambda _: None)
        self.assertEqual(self.vault_path.read_bytes(), self.blob)

    def test_rollback_when_disk_reload_raises(self) -> None:
        with mock.patch("privacy_vault.migration.load_vault", side_effect=OSError("disk read error")):
            with self.assertRaises(m.MigrationError):
                m.migrate_v1_to_v2(self.vault_path, self.password, sleep_fn=lambda _: None)
        self.assertEqual(self.vault_path.read_bytes(), self.blob)

    def test_wrong_password_raises_without_creating_backup(self) -> None:
        with self.assertRaises(m.MigrationError):
            m.migrate_v1_to_v2(self.vault_path, "wrong-password", sleep_fn=lambda _: None)
        self.assertEqual(self.vault_path.read_bytes(), self.blob)
        self.assertEqual(list(self.dir.glob("vault-v1-backup-*")), [])


def Vault_data(pt: bytes) -> dict:
    obj = json.loads(pt.decode("utf-8"))
    obj.pop("lang", None)
    return obj


class MigrationCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.vault_path = self.dir / ".vault"
        self.password = "cli-migrate-pw"
        self.plaintext = _sample_plaintext()
        self.blob = fx.encrypt_v1_fixture(self.password, self.plaintext)
        self.vault_path.write_bytes(self.blob)

    def test_normal_open_refuses_v1_without_prompting_password(self) -> None:
        with mock.patch("getpass.getpass", side_effect=AssertionError("must not prompt password")):
            rc = cli.main(["--vault", str(self.vault_path), "--lang", "zh"])
        self.assertEqual(rc, cli.V1_REQUIRED_EXIT_CODE)
        self.assertEqual(self.vault_path.read_bytes(), self.blob)
        self.assertEqual(list(self.dir.glob("vault-v1-backup-*")), [])

    def test_migrate_cli_success_end_to_end(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli._run_migrate_cli(
                self.vault_path, "zh",
                password_reader=lambda prompt: self.password,
                input_fn=lambda prompt: "yes",
                sleep_fn=lambda _: None,
            )
        self.assertEqual(rc, 0)
        self.assertIsNotNone(s.load_vault(self.vault_path, self.password, sleep_fn=lambda _: None))

    def test_migrate_cli_wrong_password_three_attempts_aborts(self) -> None:
        calls: list[str] = []

        def reader(prompt: str) -> str:
            calls.append(prompt)
            return "bad-password"

        rc = cli._run_migrate_cli(
            self.vault_path,
            "zh",
            password_reader=reader,
            input_fn=lambda prompt: self.fail("must not reach confirm on bad password"),
            sleep_fn=lambda _: None,
        )
        self.assertEqual(rc, 2)
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.vault_path.read_bytes(), self.blob)

    def test_migrate_cli_cancel_leaves_everything_untouched(self) -> None:
        for confirm in ("", "no", "Y", "YES", "yesno"):
            rc = cli._run_migrate_cli(
                self.vault_path,
                "zh",
                password_reader=lambda p: self.password,
                input_fn=lambda p, c=confirm: c,
                sleep_fn=lambda _: None,
            )
            self.assertEqual(rc, 1)
            self.assertEqual(self.vault_path.read_bytes(), self.blob)
            self.assertEqual(list(self.dir.glob("vault-v1-backup-*")), [])

    def test_migrate_cli_eof_cancels(self) -> None:
        def raise_eof(prompt: str) -> str:
            raise EOFError

        rc = cli._run_migrate_cli(
            self.vault_path, "en",
            password_reader=lambda p: self.password,
            input_fn=raise_eof,
            sleep_fn=lambda _: None,
        )
        self.assertEqual(rc, 1)
        self.assertEqual(self.vault_path.read_bytes(), self.blob)

    def test_migrate_cli_already_v2_is_idempotent_noop(self) -> None:
        s.create_vault(self.vault_path, "pw2")
        before = self.vault_path.read_bytes()
        rc = cli._run_migrate_cli(
            self.vault_path, "zh",
            password_reader=lambda p: self.fail("already v2 must not prompt password"),
            input_fn=lambda p: self.fail("already v2 must not prompt confirm"),
            sleep_fn=lambda _: None,
        )
        self.assertEqual(rc, 0)
        self.assertEqual(self.vault_path.read_bytes(), before)

    def test_migrate_cli_missing_file(self) -> None:
        rc = cli._run_migrate_cli(self.dir / "nope.vault", "zh")
        self.assertEqual(rc, 1)

    def test_password_reader_via_main_migrate(self) -> None:
        with mock.patch("getpass.getpass", return_value=self.password), \
             mock.patch("builtins.input", return_value="yes"), \
             contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["--vault", str(self.vault_path), "--migrate", "--lang", "zh"])
        self.assertEqual(rc, 0)
        self.assertIsNotNone(s.load_vault(self.vault_path, self.password, sleep_fn=lambda _: None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
