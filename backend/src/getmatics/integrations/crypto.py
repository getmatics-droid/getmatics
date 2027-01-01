"""Encryption of stored credentials (Google refresh tokens).

The key comes from CREDENTIALS_ENCRYPTION_KEY (Secret Manager on Cloud Run, .env
locally) and never touches the database. Several comma-separated keys allow
rotation: the first encrypts, all decrypt.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from getmatics.config import get_settings


class CredentialKeyError(RuntimeError):
    pass


def _fernet() -> MultiFernet:
    raw = get_settings().credentials_encryption_key.get_secret_value()
    keys = [k.strip() for k in raw.split(",") if k.strip()]
    if not keys:
        raise CredentialKeyError("CREDENTIALS_ENCRYPTION_KEY is not set")
    try:
        return MultiFernet([Fernet(k) for k in keys])
    except ValueError as exc:
        raise CredentialKeyError("CREDENTIALS_ENCRYPTION_KEY is not a valid Fernet key") from exc


def encrypt(plaintext: str) -> bytes:
    return _fernet().encrypt(plaintext.encode())


def decrypt(ciphertext: bytes) -> str:
    try:
        return _fernet().decrypt(bytes(ciphertext)).decode()
    except InvalidToken as exc:
        msg = "Stored credential cannot be decrypted with the current keys"
        raise CredentialKeyError(msg) from exc
