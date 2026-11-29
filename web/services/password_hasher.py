from __future__ import annotations

import binascii
import hashlib
import os


class PasswordHasher:
    LEGACY_MAX_LEN = 64
    SALT_HEX_LEN = 64
    ITERATIONS = 100_000

    def hash(self, password: str) -> str:
        salt = hashlib.sha256(os.urandom(60)).hexdigest().encode("ascii")
        pwdhash = hashlib.pbkdf2_hmac(
            "sha512",
            password.encode("utf-8"),
            salt,
            self.ITERATIONS,
        )
        pwdhash = binascii.hexlify(pwdhash)
        return (salt + pwdhash).decode("ascii")

    def verify(self, stored_password: str, provided_password: str) -> bool:
        if len(stored_password) < self.LEGACY_MAX_LEN:
            return stored_password == provided_password
        salt = stored_password[: self.SALT_HEX_LEN].encode("ascii")
        stored_hash = stored_password[self.SALT_HEX_LEN :]
        pwdhash = hashlib.pbkdf2_hmac(
            "sha512",
            provided_password.encode("utf-8"),
            salt,
            self.ITERATIONS,
        )
        pwdhash = binascii.hexlify(pwdhash).decode("ascii")
        return pwdhash == stored_hash

    def is_legacy_storage(self, stored_password: str) -> bool:
        return bool(stored_password) and len(stored_password) < self.LEGACY_MAX_LEN