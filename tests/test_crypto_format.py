"""v2 crypto and binary format tests (all on synthetic data)."""
from __future__ import annotations

import hashlib
import os
import secrets
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from privacy_vault import crypto as c  # noqa: E402
from privacy_vault import storage as s  # noqa: E402
from privacy_vault import legacy_v1 as legacy  # noqa: E402
import _legacy_fixture as fx  # noqa: E402


def _aes256_ecb_block(key: bytes, block: bytes) -> bytes:
    """Independent AES-256 block primitive via OpenSSL ECB (FIPS-197 verified)."""
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return enc.update(block) + enc.finalize()


def _gf128_mul(x: int, y: int) -> int:
    z, v = 0, y
    r_poly = 0xE1 << 120
    for i in range(128):
        if (x >> (127 - i)) & 1:
            z ^= v
        lsb = v & 1
        v >>= 1
        if lsb:
            v ^= r_poly
    return z


def _ref_ghash(h_bytes: bytes, aad: bytes, ct: bytes) -> bytes:
    h = int.from_bytes(h_bytes, "big")
    x = 0
    for data in (aad, ct):
        padded = data + b"\x00" * ((-len(data)) % 16)
        for i in range(0, len(padded), 16):
            x ^= int.from_bytes(padded[i : i + 16], "big")
            x = _gf128_mul(x, h)
    length_block = ((len(aad) * 8) << 64) | (len(ct) * 8)
    x = _gf128_mul(x ^ length_block, h)
    return x.to_bytes(16, "big")


def ref_gcm_encrypt(key: bytes, nonce: bytes, pt: bytes, aad: bytes) -> tuple[bytes, bytes]:
    """Independent NIST SP 800-38D reference implementation for cross-checks."""
    j0 = nonce + b"\x00\x00\x00\x01"
    out = bytearray()
    ctr = int.from_bytes(j0[-4:], "big")
    for i in range(0, len(pt), 16):
        ctr = (ctr + 1) & 0xFFFFFFFF
        cb = j0[:12] + ctr.to_bytes(4, "big")
        ks = _aes256_ecb_block(key, cb)
        chunk = pt[i : i + 16]
        out += bytes(a ^ b for a, b in zip(chunk, ks))
    ct = bytes(out)
    s_int = _ref_ghash(_aes256_ecb_block(key, b"\x00" * 16), aad, ct)
    ek_j0 = _aes256_ecb_block(key, j0)
    tag = bytes(a ^ b for a, b in zip(ek_j0, s_int))
    return ct, tag


class SpecReferenceTests(unittest.TestCase):
    """Anchor the independent reference itself to FIPS-197 and OpenSSL."""

    def test_fips197_aes256_block(self) -> None:
        k = bytes.fromhex("603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4")
        pt = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
        ct = bytes.fromhex("f3eed1bdb5d2a03c064b5a7e3db181f8")
        self.assertEqual(_aes256_ecb_block(k, pt), ct)

    def test_fixed_vector_matches_openssl_and_ref(self) -> None:
        key = bytes(range(32))
        nonce = bytes(range(12))
        pt = "Privacy Vault v2 test vector: 中文测试".encode("utf-8")
        aad = b"vault-v2"
        expected_ct = bytes.fromhex(
            "1770bf6da486bb3bdb20e2e7c5c90e5fa3a2e247845b29195b138af72749e40aacf6387b49749970db31"
        )
        expected_tag = bytes.fromhex("1492ffc70c3135a6b65f70163d53a7f7")
        ct, tag = ref_gcm_encrypt(key, nonce, pt, aad)
        self.assertEqual((ct, tag), (expected_ct, expected_tag))
        self.assertEqual(AESGCM(key).encrypt(nonce, pt, aad), expected_ct + expected_tag)


