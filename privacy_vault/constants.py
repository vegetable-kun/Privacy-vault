"""Format, KDF and security policy constants."""

APP_VERSION = "1.1.0"  # user-facing program version (--version / exe metadata)
MAGIC = b"VLT1"
VERSION = 2  # vault file format version
LEGACY_VERSION = 1

# Key derivation identifiers stored in the file header.
KDF_ID_PBKDF2_SHA256 = 1  # legacy v1 only
KDF_ID_SCRYPT = 2

# Scrypt defaults for v2 (N=2^16, r=8, p=1 -> ~64 MiB memory).
SCRYPT_N_LOG2 = 16
SCRYPT_N = 1 << SCRYPT_N_LOG2
SCRYPT_R = 8
SCRYPT_P = 1

# Strict header whitelist bounds (protect against tampered-header DoS).
MIN_SCRYPT_N_LOG2 = 14
MAX_SCRYPT_N_LOG2 = 18
MAX_SCRYPT_R = 32
MAX_SCRYPT_P = 8
MAX_SCRYPT_MEMORY_BYTES = 512 * 1024 * 1024  # 512 MiB hard ceiling

# Legacy v1 PBKDF2 parameters (used only when reading/migrating v1 files).
LEGACY_PBKDF2_ITERATIONS = 600_000
MIN_LEGACY_PBKDF2_ITERS = 100_000
MAX_LEGACY_PBKDF2_ITERS = 5_000_000
PBKDF2_KEY_LEN = 32

SALT_LEN = 16
NONCE_LEN = 12
TAG_LEN = 16
KEY_LEN = 32

AAD = b"vault-v2"
LEGACY_AAD = b"vault-v1"

DEFAULT_VAULT_NAME = ".vault"  # ~/.vault unless --vault or VAULT_PATH is given
VAULT_PATH_ENV = "VAULT_PATH"

MIN_MASTER_LEN = 2
RECOMMENDED_MASTER_LEN = 12
MAX_UNLOCK_ATTEMPTS = 3
CLIPBOARD_CLEAR_SECONDS = 30

V1_REQUIRED_EXIT_CODE = 3

EXIT_BANNER = "项目https://github.com/vegetable-kun/Privacy-vault 关注谢谢瞄^_^"
