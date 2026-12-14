"""Field protection for test directory and log records. Keep keys outside SQLite."""
import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESSIV


def has_phone_key() -> bool:
    return bool((os.getenv("JALSANKET_PHONE_KEY") or "").strip())


def _cipher() -> AESSIV | None:
    secret = os.getenv("JALSANKET_PHONE_KEY")
    if not secret:
        if os.getenv("ENVIRONMENT", "").lower() == "production" or os.getenv("RENDER", "").lower() == "true":
            raise ValueError("JALSANKET_PHONE_KEY required for phone storage")
        return None
    key = base64.b64decode(secret, altchars=b"-_", validate=True)
    if len(key) != 32:
        raise ValueError("Expected a Fernet-compatible 32-byte key")
    return AESSIV(hashlib.sha512(b"JalSanket phone v1" + key).digest())


def protect(value: str, field: str) -> str:
    cipher = _cipher()
    if cipher is None:
        return value
    # Deterministic per column for directory uniqueness and lookup.
    encrypted = cipher.encrypt(value.encode(), [field.encode()])
    return "siv1:" + base64.urlsafe_b64encode(encrypted).decode()


def reveal(value: str, field: str) -> str:
    if not value.startswith("siv1:"):
        return value
    cipher = _cipher()
    if not cipher:
        raise ValueError("Phone decryption key missing")
    return cipher.decrypt(base64.urlsafe_b64decode(value[5:]), [field.encode()]).decode()