class V2CryptoTests(unittest.TestCase):
    def test_cross_check_independent_reference_multiple_lengths(self) -> None:
        for plen in (0, 1, 15, 16, 17, 33, 1024):
            for _ in range(2):
                key = secrets.token_bytes(32)
                nonce = secrets.token_bytes(12)
                pt = secrets.token_bytes(plen)
                with mock.patch("privacy_vault.crypto.secrets.token_bytes", return_value=nonce):
                    blob = c.encrypt_to_bytes(key, pt, salt=b"\x42" * 16)
                ref_ct, ref_tag = ref_gcm_encrypt(key, nonce, pt, c.AAD)
                header_size = len(c.pack_header(b"\x42" * 16, nonce))
                self.assertEqual(blob[header_size:], ref_ct + ref_tag)
                self.assertEqual(c.decrypt_from_bytes(key, blob), pt)

    def test_roundtrip_various_sizes(self) -> None:
        for size in (0, 1, 15, 16, 17, 63, 4099):
            key = secrets.token_bytes(32)
            pt = secrets.token_bytes(size)
            blob = c.encrypt_to_bytes(key, pt)
            self.assertEqual(blob[4], 2)  # version byte
            self.assertEqual(c.decrypt_from_bytes(key, blob), pt)

    def test_unicode_json_roundtrip(self) -> None:
        key = secrets.token_bytes(32)
        pt = '{"lang":"zh","platforms":{"平台一":{"entries":[]}}}'.encode("utf-8")
        self.assertEqual(c.decrypt_from_bytes(key, c.encrypt_to_bytes(key, pt)), pt)

    def test_random_nonces(self) -> None:
        key = secrets.token_bytes(32)
        salt = b"\x11" * 16
        a = c.encrypt_to_bytes(key, b"same", salt=salt)
        b = c.encrypt_to_bytes(key, b"same", salt=salt)
        self.assertNotEqual(a, b)

    def test_tamper_ciphertext_and_tag_rejected(self) -> None:
        key = secrets.token_bytes(32)
        blob = c.encrypt_to_bytes(key, b"hello world secret")
        for pos in (len(blob) - 1, len(blob) - 17, -20, len(blob) - 1):
            bad = bytearray(blob)
            bad[pos] ^= 0x80
            with self.assertRaises(ValueError):
                c.decrypt_from_bytes(key, bytes(bad))

    def test_tamper_header_nonce_rejected_direct_and_salt_via_load(self) -> None:
        key = secrets.token_bytes(32)
        blob = c.encrypt_to_bytes(key, b"payload")
        h = c.unpack_header(blob)
        salt_start = 12
        nonce_start = salt_start + 16 + 1  # skip 16B salt + 1B nonce_len
        self.assertEqual(blob[salt_start : salt_start + 16], h.salt)
        self.assertEqual(blob[nonce_start : nonce_start + 12], h.nonce)
        # Tampering nonce must break direct decryption under the same key.
        bad_nonce = bytearray(blob)
        bad_nonce[nonce_start] ^= 0x01
        with self.assertRaises(ValueError):
            c.decrypt_from_bytes(key, bytes(bad_nonce))
        # Tampering salt changes the derived key; load_vault must reject.
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.vault"
            bad_salt = bytearray(blob)
            bad_salt[salt_start] ^= 0x01
            path.write_bytes(bytes(bad_salt))
            self.assertIsNone(s.load_vault(path, "whatever", sleep_fn=lambda _: None))

    def test_wrong_key_rejected(self) -> None:
        blob = c.encrypt_to_bytes(secrets.token_bytes(32), b"secret")
        with self.assertRaises(ValueError):
            c.decrypt_from_bytes(secrets.token_bytes(32), blob)

    def test_invalid_key_length_rejected(self) -> None:
        with self.assertRaises(ValueError):
            c.encrypt_to_bytes(b"\x00" * 16, b"pt")
        with self.assertRaises(ValueError):
            c.decrypt_from_bytes(b"\x00" * 31, b"\x00" * 100)

    def test_aad_is_bound(self) -> None:
        key = secrets.token_bytes(32)
        nonce = secrets.token_bytes(12)
        data = AESGCM(key).encrypt(nonce, b"pt", b"other-aad")
        with self.assertRaises(InvalidTag):
            AESGCM(key).decrypt(nonce, data, b"vault-v2")


class HeaderValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.salt = b"\xaa" * 16
        self.nonce = b"\xbb" * 12
        self.header = c.pack_header(self.salt, self.nonce)

    def test_pack_unpack_roundtrip(self) -> None:
        h = c.unpack_header(self.header)
        self.assertEqual(h.salt, self.salt)
        self.assertEqual(h.nonce, self.nonce)
        self.assertEqual(h.n_log2, 16)
        self.assertEqual(h.r, 8)
        self.assertEqual(h.p, 1)
        self.assertEqual(h.size, len(self.header))

    def test_custom_valid_params(self) -> None:
        hdr = c.pack_header(self.salt, self.nonce, n_log2=14, r=4, p=2)
        h = c.unpack_header(hdr)
        self.assertEqual((h.n_log2, h.r, h.p), (14, 4, 2))

    def test_bad_magic_version_kdf_rejected(self) -> None:
        for pos, val in [(0, 0x58), (4, 1), (4, 3), (5, 1), (5, 99)]:
            buf = bytearray(self.header)
            buf[pos] = val
            with self.assertRaises(ValueError):
                c.unpack_header(bytes(buf))

    def test_invalid_salt_and_nonce_length_rejected(self) -> None:
        # Layout: magic(0..3), version(4), kdf_id(5), n_log2(6), r(7..8), p(9..10),
        # salt_len(11), salt(12..27), nonce_len(28), nonce(29..40).
        self.assertEqual(self.header[11], 16)
        self.assertEqual(self.header[28], 12)
        for pos, val in [(11, 15), (11, 0), (11, 32), (28, 8), (28, 16)]:
            buf = bytearray(self.header)
            buf[pos] = val
            with self.assertRaises(ValueError):
                c.unpack_header(bytes(buf))

    def test_aad_mismatch_and_length_rejected(self) -> None:
        # aad_len field is 2 bytes right before 8-byte AAD at end of header.
        aad_len_off = len(self.header) - 10
        bad_len = bytearray(self.header)
        bad_len[aad_len_off + 1] = 7
        with self.assertRaises(ValueError):
            c.unpack_header(bytes(bad_len))
        bad_aad = bytearray(self.header)
        bad_aad[-1] ^= 1
        with self.assertRaises(ValueError):
            c.unpack_header(bytes(bad_aad))

    def test_dos_parameters_rejected(self) -> None:
        for n_log2 in (0, 10, 13, 19, 30, 255):
            buf = bytearray(self.header)
            buf[6] = n_log2  # n_log2 byte after magic(4)+version(1)+kdf(1)
            with self.assertRaises(ValueError):
                c.unpack_header(bytes(buf))
        # r is 2 bytes at offset 7..8, p is 2 bytes at 9..10
        for r_bytes in [(0, 0), (0, 33), (255, 255)]:
            buf = bytearray(self.header)
            buf[7], buf[8] = r_bytes
            with self.assertRaises(ValueError):
                c.unpack_header(bytes(buf))
        for p_bytes in [(0, 0), (0, 9), (255, 255)]:
            buf = bytearray(self.header)
            buf[9], buf[10] = p_bytes
            with self.assertRaises(ValueError):
                c.unpack_header(bytes(buf))

    def test_truncated_buffers_rejected_cleanly(self) -> None:
        for cut in (0, 1, 4, 5, 12, 13, 20, 28, 31, len(self.header) - 1):
            with self.assertRaises(ValueError):
                c.unpack_header(self.header[:cut])
        with self.assertRaises(ValueError):
            c.decrypt_from_bytes(b"\x00" * 32, self.header + b"\x00" * 5)


