from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class EncryptionError(RuntimeError):
    pass


@lru_cache
def get_fernet() -> Fernet:
    key = get_settings().fernet_key.strip()
    if not key:
        raise EncryptionError("FERNET_KEY is not configured")
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise EncryptionError(f"Invalid FERNET_KEY: {exc}")


def encrypt_text(plain: str) -> str:
    if plain is None:
        plain = ""
    f = get_fernet()
    token = f.encrypt(plain.encode("utf-8"))
    return token.decode("utf-8")


def decrypt_text(cipher: str) -> str:
    if not cipher:
        return ""
    f = get_fernet()
    try:
        return f.decrypt(cipher.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        # Backward compatibility for legacy plaintext rows.
        return cipher
