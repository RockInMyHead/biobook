import hashlib
import hmac
import re
import secrets
from pathlib import Path
from threading import BoundedSemaphore

from argon2 import PasswordHasher as Argon2PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from argon2.low_level import Type


MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
_HASHER = Argon2PasswordHasher(
    memory_cost=19456, time_cost=2, parallelism=1, salt_len=16, hash_len=32, type=Type.ID
)
_KDF_SLOTS = BoundedSemaphore(4)
_ARGON2ID = re.compile(r"\$argon2id\$v=[0-9]+\$m=[0-9]+,t=[0-9]+,p=[0-9]+\$[\w+/]+\$[\w+/]+", re.ASCII)
_LEGACY_PBKDF2 = re.compile(r"[0-9a-f]{192}")
_WRAPPED_PBKDF2 = re.compile(r"pbkdf2-sha512:([0-9a-f]{64}):(" + _ARGON2ID.pattern + r")", re.ASCII)
_DUMMY_HASH = _HASHER.hash(secrets.token_urlsafe(32))
_BREACHED_DIGESTS = frozenset(Path(__file__).resolve().parents[1].joinpath("breached_passwords.sha256").read_text(encoding="ascii").splitlines())
_CONTEXT_WORDS = frozenset({
    "biolab", "biobook", "bionotebook", "labjournal", "labos", "admin", "биолаб", "биоблокнот", "админ",
})


def new_password_error(password: str) -> str:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return "WeakPassword"
    contextual = "".join(char for char in password.casefold() if char.isalpha())
    if (
        hashlib.sha256(password.encode("utf-8")).hexdigest() in _BREACHED_DIGESTS
        or contextual in _CONTEXT_WORDS
    ):
        return "CommonPassword"
    return ""


def passwords_match(first: str, second: str) -> bool:
    first_digest = hashlib.sha256(first.encode("utf-8")).digest()
    second_digest = hashlib.sha256(second.encode("utf-8")).digest()
    return hmac.compare_digest(first_digest, second_digest)


def hash_password(password: str | bytes) -> str:
    with _KDF_SLOTS:
        return _HASHER.hash(password)


def verify_password(stored_password: str | None, provided_password: str) -> bool:
    stored_password = stored_password or ""
    with _KDF_SLOTS:
        if wrapped := _WRAPPED_PBKDF2.fullmatch(stored_password):
            legacy_salt, argon_hash = wrapped.groups()
            candidate = hashlib.pbkdf2_hmac(
                "sha512", provided_password.encode("utf-8"), legacy_salt.encode("ascii"), 100_000,
            )
        else:
            argon_hash = stored_password if _ARGON2ID.fullmatch(stored_password) else None
            candidate = provided_password
        try:
            verified = _HASHER.verify(argon_hash or _DUMMY_HASH, candidate)
        except (InvalidHashError, VerificationError):
            return False
        return bool(argon_hash and verified)


def needs_password_rehash(stored_password: str) -> bool:
    return not _ARGON2ID.fullmatch(stored_password) or _HASHER.check_needs_rehash(stored_password)


def migrate_legacy_passwords(engine) -> tuple[int, int]:
    """Protect legacy credentials before the app accepts requests. Return counts by old format."""
    plaintext_count = 0
    pbkdf2_count = 0
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA secure_delete = ON")
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        last_username = None
        while True:
            if last_username is None:
                rows = connection.exec_driver_sql(
                    "SELECT username, password FROM users ORDER BY username LIMIT 100"
                ).all()
            else:
                rows = connection.exec_driver_sql(
                    "SELECT username, password FROM users WHERE username > ? ORDER BY username LIMIT 100",
                    (last_username,),
                ).all()
            if not rows:
                break
            for username, stored_password in rows:
                if not stored_password or _ARGON2ID.fullmatch(stored_password) or _WRAPPED_PBKDF2.fullmatch(stored_password):
                    continue
                if _LEGACY_PBKDF2.fullmatch(stored_password):
                    salt, digest = stored_password[:64], bytes.fromhex(stored_password[64:])
                    connection.exec_driver_sql(
                        "UPDATE users SET password = ? WHERE username = ?",
                        (f"pbkdf2-sha512:{salt}:{hash_password(digest)}", username),
                    )
                    pbkdf2_count += 1
                    continue
                connection.exec_driver_sql(
                    "UPDATE users SET password = ?, password_was_plaintext = 1 WHERE username = ?",
                    (hash_password(stored_password), username),
                )
                plaintext_count += 1
            last_username = rows[-1][0]
    return plaintext_count, pbkdf2_count



class PasswordHasher:
    hash = staticmethod(hash_password)
    verify = staticmethod(verify_password)

    @staticmethod
    def is_legacy_storage(stored_password: str) -> bool:
        return bool(stored_password) and not _ARGON2ID.fullmatch(stored_password)
