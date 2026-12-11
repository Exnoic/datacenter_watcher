"""Reversible encryption for BMC passwords.

BMC passwords have to be sent to the BMC, so they cannot be one-way hashed.
They are encrypted with Fernet (AES-128-CBC + HMAC-SHA256); the key comes from
the CREDENTIAL_KEY environment variable and is never stored in the database.

Generate a key with:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

import os

from cryptography.fernet import Fernet, InvalidToken


class SecretsError(Exception):
    """The credential key is missing/invalid, or a stored secret cannot be decrypted."""


def _fernet() -> Fernet:
    key = os.environ.get("CREDENTIAL_KEY")
    if not key:
        raise SecretsError("CREDENTIAL_KEY is not set; cannot store or read BMC passwords")
    try:
        return Fernet(key.encode())
    except ValueError as error:
        raise SecretsError("CREDENTIAL_KEY is not a valid Fernet key") from error


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as error:
        raise SecretsError("Stored password cannot be decrypted (wrong CREDENTIAL_KEY?)") from error