class ScryptTests(unittest.TestCase):
    def test_stability_and_salt_separation(self) -> None:
        s1 = b"\x01" * 16
        s2 = b"\x02" * 16
        k1 = c.derive_key_scrypt("pw", s1, n=1 << 14)
        self.assertEqual(k1, c.derive_key_scrypt("pw", s1, n=1 << 14))
        self.assertNotEqual(k1, c.derive_key_scrypt("pw", s2, n=1 << 14))
        self.assertEqual(len(k1), 32)

    def test_matches_stdlib_hashlib_scrypt(self) -> None:
        salt = os.urandom(16)
        expected = hashlib.scrypt("hunter2".encode(), salt=salt, n=1 << 14, r=8, p=1, dklen=32, maxmem=128 * 1024 * 1024)
        got = c.derive_key_scrypt("hunter2", salt, n=1 << 14, r=8, p=1)
        self.assertEqual(got, expected)

    def test_invalid_salt_and_params_rejected(self) -> None:
        with self.assertRaises(ValueError):
            c.derive_key_scrypt("pw", b"\x00" * 15, n=1 << 14)
        for n, r, p in [(0, 8, 1), (1000, 8, 1), (1 << 12, 8, 1), (1 << 25, 8, 1), (1 << 14, 0, 1), (1 << 14, 8, 0), (1 << 20, 32, 1)]:
            with self.assertRaises(ValueError):
                c.derive_key_scrypt("pw", b"\x00" * 16, n=n, r=r, p=p)


class StorageTests(unittest.TestCase):
    def test_create_load_save_roundtrip_and_0600(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "my.vault"
            v = s.create_vault(path, "correct horse battery", lang="zh")
            v.data["platforms"]["github"] = {"entries": [{"username": "u", "password": "p"}]}
            s.save_vault(v)
            if os.name != "nt":  # POSIX mode bits are not enforced on Windows
                mode_bits = stat.S_IMODE(path.stat().st_mode)
                self.assertEqual(mode_bits, 0o600)
            loaded = s.load_vault(path, "correct horse battery", sleep_fn=lambda _: None)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.lang, "zh")
            self.assertEqual(loaded.path, path)
            self.assertEqual(loaded.data["platforms"]["github"]["entries"][0]["username"], "u")

    def test_wrong_password_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.vault"
            s.create_vault(path, "rightpw")
            self.assertIsNone(s.load_vault(path, "wrongpw", sleep_fn=lambda _: None))

    def test_corrupt_file_returns_none_not_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.vault"
            path.write_bytes(b"\x00" * 100)
            self.assertIsNone(s.load_vault(path, "pw", sleep_fn=lambda _: None))
            path.write_bytes(b"VLT1\x02" + b"\xff" * 60)
            self.assertIsNone(s.load_vault(path, "pw", sleep_fn=lambda _: None))

    def test_load_v1_raises_legacy_error(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.vault"
            blob = fx.encrypt_v1_fixture("pw", b'{"lang":"en","platforms":{}}')
            path.write_bytes(blob)
            with self.assertRaises(s.LegacyVaultError):
                s.load_vault(path, "pw", sleep_fn=lambda _: None)

    def test_from_json_rejects_non_dict(self) -> None:
        with self.assertRaises(ValueError):
            s.Vault.from_json(b"[1, 2, 3]")
        with self.assertRaises(ValueError):
            s.Vault.from_json(b"not json")


if __name__ == "__main__":
    unittest.main(verbosity=2)
